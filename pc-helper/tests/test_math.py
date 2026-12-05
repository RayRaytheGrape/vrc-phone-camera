import math
import random

from vrc_phone_camera.mapper import CameraPose, PoseCodec, PoseMapper
from vrc_phone_camera.mathutil import (
    arkit_to_unity_quat, q_axis_angle, q_from_unity_euler, q_rotate, q_to_unity_euler,
)


def close(a, b, tol=1e-6):
    return all(abs(x - y) < tol for x, y in zip(a, b))


def same_rot(a, b):
    return abs(sum(x * y for x, y in zip(a, b))) > 1 - 1e-9


def test_unity_euler_roundtrip():
    rng = random.Random(1)
    for _ in range(500):
        e = (rng.uniform(-85, 85), rng.uniform(0, 360), rng.uniform(0, 360))
        q = q_from_unity_euler(*e)
        assert same_rot(q, q_from_unity_euler(*q_to_unity_euler(q)))


def test_unity_euler_order():
    # Unity: yaw 90 turns +Z forward into +X.
    assert close(q_rotate(q_from_unity_euler(0, 90, 0), (0, 0, 1)), (1, 0, 0))
    # Pitch +90 (X) points forward down (-Y) in Unity.
    assert close(q_rotate(q_from_unity_euler(90, 0, 0), (0, 0, 1)), (0, -1, 0))


def test_arkit_forward_maps_to_unity_forward():
    # ARKit camera turned 90 deg left about Y looks toward -X in ARKit space.
    q = q_axis_angle((0, 1, 0), 90)
    f_ark = q_rotate(q, (0, 0, -1))
    assert close(f_ark, (-1, 0, 0))
    f_unity = q_rotate(arkit_to_unity_quat(q), (0, 0, 1))
    assert close(f_unity, (-1, 0, 0))  # mirroring Z keeps X


def test_mapper_identity_at_calibration_and_moves():
    cam = CameraPose((10, 2, 5), q_from_unity_euler(0, 90, 0))  # facing +X
    m = PoseMapper()
    phone_q = (0, 0, 0, 1)  # ARKit: looking down -Z, level
    m.calibrate(cam, (0, 1.5, 0), phone_q)
    out = m.map((0, 1.5, 0), phone_q)
    assert close(out.pos, cam.pos)
    assert close(q_rotate(out.rot, (0, 0, 1)), (1, 0, 0))
    # Walk 1 m forward with the phone (ARKit -Z) -> camera moves 1 m along +X.
    out = m.map((0, 1.5, -1), phone_q)
    assert close(out.pos, (11, 2, 5))
    # Raise phone 0.5 m.
    assert close(m.map((0, 2.0, 0), phone_q).pos, (10, 2.5, 5))


def test_codec_formats():
    c = PoseCodec()
    p = c.decode([1, 2, 3, 0, 90, 0])
    assert c.fmt == "euler" and close(c.encode(p), [1, 2, 3, 0, 90, 0], 1e-4)
    c = PoseCodec()
    c.decode([1, 2, 3, 0, 0, 0, 1])
    assert c.fmt == "quat"


def test_set_scale_does_not_jump():
    cam = CameraPose((0, 0, 0), (0, 0, 0, 1))
    m = PoseMapper()
    m.calibrate(cam, (0, 0, 0), (0, 0, 0, 1))
    before = m.map((1, 0, 0), (0, 0, 0, 1))
    m.set_scale(10, (1, 0, 0), (0, 0, 0, 1))
    assert close(m.map((1, 0, 0), (0, 0, 0, 1)).pos, before.pos)
    assert close(m.map((1.1, 0, 0), (0, 0, 0, 1)).pos, (2, 0, 0))


def test_smoother_and_path():
    from vrc_phone_camera.motion import Smoother, smooth_path
    s = Smoother(0.5)
    a = CameraPose((0, 0, 0), (0, 0, 0, 1))
    b = CameraPose((1, 0, 0), q_axis_angle((0, 1, 0), 90))
    s(a, 0.0)
    mid = s(b, 0.05)
    assert 0 < mid.pos[0] < 1
    for i in range(1, 100):
        out = s(b, 0.05 + i * 0.05)
    assert close(out.pos, b.pos, 1e-3)
    path = [(i / 60, CameraPose((i % 2 * 0.1, 0, 0), (0, 0, 0, 1))) for i in range(60)]
    sm = smooth_path(path)
    assert max(p.pos[0] for _, p in sm[10:50]) < 0.07  # jitter flattened


def test_selfie_turn_faces_back():
    from vrc_phone_camera.helper import TURN_AROUND
    from vrc_phone_camera.mathutil import q_mul
    rot = q_from_unity_euler(10, 30, 0)
    f = q_rotate(rot, (0, 0, 1))
    b = q_rotate(q_mul(rot, TURN_AROUND), (0, 0, 1))
    assert close(b, tuple(-c for c in f))
    assert close(q_rotate(q_mul(rot, TURN_AROUND), (0, 1, 0)), q_rotate(rot, (0, 1, 0)))  # stays upright


def test_fit_size():
    from vrc_phone_camera.streamer import fit_size
    assert fit_size(1920, 1080, (1280, 720)) == (1280, 720)
    assert fit_size(1080, 1920, (1280, 720)) == (720, 1280)  # portrait keeps its shape
    assert fit_size(1280, 720, (1920, 1080)) == (1280, 720)  # no upscaling
    assert fit_size(2000, 1001, None) == (2000, 1000)        # even sizes


def test_portrait_shaping():
    import numpy as np
    from vrc_phone_camera.streamer import VideoOptions, shape_for_phone
    arr = np.zeros((1080, 1920, 4), np.uint8)
    o = VideoOptions()
    assert shape_for_phone(arr, o).shape == (1080, 1920, 4)  # landscape phone: untouched
    o.portrait = True
    assert shape_for_phone(arr, o).shape == (1080, 606, 4)   # centre 9:16 strip
    o.portrait_mode = "rotate-cw"
    assert shape_for_phone(arr, o).shape == (1920, 1080, 4)
    assert shape_for_phone(np.zeros((1920, 1080, 4), np.uint8), o).shape == (1920, 1080, 4)
