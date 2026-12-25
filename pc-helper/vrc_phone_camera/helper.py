"""VRC Phone Camera PC app: camera control + video streaming in one program.

Phone app  --UDP JSON :9100-->  app  --OSC :9000-->  VRChat
Phone app  <--UDP JSON-------   app  <--OSC :9001--  VRChat
Phone app  --HTTP :9102------>  app  (downloads new VRChat photos)
Any phone  <--WebRTC :8889---   app  <--Spout-------  VRChat camera
Browser    <--WebRTC :8889-->   app  (the same messages, see webserver.py)
"""

from __future__ import annotations

import argparse
import asyncio
import atexit
import functools
import http.server
import json
import logging
import math
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from urllib.parse import quote

from pythonosc import dispatcher, osc_server, udp_client

from . import osc_service
from .mapper import CameraPose, PoseCodec, PoseMapper
from .mathutil import q_axis_angle, q_from_unity_euler, q_mul, q_rotate, q_to_unity_euler, yaw_deg
from .motion import Follower, Recorder, Smoother, smooth_path
from .placement import HUMAN_EYES, Placer
from .version import version
from .webserver import WebServer, local_ips

PHOTO_EXTS = {".png", ".jpg", ".jpeg"}
# What shows up in the picture. On/off switches in VRChat's camera menu.
MASKS = {"LocalPlayer", "RemotePlayer", "Environment", "ShowUIInCamera", "GreenScreen"}
# Camera settings mirrored to the phone so its controls show the real values.
SYNCED_STATE = {"Mode", "Zoom", "Exposure", "Aperture", "FocalDistance", "OrientationIsLandscape",
                "Streaming", "LookAtMe", "AutoLevelRoll", "AutoLevelPitch", "Flying", "SmoothMovement"} | MASKS
# Several phones and browsers can be connected, but one at a time moves the camera.
# These messages make their sender the one...
TAKES_CONTROL = {"take", "calibrate", "recall", "zero_height", "orbit"}
# ...and these only count when they come from it. (Phones keep sending their settings
# until the PC matches, so two phones would undo each other's changes forever.)
CONTROLLER_ONLY = {"pose", "stick", "turn", "tracking", "scale", "smooth", "height", "selfie", "level",
                   "height_lock", "follow", "frame_me", "chatbox_status", "auto_setup", "orientation",
                   "video_quality"}
CAMERA_SETTINGS = {"Zoom", "Exposure", "Aperture", "FocalDistance"}
LOOK_OFFSETS = {"LookAtMeXOffset", "LookAtMeYOffset"}
log = logging.getLogger("app")
TURN_AROUND = q_axis_angle((0, 1, 0), 180)  # selfie: spin the camera around its own up axis
# VRChat camera options that move or turn the camera on their own and fight the
# phone (shows up as flicker/jitter). Names as shown in the VRChat camera menu.
FIGHTING_OPTIONS = {
    "LookAtMe": "Look-At-Me",
    "AutoLevelRoll": "Auto Level Roll",
    "AutoLevelPitch": "Auto Level Pitch",
    "Flying": "Fly mode",
    "SmoothMovement": "Smoothing",
}


