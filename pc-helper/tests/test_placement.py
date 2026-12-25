"""Bringing the camera back to the phone, against a stand-in for VRChat (fake_vrchat.py)."""

import argparse
import json
import math
import random
import socket
import threading
import time
import urllib.request

import pytest
from fake_vrchat import FakeVRChat

from vrc_phone_camera.helper import Helper
from vrc_phone_camera.mathutil import q_axis_angle
from vrc_phone_camera.placement import Sight, find_player


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Rig:
    """The real Helper, talking UDP to the fake VRChat, with a phone sending poses at 60 Hz."""

    def __init__(self, listen=True, query=False, **vrc):
        port = free_port()
        self.vrc = FakeVRChat(port, **vrc)
        self.helper = Helper(argparse.Namespace(
            vrc_host="127.0.0.1", vrc_port=self.vrc.port, vrc_port_set=True, listen_port=port, pose_format="auto",
            scale=1, smoothing=0.0, phone_port=0, verbose=False, rate=60, pictures=None, http_port=0))
        self.to_phone, self.others = [], {}
        self.phone, self.phone_yaw, self.n, self.sending, self.running = [0.0, 1.5, 0.0], 0.0, 0, True, True
        if listen:
            self.helper.start_osc_listener()
        threads = [self.helper.output_loop, self._send_poses]
        if query:
            self.helper.read_vrc = lambda path: {k: v for k, v in self.vrc.query_values().items() if k == path}
            threads.append(self._poll)
        for t in threads:
            threading.Thread(target=t, daemon=True).start()
        time.sleep(0.1)

    def _send_poses(self):
        while self.running:
            if self.sending:
                self.n += 1
                self.say(t="pose", n=self.n, p=list(self.phone), q=list(q_axis_angle((0, 1, 0), -self.phone_yaw)))
            time.sleep(1 / 60)

    def _poll(self):
        while self.running:
            self.helper.on_query_values(self.vrc.query_values())
            time.sleep(0.3)

    def say(self, device="phone", **msg):
        out = self.to_phone if device == "phone" else self.others.setdefault(device, [])
        self.helper.receive(json.dumps(msg), device, lambda data: out.append(json.loads(data)), device)

    def placed(self, timeout=6.0):
        """Wait for the placement to finish; returns its result."""
        end = time.time() + timeout
        while time.time() < end:
            done = [m for m in self.to_phone if m["t"] == "placed"]
            if done:
                self.to_phone.clear()
                time.sleep(0.3)  # the phone drives again
                return done[-1]["ok"]
            time.sleep(0.02)
        raise AssertionError("placement never finished")

    def carry_phone(self, x, y, z, secs=1.2):
        """Walk with the phone. A sudden jump would count as an ARKit glitch."""
        start, t0 = list(self.phone), time.time()
        while (t := (time.time() - t0) / secs) < 1:
            self.phone = [a + (b - a) * t for a, b in zip(start, (x, y, z))]
            time.sleep(0.01)
        self.phone = [x, y, z]
        time.sleep(0.05)

    def notes(self):
        return " | ".join(m.get("note", "") for m in self.to_phone)

    def calibrated(self):
        """Camera open in front of the player and following the phone."""
        self.vrc.open_camera()
        time.sleep(0.3)
        self.say(t="calibrate")
        time.sleep(0.3)
        assert self.vrc.distance() < 0.6
        self.to_phone.clear()
        return self

    def close(self):
        self.running = False
        self.vrc.close()


@pytest.fixture
def rig():
    rigs = []

    def make(**kw):
        rigs.append(Rig(**kw))
        return rigs[-1]

    yield make
    for r in rigs:
        r.close()


def assert_at_phone(vrc):
    """At eye level, an arm's reach away, and Look-At-Me is off again."""
    assert abs(vrc.pose[1] - vrc.head[1]) < 0.05
    assert 0.3 < vrc.distance() < 0.5
    assert vrc.flags["LookAtMe"] is False


