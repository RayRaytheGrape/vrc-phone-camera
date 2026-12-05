"""VRC Phone Camera PC app: camera control + video streaming in one program.

Phone  --UDP JSON :9100-->  app  --OSC :9000-->  VRChat
Phone  <--UDP JSON-------   app  <--OSC :9001--  VRChat
Phone  <--WebRTC :8889---   app  <--Spout-------  VRChat camera
Phone  --HTTP :9102------>  app  (downloads new VRChat photos)
"""

from __future__ import annotations

import argparse
import asyncio
import functools
import http.server
import json
import logging
import os
import socket
import threading
import time
from pathlib import Path
from urllib.parse import quote

from pythonosc import dispatcher, osc_server, udp_client

from .mapper import CameraPose, PoseCodec, PoseMapper
from .mathutil import q_axis_angle, q_mul
from .motion import Recorder, Smoother, smooth_path

PHOTO_EXTS = {".png", ".jpg", ".jpeg"}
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
            with self.lock:
                self.cam_pose = pose
        else:
            name = address.rsplit("/", 1)[-1]
            if values and isinstance(values[0], bool):
                was = self.cam_flags.get(name)
                self.cam_flags[name] = values[0]
                if values[0] and not was and name in FIGHTING_OPTIONS and self.mapper.calibrated:
                    self.warn_fighting()
            if self.args.verbose:
                log.info("[vrc] %s %s", address, values)

    def start_osc_listener(self) -> None:
        d = dispatcher.Dispatcher()
        d.map("/usercamera/*", self.on_vrc)
        server = osc_server.ThreadingOSCUDPServer(("127.0.0.1", self.args.listen_port), d)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        log.info("Listening for VRChat on 127.0.0.1:%d", self.args.listen_port)

    def send_pose(self, pose: CameraPose) -> None:
        self.vrc.send_message("/usercamera/Pose", self.codec.encode(pose))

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
            "note": note,
        })

    def handle_phone(self, msg: dict) -> None:
        t = msg.get("t")
        if t == "pose":
            p, q = tuple(msg["p"]), tuple(msg["q"])
            self.last_phone_pose = (p, q)
            if not self.tracking or self.playing:
                return
            target = self.mapper.map(p, q)
            if target is not None:
                if self.selfie:
                    target = CameraPose(target.pos, q_mul(target.rot, TURN_AROUND))
                out = self.smoother(target)
                self.recorder.add(out)
                self.send_pose(out)
        elif t == "calibrate":
            self.calibrate()
        elif t == "capture":
            delay = max(0, min(30, int(msg.get("delay", 0))))
            threading.Thread(target=self.capture, args=(delay, bool(msg.get("chatbox"))), daemon=True).start()
        elif t == "zoom":
            self.vrc.send_message("/usercamera/Zoom", float(msg["v"]))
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
            self.vrc.send_message("/usercamera/OrientationIsLandscape", landscape)
            if self.video_opts:
                self.video_opts.portrait = not landscape
        elif t == "ping":
            self.status()
        elif t == "hello":
            log.info("Phone connected from %s", self.phone_addr[0] if self.phone_addr else "?")
            self.status("connected")

    # ---------- photos, chatbox ----------
    def chatbox(self, text: str) -> None:
        # [text, send now (skip keyboard), play notification sound]
        self.vrc.send_message("/chatbox/input", [text, True, False])

    def capture(self, delay: int, chat: bool) -> None:
        for n in range(delay, 0, -1):
            if chat:
                self.chatbox(f"📸 Photo in {n}...")
            time.sleep(1)
        self.vrc.send_message("/usercamera/Capture", True)
        if chat:
            self.chatbox("📸 Click!")

    def chatbox_loop(self) -> None:
        # VRChat clears chatbox text after a while, so repeat it.
        while True:
            time.sleep(15)
            if self.chatbox_status and self.mapper.calibrated and self.tracking:
                self.chatbox("🎥 Filming with phone camera")

    # ---------- avatar (optional; see docs/avatar-setup.md) ----------
    def update_avatar_active(self) -> None:
        self.vrc.send_message("/avatar/parameters/PhoneCamActive", bool(self.mapper.calibrated and self.tracking))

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
            self.mapper.calibrate(self.unflip(path[-1][1]), *self.last_phone_pose)
        self.status("Move finished")

    def warn_fighting(self) -> None:
        on = [label for key, label in FIGHTING_OPTIONS.items() if self.cam_flags.get(key)]
        if on:
            msg = "Turn off " + ", ".join(on) + " in the VRChat camera to stop flicker"
            log.info(msg)
            self.status(msg)

    def unflip(self, pose: CameraPose) -> CameraPose:
        """The camera's 'phone-facing' pose, undoing the selfie turn if it's on."""
        return CameraPose(pose.pos, q_mul(pose.rot, TURN_AROUND)) if self.selfie else pose

    def calibrate(self) -> None:
        with self.lock:
            cam = self.cam_pose
        if self.last_phone_pose is None:
            return self.status("No movement from the phone yet")
        if cam is None:
            return self.status("No camera position from VRChat yet. Open the camera and move it a little.")
        self.mapper.calibrate(self.unflip(cam), *self.last_phone_pose)
        self.smoother.reset()
        log.info("Calibrated at camera position %s", tuple(round(c, 2) for c in cam.pos))
        self.update_avatar_active()
        self.status("calibrated")
        self.warn_fighting()

    def phone_loop(self) -> None:
        log.info("Listening for the phone on UDP %d", self.args.phone_port)
        while True:
            try:
                data, addr = self.sock.recvfrom(4096)
            except ConnectionResetError:  # Windows reports ICMP errors here
                continue
            self.phone_addr = addr
            try:
                self.handle_phone(json.loads(data))
            except (ValueError, KeyError, TypeError) as e:
                log.warning("bad message %r: %s", data[:80], e)

    # ---------- photo transfer ----------
    def start_photo_server(self) -> None:
        root = self.args.pictures
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
        handler.log_message = lambda *a, **k: None  # type: ignore[method-assign]
        server = http.server.ThreadingHTTPServer(("0.0.0.0", self.args.http_port), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        threading.Thread(target=self.watch_photos, daemon=True).start()
        log.info("Watching %s for new photos", root)

    def watch_photos(self) -> None:
        root: Path = self.args.pictures
        seen = {p for p in root.rglob("*") if p.suffix.lower() in PHOTO_EXTS} if root.exists() else set()
        while True:
            time.sleep(1.0)
            if not root.exists():
                continue
            for p in root.rglob("*"):
                if p.suffix.lower() not in PHOTO_EXTS or p in seen:
                    continue
                seen.add(p)
                time.sleep(0.5)  # let VRChat finish writing
                rel = p.relative_to(root).as_posix()
                log.info("New photo %s", rel)
                self.send_phone({"t": "photo", "path": "/" + quote(rel), "port": self.args.http_port})

    def start_background(self) -> None:
        self.start_osc_listener()
        if self.args.pictures:
            self.start_photo_server()
        threading.Thread(target=self.chatbox_loop, daemon=True).start()
        threading.Thread(target=self.phone_loop, daemon=True).start()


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

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("aioice").setLevel(logging.WARNING)
    logging.getLogger("aiortc").setLevel(logging.WARNING)

    helper = Helper(args)
    helper.start_background()
    log.info("This PC's IP (if the phone doesn't find it automatically): %s", local_ip())
    _zc = advertise(args)  # keep a reference so it stays registered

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