class Link:
    """One connection: an iPhone or Android app (UDP) or a browser (WebRTC)."""

    def __init__(self, send, device: str, name: str) -> None:
        self.send, self.device, self.name = send, device, name
        self.seen = time.perf_counter()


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
        self.links: dict[str, Link] = {}         # everything connected, by address
        self.driver: str | None = None           # the device that moves the camera
        self.poses: dict[str, tuple] = {}        # newest pose of each device: (time, position, rotation)
        self.msg_lock = threading.RLock()        # one message at a time, whichever way it came in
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
        self.osc_service = None             # our OSCQuery announcement, if we need one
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
        self.placer = Placer(self)          # brings the camera back to the phone
        self.read_vrc = lambda path: {}     # asks VRChat for one value; set by main()
        self.cam_pose_time = 0.0
        self.pose_heard = False             # VRChat sends us Pose live (else we only have OSCQuery's)
        self.last_query_pose: list | None = None
        self.flag_echo: dict[str, bool] = {}     # newest on/off value VRChat sent for each toggle
        self.look_offsets: dict[str, float] = {}
        self.cam_open = False               # we have proof it's open. Mode isn't always: see on_mode()
        self.cam_closed = False             # seen closing: don't send poses until it opens again
        self.cam_closed_time = 0.0
        self.mode_time = -10.0              # last time the camera mode was set or reported
        self.mode_sent, self.mode_sent_time = 0, -10.0
        self.mode_zero_time = -10.0
        self.play_thread: threading.Thread | None = None
        self.stick: tuple | None = None     # on-screen stick: (right, up, forward, turn, time)
        self.stick_seq = -1
        self.frame_me = False               # VRChat's Look-At-Me aims the camera, the phone only moves it
        self.auto_scale = False             # movement scale follows the avatar's size
        self.eye: float | None = None       # the avatar's eye height, when VRChat has told us
        self.flip_lock = threading.RLock()
        self.wishes: dict[str, bool] = {}   # toggles waiting to be set
        self.osc_heard = False              # VRChat has sent us something
        self.vrchat_running = lambda: None  # with OSC on, that is. None = can't tell. Set by main()
        self.video_is_vrchat = lambda: False    # is VRChat's camera in the video right now? Set by main()

    # ---------- VRChat -> app ----------
    def on_vrc(self, address: str, *values) -> None:
        if address == "/usercamera/Pose":
            pose = self.codec.decode(list(values))
            if pose is None:
                log.warning("unexpected Pose args: %r", values)
                return
            self.pose_heard = True
            self.set_reported_pose(pose)
        else:
            if values:
                name = address.rsplit("/", 1)[-1]
                if isinstance(values[0], bool):
                    self.flag_echo[name] = values[0]
                self.update_cam_state({name: values[0]})
            if self.args.verbose:
                log.info("[vrc] %s %s", address, values)

    def on_query_values(self, values: dict) -> None:
        """Live values read from VRChat's OSCQuery server."""
        self.on_eye_height("", values.get("/avatar/eyeheight"))
        if not self.osc_listening:
            for name in ("VelocityMagnitude", "AngularY"):
                v = values.get("/avatar/parameters/" + name)
                if isinstance(v, (int, float)):
                    self.on_avatar_param(name, v)
        pose = values.get("/usercamera/Pose")
        # OSCQuery's Pose can be stale, so it's only a stand-in until VRChat sends Pose
        # live, and hearing the same value again isn't news.
        if isinstance(pose, list) and not self.pose_heard and pose != self.last_query_pose:
            leftover, self.last_query_pose = self.last_query_pose is None, pose
            decoded = self.codec.decode(pose)
            if decoded:
                self.set_reported_pose(decoded, proof=not leftover)
        self.update_cam_state({k.rsplit("/", 1)[-1]: v for k, v in values.items() if k.startswith("/usercamera/")})

    def on_avatar_param(self, address: str, *values) -> None:
        if not values or not isinstance(values[0], (int, float)):
            return
        v = (float(values[0]), time.perf_counter())
        if address.endswith("VelocityMagnitude"):
            self.avatar_speed = v
        else:
            self.avatar_turn = v

    def on_eye_height(self, address: str, *values) -> None:
        v = values[0] if values else None
        if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v < 10000 and v != self.eye:
            self.eye = float(v)
            if self.auto_scale:
                with self.msg_lock:
                    self.apply_auto_scale()

    def apply_auto_scale(self) -> None:
        """VRChat scales the world to your avatar: for one half your size, moving your real
        hand 10 cm moves the avatar's hand 5 cm. The camera has to do the same to stay in it."""
        self.set_scale(max(0.02, min(50.0, self.eye_height() / HUMAN_EYES)))

    def set_scale(self, scale: float) -> None:
        if self.last_phone_pose:
            self.mapper.set_scale(scale, *self.last_phone_pose)
        else:
            self.mapper.scale = scale

    def avatar_motion(self, now: float) -> tuple[float, float]:
        # VRChat sends these when they change; a stale value means we missed the stop.
        speed = self.avatar_speed[0] if now - self.avatar_speed[1] < 1.0 else 0.0
        turn = self.avatar_turn[0] if now - self.avatar_turn[1] < 1.0 else 0.0
        return speed, turn

    def set_reported_pose(self, pose: CameraPose, proof: bool = True) -> None:
        now = time.perf_counter()
        if pose.pos == (0.0, 0.0, 0.0):
            return  # VRChat hasn't filled it in yet. Calibrating on this sent the camera to the world's origin.
        if self.cam_closed and now - self.cam_closed_time > 0.5:
            self.camera_opened()  # it moves, so it's open, even if we missed the Mode report
        self.cam_open |= proof and not self.cam_closed
        with self.lock:
            self.cam_pose, self.cam_pose_time = pose, now
            if self.placer.busy:
                self.placer.on_report(pose)
                return
            sent = self.last_sent
            speed, turn = self.avatar_motion(now)
            if self.follower.enabled and self.mapper.calibrated and self.tracking:
                if self.follower.update(pose, self.pose_bias, now, speed, turn, self.phone_speed, not self.frame_me):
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
            if isinstance(v, str) or (isinstance(v, float) and not math.isfinite(v)):
                continue  # OSCQuery says "NaN" for settings that aren't filled in yet
            if name in LOOK_OFFSETS and not self.placer.busy:
                self.look_offsets[name] = float(v)
            if name not in SYNCED_STATE or (name == "Mode" and self.is_echo(v)):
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
                if v and not was and name in self.fighting() and self.mapper.calibrated:
                    self.warn_fighting()
            if isinstance(v, float):
                v = round(v, 2)
                if name == "Zoom" and self.zoom_target is None and time.perf_counter() - self.zoom_sent_time > 1.0:
                    self.zoom_now = v  # zoomed in VRChat's own menu
            if self.cam_state.get(name) != v:
                before = self.cam_state.get(name)
                self.cam_state[name] = v
                changed[name] = v
                if name == "Mode":
                    self.on_mode(before, v)
        for name in [n for n in self.pending_toggles if n in self.cam_flags]:
            self.set_toggle(name, self.pending_toggles[name])
        if changed:
            self.send_phone({"t": "cam", "state": changed})
            # Camera opened in another mode (VRChat opens in Photo): switch it for the phone.
            if self.auto_setup and self.links and ("Mode" in changed or changed.get("Streaming") is False):
                self.ensure_camera_ready()
            if "OrientationIsLandscape" in changed and self.video_opts:
                self.video_opts.portrait = not bool(changed["OrientationIsLandscape"])

    def is_echo(self, mode: object) -> bool:
        """VRChat repeats a mode we write even if its camera is closed, so that says nothing."""
        return not self.cam_open and mode == self.mode_sent and time.perf_counter() - self.mode_sent_time < 2.0

    def camera_seen(self) -> bool:
        """Is VRChat's camera open, as far as we can tell?"""
        return self.video_is_vrchat() or (self.cam_open and self.cam_state.get("Mode") != 0)

    def on_mode(self, before: object, mode: object) -> None:
        """Notice the camera being closed and opened in VRChat. Switching modes also goes
        through 0 for a moment, which can't happen with a closed camera."""
        now = time.perf_counter()
        self.mode_time = now
        ours = now - self.mode_sent_time < 2.0
        self.cam_open = mode != 0 or ours
        if mode == 0:
            self.mode_zero_time = now
            if before is not None and not ours:
                self.cam_closed, self.cam_closed_time = True, now
        elif before == 0 and not ours and now - self.mode_zero_time > 0.7:
            self.camera_opened()
        else:
            self.cam_closed = False

    def camera_opened(self) -> None:
        """VRChat opens the camera in front of you. Going on with the old calibration would
        pull it straight back to wherever it was before, so start again from here."""
        with self.lock:
            self.last_sent = self.target = None
            if self.cam_pose_time < self.cam_closed_time + 0.3:
                self.cam_pose = None
        if self.mapper.calibrated and self.tracking:
            if time.perf_counter() - self.last_phone_packet < 2.0:
                log.info("Camera reopened: moving it to the phone")
                self.placer.start("opened")
            else:
                self.pending_recal = True
        self.cam_closed = False

    def pose_since_opened(self) -> CameraPose | None:
        with self.lock:
            return self.cam_pose if self.cam_pose_time > self.cam_closed_time + 0.3 else None

    def send_mode(self, mode: int) -> None:
        self.mode_sent = mode
        self.mode_time = self.mode_sent_time = time.perf_counter()
        self.vrc.send_message("/usercamera/Mode", mode)

    def eye_height(self) -> float:
        """Your avatar's eye height in metres."""
        return self.eye or HUMAN_EYES

    def set_vrc_port(self, port: int) -> None:
        if port != self.args.vrc_port and not self.args.vrc_port_set:
            log.info("VRChat listens for OSC on port %d", port)
            self.args.vrc_port = port
            self.vrc = udp_client.SimpleUDPClient(self.args.vrc_host, port)

    def start_osc_listener(self) -> None:
        # One thread handles all messages, so they're seen in the order VRChat sent them.
        try:
            server = osc_server.BlockingOSCUDPServer(("127.0.0.1", self.args.listen_port), self.osc_dispatcher())
        except OSError:
            # Another OSC app owns the port. Ask VRChat to send to us as well, and read
            # the camera through OSCQuery until it does.
            log.warning("Port %d is used by another OSC app; asking VRChat to send to this app too",
                        self.args.listen_port)
            server = osc_server.BlockingOSCUDPServer(("127.0.0.1", 0), self.osc_dispatcher(self.on_first_osc))
            threading.Thread(target=self.announce_osc, args=(server.server_address[1],), daemon=True).start()
        else:
            self.osc_listening = True
            log.info("Listening for VRChat on 127.0.0.1:%d", self.args.listen_port)
        threading.Thread(target=server.serve_forever, daemon=True, name="osc-in").start()

    def osc_dispatcher(self, first=lambda: None) -> dispatcher.Dispatcher:
        def then(handler):
            def handle(address: str, *values) -> None:
                self.osc_heard = True
                first()
                handler(address, *values)
            return handle

        d = dispatcher.Dispatcher()
        d.map("/usercamera/*", then(self.on_vrc))
        d.map("/avatar/parameters/VelocityMagnitude", then(self.on_avatar_param))
        d.map("/avatar/parameters/AngularY", then(self.on_avatar_param))
        d.map("/avatar/eyeheight", then(self.on_eye_height))
        return d

    def announce_osc(self, port: int) -> None:
        self.osc_service = osc_service.announce(port)  # takes a few seconds

    def on_first_osc(self) -> None:
        if not self.osc_listening:
            self.osc_listening = True
            log.info("VRChat is sending to this app directly")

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
    def receive(self, data: bytes | str, address: str, send, name: str = "iPhone", device: str = "") -> None:
        """A message from a phone or browser. `send` answers it; `device` is who it's from,
        for when one device has more than one connection."""
        try:
            msg = json.loads(data)
            link = self.links.get(address)
            if link is None:
                link = self.links[address] = Link(send, device or address, name)
                log.info("%s connected (%s)", msg.get("name") or name, address)
            link.send, link.seen = send, time.perf_counter()
            if msg.get("id"):
                link.device = str(msg["id"])[:40]
            if msg.get("name"):
                link.name = str(msg["name"])[:40]
            with self.msg_lock:
                self.handle_phone(msg, link.device)
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            log.warning("bad message %r: %s", data[:80], e)
        except Exception:  # noqa: BLE001 - never let one bad moment stop the phone link
            log.exception("Error handling %r", data[:80])

    def drop_link(self, address: str) -> None:
        self.links.pop(address, None)

    def live_links(self) -> list[Link]:
        now = time.perf_counter()
        for address, link in list(self.links.items()):
            if now - link.seen > 10:
                self.drop_link(address)
        return list(self.links.values())

    def send_phone(self, msg: dict, only: str | None = None) -> None:
        """Tell every phone and browser, or `only` one device."""
        for link in self.live_links():
            if only is not None and link.device != only:
                continue
            out = {**msg, "driving": link.device == self.driver} if msg["t"] == "status" else msg
            try:
                link.send(json.dumps(out).encode())
            except (OSError, RuntimeError):  # it's gone; it will be dropped soon
                pass

    def take_over(self, device: str) -> None:
        """From now on `device` moves the camera, starting from where the camera is."""
        old, self.driver = self.driver, device
        if old is not None:
            self.status("Another device moves the camera now", only=old)
        now = time.perf_counter()
        at, p, q = self.poses.get(device, (-10.0, None, None))
        self.last_phone_pose = (p, q) if now - at < 2 else None
        self.last_phone_packet = now
        self.last_seq = self.stick_seq = -1
        self.stick = None
        self.pending_recal = self.mapper.calibrated and old is not None
        with self.lock:
            self.target = None

    def driver_name(self) -> str:
        """What moves the camera right now, or "" if nothing does."""
        if time.perf_counter() - self.last_phone_packet > 3:
            return ""
        return next((k.name for k in list(self.links.values()) if k.device == self.driver), "")

    def status(self, note: str = "", only: str | None = None) -> None:
        self.send_phone({"t": "status", **self.state(note)}, only)

    def state(self, note: str = "") -> dict:
        running = self.vrchat_running()
        return {
            "driver": self.driver_name(),
            "calibrated": self.mapper.calibrated,
            "osc": self.osc_heard if running is None else running,
            "vrchat": self.camera_seen(),
            "tracking": self.tracking,
            "recording": self.recorder.recording,
            "playing": self.playing,
            "clip": round(self.recorder.duration, 1),
            "scale": 0 if self.auto_scale else self.mapper.scale,   # 0 = matches the avatar's size
            "selfie": self.selfie,
            "level": self.level_horizon,
            "follow": self.follower.enabled,
            "frame_me": self.frame_me,
            "height_lock": self.want_height_lock,
            "height": self.height_offset,
            "smooth": round(self.smoother.strength, 3),
            "chatbox_status": self.chatbox_status,
            "auto_setup": self.auto_setup,
            "landscape": self.want_landscape,
            "video_quality": self.video_quality,
            "session": self.session,
            "version": version(),
            "note": note,
        }

    def handle_phone(self, msg: dict, device: str = "phone") -> None:
        t = msg.get("t")
        now = time.perf_counter()
        if "q" in msg and "p" in msg:
            self.poses[device] = (now, tuple(msg["p"]), tuple(msg["q"]))
        if device != self.driver:
            active = self.driver is not None and now - self.last_phone_packet < 3  # as in driver_name()
            if t in TAKES_CONTROL or (t in CONTROLLER_ONLY and not active):
                self.take_over(device)
            elif t in CONTROLLER_ONLY:
                return
        if t != "pose" and "q" in msg and "p" in msg:  # a browser sends its pose along with the command
            self.last_phone_packet, self.last_phone_pose = now, self.poses[device][1:]
        if t == "pose":
            # Wi-Fi can deliver packets late or out of order; drop anything older
            # than what we already have (that caused occasional back-jumps).
            n = msg.get("n")
            if isinstance(n, int):
                if self.last_seq - 1000 < n <= self.last_seq:
                    return
                self.last_seq = n
            gap, self.last_phone_packet = now - self.last_phone_packet, now
            p, q = tuple(msg["p"]), tuple(msg["q"])
            prev = self.last_phone_pose
            self.last_phone_pose = (p, q)
            if self.placer.busy:
                return
            if self.pending_recal:
                self.pending_recal = False
                self.calibrate()
                return
            # ARKit sometimes re-finds its place and the position jumps. At 60 Hz a
            # real hand can't move 30 cm between frames, so treat that as a glitch.
            # After a Wi-Fi gap you may really have walked that far: allow for it, or
            # the camera would be left behind by that much for good.
            if prev and self.last_target_pos and math.dist(p, prev[0]) > 0.3 + 1.5 * min(gap, 3.0):
                self.mapper.reanchor_position(self.last_target_pos, p)
            if not self.tracking or self.playing:
                return
            target = self.mapper.map(p, q)
            if target is not None:
                self.last_target_pos = target.pos
                target = self.selfie_turn(target)
                new_target = self.stabilize(target)
                with self.lock:
                    old = self.target
                    if old is None or sum((a - b) ** 2 for a, b in zip(old.pos, new_target.pos)) > 2.5e-5:
                        self.target_moved_time = now
                    self.target = new_target
                    self.target_time = now
                    self.track_phone_speed(new_target, now)
        elif t == "calibrate":
            self.tracking = True  # Calibrate also ends a pause
            self.calibrate()
        elif t in ("recall", "zero_height"):
            self.place("height" if t == "zero_height" and self.mapper.calibrated else "recall")
        elif t == "orbit":
            self.place("orbit")
        elif t == "take":
            self.status()
        elif t == "stick":
            n = int(msg.get("n", 0))
            if n and self.stick_seq - 1000 < n <= self.stick_seq:
                return  # late: the stick has moved since
            self.stick_seq = n
            right, up, forward = (max(-20.0, min(20.0, float(c))) for c in msg["v"])
            self.stick = (right, up, forward, max(-180.0, min(180.0, float(msg.get("turn", 0)))), now)
        elif t == "frame_me":
            self.set_frame_me(bool(msg["v"]))
        elif t == "show" and msg.get("key") in MASKS:
            self.want_toggle(msg["key"], bool(msg["v"]))
        elif t == "turn":
            self.turn_view(max(-180.0, min(180.0, float(msg["v"]))))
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
            self.send_mode(int(msg["v"]))
        elif t == "zoom":
            # Eased and sent at most 30 times a second by output_loop: a burst of
            # instant zoom jumps redraws the whole picture every frame, which floods
            # the video stream (freezes) and can make the camera hitch.
            self.zoom_target = max(20.0, min(150.0, float(msg["v"])))
        elif t == "set" and msg.get("key") in CAMERA_SETTINGS:
            self.vrc.send_message(f"/usercamera/{msg['key']}", float(msg["v"]))
        elif t == "scale":
            self.auto_scale = float(msg["v"]) == 0
            if self.auto_scale:
                self.apply_auto_scale()
            else:
                self.set_scale(float(msg["v"]))
            self.status(f"Movement scale {self.mapper.scale:.2g}x" + (" to match your avatar" if self.auto_scale else ""))
        elif t == "smooth":
            self.smoother.strength = max(0.0, min(1.0, float(msg["v"])))
        elif t == "tracking":
            resumed = bool(msg["v"]) and not self.tracking
            self.tracking = bool(msg["v"])
            self.smoother.reset()
            if resumed and self.mapper.calibrated and self.last_phone_pose:
                self.calibrate()  # carry on from where the camera is, wherever the phone went meanwhile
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
            self.status(only=device)
        elif t == "hello":
            if device == self.driver:
                self.last_seq = self.stick_seq = -1  # the phone app (re)started and counts from 1 again
                # A restarted phone app has a new ARKit space, so the old calibration
                # would throw the camera somewhere else. Re-anchor on its first pose,
                # where the camera is now (no jump).
                self.pending_recal = self.mapper.calibrated
            self.status("connected", only=device)
            if self.auto_setup:
                self.ensure_camera_ready(opening=True)
            if self.cam_state:
                self.send_phone({"t": "cam", "state": self.cam_state}, only=device)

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
        self.step_stick(interval)
        with self.lock:
            target, age = self.target, time.perf_counter() - self.target_time
        if self.placer.busy or self.cam_closed:
            return
        if target is None or self.playing or not self.tracking or age > 1.0:
            return  # phone quiet: leave the camera alone
        out = self.smoother(target)
        self.recorder.add(out)
        self.send_pose(out)

    def step_stick(self, dt: float) -> None:
        """Fly with the on-screen stick: `forward` is where the picture looks."""
        if self.stick is None:
            return
        right, up, forward, turn, at = self.stick
        if time.perf_counter() - at > 0.4:
            self.stick = None  # nothing from the phone any more: stop, don't drift away
            return
        if self.placer.busy or self.playing or not self.tracking or not self.last_phone_pose:
            return
        with self.msg_lock:
            if self.pending_recal:
                return  # the calibration is still another device's
            now = self.mapper.map(*self.last_phone_pose)
            if now is None:
                return
            seen = self.cam_pose.rot if self.frame_me and self.cam_pose else self.selfie_turn(now).rot
            k = dt * self.mapper.scale
            d = q_rotate(q_axis_angle((0, 1, 0), yaw_deg(seen)), (right * k, up * k, forward * k))
            self.mapper.nudge(d)
            if turn:
                self.mapper.turn(turn * dt, None, *self.last_phone_pose)
            if self.height_lock is not None:
                self.height_lock += d[1]
            now = self.mapper.map(*self.last_phone_pose)
            self.last_target_pos = now.pos  # type: ignore[union-attr]
            out = self.stabilize(self.selfie_turn(now))  # type: ignore[arg-type]
            with self.lock:
                self.target, self.target_time = out, time.perf_counter()
                self.target_moved_time = self.target_time

    def selfie_turn(self, pose: CameraPose) -> CameraPose:
        return CameraPose(pose.pos, q_mul(pose.rot, TURN_AROUND)) if self.selfie else pose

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
            self.play(smooth_path(self.recorder.path), "Playing move")
        elif cmd == "stop_play":
            self.playing = False

    def stop_playing(self) -> None:
        self.playing = False
        if self.play_thread:
            self.play_thread.join(1.0)

    def play(self, path: list[tuple[float, CameraPose]], note: str) -> None:
        self.playing = True
        self.play_thread = threading.Thread(target=self.play_path, args=(path, note), daemon=True)
        self.play_thread.start()

    def play_path(self, path: list[tuple[float, CameraPose]], note: str) -> None:
        self.status(note)
        start, last = time.perf_counter(), None
        for t, pose in path:
            if not self.playing:
                break
            wait = start + t - time.perf_counter()
            if wait > 0:
                time.sleep(wait)
            self.send_pose(pose)
            last = pose
        # Carry on from where the move ended, or was stopped.
        if self.last_phone_pose and last:
            self.anchor(self.unapply(last))
        self.playing = False
        self.status("Move finished")

    def ensure_camera_ready(self, opening: bool = False) -> None:
        """Put VRChat's camera in the state the phone needs: Stream mode with the
        Spout feed on, and none of the options that move the camera by themselves.
        VRChat's toggles flip when sent, so we only send ones we know are wrong."""
        mode = self.cam_state.get("Mode")
        if mode == 0 and self.osc_listening:
            return  # Closed. VRChat won't open it for us, but would report Mode 2 as if it had.
        if mode != 2 and (opening or mode not in (None, 0)):
            self.send_mode(2)
            log.info("Switched the VRChat camera to Stream mode")
        now = time.perf_counter()
        if self.cam_state.get("Streaming") is False and now - self.toggle_sent.get("Streaming", -10.0) > 2.5:
            self.vrc.send_message("/usercamera/Streaming", True)
            self.toggle_sent["Streaming"] = now
            self.cam_state["Streaming"] = True
            log.info("Turned on the camera's Spout stream")
        fixed = []
        for key, label in self.fighting().items():
            if self.cam_flags.get(key) and now - self.toggle_sent.get(key, -10.0) > 2.5:
                self.vrc.send_message(f"/usercamera/{key}", False)
                self.toggle_sent[key] = now
                self.cam_flags[key] = False
                fixed.append(label)
        if fixed:
            self.status("Turned off " + ", ".join(fixed) + " so it doesn't fight the phone")

    def fighting(self) -> dict[str, str]:
        """Camera options that must be off right now. Look-At-Me is fine while we use it."""
        ours = self.frame_me or self.placer.busy
        return {k: v for k, v in FIGHTING_OPTIONS.items() if not (ours and k == "LookAtMe")}

    def set_frame_me(self, on: bool) -> None:
        if on != self.frame_me:
            self.frame_me = on
            if not self.placer.busy:  # if it is, it leaves Look-At-Me the way we want it
                self.want_toggle("LookAtMe", on)
            self.status("VRChat keeps the camera pointed at you" if on else "Your phone aims the camera")

    def want_toggle(self, name: str, want: bool) -> None:
        """Set a camera option for the user, checking that it really changed."""
        self.wishes[name] = want
        threading.Thread(target=self._grant, args=(name,), daemon=True).start()

    def _grant(self, name: str) -> None:
        with self.flip_lock:  # one at a time, and only the newest wish counts
            want = self.wishes.pop(name, None)
            if want is None:
                return
            self.flip(name, want)
            self.cam_state[name] = self.cam_flags[name]
            self.send_phone({"t": "cam", "state": {name: self.cam_flags[name]}})

    def flip(self, name: str, want: bool) -> None:
        """Toggles flip when written, so look at what it became and flip again if needed.
        Waits for VRChat, so never call this from the message loops."""
        with self.flip_lock:
            for _ in range(2):
                if self.cam_flags.get(name) is want:
                    return
                self.flag_echo.pop(name, None)
                self.vrc.send_message(f"/usercamera/{name}", want)
                self.toggle_sent[name] = sent = time.perf_counter()
                became = None
                while became is None and time.perf_counter() - sent < 0.35:
                    time.sleep(0.01)
                    became = self.flag_echo.get(name)
                if became is None and not self.osc_listening:
                    became = self.read_vrc(f"/usercamera/{name}").get(f"/usercamera/{name}")
                self.cam_flags[name] = became if isinstance(became, bool) else want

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
        on = [label for key, label in self.fighting().items() if self.cam_flags.get(key)]
        if on:
            msg = "Turn off " + ", ".join(on) + " in the VRChat camera to stop flicker"
            log.info(msg)
            self.status(msg)

    def unflip(self, pose: CameraPose) -> CameraPose:
        """The camera's 'phone-facing' pose, undoing the selfie turn if it's on."""
        return self.selfie_turn(pose)  # turning half way twice is no turn at all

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
        if sent is not None and (cam is None or time.perf_counter() - self.last_sent_time < 1.0):
            return self.unapply(sent)
        if cam is None:
            return None
        if self.last_sent is None:
            # Never driven it this session: VRChat's pose is the truth, nothing to undo.
            return cam
        corrected = CameraPose(tuple(c - b for c, b in zip(cam.pos, bias)), cam.rot)  # type: ignore[arg-type]
        return self.unapply(corrected)

    def place(self, kind: str) -> None:
        """Bring the camera to the phone, or zero its height. See placement.py."""
        if self.last_phone_pose is None or time.perf_counter() - self.last_phone_packet > 2.0:
            return self.status("No movement from the phone yet")
        paused, self.tracking = not self.tracking, True
        if paused and kind == "height":
            self.calibrate()  # the phone may have moved: start from where the camera is
        if kind != "orbit":
            self.height_offset = 0.0
        self.cam_closed = False  # you're asking for it, so try even if it looked closed
        if self.auto_setup:
            self.ensure_camera_ready(opening=True)
        self.placer.start(kind)

    def anchor(self, cam: CameraPose) -> None:
        """From now on, the phone's current pose means `cam`."""
        self.mapper.calibrate(cam, *self.last_phone_pose)  # type: ignore[misc]
        self.last_target_pos = cam.pos
        self.pending_recal = False
        self.smoother.reset()
        self.height_lock = None
        with self.lock:
            self.follower.reset()  # the new calibration already includes any follow offset
            self.target = None
        self.update_avatar_active()

    def set_height(self, y: float) -> None:
        """Put the camera at world height `y`, leaving everything else as it is."""
        cur = self.mapper.map(*self.last_phone_pose)  # type: ignore[misc]
        if cur is None:
            return
        with self.lock:
            y -= self.follower.t[1]  # added again on the way out
        self.last_target_pos = (cur.pos[0], y, cur.pos[2])
        self.mapper.reanchor_position(self.last_target_pos, self.last_phone_pose[0])  # type: ignore[index]
        self.height_lock = None  # a locked height is taken again from the new one

    def turn_view(self, deg: float) -> None:
        cur = self.mapper.map(*self.last_phone_pose) if self.last_phone_pose else None
        if cur is None or self.placer.busy:
            return
        # Swing around you if we know where you are, so the camera stays in front of you.
        head = self.placer.head
        near = head is not None and math.hypot(head[0] - cur.pos[0], head[2] - cur.pos[2]) < 3.0
        pivot = head if near and not self.follower.enabled else None
        self.last_target_pos = self.mapper.turn(deg, pivot, *self.last_phone_pose)  # type: ignore[misc]

    def calibrate(self) -> None:
        if self.placer.busy:
            return
        if self.auto_setup:
            self.ensure_camera_ready(opening=True)
        if self.last_phone_pose is None:
            return self.status("No movement from the phone yet")
        cam = self.calibration_base()
        if cam is None:
            # VRChat only reports the camera when it moves, so we don't know where it is
            # yet. Rather than guess, bring it to the phone.
            if self.tracking:
                self.placer.start("find")
            return
        self.anchor(cam)
        log.info("Calibrated at camera position %s", tuple(round(c, 2) for c in cam.pos))
        self.status("Calibrated where the camera is. Too far away? Use Bring to Me")
        self.warn_fighting()

    def phone_loop(self) -> None:
        log.info("Listening for the phone on UDP %d", self.args.phone_port)
        while True:
            try:
                data, addr = self.sock.recvfrom(4096)
            except OSError:  # Windows reports ICMP errors here (phone app closed)
                time.sleep(0.01)
                continue
            # A phone gets a new port each time it reconnects, so go by its IP.
            self.receive(data, f"{addr[0]}:{addr[1]}", lambda d, to=addr: self.sock.sendto(d, to), device=addr[0])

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
    ip = local_ips()[0]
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


