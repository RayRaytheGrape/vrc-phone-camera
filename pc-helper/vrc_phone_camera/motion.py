"""Steadier movement and recorded camera moves."""

from __future__ import annotations

import time

from .mapper import CameraPose
from .mathutil import Quat, Vec3, lerp3, q_norm, q_slerp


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
