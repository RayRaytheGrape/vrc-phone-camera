"""A stand-in for VRChat's camera OSC, for tests that need the real round trip.

It copies what people have measured on the live game (Velza Iris' osc-findings.md,
VRChat's feedback board, and this project's own notes):

  * Pose is world space, and VRChat only reports it when it changes, about 90 ms later.
  * With Look-At-Me on, the position we send is kept and the reported rotation points
    at the player, plus the X (yaw) and Y (pitch) offsets in degrees.
  * Toggles flip when written, whatever value is sent.
  * Mode can't open a closed camera, but the written value is still echoed.
    Switching modes while open reports 0 first.
  * Everything except the Mode echo is ignored while the camera is closed.
  * For about half a second after a mode switch, other commands are lost.
  * OSCQuery can keep reporting an all-zero Pose, and "NaN" for Zoom.
"""

from __future__ import annotations

import math
import socket
import threading
import time

from pythonosc.osc_message import OscMessage
from pythonosc.osc_message_builder import OscMessageBuilder

TOGGLES = {"LookAtMe": False, "AutoLevelRoll": False, "AutoLevelPitch": False, "Flying": False, "SmoothMovement": False,
           "Streaming": True, "LocalPlayer": True, "RemotePlayer": True, "Environment": True, "ShowUIInCamera": False,
           "GreenScreen": False}


class FakeVRChat:
    def __init__(self, out_port: int, head=(40.0, 1.65, -25.0), facing: float = 0.0, latency: float = 0.09,
                 fps: float = 72.0) -> None:
        self.head, self.facing, self.latency, self.fps = head, facing, latency, fps
        self.sway = 0.0             # metres: nobody stands perfectly still in VR
        self.pose = [0.0] * 6
        self.reported: list[float] | None = None
        self.mode = 0
        self.is_open = False
        self.deaf_until = 0.0
        self.flags = dict(TOGGLES)
        self.offsets = {"LookAtMeXOffset": 0.0, "LookAtMeYOffset": 0.0}
        self.look_at_me_works = True
        self.received: list[tuple[str, list]] = []
        self.pose_log: list[tuple[float, list[float]]] = []   # poses VRChat accepted
        self._out: list[tuple[float, bytes]] = []
        self._out_addr = ("127.0.0.1", out_port)
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.setblocking(False)
        self.port = self._sock.getsockname()[1]
        self._lock = threading.RLock()
        self._run = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._run = False
        self._thread.join(1)
        self._sock.close()

    # ---- what the player does ----
    def open_camera(self, mode: int = 2, report_pose: bool = True) -> None:
        """Opening always puts the camera in front of the player."""
        with self._lock:
            f = math.radians(self.facing)
            self.pose = [self.head[0] + 0.5 * math.sin(f), self.head[1] - 0.1, self.head[2] + 0.5 * math.cos(f),
                         0.0, self.facing % 360, 0.0]
            # VRChat often sends no Pose when the camera opens.
            self.reported = None if report_pose else list(self.pose)
            self.is_open, self.mode = True, mode
            self._emit("Mode", mode)

    def close_camera(self) -> None:
        with self._lock:
            self.is_open, self.mode = False, 0
            self._emit("Mode", 0)

    def walk(self, dx: float, dz: float, dy: float = 0.0) -> None:
        with self._lock:  # joystick movement with the camera's Anchor on World
            self.head = (self.head[0] + dx, self.head[1] + dy, self.head[2] + dz)

    def become(self, eye_height: float) -> None:
        with self._lock:  # another avatar, or avatar scaling
            self._emit("/avatar/eyeheight", eye_height)

    def grab(self, pose: list[float]) -> None:
        with self._lock:
            self.pose = list(pose)

    def query_values(self) -> dict:
        """What OSCQuery says: right about most things, useless for Pose."""
        with self._lock:
            out = {"/usercamera/Pose": [0.0] * 6, "/usercamera/Zoom": "NaN", "/usercamera/Mode": self.mode}
            out.update({f"/usercamera/{k}": v for k, v in {**self.flags, **self.offsets}.items()})
            return out

    def distance(self) -> float:
        with self._lock:
            return math.dist(self.pose[:3], self.head)

    # ---- the game ----
    def _emit(self, name: str, *values) -> None:
        b = OscMessageBuilder(address=name if name.startswith("/") else f"/usercamera/{name}")
        for v in values:
            b.add_arg(v)
        self._out.append((time.perf_counter() + self.latency, b.build().dgram))

    def _handle(self, address: str, args: list) -> None:
        self.received.append((address, args))
        name = address.rsplit("/", 1)[-1]
        if name == "Mode":
            if self.is_open and args[0] != self.mode:
                self._emit("Mode", 0)
                self.mode = args[0]
                self.deaf_until = time.perf_counter() + 0.5
            self._emit("Mode", args[0])
        elif not self.is_open or time.perf_counter() < self.deaf_until:
            return
        elif name == "Pose":
            self.pose = [*args[:3], *(a % 360 for a in args[3:6])]
            self.pose_log.append((time.perf_counter(), list(self.pose)))
        elif name in self.flags:
            self.flags[name] = not self.flags[name]
            self._emit(name, self.flags[name])
        elif name in self.offsets:
            self.offsets[name] = args[0]
            self._emit(name, args[0])

    def _loop(self) -> None:
        while self._run:
            time.sleep(1 / self.fps)
            with self._lock:
                while True:
                    try:
                        m = OscMessage(self._sock.recv(4096))
                    except (BlockingIOError, ConnectionResetError):
                        break
                    if m.address.startswith("/usercamera/"):
                        self._handle(m.address, list(m.params))
                if self.is_open and self.flags["LookAtMe"] and self.look_at_me_works:
                    s = self.sway * math.sin(time.perf_counter() * 3)
                    d = [self.head[0] + s - self.pose[0], self.head[1] - self.pose[1], self.head[2] + s - self.pose[2]]
                    yaw = math.degrees(math.atan2(d[0], d[2])) + self.offsets["LookAtMeXOffset"]
                    pitch = -math.degrees(math.atan2(d[1], math.hypot(d[0], d[2]))) + self.offsets["LookAtMeYOffset"]
                    self.pose[3:6] = [pitch % 360, yaw % 360, 0.0]
                if self.is_open and self.pose != self.reported:
                    self.reported = list(self.pose)
                    self._emit("Pose", *self.pose)
                now = time.perf_counter()
                due = [d for t, d in self._out if t <= now]
                self._out = [(t, d) for t, d in self._out if t > now]
            for d in due:
                self._sock.sendto(d, self._out_addr)
