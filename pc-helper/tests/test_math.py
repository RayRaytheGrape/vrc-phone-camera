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
    h.send_phone = lambda msg, only=None: sent.append(msg)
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
    h.status = lambda *a, **k: None
    h.auto_setup = False
    return h


def _drive(h, phone=(0, 0, 0), n=[100]):
    n[0] += 1
    h.handle_phone({"t": "pose", "n": n[0], "p": list(phone), "q": [0, 0, 0, 1]})
    out = h.smoother(h.target)
    h.send_pose(out)
    return out


def test_repeated_calibrate_does_not_climb():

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


def _simulate_local_anchor(phone_vel, avatar_vel, turn_rate=0.0, secs=2.0, enabled=True):
    """VRChat with Anchor=Local: each 90 Hz frame applies our newest pose (as an
    offset from the player), then the player moves and the camera moves along."""
    from vrc_phone_camera.mapper import CameraPose
    from vrc_phone_camera.motion import Follower
    f = Follower()
    f.enabled = enabled
    ident = (0.0, 0.0, 0.0, 1.0)
    player = [0.0, 0.0, 0.0]
    offset = None
    pending = None
    t, next_send, cam = 0.0, 0.0, None
    while t < secs:
        if t >= next_send:  # our 60 Hz sender
            out = CameraPose((1.0 + phone_vel * t, 1.5, 0.0), ident)
            world = f.apply(out)
            f.record(world, t)
            pending = world
            next_send += 1 / 60
        if pending is not None:  # VRChat applies it at frame start
            offset = [pending.pos[i] - player[i] for i in range(3)]
            pending = None
        player[2] += avatar_vel / 90  # joystick forward (+Z)
        cam = CameraPose(tuple(player[i] + offset[i] for i in range(3)), ident)
        f.update(cam, (0.0, 0.0, 0.0), t + 0.002, abs(avatar_vel), turn_rate, abs(phone_vel))
        t += 1 / 90
    return f, cam, player


def test_follow_keeps_up_with_joystick():
    f, cam, player = _simulate_local_anchor(phone_vel=0.0, avatar_vel=3.0)
    assert abs(cam.pos[2] - player[2]) < 0.1   # camera stayed with the avatar (~6 m)
    assert abs(f.t[2] - player[2]) < 0.1
    assert abs(cam.pos[0] - 1.0) < 1e-6        # nothing sideways


def test_follow_ignores_real_walking():
    # Walking for real moves the phone too: that's already in the phone's pose.
    f, _, _ = _simulate_local_anchor(phone_vel=1.0, avatar_vel=1.0)
    assert f.t == (0.0, 0.0, 0.0)


def test_follow_does_nothing_when_off_or_still():
    f, cam, player = _simulate_local_anchor(phone_vel=0.0, avatar_vel=3.0, enabled=False)
    assert f.t == (0.0, 0.0, 0.0)
    f, _, _ = _simulate_local_anchor(phone_vel=0.0, avatar_vel=0.0)
    assert f.t == (0.0, 0.0, 0.0)


def test_follow_turns_with_avatar():
    """Smooth-turning with the joystick swings a Local-anchored camera around you."""
    from vrc_phone_camera.mapper import CameraPose
    from vrc_phone_camera.mathutil import q_axis_angle, q_conj, q_mul, q_rotate, yaw_deg
    from vrc_phone_camera.motion import Follower
    f = Follower()
    f.enabled = True
    ident = (0.0, 0.0, 0.0, 1.0)
    pyaw = 0.0           # player heading, degrees
    local = None         # camera pose in the player's frame (player at origin)
    pending, t, next_send = None, 0.0, 0.0
    while t < 2.0:
        if t >= next_send:
            world = f.apply(CameraPose((0.0, 1.5, 1.0), ident))  # phone held 1 m in front
            f.record(world, t)
            pending, next_send = world, next_send + 1 / 60
        qp = q_axis_angle((0, 1, 0), pyaw)
        if pending is not None:
            local = (q_rotate(q_conj(qp), pending.pos), q_mul(q_conj(qp), pending.rot))
            pending = None
        pyaw += 45 / 90
        qp = q_axis_angle((0, 1, 0), pyaw)
        cam = CameraPose(q_rotate(qp, local[0]), q_mul(qp, local[1]))
        f.update(cam, (0.0, 0.0, 0.0), t + 0.002, 0.0, 1.0, 0.0)
        t += 1 / 90
    # Turned 90 degrees: camera should be at the player's new front (+X) and facing that way.
    assert abs(cam.pos[0] - 1.0) < 0.05 and abs(cam.pos[2]) < 0.05
    assert abs(((yaw_deg(cam.rot) - 90) + 180) % 360 - 180) < 2
    assert abs(f.yaw - 90) < 2


