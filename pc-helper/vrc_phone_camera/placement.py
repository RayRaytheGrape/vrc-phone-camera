"""Finds you in the VRChat world, so the camera can be brought back to your phone.

VRChat's OSC never says where your avatar is. But with the camera's Look-At-Me
option on, VRChat turns the camera toward you and reports the rotation it used,
while keeping the position we asked for. So each spot we put the camera in gives a
straight line that passes through you, and two lines from different spots cross
where you are. It takes a second or two and needs nothing but the camera's own OSC
controls.
"""

from __future__ import annotations

import logging
import math
import queue
import threading
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

from .mapper import CameraPose
from .mathutil import Vec3, q_axis_angle, q_rotate, yaw_deg
from .motion import orbit_path

if TYPE_CHECKING:
    from .helper import Helper

log = logging.getLogger("place")

ECHO_TIMEOUT = 0.5   # s to wait for VRChat to report a pose we sent (normally ~0.09)
ECHO_SETTLE = 0.12   # s to keep listening after that, so Look-At-Me has turned the camera
MODE_SETTLE = 0.8    # s after a camera mode change before VRChat listens again (it drops ~0.5 s)
HUMAN_EYES = 1.6     # eye height of an average person, metres
ARM_REACH = 0.25     # how far in front of your eyes the phone is held, as a share of eye height


# ---------- geometry ----------
@dataclass
class Sight:
    """The camera at `pos`, looking along `dir` (length 1) straight at the player."""
    pos: Vec3
    dir: Vec3


@dataclass
class Fix:
    point: Vec3
    angle: float  # degrees between the two lines; near 0 means a poor distance estimate
    miss: float   # metres between the lines where they pass closest


def _add(a: Vec3, b: Vec3, k: float = 1.0) -> Vec3:
    return (a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k)


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross_sights(a: Sight, b: Sight) -> Fix | None:
    """Where two sight lines (nearly) meet. None if they're parallel or meet behind a camera."""
    w = _add(a.pos, b.pos, -1)
    along = _dot(a.dir, b.dir)
    den = 1 - along * along
    if den < 1e-6:  # less than about 0.06 degrees apart
        return None
    da, db = _dot(a.dir, w), _dot(b.dir, w)
    ta, tb = (along * db - da) / den, (db - along * da) / den
    if ta <= 0 or tb <= 0:
        return None
    pa, pb = _add(a.pos, a.dir, ta), _add(b.pos, b.dir, tb)
    mid = tuple((x + y) / 2 for x, y in zip(pa, pb))
    return Fix(mid, math.degrees(math.asin(min(1.0, math.sqrt(den)))), math.dist(pa, pb))  # type: ignore[arg-type]


def find_player(probe: Callable[[Vec3], Sight | None], start: Vec3) -> Vec3 | None:
    """Take sights until two of them cross cleanly. `probe` puts the camera somewhere
    and returns where it then looks."""
    a = probe(start)
    if a is None:
        return None
    flat = math.hypot(a.dir[0], a.dir[2])
    ahead = (a.dir[0] / flat, 0.0, a.dir[2] / flat) if flat > 0.05 else (0.0, 0.0, 1.0)
    side = (ahead[2], 0.0, -ahead[0])
    fix = None
    for base in (3.0, 30.0):  # step sideways; further if you're so far off that 3 m changes nothing
        b = probe(_add(start, side, base))
        fix = cross_sights(a, b) if b else None
        if fix:
            break
    for _ in range(3):
        if fix is None:
            return None
        if fix.angle >= 20 and fix.miss <= 0.15:
            return fix.point
        # A rough fix from far away. Look again from close by, from two sides.
        a, b = probe(_add(fix.point, side, 1.5)), probe(_add(fix.point, ahead, -1.5))
        fix = cross_sights(a, b) if a and b else None
    return fix.point if fix and fix.angle >= 20 and fix.miss <= 0.15 else None