# ---------- geometry ----------
def test_find_player_from_anywhere():
    rng = random.Random(3)
    for _ in range(300):
        head = tuple(rng.uniform(-300, 300) for _ in range(3))
        start = tuple(h + rng.uniform(-200, 200) for h in head)
        looks = []

        def probe(pos):
            target = [h + rng.uniform(-0.01, 0.01) for h in head]  # the player sways a little
            d = [t - p for t, p in zip(target, pos)]
            n = math.hypot(*d)
            looks.append(pos)
            return Sight(pos, tuple(c / n for c in d))

        found = find_player(probe, start)
        assert found is not None and math.dist(found, head) < 0.1
        assert len(looks) <= 7


def test_find_player_gives_up_when_the_camera_does_not_turn():
    assert find_player(lambda pos: Sight(pos, (0.0, 0.0, 1.0)), (0.0, 1.0, 0.0)) is None
    assert find_player(lambda pos: None, (0.0, 1.0, 0.0)) is None


# ---------- bring to me ----------
def test_bring_to_me_from_far_away(rig):
    r = rig().calibrated()
    r.vrc.sway = 0.02
    r.vrc.walk(60, -35, dy=8)                  # joystick, upstairs, camera left behind
    r.say(t="height", v=0.7)
    time.sleep(0.2)
    assert r.vrc.distance() > 60
    r.say(t="calibrate")                       # by design this never moves the camera
    time.sleep(0.3)
    assert r.vrc.distance() > 60
    r.say(t="recall")
    assert r.placed()
    assert_at_phone(r.vrc)
    assert r.helper.height_offset == 0         # the height slider doesn't lift it off again
    # and it keeps following the phone from there
    x, y, z = r.vrc.pose[:3]
    r.phone = [0.0, 1.7, -0.25]
    time.sleep(0.4)
    assert math.dist(r.vrc.pose[:3], (x, y + 0.2, z + 0.25)) < 0.02


def test_first_calibrate_with_an_all_zero_pose(rig):
    """OSCQuery reports 0,0,0 until the camera moves. That used to become the camera's place."""
    r = rig(query=True)
    r.vrc.open_camera(report_pose=False)
    time.sleep(0.5)
    r.say(t="ping")
    assert r.to_phone[-1]["vrchat"] is True    # it's open, even though we don't know where
    r.say(t="calibrate")
    assert r.placed()
    assert_at_phone(r.vrc)


@pytest.mark.parametrize("report_pose", [True, False])
@pytest.mark.parametrize("mode", [1, 2])
def test_reopened_camera_is_not_dragged_back(rig, report_pose, mode):
    r = rig().calibrated()
    r.vrc.walk(20, 5)
    r.vrc.close_camera()
    time.sleep(1.0)
    r.vrc.open_camera(mode=mode, report_pose=report_pose)
    r.vrc.pose_log.clear()
    assert r.placed()
    assert r.vrc.distance() < 0.6
    old_spot = (40.0, 1.55, -24.5)
    assert all(math.dist(p[:3], old_spot) > 1 for _, p in r.vrc.pose_log)
    assert r.vrc.mode == 2                     # opened in Photo: still switched to Stream


def test_switching_modes_is_not_reopening(rig):
    r = rig().calibrated()
    time.sleep(2.1)                            # past the window for our own mode changes
    with r.vrc._lock:                          # Stream > Print in VRChat's menu: reports 0, then 5
        r.vrc._emit("Mode", 0)
        r.vrc._emit("Mode", 5)
    time.sleep(0.4)
    assert not r.helper.placer.busy and not r.helper.cam_closed


def test_look_at_me_offsets_are_put_back(rig):
    r = rig().calibrated()
    with r.vrc._lock:
        r.vrc.offsets.update(LookAtMeXOffset=12.0, LookAtMeYOffset=-8.0)
        r.vrc._emit("LookAtMeXOffset", 12.0)
        r.vrc._emit("LookAtMeYOffset", -8.0)
    r.vrc.walk(10, 10)
    time.sleep(0.2)
    r.say(t="recall")
    assert r.placed()
    assert_at_phone(r.vrc)
    assert r.vrc.offsets == {"LookAtMeXOffset": 12.0, "LookAtMeYOffset": -8.0}


def test_works_when_look_at_me_state_was_wrong(rig):
    r = rig().calibrated()
    r.helper.cam_flags["LookAtMe"] = True      # we think it's on, but it isn't
    r.vrc.walk(10, 10)
    r.say(t="recall")
    assert r.placed()
    assert_at_phone(r.vrc)


