"""VRC Phone Camera PC app: camera control + video streaming in one program.

Phone  --UDP JSON :9100-->  app  --OSC :9000-->  VRChat
Phone  <--UDP JSON-------   app  <--OSC :9001--  VRChat
Phone  <--WebRTC :8889---   app  <--Spout-------  VRChat camera
Phone  --HTTP :9102------>  app  (downloads new VRChat photos)
"""

from __future__ import annotations

import argparse
import asyncio
import atexit
import functools
import http.server
import json
import logging
import os
import socket
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote

from pythonosc import dispatcher, osc_server, udp_client

from .mapper import CameraPose, PoseCodec, PoseMapper
from .mathutil import q_axis_angle, q_from_unity_euler, q_mul, q_to_unity_euler
from .motion import Follower, Recorder, Smoother, smooth_path

PHOTO_EXTS = {".png", ".jpg", ".jpeg"}
# Camera settings mirrored to the phone so its controls show the real values.
SYNCED_STATE = {"Mode", "Zoom", "Exposure", "Aperture", "FocalDistance", "OrientationIsLandscape",
                "Streaming", "LookAtMe", "AutoLevelRoll", "AutoLevelPitch", "Flying", "SmoothMovement"}
CAMERA_SETTINGS = {"Zoom", "Exposure", "Aperture", "FocalDistance"}
log = logging.getLogger("app")
TURN_AROUND = q_axis_angle((0, 1, 0), 180)
# VRChat camera options that move or turn the camera on their own and fight the
# phone (shows up as flicker/jitter). Names as shown in the VRChat camera menu.
FIGHTING_OPTIONS = {
    "LookAtMe": "Look-At-Me",
    "AutoLevelRoll": "Auto Level Roll",
    "AutoLevelPitch": "Auto Level Pitch",
    "Flying": "Fly mode",
    "SmoothMovement": "Smoothing",
}  # selfie: spin the camera around its own up axis


def default_pictures_dir() -> Path:
    return Path(os.environ.get("USERPROFILE", Path.home())) / "Pictures" / "VRChat"


