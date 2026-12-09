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


def test_oscquery_flatten_and_state_sync():
    import argparse
    from vrc_phone_camera.helper import Helper
    from vrc_phone_camera.vrc_query import flatten
    tree = {"FULL_PATH": "/usercamera", "CONTENTS": {
        "Zoom": {"FULL_PATH": "/usercamera/Zoom", "TYPE": "f", "VALUE": [60.0]},
        "Mode": {"FULL_PATH": "/usercamera/Mode", "TYPE": "i", "VALUE": [2]},
        "LookAtMe": {"FULL_PATH": "/usercamera/LookAtMe", "TYPE": "T", "VALUE": [False]},
        "Pose": {"FULL_PATH": "/usercamera/Pose", "TYPE": "ffffff", "VALUE": [1, 2, 3, 0, 90, 0]},
    }}
    vals = flatten(tree)
    assert vals["/usercamera/Zoom"] == 60.0 and vals["/usercamera/Pose"] == [1, 2, 3, 0, 90, 0]
    a = argparse.Namespace(vrc_host="127.0.0.1", vrc_port=9299, pose_format="auto", scale=1, smoothing=0,
                           phone_port=0, verbose=False)
    h = Helper(a)
    sent = []
    h.send_phone = sent.append
    h.on_query_values(vals)
    assert h.cam_pose is not None and h.cam_pose.pos == (1.0, 2.0, 3.0)
    assert sent[-1]["state"] == {"Zoom": 60.0, "Mode": 2, "LookAtMe": False}
    h.on_query_values(vals)
    assert len(sent) == 1  # nothing changed, nothing sent


def test_level_horizon_and_height_lock():
    import argparse
    from vrc_phone_camera.helper import Helper
    a = argparse.Namespace(vrc_host="127.0.0.1", vrc_port=9299, pose_format="auto", scale=1, smoothing=0,
                           phone_port=0, verbose=False)
    h = Helper(a)
    h.level_horizon = True
    h.want_height_lock = True
    p = h.stabilize(CameraPose((0, 1.5, 0), q_from_unity_euler(10, 40, 25)))
    assert abs(q_to_unity_euler(p.rot)[2]) < 1e-6 or abs(q_to_unity_euler(p.rot)[2] - 360) < 1e-6
    p2 = h.stabilize(CameraPose((1, 2.5, 0), (0, 0, 0, 1)))
    assert p2.pos[1] == 1.5


def test_out_of_order_and_jump_guard():
    import argparse
    from vrc_phone_camera.helper import Helper
    a = argparse.Namespace(vrc_host="127.0.0.1", vrc_port=9299, pose_format="auto", scale=1, smoothing=0,
                           phone_port=0, verbose=False)
    h = Helper(a)
    h.mapper.calibrate(CameraPose((0, 1, 0), (0, 0, 0, 1)), (0, 0, 0), (0, 0, 0, 1))
    h.handle_phone({"t": "pose", "n": 5, "p": [0, 0, 0.1], "q": [0, 0, 0, 1]})
    first = h.target.pos
    h.handle_phone({"t": "pose", "n": 4, "p": [0, 0, 0.5], "q": [0, 0, 0, 1]})  # late packet: ignored
    assert h.target.pos == first
    h.handle_phone({"t": "pose", "n": 6, "p": [5, 0, 0.1], "q": [0, 0, 0, 1]})   # ARKit jump: camera stays
    assert close(h.target.pos, first)
    h.handle_phone({"t": "height", "v": 0.5})
    h.handle_phone({"t": "pose", "n": 7, "p": [5, 0, 0.1], "q": [0, 0, 0, 1]})
    assert close(h.target.pos, (first[0], first[1] + 0.5, first[2]))


def _helper():
    import argparse
    from vrc_phone_camera.helper import Helper
    a = argparse.Namespace(vrc_host="127.0.0.1", vrc_port=9299, pose_format="auto", scale=1, smoothing=0,
                           phone_port=0, verbose=False)
    h = Helper(a)
    h.status = lambda note="": None
    h.auto_setup = False
    return h


def _drive(h, phone=(0, 0, 0), n=[100]):
    n[0] += 1
    h.handle_phone({"t": "pose", "n": n[0], "p": list(phone), "q": [0, 0, 0, 1]})
    out = h.smoother(h.target)
    h.send_pose(out)
    return out


def test_repeated_calibrate_does_not_climb():
    import time as _t
    h = _helper()
    h.set_reported_pose(CameraPose((0, 1.6, 0), (0, 0, 0, 1)))
    h.handle_phone({"t": "pose", "n": 1, "p": [0, 0, 0], "q": [0, 0, 0, 1]})
    h.handle_phone({"t": "height", "v": 0.5})
    h.calibrate()
    first = _drive(h).pos
    for _ in range(5):
        # VRChat reports the camera 10 cm above where we put it
        h.set_reported_pose(CameraPose((first[0], first[1] + 0.1, first[2]), (0, 0, 0, 1)))
        h.calibrate()
        out = _drive(h).pos
        assert close(out, first, 1e-6), out


def test_calibrate_after_pause_uses_vrchat_with_offset_removed():
    h = _helper()
    h.set_reported_pose(CameraPose((0, 1.6, 0), (0, 0, 0, 1)))
    h.handle_phone({"t": "pose", "n": 1, "p": [0, 0, 0], "q": [0, 0, 0, 1]})
    h.handle_phone({"t": "height", "v": 0.5})
    h.calibrate()
    sent = _drive(h).pos                    # (0, 2.1, 0)
    h.last_sent_time -= 10                  # long pause: not driving any more
    h.set_reported_pose(CameraPose(sent, (0, 0, 0, 1)))
    h.calibrate()
    assert close(_drive(h).pos, sent, 1e-6)  # stays put, doesn't add 0.5 m again


def test_loss_controller_steps():
    from vrc_phone_camera.streamer import LossController
    lo, hi = 2_000_000, 12_000_000
    cap, clean = LossController.step(10_000_000, 0.15, 5, lo, hi)
    assert cap == 6_000_000 and clean == 0          # heavy loss: big cut
    cap, clean = LossController.step(cap, 0.05, clean, lo, hi)
    assert cap == 4_800_000 and clean == 0          # some loss: smaller cut
    for _ in range(2):
        cap, clean = LossController.step(cap, 0.0, clean, lo, hi)
    assert cap == 4_800_000                         # waits a few clean seconds
    cap, clean = LossController.step(cap, 0.0, clean, lo, hi)
    assert cap == 5_280_000                         # then creeps back up
    assert LossController.step(lo, 0.5, 0, lo, hi)[0] == lo
    assert LossController.step(hi, 0.0, 9, lo, hi)[0] == hi