def test_failure_leaves_the_camera_alone(rig):
    r = rig().calibrated()
    r.vrc.look_at_me_works = False
    before = list(r.vrc.pose)
    r.say(t="recall")
    assert r.placed() is False
    assert math.dist(r.vrc.pose[:3], before[:3]) < 0.02 and r.vrc.flags["LookAtMe"] is False


def test_closed_camera_says_so(rig):
    r = rig()
    r.say(t="recall")
    end = time.time() + 5
    while "isn't answering" not in r.notes() and time.time() < end:
        time.sleep(0.05)
    assert "isn't answering" in r.notes()


def test_works_through_oscquery_alone(rig):
    """Port 9001 taken and VRChat not sending to us: poses can still be read one by one."""
    r = rig(listen=False)
    r.helper.read_vrc = lambda path: {
        "/usercamera/Pose": {path: list(r.vrc.pose)}, "/usercamera/LookAtMe": {path: r.vrc.flags["LookAtMe"]},
    }.get(path, {})
    r.vrc.open_camera(report_pose=False)
    r.say(t="recall")
    assert r.placed()
    assert_at_phone(r.vrc)


def test_waits_for_a_mode_switch(rig):
    r = rig().calibrated()
    r.helper.auto_setup = False
    r.say(t="mode", v=1)
    time.sleep(0.4)
    r.helper.auto_setup = True
    r.vrc.walk(12, 3)
    r.say(t="recall")                          # switches back to Stream first
    assert r.placed()
    assert_at_phone(r.vrc)
    assert r.vrc.mode == 2


# ---------- height, turning ----------
def test_zero_height_only_changes_height(rig):
    r = rig().calibrated()
    r.say(t="height", v=1.4)
    r.phone[1] = 0.9
    time.sleep(0.3)
    x, y, z = r.vrc.pose[:3]
    assert abs(y - r.vrc.head[1]) > 0.5
    r.say(t="zero_height")
    assert r.placed()
    assert math.dist(r.vrc.pose[:3], (x, r.vrc.head[1], z)) < 0.05
    r.phone[1] = 1.1
    time.sleep(0.3)
    assert abs(r.vrc.pose[1] - r.vrc.head[1] - 0.2) < 0.05


def test_zero_height_moves_a_locked_height(rig):
    r = rig().calibrated()
    r.say(t="height_lock", v=True)
    r.vrc.walk(0, 0, dy=3)
    r.say(t="zero_height")
    assert r.placed()
    assert abs(r.vrc.pose[1] - r.vrc.head[1]) < 0.05


def test_zero_height_while_paused_stays_put(rig):
    r = rig().calibrated()
    x, _, z = r.vrc.pose[:3]
    r.say(t="tracking", v=False)
    r.carry_phone(2.0, 1.0, 3.0)
    r.say(t="zero_height")
    assert r.placed()
    assert math.dist(r.vrc.pose[:3], (x, r.vrc.head[1], z)) < 0.05


def test_turn_swings_the_view_around_you(rig):
    r = rig().calibrated()
    r.say(t="recall")
    assert r.placed()
    r.say(t="turn", v=90)
    time.sleep(0.3)
    assert abs(r.vrc.pose[4] - 90) < 1                          # looks right
    assert abs(r.vrc.pose[0] - r.vrc.head[0] - 0.4) < 0.06      # and is still in front of you
    assert abs(r.vrc.pose[2] - r.vrc.head[2]) < 0.06
    x = r.vrc.pose[0]
    r.phone[2] -= 0.3                                           # phone forward = camera forward
    time.sleep(0.3)
    assert abs(r.vrc.pose[0] - x - 0.3) < 0.02


# ---------- pausing, Wi-Fi gaps ----------
def test_calibrate_ends_a_pause_where_you_put_the_camera(rig):
    r = rig().calibrated()
    r.say(t="tracking", v=False)
    r.carry_phone(2.0, 1.2, 1.0)
    r.vrc.grab([44.0, 2.0, -20.0, 0.0, 30.0, 0.0])              # placed by hand in VR
    time.sleep(0.3)
    r.say(t="calibrate")
    time.sleep(0.3)
    assert r.helper.tracking and math.dist(r.vrc.pose[:3], (44.0, 2.0, -20.0)) < 0.02
    r.phone[1] += 0.2
    time.sleep(0.3)
    assert abs(r.vrc.pose[1] - 2.2) < 0.02