# ---------- doing it in VRChat ----------
class Placer:
    """Runs one placement at a time on its own thread. While `busy`, the helper
    doesn't send phone poses, so nothing else moves the camera.

    recall  bring the camera to the phone, at eye level, height slider back to 0
    find    the same, but keep the height slider
    height  only put the camera at eye level
    orbit   find you, then fly one circle around you
    opened  the camera was just opened, so it's already in front of you: carry on
            from there, or use `find` if VRChat doesn't say where that is
    """

    def __init__(self, helper: Helper) -> None:
        self.h = helper
        self.busy = False
        self.head: Vec3 | None = None  # where we last found you
        self._start_lock = threading.Lock()
        self._reports: queue.SimpleQueue[tuple[float, CameraPose]] = queue.SimpleQueue()
        self._heard = False
        self._orbit: list | None = None

    def start(self, kind: str) -> bool:
        with self._start_lock:
            if self.busy:
                return False
            self.busy = True
        threading.Thread(target=self._run, args=(kind,), daemon=True, name="place").start()
        return True

    def on_report(self, pose: CameraPose) -> None:
        self._reports.put((time.perf_counter(), pose))

    def _run(self, kind: str) -> None:
        h = self.h
        ok, note = False, "Couldn't move the camera"
        try:
            h.stop_playing()
            self._wait_for_mode()
            if kind == "opened":
                cam = h.pose_since_opened()
                if cam is not None:
                    h.anchor(cam)
                    if h.frame_me:
                        h.flip("LookAtMe", True)
                    ok, note = True, "Camera reopened: following your phone from here"
            if not ok:
                ok, note = self._place(kind)
        except Exception:  # noqa: BLE001 - always hand the camera back to the phone
            log.exception("Placing the camera failed")
        finally:
            with h.lock:
                h.target = None
            path, self._orbit = self._orbit, None
            if path:
                h.play(path, "Flying around you")
            self.busy = False
        log.info("%s", note)
        h.status(note)
        h.send_phone({"t": "placed", "ok": ok, "what": kind})

    def _place(self, kind: str) -> tuple[bool, str]:
        h = self.h
        before = h.last_sent if kind == "orbit" and h.last_sent else h.cam_pose
        h.status("Finding you… hold the phone at eye level and stand still")
        head = self.locate()
        if head is not None and h.last_phone_pose is not None:
            if kind == "height":
                h.set_height(head[1])
                return True, "Height zeroed: the camera is at your eye level"
            if kind == "orbit":
                size = h.eye_height() / HUMAN_EYES
                self._orbit = orbit_path(head, before or self._at_phone(head, None), size)
                return True, "Flying around you"
            h.anchor(self._at_phone(head, before))
            return True, "The camera is at your phone"
        # Didn't work. Leave things as they were.
        if kind == "opened":
            h.mapper.clear()  # don't drag it back to the old spot
        elif before is not None:
            h.vrc.send_message("/usercamera/Pose", h.codec.encode(before))
        if not self._heard:
            return False, "VRChat isn't answering. Open its camera, keep the menu open, and try again"
        return False, "Couldn't find you. Stand still and try again, or close and reopen the VRChat camera"

    def _at_phone(self, head: Vec3, before: CameraPose | None) -> CameraPose:
        """Where the phone is when you hold it up: an arm's reach in front of your eyes,
        in the direction it points. The view keeps its heading; "turn" corrects that."""
        h = self.h
        now = h.mapper.map(*h.last_phone_pose)
        yaw = yaw_deg((now or before).rot) if now or before else 0.0
        reach = max(0.05, min(3.0, ARM_REACH * h.eye_height()))
        rot = q_axis_angle((0, 1, 0), yaw)
        return CameraPose(_add(head, q_rotate(rot, (0, 0, 1)), reach), rot)

    def locate(self) -> Vec3 | None:
        """Your head's position in the world, or None. Puts Look-At-Me back afterwards."""
        h = self.h
        self._heard = False
        here = h.cam_pose.pos if h.cam_pose else (0.0, 1.5, 0.0)
        start = _add(here, (0.0, 0.25, 0.0))  # VRChat stays silent if the pose doesn't change
        was_on = h.cam_flags.get("LookAtMe") is True and not h.auto_setup
        offsets = {k: v for k, v in h.look_offsets.items() if abs(v) > 0.01}
        try:
            for name in offsets:
                h.vrc.send_message(f"/usercamera/{name}", 0.0)
            for attempt in range(2):
                if attempt:  # maybe we had its on/off state wrong
                    h.cam_flags.pop("LookAtMe", None)
                h.flip("LookAtMe", True)
                found = find_player(self._probe, start)
                if found:
                    self.head = found
                    log.info("Found you at %s", tuple(round(c, 2) for c in found))
                    return found
                if not self._heard:
                    break
            return None
        finally:
            if not (was_on or h.frame_me):
                h.flip("LookAtMe", False)
            for name, v in offsets.items():
                h.vrc.send_message(f"/usercamera/{name}", v)

    def _probe(self, pos: Vec3) -> Sight | None:
        """Put the camera at `pos` and see which way Look-At-Me turns it. The rotation we
        send never changes, so if Look-At-Me isn't working the lines come out parallel."""
        h = self.h
        for attempt in range(2):
            want = _add(pos, (0.0, 0.1 * attempt, 0.0))
            sent = time.perf_counter()
            h.vrc.send_message("/usercamera/Pose", h.codec.encode(CameraPose(want, (0.0, 0.0, 0.0, 1.0))))
            first = seen = None
            while True:
                now = time.perf_counter()
                if first and now - first >= ECHO_SETTLE:
                    return Sight(seen.pos, q_rotate(seen.rot, (0, 0, 1)))  # type: ignore[union-attr]
                if not first and now - sent > ECHO_TIMEOUT:
                    break
                got = self._next_report(sent)
                if got is not None and math.dist(got.pos, want) < 0.05:
                    self._heard = True
                    first, seen = first or time.perf_counter(), got
        return None

    def _next_report(self, since: float) -> CameraPose | None:
        h = self.h
        if not h.osc_listening:  # no live messages from VRChat, so ask it
            time.sleep(0.03)
            v = h.read_vrc("/usercamera/Pose").get("/usercamera/Pose")
            return h.codec.decode(v) if isinstance(v, list) else None
        try:
            at, pose = self._reports.get(timeout=0.02)
        except queue.Empty:
            return None
        return pose if at >= since else None

    def _wait_for_mode(self) -> None:
        deadline = time.perf_counter() + 3.0
        while time.perf_counter() < min(deadline, self.h.mode_time + MODE_SETTLE):
            time.sleep(0.05)
