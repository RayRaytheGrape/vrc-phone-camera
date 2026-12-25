"""Small quaternion helpers. No numpy needed.

Quaternions are tuples (x, y, z, w).
Unity (VRChat) uses a left-handed, Y-up frame where cameras look down +Z.
ARKit uses a right-handed, Y-up frame where cameras look down -Z.
"""

from __future__ import annotations

import math

Vec3 = tuple[float, float, float]
Quat = tuple[float, float, float, float]


def q_mul(a: Quat, b: Quat) -> Quat:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def q_conj(q: Quat) -> Quat:
    x, y, z, w = q
    return (-x, -y, -z, w)


def q_norm(q: Quat) -> Quat:
    n = math.sqrt(sum(c * c for c in q)) or 1.0
    return tuple(c / n for c in q)  # type: ignore[return-value]


def q_rotate(q: Quat, v: Vec3) -> Vec3:
    x, y, z, _ = q_mul(q_mul(q, (v[0], v[1], v[2], 0.0)), q_conj(q))
    return (x, y, z)


def q_axis_angle(axis: Vec3, deg: float) -> Quat:
    h = math.radians(deg) / 2
    s = math.sin(h)
    return (axis[0] * s, axis[1] * s, axis[2] * s, math.cos(h))


def q_from_unity_euler(ex: float, ey: float, ez: float) -> Quat:
    """Unity applies Z, then X, then Y (degrees)."""
    qx = q_axis_angle((1, 0, 0), ex)
    qy = q_axis_angle((0, 1, 0), ey)
    qz = q_axis_angle((0, 0, 1), ez)
    return q_mul(q_mul(qy, qx), qz)


def q_to_unity_euler(q: Quat) -> Vec3:
    x, y, z, w = q_norm(q)
    sx = max(-1.0, min(1.0, 2 * (w * x - y * z)))
    ex = math.degrees(math.asin(sx))
    if abs(sx) > 0.9999:  # gimbal lock: put everything in Y
        ey = math.degrees(math.atan2(-2 * (x * z - w * y), 1 - 2 * (y * y + z * z)))
        ez = 0.0
    else:
        ey = math.degrees(math.atan2(2 * (w * y + x * z), 1 - 2 * (x * x + y * y)))
        ez = math.degrees(math.atan2(2 * (w * z + x * y), 1 - 2 * (x * x + z * z)))
    return (ex % 360, ey % 360, ez % 360)


def yaw_deg(q: Quat) -> float:
    """Heading of the +Z (forward) axis around world Y, Unity convention."""
    fx, _, fz = q_rotate(q, (0, 0, 1))
    return math.degrees(math.atan2(fx, fz))


def arkit_to_unity_pos(p: Vec3) -> Vec3:
    return (p[0], p[1], -p[2])


def arkit_to_unity_quat(q: Quat) -> Quat:
    # Mirror across the XY plane. This also maps the ARKit camera's -Z view
    # direction onto Unity's +Z view direction.
    return (-q[0], -q[1], q[2], q[3])


def lerp3(a: Vec3, b: Vec3, t: float) -> Vec3:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


def q_slerp(a: Quat, b: Quat, t: float) -> Quat:
    dot = sum(x * y for x, y in zip(a, b))
    if dot < 0:  # take the short way round
        b, dot = tuple(-c for c in b), -dot  # type: ignore[assignment]
    if dot > 0.9995:
        return q_norm(tuple(x + (y - x) * t for x, y in zip(a, b)))  # type: ignore[arg-type]
    th = math.acos(dot)
    s = math.sin(th)
    wa, wb = math.sin((1 - t) * th) / s, math.sin(t * th) / s
    return tuple(wa * x + wb * y for x, y in zip(a, b))  # type: ignore[return-value]