def test_query_fast_poll_reads_pose_and_movement():
    """With our OSC port taken (e.g. by SlimeVR) and Follow on, read VRChat's
    OSCQuery server quickly for the camera pose and avatar movement."""
    import http.server
    import json as _json
    import threading
    import time
    from vrc_phone_camera.vrc_query import VRChatQuery

    leaves = {
        "/usercamera/Pose": [1.0, 2.0, 3.0, 0.0, 90.0, 0.0],
        "/avatar/parameters/VelocityMagnitude": [2.5],
        "/avatar/parameters/AngularY": [0.0],
    }

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            v = leaves.get(self.path)
            body = _json.dumps({"FULL_PATH": self.path, "VALUE": v} if v else {"CONTENTS": {}}).encode()
            self.send_response(200 if v or self.path == "/usercamera" else 404)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    got = []
    q = VRChatQuery(got.append, fast=lambda: True, interval=10.0)
    q.http_port = srv.server_address[1]
    threading.Thread(target=q._poll, daemon=True).start()
    time.sleep(0.6)
    srv.shutdown()
    fast = [v for v in got if "/avatar/parameters/VelocityMagnitude" in v]
    assert len(fast) >= 5
    assert fast[-1]["/avatar/parameters/VelocityMagnitude"] == 2.5
    assert fast[-1]["/usercamera/Pose"] == [1.0, 2.0, 3.0, 0.0, 90.0, 0.0]


def test_zoom_glides_and_is_rate_limited():
    import time
    from vrc_phone_camera.helper import Helper

    class FakeOSC:
        def __init__(self):
            self.sent = []

        def send_message(self, addr, v):
            self.sent.append((time.perf_counter(), v))

    h = object.__new__(Helper)
    h.vrc = FakeOSC()
    h.zoom_target, h.zoom_now, h.zoom_sent_time = 120.0, 40.0, 0.0
    t_end = time.perf_counter() + 1.0
    while time.perf_counter() < t_end and h.zoom_target is not None:
        h.step_zoom(1 / 60)
        time.sleep(1 / 60)
    vals = [v for _, v in h.vrc.sent]
    assert vals[-1] == 120.0 and h.zoom_target is None       # arrives exactly
    assert all(b >= a for a, b in zip(vals, vals[1:]))       # glides one way, no jumps back
    assert vals[0] < 80                                      # didn't jump straight there
    gaps = [b - a for (a, _), (b, _) in zip(h.vrc.sent, h.vrc.sent[1:])]
    assert min(gaps[:-1]) >= 1 / 30 - 0.004                  # at most ~30 sends a second


def test_stale_toggle_report_does_not_flip_it_back():
    """VRChat toggles flip when sent. A late 'still on' report right after we turned
    Fly mode off must not make us send it again (that would turn it back on)."""
    from vrc_phone_camera.helper import Helper
    from vrc_phone_camera.placement import Placer

    class FakeOSC:
        def __init__(self):
            self.sent = []

        def send_message(self, addr, v):
            self.sent.append(addr)

    class FakeMapper:
        calibrated = True

    h = object.__new__(Helper)
    h.vrc, h.mapper = FakeOSC(), FakeMapper()
    h.placer = Placer(h)
    h.cam_flags, h.cam_state, h.toggle_sent = {}, {"Mode": 2, "Streaming": True}, {}
    h.pending_toggles = {}
    h.zoom_target, h.zoom_sent_time = None, 0.0
    h.auto_setup, h.links, h.video_opts, h.frame_me = True, {}, None, False
    h.status = lambda *a, **k: None
    h.send_phone = lambda *a, **k: None
    h.update_cam_state({"Flying": True})      # user (or VRChat) has Fly on
    assert h.vrc.sent.count("/usercamera/Flying") == 1
    h.update_cam_state({"Flying": True})      # stale report a moment later
    h.update_cam_state({"Flying": True})
    assert h.vrc.sent.count("/usercamera/Flying") == 1


def test_orientation_only_sent_when_different():
    """OrientationIsLandscape is a toggle: re-sending the phone's setting on every
    reconnect used to flip VRChat to the wrong orientation."""
    from vrc_phone_camera.helper import Helper

    class FakeOSC:
        def __init__(self):
            self.sent = []

        def send_message(self, addr, v):
            self.sent.append((addr, v))

    h = object.__new__(Helper)
    h.vrc = FakeOSC()
    h.cam_flags, h.cam_state, h.toggle_sent, h.pending_toggles = {}, {}, {}, {}
    h.set_toggle("OrientationIsLandscape", True)          # VRChat's value unknown yet: wait
    assert h.vrc.sent == []
    h.cam_flags["OrientationIsLandscape"] = True
    h.set_toggle("OrientationIsLandscape", True)          # already right: don't flip it
    assert h.vrc.sent == []
    h.set_toggle("OrientationIsLandscape", False)         # different: send once
    h.set_toggle("OrientationIsLandscape", False)
    assert h.vrc.sent == [("/usercamera/OrientationIsLandscape", False)]