class Helper:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.vrc = udp_client.SimpleUDPClient(args.vrc_host, args.vrc_port)
        self.codec = PoseCodec(args.pose_format)
        self.mapper = PoseMapper(scale=args.scale)
        self.smoother = Smoother(args.smoothing)
        self.recorder = Recorder()
        self.playing = False
        self.cam_pose: CameraPose | None = None
        self.phone_addr: tuple[str, int] | None = None
        self.last_phone_pose = None
        self.tracking = True
        self.chatbox_status = False
        self.selfie = False
        self.cam_flags: dict[str, bool] = {}
        self.cam_state: dict[str, object] = {}
        self.level_horizon = False
        self.height_lock: float | None = None
        self.want_height_lock = False
        self.height_offset = float(getattr(args, "height_offset", 0.0))
        self.target: CameraPose | None = None     # newest pose wanted, from the phone
        self.target_time = 0.0
        self.last_seq = -1
        self.last_target_pos = None
        self.last_sent: CameraPose | None = None   # last pose we told VRChat
        self.last_sent_time = 0.0
        self.target_moved_time = 0.0
        self.pose_bias = (0.0, 0.0, 0.0)  # VRChat may report the camera slightly off from where we set it
        self.toggle_sent: dict[str, float] = {}  # when we last flipped each VRChat toggle
        self.pending_toggles: dict[str, bool] = {}  # wanted, waiting to learn VRChat's current value
        self.session = os.urandom(4).hex()   # changes each start, so the phone knows to resend settings
        self.pending_recal = False
        self.video_quality = "sharp"
        self.want_landscape: bool | None = None
        self.zoom_target: float | None = None
        self.zoom_now: float | None = None
        self.zoom_sent_time = 0.0
        self.osc_listening = False          # False if another app (e.g. SlimeVR) owns our OSC port
        self.follower = Follower()          # experimental: follow joystick movement (camera Anchor = Local)
        self.avatar_speed = (0.0, 0.0)      # (m/s, time) from VRChat's VelocityMagnitude
        self.avatar_turn = (0.0, 0.0)       # (AngularY, time)
        self.phone_speed = 0.0              # m/s of the phone-driven target, smoothed
        self.last_speed_sample: tuple[float, tuple] | None = None
        self.auto_setup = True              # put the VRChat camera in the right state automatically
        self.last_phone_packet = 0.0
        self.avatar_active_sent: bool | None = None
        self.photo_paths: set[str] = set()  # only these files are served to the phone
        self.video_opts = None  # set by main() when streaming
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("0.0.0.0", args.phone_port))
        self.lock = threading.Lock()

    # ---------- VRChat -> app ----------
    def on_vrc(self, address: str, *values) -> None:
        if address == "/usercamera/Pose":
            pose = self.codec.decode(list(values))
            if pose is None:
                log.warning("unexpected Pose args: %r", values)
                return
            self.set_reported_pose(pose)
        else:
            if values:
                self.update_cam_state({address.rsplit("/", 1)[-1]: values[0]})
            if self.args.verbose:
                log.info("[vrc] %s %s", address, values)

    def on_query_values(self, values: dict) -> None:
        """Live values read from VRChat's OSCQuery server."""
        if not self.osc_listening:
            for name in ("VelocityMagnitude", "AngularY"):
                v = values.get("/avatar/parameters/" + name)
                if isinstance(v, (int, float)):
                    self.on_avatar_param(name, v)
        pose = values.get("/usercamera/Pose")
        if isinstance(pose, list):
            decoded = self.codec.decode(pose)
            if decoded:
                self.set_reported_pose(decoded)
        self.update_cam_state({k.rsplit("/", 1)[-1]: v for k, v in values.items() if k.startswith("/usercamera/")})

    def on_avatar_param(self, address: str, *values) -> None:
        if not values or not isinstance(values[0], (int, float)):
            return
        v = (float(values[0]), time.perf_counter())
        if address.endswith("VelocityMagnitude"):
            self.avatar_speed = v
        else:
            self.avatar_turn = v

    def avatar_motion(self, now: float) -> tuple[float, float]:
        # VRChat sends these when they change; a stale value means we missed the stop.
        speed = self.avatar_speed[0] if now - self.avatar_speed[1] < 1.0 else 0.0
        turn = self.avatar_turn[0] if now - self.avatar_turn[1] < 1.0 else 0.0
        return speed, turn

    def set_reported_pose(self, pose: CameraPose) -> None:
        now = time.perf_counter()
        with self.lock:
            self.cam_pose = pose
            sent = self.last_sent
            speed, turn = self.avatar_motion(now)
            if self.follower.enabled and self.mapper.calibrated and self.tracking:
                if self.follower.update(pose, self.pose_bias, now, speed, turn, self.phone_speed):
                    return
            if speed > 0.15 or abs(turn) > 0.05:
                return  # avatar moving: differences now are movement, not a fixed offset
            # Learn any fixed offset between what we send and what VRChat reports,
            # but only while the camera is holding still (no lag from movement).
            if sent and now - self.last_sent_time < 0.5 and now - self.target_moved_time > 0.7:
                d = tuple(a - b for a, b in zip(pose.pos, sent.pos))
                if sum(c * c for c in d) < 0.25:
                    self.pose_bias = tuple(0.8 * b + 0.2 * c for b, c in zip(self.pose_bias, d))  # type: ignore[assignment]

    def update_cam_state(self, changes: dict) -> None:
        changed = {}
        for name, v in changes.items():
            if name not in SYNCED_STATE:
                continue
            if isinstance(v, bool):
                # Right after we flip a toggle, VRChat (or a slower OSCQuery read) can
                # still report the old value. Acting on that would flip it straight
                # back, e.g. turning Fly mode ON, which hands the desktop mouse to the
                # camera. So ignore reports for a moment after we send one.
                if time.perf_counter() - self.toggle_sent.get(name, -10.0) < 2.5:
                    continue
                was = self.cam_flags.get(name)
                self.cam_flags[name] = v
                if v and not was and name in FIGHTING_OPTIONS and self.mapper.calibrated:
                    self.warn_fighting()
            if isinstance(v, float):
                v = round(v, 2)
                if name == "Zoom" and self.zoom_target is None and time.perf_counter() - self.zoom_sent_time > 1.0:
                    self.zoom_now = v  # zoomed in VRChat's own menu
            if self.cam_state.get(name) != v:
                self.cam_state[name] = v
                changed[name] = v
        for name in [n for n in self.pending_toggles if n in self.cam_flags]:
            self.set_toggle(name, self.pending_toggles[name])
        if changed:
            self.send_phone({"t": "cam", "state": changed})
            # Camera opened in another mode (VRChat opens in Photo): switch it for the phone.
            if self.auto_setup and self.phone_addr and ("Mode" in changed or changed.get("Streaming") is False):
                self.ensure_camera_ready()
            if "OrientationIsLandscape" in changed and self.video_opts:
                self.video_opts.portrait = not bool(changed["OrientationIsLandscape"])

    def set_vrc_port(self, port: int) -> None:
        if port != self.args.vrc_port and not self.args.vrc_port_set:
            log.info("VRChat listens for OSC on port %d", port)
            self.args.vrc_port = port
            self.vrc = udp_client.SimpleUDPClient(self.args.vrc_host, port)

    def start_osc_listener(self) -> None:
        d = dispatcher.Dispatcher()
        d.map("/usercamera/*", self.on_vrc)
        d.map("/avatar/parameters/VelocityMagnitude", self.on_avatar_param)
        d.map("/avatar/parameters/AngularY", self.on_avatar_param)
        try:
            server = osc_server.ThreadingOSCUDPServer(("127.0.0.1", self.args.listen_port), d)
        except OSError:
            # Another OSC app owns the port. We can still read the camera through OSCQuery.
            log.warning("Port %d is used by another OSC app; reading the camera through OSCQuery instead",
                        self.args.listen_port)
            return
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.osc_listening = True
        log.info("Listening for VRChat on 127.0.0.1:%d", self.args.listen_port)

    def send_pose(self, pose: CameraPose) -> None:
        now = time.perf_counter()
        with self.lock:
            pose = self.follower.apply(pose)
            if self.follower.enabled:
                self.follower.record(pose, now)
        self.vrc.send_message("/usercamera/Pose", self.codec.encode(pose))
        self.last_sent = pose
        self.last_sent_time = now

    # ---------- phone <-> app ----------
    def send_phone(self, msg: dict) -> None:
        if self.phone_addr:
            self.sock.sendto(json.dumps(msg).encode(), self.phone_addr)

    def status(self, note: str = "") -> None:
        self.send_phone({
            "t": "status",
            "calibrated": self.mapper.calibrated,
            "vrchat": self.cam_pose is not None,
            "tracking": self.tracking,
            "recording": self.recorder.recording,
            "playing": self.playing,
            "clip": round(self.recorder.duration, 1),
            "scale": self.mapper.scale,
            "selfie": self.selfie,
            "level": self.level_horizon,
            "follow": self.follower.enabled,
            "height_lock": self.want_height_lock,
            "height": self.height_offset,
            "smooth": round(self.smoother.strength, 3),
            "chatbox_status": self.chatbox_status,
            "auto_setup": self.auto_setup,
            "landscape": self.want_landscape,
            "video_quality": self.video_quality,
            "session": self.session,
            "note": note,
        })

    def handle_phone(self, msg: dict) -> None:
        t = msg.get("t")
        if t == "pose":
            # Wi-Fi can deliver packets late or out of order; drop anything older
            # than what we already have (that caused occasional back-jumps).
            n = msg.get("n")
            if isinstance(n, int):
                if self.last_seq - 1000 < n <= self.last_seq:
                    return
                self.last_seq = n
            self.last_phone_packet = time.perf_counter()
            p, q = tuple(msg["p"]), tuple(msg["q"])
            prev = self.last_phone_pose
            self.last_phone_pose = (p, q)
            if self.pending_recal:
                self.pending_recal = False
                self.calibrate()
                return
            # ARKit sometimes re-finds its place and the position jumps. At 60 Hz a
            # real hand can't move 30 cm between frames, so treat that as a glitch.
            if prev and self.last_target_pos and sum((a - b) ** 2 for a, b in zip(p, prev[0])) > 0.09:
                self.mapper.reanchor_position(self.last_target_pos, p)
            if not self.tracking or self.playing:
                return
            target = self.mapper.map(p, q)
            if target is not None:
                self.last_target_pos = target.pos
                if self.selfie:
                    target = CameraPose(target.pos, q_mul(target.rot, TURN_AROUND))
                new_target = self.stabilize(target)
                now = time.perf_counter()
                with self.lock:
                    old = self.target
                    if old is None or sum((a - b) ** 2 for a, b in zip(old.pos, new_target.pos)) > 2.5e-5:
                        self.target_moved_time = now
                    self.target = new_target
                    self.target_time = now
                    self.track_phone_speed(new_target, now)
        elif t == "calibrate":
            self.calibrate()
        elif t == "capture":
            delay = max(0, min(30, int(msg.get("delay", 0))))
            burst = max(1, min(10, int(msg.get("burst", 1))))
            threading.Thread(target=self.capture, args=(delay, bool(msg.get("chatbox")), burst), daemon=True).start()
        elif t == "level":
            self.level_horizon = bool(msg["v"])
        elif t == "video_quality":
            # "fast": 720p, less to encode and send, so lower delay on weak Wi-Fi.
            self.video_quality = "fast" if msg.get("v") == "fast" else "sharp"
            if self.video_opts:
                self.video_opts.box = (1280, 720) if self.video_quality == "fast" else None
        elif t == "follow":
            self.set_follow(bool(msg["v"]))
        elif t == "height":
            self.height_offset = max(-2.0, min(3.0, float(msg["v"])))
        elif t == "height_lock":
            self.want_height_lock = bool(msg["v"])
            self.height_lock = None  # taken from the next pose
        elif t == "auto_setup":
            self.auto_setup = bool(msg["v"])
        elif t == "mode":
            self.vrc.send_message("/usercamera/Mode", int(msg["v"]))
        elif t == "zoom":
            # Eased and sent at most 30 times a second by output_loop: a burst of
            # instant zoom jumps redraws the whole picture every frame, which floods
            # the video stream (freezes) and can make the camera hitch.
            self.zoom_target = max(20.0, min(150.0, float(msg["v"])))
        elif t == "set" and msg.get("key") in CAMERA_SETTINGS:
            self.vrc.send_message(f"/usercamera/{msg['key']}", float(msg["v"]))
        elif t == "scale":
            if self.last_phone_pose:
                self.mapper.set_scale(float(msg["v"]), *self.last_phone_pose)
            else:
                self.mapper.scale = float(msg["v"])
            self.status(f"Movement scale {self.mapper.scale:g}x")
        elif t == "smooth":
            self.smoother.strength = max(0.0, min(1.0, float(msg["v"])))
        elif t == "tracking":
            self.tracking = bool(msg["v"])
            self.smoother.reset()
            self.update_avatar_active()
            self.status()
        elif t == "selfie":
            self.selfie = bool(msg["v"])
            self.status("Selfie view" if self.selfie else "Normal view")
        elif t == "chatbox_status":
            self.chatbox_status = bool(msg["v"])
            if not self.chatbox_status:
                self.chatbox("")
        elif t == "rec":
            self.handle_rec(str(msg.get("v")))
        elif t == "orientation":
            landscape = bool(msg["landscape"])
            self.want_landscape = landscape
            # A toggle: sending it flips it, so only send when VRChat's is different.
            self.set_toggle("OrientationIsLandscape", landscape)
            if self.video_opts:
                self.video_opts.portrait = not landscape
        elif t == "ping":
            self.status()
        elif t == "hello":
            self.last_seq = -1  # the phone app (re)started and counts from 1 again
            # A restarted phone app has a new ARKit space, so the old calibration
            # would throw the camera somewhere else. Re-anchor on its first pose,
            # where the camera is now (no jump).
            self.pending_recal = self.mapper.calibrated
            log.info("Phone connected from %s", self.phone_addr[0] if self.phone_addr else "?")
            self.status("connected")
            if self.auto_setup:
                self.ensure_camera_ready(opening=True)
            if self.cam_state:
                self.send_phone({"t": "cam", "state": self.cam_state})

    # ---------- photos, chatbox ----------
    def chatbox(self, text: str) -> None:
        # [text, send now (skip keyboard), play notification sound]
        self.vrc.send_message("/chatbox/input", [text, True, False])

    def capture(self, delay: int, chat: bool, burst: int = 1) -> None:
        for n in range(delay, 0, -1):
            if chat:
                self.chatbox(f"📸 Photo in {n}...")
            time.sleep(1)
        for i in range(burst):
            if i:
                time.sleep(0.6)  # VRChat needs a moment between photos
            self.vrc.send_message("/usercamera/Capture", True)
        if chat:
            self.chatbox("📸 Click!" if burst == 1 else f"📸 {burst} photos!")

    def stabilize(self, pose: CameraPose) -> CameraPose:
        """Optional gimbal-like helpers: keep the horizon level and/or hold the height."""
        pos, rot = pose.pos, pose.rot
        if self.level_horizon:
            ex, ey, _ = q_to_unity_euler(rot)
            rot = q_from_unity_euler(ex, ey, 0.0)  # Unity's Z euler angle is roll
        if self.want_height_lock:
            if self.height_lock is None:
                self.height_lock = pos[1]
            pos = (pos[0], self.height_lock, pos[2])
        if self.height_offset:
            pos = (pos[0], pos[1] + self.height_offset, pos[2])
        return CameraPose(pos, rot)

    def output_loop(self) -> None:
        """Send the camera pose to VRChat at a steady rate, smoothing toward the
        newest phone pose. Decoupling from packet arrival hides Wi-Fi jitter."""
        interval = 1.0 / self.args.rate
        next_t = time.perf_counter()
        while True:
            next_t += interval
            delay = next_t - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            else:
                next_t = time.perf_counter()  # fell behind; don't try to catch up
            # Phone gone quiet (app closed, Wi-Fi lost): hide the avatar prop.
            silent = time.perf_counter() - self.last_phone_packet > 5
            if silent and self.avatar_active_sent:
                self.update_avatar_active(force_off=True)
            elif not silent and self.avatar_active_sent is False and self.mapper.calibrated and self.tracking:
                self.update_avatar_active()
            try:
                self.output_tick(interval)
            except Exception:  # noqa: BLE001 - keep driving the camera no matter what
                log.exception("Camera update failed")
                time.sleep(0.5)

    def output_tick(self, interval: float) -> None:
        self.step_zoom(interval)
        with self.lock:
            target, age = self.target, time.perf_counter() - self.target_time
        if target is None or self.playing or not self.tracking or age > 1.0:
            return  # phone quiet: leave the camera alone
        out = self.smoother(target)
        self.recorder.add(out)
        self.send_pose(out)

    def step_zoom(self, dt: float) -> None:
        goal = self.zoom_target
        if goal is None:
            return
        now = time.perf_counter()
        cur = self.zoom_now if self.zoom_now is not None else goal
        # Ease toward the pinch (time constant 0.08 s) so zoom glides instead of jumping.
        cur = goal if abs(goal - cur) < 0.05 else cur + (goal - cur) * min(1.0, dt / 0.08)
        if cur == goal:
            self.zoom_target = None
        elif now - self.zoom_sent_time < 1 / 30:
            self.zoom_now = cur
            return
        self.zoom_now = cur
        self.zoom_sent_time = now
        self.vrc.send_message("/usercamera/Zoom", round(cur, 2))

    def chatbox_loop(self) -> None:
        # VRChat clears chatbox text after a while, so repeat it.
        while True:
            time.sleep(15)
            if self.chatbox_status and self.mapper.calibrated and self.tracking:
                self.chatbox("🎥 Filming with phone camera")

    # ---------- avatar (optional; see docs/avatar-setup.md) ----------
    def update_avatar_active(self, force_off: bool = False) -> None:
        on = bool(self.mapper.calibrated and self.tracking and not force_off)
        self.avatar_active_sent = on
        self.vrc.send_message("/avatar/parameters/PhoneCamActive", on)

    # ---------- recorded moves ----------
    def handle_rec(self, cmd: str) -> None:
        if cmd == "start" and self.mapper.calibrated:
            self.playing = False
            self.recorder.start()
            self.status("Recording move")
        elif cmd == "stop":
            self.recorder.stop()
            self.status(f"Recorded {self.recorder.duration:.1f}s")
        elif cmd == "play" and self.recorder.path and not self.playing:
            self.recorder.stop()
            threading.Thread(target=self.play_path, daemon=True).start()
        elif cmd == "stop_play":
            self.playing = False

    def play_path(self) -> None:
        self.playing = True
        self.status("Playing move")
        path = smooth_path(self.recorder.path)
        start = time.perf_counter()
        for t, pose in path:
            if not self.playing:
                break
            wait = start + t - time.perf_counter()
            if wait > 0:
                time.sleep(wait)
            self.send_pose(pose)
        self.playing = False
        self.smoother.reset()
        # Re-anchor so live tracking resumes from where the move ended.
        if self.last_phone_pose and path:
            self.mapper.calibrate(self.unapply(path[-1][1]), *self.last_phone_pose)
        self.status("Move finished")

    def ensure_camera_ready(self, opening: bool = False) -> None:
        """Put VRChat's camera in the state the phone needs: Stream mode with the
        Spout feed on, and none of the options that move the camera by themselves.
        VRChat's toggles flip when sent, so we only send ones we know are wrong."""
        mode = self.cam_state.get("Mode")
        if mode != 2 and (opening or mode not in (None, 0)):
            self.vrc.send_message("/usercamera/Mode", 2)
            log.info("Switched the VRChat camera to Stream mode")
        now = time.perf_counter()
        if self.cam_state.get("Streaming") is False and now - self.toggle_sent.get("Streaming", -10.0) > 2.5:
            self.vrc.send_message("/usercamera/Streaming", True)
            self.toggle_sent["Streaming"] = now
            self.cam_state["Streaming"] = True
            log.info("Turned on the camera's Spout stream")
        fixed = []
        for key, label in FIGHTING_OPTIONS.items():
            if self.cam_flags.get(key) and now - self.toggle_sent.get(key, -10.0) > 2.5:
                self.vrc.send_message(f"/usercamera/{key}", False)
                self.toggle_sent[key] = now
                self.cam_flags[key] = False
                fixed.append(label)
        if fixed:
            self.status("Turned off " + ", ".join(fixed) + " so it doesn't fight the phone")

    def set_toggle(self, name: str, want: bool) -> None:
        """Make a VRChat camera toggle match `want`. Toggles flip when sent, so
        send only if VRChat's current value is known and different."""
        have = self.cam_flags.get(name)
        if have is None:
            self.pending_toggles[name] = want  # applied once VRChat tells us its value
            return
        self.pending_toggles.pop(name, None)
        now = time.perf_counter()
        if have != want and now - self.toggle_sent.get(name, -10.0) > 2.5:
            self.vrc.send_message(f"/usercamera/{name}", want)
            self.toggle_sent[name] = now
            self.cam_flags[name] = want
            self.cam_state[name] = want

    def warn_fighting(self) -> None:
        if self.auto_setup:
            return self.ensure_camera_ready()
        on = [label for key, label in FIGHTING_OPTIONS.items() if self.cam_flags.get(key)]
        if on:
            msg = "Turn off " + ", ".join(on) + " in the VRChat camera to stop flicker"
            log.info(msg)
            self.status(msg)

    def unflip(self, pose: CameraPose) -> CameraPose:
        """The camera's 'phone-facing' pose, undoing the selfie turn if it's on."""
        return CameraPose(pose.pos, q_mul(pose.rot, TURN_AROUND)) if self.selfie else pose

    def unapply(self, pose: CameraPose) -> CameraPose:
        """Undo the extras we add on top of the phone (selfie turn, height offset),
        so re-anchoring on a pose doesn't add them a second time."""
        pose = self.unflip(pose)
        if self.height_offset:
            pose = CameraPose((pose.pos[0], pose.pos[1] - self.height_offset, pose.pos[2]), pose.rot)
        return pose

    def track_phone_speed(self, target: CameraPose, now: float) -> None:
        last = self.last_speed_sample
        self.last_speed_sample = (now, target.pos)
        if last is None or now - last[0] <= 0 or now - last[0] > 0.5:
            return
        d = sum((a - b) ** 2 for a, b in zip(target.pos, last[1])) ** 0.5
        self.phone_speed = 0.7 * self.phone_speed + 0.3 * (d / (now - last[0]))

    def set_follow(self, on: bool) -> None:
        if on == self.follower.enabled:
            return
        if not on and self.mapper.calibrated and self.last_phone_pose is not None:
            # Re-anchor where the camera is now, so turning it off doesn't make it jump back.
            self.calibrate()
        with self.lock:
            self.follower.reset()
            self.follower.enabled = on
        self.status("Follow on: set the VRChat camera's Anchor to Local" if on else "Follow off")

    def calibration_base(self) -> CameraPose | None:
        """Where the camera really is now. While we're driving it, that's the pose
        we last sent; otherwise VRChat's reported pose (corrected for any offset)."""
        with self.lock:
            sent, cam, bias = self.last_sent, self.cam_pose, self.pose_bias
        if sent is not None and time.perf_counter() - self.last_sent_time < 1.0:
            return self.unapply(sent)
        if cam is None:
            return None
        if self.last_sent is None:
            # Never driven it this session: VRChat's pose is the truth, nothing to undo.
            return cam
        corrected = CameraPose(tuple(c - b for c, b in zip(cam.pos, bias)), cam.rot)  # type: ignore[arg-type]
        return self.unapply(corrected)

    def calibrate(self) -> None:
        if self.auto_setup:
            self.ensure_camera_ready(opening=True)
        if self.last_phone_pose is None:
            return self.status("No movement from the phone yet")
        cam = self.calibration_base()
        if cam is None:
            return self.status("No camera position from VRChat yet. Open the camera and move it a little.")
        self.mapper.calibrate(cam, *self.last_phone_pose)
        with self.lock:
            self.follower.reset()  # the new calibration already includes any follow offset
        self.smoother.reset()
        self.height_lock = None
        with self.lock:
            self.target = None
        log.info("Calibrated at camera position %s", tuple(round(c, 2) for c in cam.pos))
        self.update_avatar_active()
        self.status("calibrated")
        self.warn_fighting()

    def phone_loop(self) -> None:
        log.info("Listening for the phone on UDP %d", self.args.phone_port)
        while True:
            try:
                data, addr = self.sock.recvfrom(4096)
            except OSError:  # Windows reports ICMP errors here (phone app closed)
                time.sleep(0.01)
                continue
            self.phone_addr = addr
            try:
                self.handle_phone(json.loads(data))
            except (ValueError, KeyError, TypeError) as e:
                log.warning("bad message %r: %s", data[:80], e)
            except Exception:  # noqa: BLE001 - never let one bad moment stop the phone link
                log.exception("Error handling %r", data[:80])

    # ---------- photo transfer ----------
    def start_photo_server(self) -> None:
        root = self.args.pictures
        allowed = self.photo_paths

        class PhotoHandler(http.server.SimpleHTTPRequestHandler):
            # Serve only photos taken while the app runs; no folder listings.
            def do_GET(self):  # noqa: N802
                if self.path.split("?")[0] not in allowed:
                    self.send_error(404)
                    return
                super().do_GET()

            def do_HEAD(self):  # noqa: N802
                self.do_GET()

            def list_directory(self, path):
                self.send_error(404)

            def log_message(self, *a, **k):
                pass

        handler = functools.partial(PhotoHandler, directory=str(root))
        server = http.server.ThreadingHTTPServer(("0.0.0.0", self.args.http_port), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        threading.Thread(target=self.watch_photos, daemon=True).start()
        log.info("Watching %s for new photos", root)

    def watch_photos(self) -> None:
        """Look for new photos. Only folders changed since the last look are
        scanned, so a big VRChat photo library doesn't cost CPU."""
        root: Path = self.args.pictures
        started = time.time()
        last = started
        seen: set[Path] = set()
        while True:
            time.sleep(1.0)
            if not root.exists():
                continue
            now = time.time()
            dirs = [root] + [d for d in root.iterdir() if d.is_dir()]
            for d in dirs:
                try:
                    if d.stat().st_mtime < last - 2:
                        continue
                    files = list(d.iterdir())
                except OSError:
                    continue
                for p in files:
                    if p.suffix.lower() not in PHOTO_EXTS or p in seen:
                        continue
                    try:
                        if p.stat().st_mtime < started:
                            continue
                    except OSError:
                        continue
                    seen.add(p)
                    self.announce_photo(p)
            last = now

    def announce_photo(self, p: Path) -> None:
        # Wait until VRChat has finished writing (size stops changing).
        size = -1
        for _ in range(20):
            try:
                s = p.stat().st_size
            except OSError:
                return
            if s == size and s > 0:
                break
            size = s
            time.sleep(0.25)
        rel = "/" + quote(p.relative_to(self.args.pictures).as_posix())
        self.photo_paths.add(rel)
        log.info("New photo %s", p.name)
        self.send_phone({"t": "photo", "path": rel, "port": self.args.http_port})

    def start_background(self) -> None:
        self.start_osc_listener()
        if self.args.pictures:
            self.start_photo_server()
        threading.Thread(target=self.chatbox_loop, daemon=True).start()
        threading.Thread(target=self.phone_loop, daemon=True).start()
        threading.Thread(target=self.output_loop, daemon=True, name="pose-out").start()


def advertise(args: argparse.Namespace):
    """Announce the app on the local network (Bonjour) so the phone finds it."""
    try:
        from zeroconf import ServiceInfo, Zeroconf
    except ImportError:
        log.info("zeroconf not installed; the phone will need the IP typed in")
        return None
    ip = local_ip()
    info = ServiceInfo(
        "_vrcphonecam._udp.local.",
        f"VRC Phone Camera on {socket.gethostname()}._vrcphonecam._udp.local.",
        addresses=[socket.inet_aton(ip)],
        port=args.phone_port,
        properties={"video": str(args.video_port), "photos": str(args.http_port)},
    )
    zc = Zeroconf()
    try:
        zc.register_service(info)
        log.info("Phone app can find this PC automatically")
    except Exception as e:  # noqa: BLE001 - discovery is a convenience only
        log.warning("Could not announce on the network (%s); type the IP in the phone app", e)
    return zc


def local_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no packet is sent
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def parse_size(text: str) -> tuple[int, int] | None | str:
    t = text.lower().strip()
    presets = {"auto": "auto", "source": None, "native": None, "1080p": (1920, 1080),
               "720p": (1280, 720), "540p": (960, 540), "1440p": (2560, 1440)}
    if t in presets:
        return presets[t]
    w, h = t.split("x")
    return int(w), int(h)


def main() -> None:
    ap = argparse.ArgumentParser(description="VRC Phone Camera: control VRChat's camera from your iPhone")
    ap.add_argument("--vrc-host", default="127.0.0.1")
    ap.add_argument("--vrc-port", type=int, default=9000, help="VRChat OSC input port")
    ap.add_argument("--listen-port", type=int, default=9001, help="VRChat OSC output port")
    ap.add_argument("--phone-port", type=int, default=9100)
    ap.add_argument("--http-port", type=int, default=9102)
    ap.add_argument("--scale", type=float, default=1.0, help="Metres in game per metre of phone movement")
    ap.add_argument("--smoothing", type=float, default=0.3, help="0 = raw, 1 = very smooth")
    ap.add_argument("--height-offset", type=float, default=0.0, help="Raise (+) or lower (-) the camera, metres")
    ap.add_argument("--rate", type=int, default=60, help="Camera updates sent to VRChat per second")
    ap.add_argument("--pose-format", choices=["auto", "euler", "quat"], default="auto")
    ap.add_argument("--pictures", type=Path, default=default_pictures_dir())
    # video
    ap.add_argument("--video", choices=["spout", "test", "off"], default="spout",
                    help="spout = VRChat camera, test = moving test image, off = use OBS/MediaMTX instead")
    ap.add_argument("--video-port", type=int, default=8889)
    ap.add_argument("--video-size", default="auto",
                    help="auto (1080p on a graphics-card encoder, else 720p), 1080p, 720p, 540p, source, or WxH")
    ap.add_argument("--fps", type=int, default=60)
    ap.add_argument("--encoder", default="auto", help="auto, h264_nvenc, h264_amf, h264_qsv, libx264")
    ap.add_argument("--spout-sender", default="", help="Spout sender name (default: the active one)")
    ap.add_argument("--flip-video", action="store_true", help="Flip the video if it shows upside down")
    ap.add_argument("--portrait-video", choices=["crop", "rotate-cw", "rotate-ccw", "off"], default="crop",
                    help="How to make the video vertical when the phone is in portrait")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    args.vrc_port_set = any(a.startswith("--vrc-port") for a in sys.argv[1:])

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("aioice").setLevel(logging.WARNING)
    logging.getLogger("aiortc").setLevel(logging.WARNING)

    helper = Helper(args)
    helper.start_background()

    def on_exit() -> None:
        # Don't leave the avatar prop or a chatbox message behind.
        try:
            helper.update_avatar_active(force_off=True)
            if helper.chatbox_status:
                helper.chatbox("")
        except Exception:  # noqa: BLE001
            pass

    atexit.register(on_exit)
    log.info("This PC's IP (if the phone doesn't find it automatically): %s", local_ip())
    _zc = advertise(args)  # keep a reference so it stays registered
    from .vrc_query import VRChatQuery
    VRChatQuery(helper.on_query_values, helper.set_vrc_port,
                fast=lambda: not helper.osc_listening and helper.follower.enabled).start()

    if args.video == "off":
        threading.Event().wait()
        return

    from . import streamer

    if args.encoder != "auto":
        streamer.pick_encoder(args.encoder)
    source = (streamer.TestPatternSource() if args.video == "test"
              else streamer.SpoutSource(args.spout_sender, args.flip_video))
    helper.video_opts = streamer.VideoOptions(args.portrait_video)
    st = streamer.Streamer(source, port=args.video_port, size=parse_size(args.video_size), max_fps=args.fps,
                           opts=helper.video_opts)
    try:
        asyncio.run(st.run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
