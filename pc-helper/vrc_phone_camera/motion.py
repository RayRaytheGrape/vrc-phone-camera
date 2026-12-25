"""Steadier movement and recorded camera moves."""

from __future__ import annotations

import math
import time

from .mapper import CameraPose
from .mathutil import (
    Quat, Vec3, lerp3, q_axis_angle, q_from_unity_euler, q_mul, q_norm, q_rotate, q_slerp, yaw_deg,
)


class Smoother:
    """Frame-rate independent exponential smoothing.
    strength 0 = raw phone movement, 1 = very floaty."""

    def __init__(self, strength: float = 0.3) -> None:
        self.strength = strength
        self._last: CameraPose | None = None
        self._t = 0.0

    def reset(self) -> None:
        self._last = None

    def __call__(self, target: CameraPose, now: float | None = None) -> CameraPose:
        now = time.perf_counter() if now is None else now
        if self._last is None or self.strength <= 0:
            self._last, self._t = target, now
            return target
        dt = min(0.1, max(0.0, now - self._t))
        self._t = now
        # time constant from 0 to ~0.5 s
        tau = 0.5 * self.strength ** 1.5
        a = 1.0 if tau <= 0 else 1.0 - pow(2.718281828, -dt / tau)
        self._last = CameraPose(lerp3(self._last.pos, target.pos, a), q_norm(q_slerp(self._last.rot, target.rot, a)))
        return self._last


