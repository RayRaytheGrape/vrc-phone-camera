"""Several devices, the on-screen stick, camera moves and toggles, against the fake VRChat."""

import math
import time

from test_placement import rig  # noqa: F401 - pytest fixture

HELD = {"p": [0, 0, 0], "q": [0, 0, 0, 1]}


def yaw_to(a, b):
    return math.degrees(math.atan2(b[0] - a[0], b[2] - a[2]))


def turn_between(a, b):
    return abs((a - b + 180) % 360 - 180)


def test_only_one_device_moves_the_camera(rig):
    r = rig().calibrated()
    before = list(r.vrc.pose)
    r.say("tablet", t="pose", n=1, p=[3, 0, 0], q=[0, 0, 0, 1])
    r.say("tablet", t="stick", n=2, v=[0, 0, 5])
    r.say("tablet", t="scale", v=10)
    time.sleep(0.3)
    assert math.dist(r.vrc.pose[:3], before[:3]) < 0.01 and r.helper.mapper.scale == 1
    r.say("tablet", t="capture")               # photos work from anywhere
    time.sleep(0.2)
    assert ("/usercamera/Capture", [True]) in r.vrc.received

    r.say("tablet", t="take", **HELD)
    r.say("tablet", t="pose", n=1, **HELD)
    time.sleep(0.3)
    assert r.helper.driver == "tablet"
    assert math.dist(r.vrc.pose[:3], before[:3]) < 0.01      # no jump, and the phone is ignored
    assert [m for m in r.to_phone if m["t"] == "status"][-1]["driving"] is False
    assert [m for m in r.others["tablet"] if m["t"] == "status"][-1]["driving"] is True


def test_a_silent_device_can_be_replaced(rig):
    r = rig().calibrated()
    r.sending = False
    r.helper.last_phone_packet -= 4
    r.say("tablet", t="pose", n=1, **HELD)
    assert r.helper.driver == "tablet"


def test_stick_flies_where_the_camera_looks_and_stops(rig):
    r = rig(facing=90.0).calibrated()
    a = list(r.vrc.pose)
    t0 = time.time()
    n = 0
    while time.time() - t0 < 1.0:
        n += 1
        r.say(t="stick", n=n, v=[0, 0, 2])
        time.sleep(0.05)
    r.say(t="stick", n=n + 1, v=[0, 0, 0])
    time.sleep(0.4)
    b = list(r.vrc.pose)
    assert 1.6 < math.dist(a[:3], b[:3]) < 2.4 and turn_between(yaw_to(a, b), 90) < 2
    r.say(t="stick", n=n, v=[0, 0, 2])         # arrives late: must not start it again
    time.sleep(0.3)
    assert math.dist(r.vrc.pose[:3], b[:3]) < 0.01


def test_a_lost_stop_does_not_fly_away(rig):
    r = rig().calibrated()
    a = list(r.vrc.pose)
    r.say(t="stick", n=1, v=[2, 0, 0])
    time.sleep(1.5)
    assert math.dist(r.vrc.pose[:3], a[:3]) < 1.1


def test_keep_me_in_frame(rig):
    r = rig().calibrated()
    r.say(t="frame_me", v=True)
    time.sleep(0.6)
    assert r.vrc.flags["LookAtMe"] is True
    r.vrc.walk(3, 4)
    time.sleep(0.4)
    assert turn_between(r.vrc.pose[4], yaw_to(r.vrc.pose, r.vrc.head)) < 1
    r.say(t="recall")                          # uses Look-At-Me itself, and must leave it on
    assert r.placed() and r.vrc.flags["LookAtMe"] is True
    r.say(t="frame_me", v=False)
    time.sleep(0.6)
    assert r.vrc.flags["LookAtMe"] is False


def test_fly_around_me(rig):
    r = rig().calibrated()
    r.say(t="orbit")
    assert r.placed()
    r.vrc.pose_log.clear()
    time.sleep(8)
    log = [p for _, p in r.vrc.pose_log][120:]  # after gliding to the circle
    head = r.vrc.head
    dist = [math.dist((p[0], p[2]), (head[0], head[2])) for p in log]
    assert max(dist) - min(dist) < 0.1 and 1.8 < dist[0] < 2.2
    assert all(turn_between(p[4], yaw_to(p, head)) < 3 for p in log)
    r.say(t="rec", v="stop_play")
    time.sleep(0.4)
    stopped = list(r.vrc.pose)
    time.sleep(0.4)
    assert not r.helper.playing and math.dist(r.vrc.pose[:3], stopped[:3]) < 0.01


def test_hiding_things_ends_where_asked(rig):
    r = rig().calibrated()
    r.say(t="show", key="RemotePlayer", v=False)   # we don't know its value yet
    time.sleep(0.6)
    assert r.vrc.flags["RemotePlayer"] is False
    r.say(t="show", key="GreenScreen", v=False)    # already off, but we don't know that
    time.sleep(1.0)
    assert r.vrc.flags["GreenScreen"] is False
    r.say(t="show", key="LocalPlayer", v=False)
    r.say(t="show", key="LocalPlayer", v=True)     # quick double tap
    time.sleep(1.0)
    assert r.vrc.flags["LocalPlayer"] is True


def test_auto_scale_follows_the_avatar(rig):
    r = rig().calibrated()
    r.say(t="scale", v=0)
    before = list(r.vrc.pose)
    r.vrc.become(0.8)                          # half the size of a person
    time.sleep(0.4)
    assert abs(r.helper.mapper.scale - 0.5) < 1e-6 and math.dist(r.vrc.pose[:3], before[:3]) < 0.01
    r.carry_phone(0.4, 1.5, 0)
    time.sleep(0.3)
    assert abs(math.dist(r.vrc.pose[:3], before[:3]) - 0.2) < 0.02