def test_resuming_does_not_jump(rig):
    r = rig().calibrated()
    before = list(r.vrc.pose[:3])
    r.say(t="tracking", v=False)
    r.carry_phone(3.0, 1.0, 2.0)
    r.say(t="tracking", v=True)
    time.sleep(0.3)
    assert math.dist(r.vrc.pose[:3], before) < 0.02


def test_walking_during_a_wifi_gap_is_not_a_glitch(rig):
    r = rig().calibrated()
    before = list(r.vrc.pose[:3])
    r.sending = False
    time.sleep(0.8)
    r.phone[0] += 0.9                                           # walked on while Wi-Fi was out
    r.sending = True
    time.sleep(0.3)
    assert abs(math.dist(r.vrc.pose[:3], before) - 0.9) < 0.03
    r.phone[0] += 5                                             # but this is ARKit jumping
    time.sleep(0.3)
    assert abs(math.dist(r.vrc.pose[:3], before) - 0.9) < 0.03


# ---------- sharing VRChat with other OSC apps ----------
def test_oscquery_description():
    from vrc_phone_camera import osc_service
    web = osc_service.serve("Test", 9555)

    def get(path):
        with urllib.request.urlopen(f"http://127.0.0.1:{web.server_address[1]}{path}", timeout=2) as f:
            return json.loads(f.read())

    assert get("/?HOST_INFO")["OSC_PORT"] == 9555
    assert set(get("/")["CONTENTS"]) == {"usercamera", "avatar"}
    assert get("/usercamera")["FULL_PATH"] == "/usercamera"
    web.shutdown()


def test_taken_port_gets_its_own(rig, monkeypatch):
    from vrc_phone_camera import osc_service
    ports = []
    monkeypatch.setattr(osc_service, "announce", ports.append)
    r = rig(listen=False)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as other_app:
        other_app.bind(("127.0.0.1", 0))
        r.helper.args.listen_port = other_app.getsockname()[1]
        r.helper.start_osc_listener()
    time.sleep(0.2)
    assert ports and not r.helper.osc_listening                 # nothing heard yet
    r.vrc._out_addr = ("127.0.0.1", ports[0])                   # VRChat finds us
    r.vrc.open_camera()
    time.sleep(0.4)
    assert r.helper.osc_listening and r.helper.cam_pose is not None


def test_yaw_is_kept_when_brought_back(rig):
    r = rig(facing=120.0).calibrated()
    r.phone_yaw = 35.0
    time.sleep(0.3)
    r.vrc.walk(9, 9)
    r.say(t="recall")
    assert r.placed()
    assert abs((r.vrc.pose[4] - 155 + 180) % 360 - 180) < 1
    f = math.radians(155)
    ahead = (r.vrc.pose[0] - r.vrc.head[0]) * math.sin(f) + (r.vrc.pose[2] - r.vrc.head[2]) * math.cos(f)
    assert abs(ahead - 0.4) < 0.05


# ---------- is the camera open? ----------
def test_our_own_mode_echo_is_not_an_open_camera(rig):
    """VRChat repeats Mode back even with its camera closed."""
    r = rig()
    r.say(t="hello")                           # auto setup writes Mode 2
    time.sleep(0.4)
    r.say(t="ping")
    assert r.to_phone[-1]["vrchat"] is False and r.to_phone[-1]["osc"] is True
    r.vrc.open_camera(mode=1, report_pose=False)
    time.sleep(1.2)
    r.say(t="ping")
    assert r.to_phone[-1]["vrchat"] is True and r.vrc.mode == 2
    time.sleep(2)
    r.vrc.close_camera()
    time.sleep(0.3)
    r.say(t="ping")
    assert r.to_phone[-1]["vrchat"] is False


def test_camera_opened_before_the_app_is_noticed(rig):
    r = rig(listen=False)
    r.vrc.open_camera(mode=1, report_pose=False)
    time.sleep(0.3)
    r.helper.start_osc_listener()              # started too late to hear about it
    r.say(t="hello")
    time.sleep(0.5)
    r.say(t="ping")
    assert r.to_phone[-1]["vrchat"] is True and r.vrc.mode == 2