def smooth_path(path: list[tuple[float, CameraPose]], radius: int = 8) -> list[tuple[float, CameraPose]]:
    """Centered moving average over +-radius samples, to make recorded moves glide."""
    out = []
    n = len(path)
    for i, (t, _) in enumerate(path):
        lo, hi = max(0, i - radius), min(n, i + radius + 1)
        window = [p for _, p in path[lo:hi]]
        pos: Vec3 = tuple(sum(p.pos[k] for p in window) / len(window) for k in range(3))  # type: ignore[assignment]
        ref = window[len(window) // 2].rot
        acc = [0.0, 0.0, 0.0, 0.0]
        for p in window:
            sign = 1.0 if sum(x * y for x, y in zip(ref, p.rot)) >= 0 else -1.0
            for k in range(4):
                acc[k] += sign * p.rot[k]
        rot: Quat = q_norm(tuple(acc))  # type: ignore[arg-type]
        out.append((t, CameraPose(pos, rot)))
    return out


def look_at(eye: Vec3, target: Vec3) -> Quat:
    d = (target[0] - eye[0], target[1] - eye[1], target[2] - eye[2])
    return q_from_unity_euler(-math.degrees(math.atan2(d[1], math.hypot(d[0], d[2]))),
                              math.degrees(math.atan2(d[0], d[2])), 0.0)


def _ease(x: float) -> float:
    return x * x * (3 - 2 * x)


def orbit_path(center: Vec3, start: CameraPose, size: float = 1.0, seconds: float = 14.0,
               rate: int = 60) -> list[tuple[float, CameraPose]]:
    """One full circle around `center`, always looking at it. Starts where the camera is,
    or glides to a sensible distance first. `size` is the avatar's size (1 = human)."""
    dx, dy, dz = (start.pos[i] - center[i] for i in range(3))
    away, a0 = math.hypot(dx, dz), math.atan2(dx, dz)
    radius, height = away, dy
    if not 0.8 * size <= away <= 6 * size or abs(dy) > 4 * size:
        radius, height = 2.0 * size, 0.1 * size

    def on_circle(angle: float) -> Vec3:
        return (center[0] + radius * math.sin(angle), center[1] + height, center[2] + radius * math.cos(angle))

    path, first = [], on_circle(a0)
    lead = 1.5 if math.dist(first, start.pos) < 8 * size else 0.0  # from further away, just cut to the circle
    for i in range(int(lead * rate)):
        k = _ease(i / (lead * rate))
        path.append((i / rate, CameraPose(lerp3(start.pos, first, k), q_norm(q_slerp(start.rot, look_at(first, center), k)))))
    n, ramp = int(seconds * rate), 0.15  # speeds up over the first 15% and slows down over the last
    for i in range(n + 1):
        x = i / n
        if x < ramp:
            turned = x * x / (2 * ramp)
        elif x > 1 - ramp:
            turned = 1 - ramp - (1 - x) ** 2 / (2 * ramp)
        else:
            turned = x - ramp / 2
        pos = on_circle(a0 + 2 * math.pi * turned / (1 - ramp))
        path.append((lead + i / rate, CameraPose(pos, look_at(pos, center))))
    return path


class Recorder:
    def __init__(self) -> None:
        self.path: list[tuple[float, CameraPose]] = []
        self.recording = False
        self._t0 = 0.0

    def start(self) -> None:
        self.path = []
        self.recording = True
        self._t0 = time.perf_counter()

    def stop(self) -> None:
        self.recording = False

    def add(self, pose: CameraPose) -> None:
        if self.recording:
            self.path.append((time.perf_counter() - self._t0, pose))

    @property
    def duration(self) -> float:
        return self.path[-1][0] if self.path else 0.0


class Follower:
    """Experimental "follow my avi" for joystick movement.

    VRChat's OSC only places the camera in world space and never says where the
    avatar is. But with the VRChat camera's Anchor set to **Local**, VRChat itself
    carries the camera along when you move. Each pose VRChat reports back is then
    "the pose we sent + how far you moved since". We keep that difference as a
    follow transform (a heading turn plus an offset) and apply it to every pose we
    send, so the camera keeps up with you.

    Every sent pose remembers the follow transform it was sent with, and a report
    sets the transform to (that one + the measured move). So repeated or late
    reports never count the same movement twice.

    Moves are only taken while the avatar is moving or turning (VRChat's
    VelocityMagnitude/AngularY) and the phone itself is nearly still compared to
    the avatar. Real walking moves the phone too, so it's already in the phone's
    pose and must not be added again. Anything doubtful is skipped: the worst case
    is the camera falling a bit behind (tap Calibrate), never running away.
    With the Anchor on World, reports match what we send and nothing changes.
    """

    def __init__(self) -> None:
        self.enabled = False
        self.yaw = 0.0
        self.t: Vec3 = (0.0, 0.0, 0.0)
        self.sent: list[tuple[float, CameraPose, float, Vec3]] = []  # (time, world pose, yaw, t)

    def reset(self) -> None:
        self.yaw, self.t = 0.0, (0.0, 0.0, 0.0)
        self.sent.clear()

    def apply(self, pose: CameraPose) -> CameraPose:
        if not self.enabled or (self.yaw == 0.0 and self.t == (0.0, 0.0, 0.0)):
            return pose
        qy = q_axis_angle((0, 1, 0), self.yaw)
        p = q_rotate(qy, pose.pos)
        return CameraPose((p[0] + self.t[0], p[1] + self.t[1], p[2] + self.t[2]), q_norm(q_mul(qy, pose.rot)))

    def record(self, world: CameraPose, now: float) -> None:
        self.sent.append((now, world, self.yaw, self.t))
        cutoff = now - 0.3
        while self.sent and self.sent[0][0] < cutoff:
            self.sent.pop(0)

    def update(self, reported: CameraPose, bias: Vec3, now: float,
               avatar_speed: float, avatar_turn: float, phone_speed: float, turns: bool = True) -> bool:
        """Feed one pose reported by VRChat. Returns True if the transform changed.
        With turns=False only the position counts (Look-At-Me is choosing the rotation)."""
        if not self.enabled or not self.sent:
            return False
        moving = avatar_speed > 0.15 or abs(avatar_turn) > 0.05
        if not moving or phone_speed > 0.5 * max(avatar_speed, 0.3):
            return False
        rep = tuple(c - b for c, b in zip(reported.pos, bias))
        # Match the report to the sent pose it's closest to (VRChat may not have
        # applied our newest one yet). Picking the closest can only under-count.
        best = None
        for ts, world, yaw0, t0 in self.sent:
            if now - ts > 0.3:
                continue
            d = (rep[0] - world.pos[0], rep[1] - world.pos[1], rep[2] - world.pos[2])
            n = d[0] * d[0] + d[1] * d[1] + d[2] * d[2]
            if best is None or n < best[0]:
                best = (n, d, world, yaw0, t0)
        if best is None:
            return False
        n, d, world, yaw0, t0 = best
        if n > 0.6 * 0.6:
            return False  # a jump (respawn, teleport, camera grabbed): don't follow it
        dy = (yaw_deg(reported.rot) - yaw_deg(world.rot) + 180) % 360 - 180
        if abs(dy) > 25 or not turns:
            dy = 0.0
        if n < 1e-6 and abs(dy) < 0.05:
            return False
        # New transform = (turn dy around the sent position, then shift d) after the old one.
        qd = q_axis_angle((0, 1, 0), dy)
        rel = (t0[0] - world.pos[0], t0[1] - world.pos[1], t0[2] - world.pos[2])
        r = q_rotate(qd, rel)
        self.t = (r[0] + world.pos[0] + d[0], r[1] + world.pos[1] + d[1], r[2] + world.pos[2] + d[2])
        self.yaw = yaw0 + dy
        return True
