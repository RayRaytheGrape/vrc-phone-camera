"""PC helper: relays the phone's movement and buttons to VRChat's camera.

Phone  --UDP JSON :9100-->  helper  --OSC :9000-->  VRChat
Phone  <--UDP JSON-------   helper  <--OSC :9001--  VRChat
Phone  --HTTP :9102------>  helper  (downloads new VRChat photos)
"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import os
import socket
import threading
import time
from pathlib import Path
from urllib.parse import quote

from pythonosc import dispatcher, osc_server, udp_client

from .mapper import CameraPose, PoseCodec, PoseMapper

PHOTO_EXTS = {".png", ".jpg", ".jpeg"}


def default_pictures_dir() -> Path:
    return Path(os.environ.get("USERPROFILE", Path.home())) / "Pictures" / "VRChat"


class Helper:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.vrc = udp_client.SimpleUDPClient(args.vrc_host, args.vrc_port)
        self.codec = PoseCodec(args.pose_format)
        self.mapper = PoseMapper(scale=args.scale)
        self.cam_pose: CameraPose | None = None
        self.cam_pose_time = 0.0
        self.phone_addr: tuple[str, int] | None = None
        self.last_phone_pose = None
        self.tracking = True
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("0.0.0.0", args.phone_port))
        self.lock = threading.Lock()

    # ---------- VRChat -> helper ----------
    def on_vrc(self, address: str, *values) -> None:
        if address == "/usercamera/Pose":
            pose = self.codec.decode(list(values))
            if pose is None:
                print(f"[vrc] unexpected Pose args: {values!r}")
                return
            with self.lock:
                self.cam_pose = pose
                self.cam_pose_time = time.time()
        elif self.args.verbose:
            print(f"[vrc] {address} {values}")

    def start_osc_listener(self) -> None:
        d = dispatcher.Dispatcher()
        d.map("/usercamera/*", self.on_vrc)
        server = osc_server.ThreadingOSCUDPServer(("127.0.0.1", self.args.listen_port), d)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        print(f"[vrc] listening for VRChat on 127.0.0.1:{self.args.listen_port}")

    # ---------- phone <-> helper ----------
    def send_phone(self, msg: dict) -> None:
        if self.phone_addr:
            self.sock.sendto(json.dumps(msg).encode(), self.phone_addr)

    def status(self, note: str = "") -> None:
        self.send_phone({
            "t": "status",
            "calibrated": self.mapper.calibrated,
            "vrchat": self.cam_pose is not None,
            "tracking": self.tracking,
            "note": note,
        })

    def handle_phone(self, msg: dict) -> None:
        t = msg.get("t")
        if t == "pose":
            p, q = tuple(msg["p"]), tuple(msg["q"])
            self.last_phone_pose = (p, q)
            if not self.tracking:
                return
            target = self.mapper.map(p, q)
            if target is not None:
                self.vrc.send_message("/usercamera/Pose", self.codec.encode(target))
        elif t == "calibrate":
            self.calibrate()
        elif t == "capture":
            delay = max(0, min(30, int(msg.get("delay", 0))))
            chat = bool(msg.get("chatbox", False))
            threading.Thread(target=self.capture, args=(delay, chat), daemon=True).start()
        elif t == "zoom":
            self.vrc.send_message("/usercamera/Zoom", float(msg["v"]))
        elif t == "tracking":
            self.tracking = bool(msg["v"])
            self.update_avatar_active()
            self.status()
        elif t == "hello":
            print(f"[phone] connected from {self.phone_addr[0]}")
            self.status("connected")

    def chatbox(self, text: str) -> None:
        # [text, send now (skip keyboard), play notification sound]
        self.vrc.send_message("/chatbox/input", [text, True, False])

    def capture(self, delay: int, chat: bool) -> None:
        for n in range(delay, 0, -1):
            if chat:
                self.chatbox(f"📸 Photo in {n}...")
            time.sleep(1)
        self.vrc.send_message("/usercamera/Capture", True)
        self.flash()
        if chat:
            self.chatbox("📸 Click!")

    # ---------- avatar signals (optional; see docs/avatar-setup.md) ----------
    def avatar(self, name: str, value) -> None:
        self.vrc.send_message(f"/avatar/parameters/{name}", value)

    def update_avatar_active(self) -> None:
        self.avatar("PhoneCamActive", self.mapper.calibrated and self.tracking)

    def flash(self) -> None:
        self.avatar("PhoneCamFlash", True)
        time.sleep(0.25)
        self.avatar("PhoneCamFlash", False)

    def calibrate(self) -> None:
        with self.lock:
            cam = self.cam_pose
        if self.last_phone_pose is None:
            return self.status("No movement from the phone yet")
        if cam is None:
            return self.status("No camera position from VRChat yet. Open the camera and move it a little.")
        self.mapper.calibrate(cam, *self.last_phone_pose)
        print(f"[cal] calibrated at camera pos {tuple(round(c, 2) for c in cam.pos)} (format: {self.codec.fmt})")
        self.update_avatar_active()
        self.status("calibrated")

    def phone_loop(self) -> None:
        print(f"[phone] listening for the phone on UDP {self.args.phone_port}")
        while True:
            data, addr = self.sock.recvfrom(4096)
            self.phone_addr = addr
            try:
                self.handle_phone(json.loads(data))
            except (ValueError, KeyError, TypeError) as e:
                print(f"[phone] bad message {data[:80]!r}: {e}")

    # ---------- photos ----------
    def start_photo_server(self) -> None:
        root = self.args.pictures
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
        handler.log_message = lambda *a, **k: None  # type: ignore[method-assign]
        server = http.server.ThreadingHTTPServer(("0.0.0.0", self.args.http_port), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        threading.Thread(target=self.watch_photos, daemon=True).start()
        print(f"[photo] watching {root}, serving on port {self.args.http_port}")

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
                print(f"[photo] new {rel}")
                self.send_phone({"t": "photo", "path": "/" + quote(rel), "port": self.args.http_port})

    def run(self) -> None:
        self.start_osc_listener()
        if self.args.pictures:
            self.start_photo_server()
        self.phone_loop()


def main() -> None:
    ap = argparse.ArgumentParser(description="Relay iPhone camera movement to VRChat's camera over OSC")
    ap.add_argument("--vrc-host", default="127.0.0.1")
    ap.add_argument("--vrc-port", type=int, default=9000, help="VRChat OSC input port")
    ap.add_argument("--listen-port", type=int, default=9001, help="VRChat OSC output port")
    ap.add_argument("--phone-port", type=int, default=9100)
    ap.add_argument("--http-port", type=int, default=9102)
    ap.add_argument("--scale", type=float, default=1.0, help="Metres in game per metre of phone movement")
    ap.add_argument("--pose-format", choices=["auto", "euler", "quat"], default="auto")
    ap.add_argument("--pictures", type=Path, default=default_pictures_dir())
    ap.add_argument("--verbose", action="store_true")
    Helper(ap.parse_args()).run()


if __name__ == "__main__":
    main()