def already_running(port: int) -> bool:
    """Is it this app that has our port?"""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=2) as r:  # noqa: S310
            return json.loads(r.read()).get("app") == "vrc-phone-camera"
    except (OSError, ValueError):
        return False


def parse_size(text: str) -> tuple[int, int] | None | str:
    t = text.lower().strip()
    presets = {"auto": "auto", "source": None, "native": None, "1080p": (1920, 1080),
               "720p": (1280, 720), "540p": (960, 540), "1440p": (2560, 1440)}
    if t in presets:
        return presets[t]
    w, h = t.split("x")
    return int(w), int(h)


def main() -> None:
    ap = argparse.ArgumentParser(description="VRC Phone Camera: control VRChat's camera from your phone")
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
    ap.add_argument("--video-port", type=int, default=8889, help="Port of the web page and the video")
    ap.add_argument("--secure-port", type=int, default=8890,
                    help="https port, for tilt control in browsers (0 = off)")
    ap.add_argument("--no-browser", action="store_true", help="Don't open the setup page at start")
    ap.add_argument("--video-size", default="auto",
                    help="auto (1080p on a graphics-card encoder, else 720p), 1080p, 720p, 540p, source, or WxH")
    ap.add_argument("--fps", type=int, default=60)
    ap.add_argument("--encoder", default="auto", help="auto, h264_nvenc, h264_amf, h264_qsv, libx264")
    ap.add_argument("--spout-sender", default="", help="Spout sender name (default: the active one)")
    ap.add_argument("--flip-video", action="store_true", help="Flip the video if it shows upside down")
    ap.add_argument("--portrait-video", choices=["crop", "rotate-cw", "rotate-ccw", "off"], default="crop",
                    help="How to make the video vertical when the phone is in portrait")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--version", action="version", version=version())
    args = ap.parse_args()
    args.vrc_port_set = any(a.startswith("--vrc-port") for a in sys.argv[1:])

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("aioice").setLevel(logging.WARNING)
    logging.getLogger("aiortc").setLevel(logging.WARNING)

    log.info("VRC Phone Camera %s", version())
    try:
        helper = Helper(args)
    except OSError:
        if already_running(args.video_port):
            log.info("Already running. Opening its setup page.")
            webbrowser.open(f"http://127.0.0.1:{args.video_port}/pc")
            return
        raise SystemExit(f"Another program is using port {args.phone_port}. Close it, or start this app with "
                         "--phone-port and another number.") from None
    helper.start_background()

    def on_exit() -> None:
        # Don't leave the avatar prop or a chatbox message behind.
        try:
            helper.update_avatar_active(force_off=True)
            if helper.chatbox_status:
                helper.chatbox("")
            if helper.osc_service:
                helper.osc_service.close()
        except Exception:  # noqa: BLE001
            pass

    atexit.register(on_exit)
    log.info("This PC's IP (if the phone doesn't find it automatically): %s", local_ips()[0])
    _zc = advertise(args)  # keep a reference so it stays registered
    from .vrc_query import VRChatQuery
    query = VRChatQuery(helper.on_query_values, helper.set_vrc_port,
                        fast=lambda: not helper.osc_listening and helper.follower.enabled)
    helper.read_vrc = query.read
    helper.vrchat_running = lambda: query.running
    query.start()

    st = None
    if args.video != "off":
        from . import streamer

        if args.encoder != "auto":
            streamer.pick_encoder(args.encoder)
        source = (streamer.TestPatternSource() if args.video == "test"
                  else streamer.SpoutSource(args.spout_sender, args.flip_video))
        helper.video_opts = streamer.VideoOptions(args.portrait_video)
        helper.video_is_vrchat = lambda: source.live and source.sender.startswith("VRC")
        st = streamer.Streamer(source, size=parse_size(args.video_size), max_fps=args.fps, opts=helper.video_opts)
    server = WebServer(helper, args.video_port, args.secure_port, st, open_page=not args.no_browser)
    try:
        asyncio.run(server.run())
    except KeyboardInterrupt:
        pass
    except OSError as e:
        raise SystemExit(f"Port {args.video_port} is used by another program ({e}). Close it, or start this app with "
                         "--video-port and another number.") from None


if __name__ == "__main__":
    main()
