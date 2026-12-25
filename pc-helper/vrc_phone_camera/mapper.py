"""Turns phone poses (ARKit space) into VRChat camera poses (world space).

Calibration captures the in-game camera pose and the phone pose at the same
moment. After that, phone movement is applied relative to that point. Only the
heading (yaw) is re-aligned, so the phone's real tilt and roll stay true to
gravity and the in-game horizon stays level when the phone is level.
"""

from __future__ import annotations

from dataclasses import dataclass

from .mathutil import (
    Quat,
    Vec3,
    arkit_to_unity_pos,
    arkit_to_unity_quat,
    q_axis_angle,
    q_from_unity_euler,
    q_mul,
    q_norm,
    q_rotate,
    q_to_unity_euler,
    yaw_deg,
)


@dataclass
class CameraPose:
    pos: Vec3
    rot: Quat


class PoseCodec:
    """Reads and writes /usercamera/Pose arguments.

    Confirmed on VRChat (Dec 2026): 6 floats
    (position xyz, Unity euler xyz in degrees: pitch, yaw, roll). We also accept 7
    (position xyz, quaternion xyzw). The first message VRChat sends us
    decides which format we write back.
    """

    def __init__(self, fmt: str = "auto") -> None:
        self.fmt = fmt  # "auto", "euler", or "quat"

    def decode(self, args: list) -> CameraPose | None:
        vals = [float(a) for a in args if isinstance(a, (int, float))]
        if len(vals) == 6:
            if self.fmt == "auto":
                self.fmt = "euler"
            return CameraPose(tuple(vals[:3]), q_from_unity_euler(*vals[3:6]))
        if len(vals) == 7:
            if self.fmt == "auto":
                self.fmt = "quat"
            return CameraPose(tuple(vals[:3]), q_norm(tuple(vals[3:7])))
        return None

    def encode(self, pose: CameraPose) -> list[float]:
        if self.fmt == "quat":
            return [*pose.pos, *pose.rot]
        return [*pose.pos, *q_to_unity_euler(pose.rot)]


class PoseMapper:
    def __init__(self, scale: float = 1.0) -> None:
        self.scale = scale
        self._origin_cam: CameraPose | None = None
        self._origin_phone_pos: Vec3 | None = None
        self._yaw_fix: Quat = (0.0, 0.0, 0.0, 1.0)

    @property
    def calibrated(self) -> bool:
        return self._origin_cam is not None

    def calibrate(self, cam: CameraPose, phone_pos: Vec3, phone_rot: Quat) -> None:
        u_pos = arkit_to_unity_pos(phone_pos)
        u_rot = arkit_to_unity_quat(phone_rot)
        self._origin_cam = cam
        self._origin_phone_pos = u_pos
        self._yaw_fix = q_axis_angle((0, 1, 0), yaw_deg(cam.rot) - yaw_deg(u_rot))

    def set_scale(self, scale: float, phone_pos: Vec3, phone_rot: Quat) -> None:
        """Change movement scale without the camera jumping: re-anchor at the
        current output pose."""
        current = self.map(phone_pos, phone_rot)
        self.scale = scale
        if current is not None:
            self._origin_cam = CameraPose(current.pos, self._origin_cam.rot)  # type: ignore[union-attr]
            self._origin_phone_pos = arkit_to_unity_pos(phone_pos)

    def turn(self, deg: float, pivot: Vec3 | None, phone_pos: Vec3, phone_rot: Quat) -> Vec3 | None:
        """Turn the view and all further movement by `deg` (+ = right) around `pivot`, or
        around the camera itself. For when the avatar turned with the joystick, so the
        room and the world no longer line up. Returns the camera's new position."""
        current = self.map(phone_pos, phone_rot)
        if current is None:
            return None
        q = q_axis_angle((0, 1, 0), deg)
        c = pivot or current.pos
        r = q_rotate(q, (current.pos[0] - c[0], current.pos[1] - c[1], current.pos[2] - c[2]))
        pos = (c[0] + r[0], c[1] + r[1], c[2] + r[2])
        self._yaw_fix = q_norm(q_mul(q, self._yaw_fix))
        self.reanchor_position(pos, phone_pos)
        return pos

    def nudge(self, d: Vec3) -> None:
        """Move the camera, and everything the phone does from now on, by `d`."""
        if self._origin_cam is not None:
            o = self._origin_cam
            self._origin_cam = CameraPose((o.pos[0] + d[0], o.pos[1] + d[1], o.pos[2] + d[2]), o.rot)

    def clear(self) -> None:
        """Forget the calibration."""
        self._origin_cam = self._origin_phone_pos = None

    def reanchor_position(self, cam_pos: Vec3, phone_pos: Vec3) -> None:
        """Keep the camera where it is while the phone's position jumps
        (e.g. ARKit re-finding its place). Heading alignment is kept."""
        if self._origin_cam is None:
            return
        self._origin_cam = CameraPose(cam_pos, self._origin_cam.rot)
        self._origin_phone_pos = arkit_to_unity_pos(phone_pos)

    def map(self, phone_pos: Vec3, phone_rot: Quat) -> CameraPose | None:
        if self._origin_cam is None or self._origin_phone_pos is None:
            return None
        u_pos = arkit_to_unity_pos(phone_pos)
        u_rot = arkit_to_unity_quat(phone_rot)
        delta = tuple((u_pos[i] - self._origin_phone_pos[i]) * self.scale for i in range(3))
        moved = q_rotate(self._yaw_fix, delta)  # type: ignore[arg-type]
        o = self._origin_cam.pos
        pos = (o[0] + moved[0], o[1] + moved[1], o[2] + moved[2])
        rot = q_norm(q_mul(self._yaw_fix, u_rot))
        return CameraPose(pos, rot)
