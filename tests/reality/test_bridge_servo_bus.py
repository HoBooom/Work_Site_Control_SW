"""브리지가 서보 연결을 한 번 열고 쥐고 있는가(리셋은 처음과, 연결이 답하지 않을 때만). 실물 포트 없이 가짜 버스로 본다"""
import sys
import threading
import time
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "arm-bridge"))
pytest.importorskip("cv2", reason="arm_bridge는 OpenCV를 쓴다")
import arm_bridge as AB  # noqa: E402


class _Bus:
    made = []

    def __init__(self, ids=(1, 2, 3, 4, 5), **kw):
        self.ids, self.port, self.alive, self.closed = tuple(ids), "fake-tty", True, False
        _Bus.made.append(self)

    def open(self):
        return self

    def ping(self, sid):
        return self.alive and not self.closed

    def close(self):
        self.closed = True


def _bridge(monkeypatch):
    _Bus.made = []
    monkeypatch.setattr(AB.sts, "Bus", _Bus)
    monkeypatch.setattr(AB, "log", lambda *a: None)
    br = AB.Bridge.__new__(AB.Bridge)
    br.a = types.SimpleNamespace(video=None, fake_follow5=False)
    br._bus = None
    br._bus_lock = threading.Lock()
    br.servo_state = "none"
    br._t_health = 0.0
    br.status = lambda *a, **k: None
    resets = []
    br.reset_board = lambda: (resets.append(1), True)[1]
    return br, resets


def test_bus_is_opened_once_and_kept(monkeypatch):
    br, resets = _bridge(monkeypatch)
    b1 = br.servo_bus()
    b2 = br.servo_bus()
    b3 = br.servo_bus()
    assert b1 is b2 is b3 and len(_Bus.made) == 1 and len(resets) == 1 and not b1.closed


def test_dead_bus_is_released_and_reset_once(monkeypatch):
    br, resets = _bridge(monkeypatch)
    b1 = br.servo_bus()
    b1.alive = False                  # 보드가 빠졌다 등
    b2 = br.servo_bus()
    assert b2 is not b1 and b1.closed and len(resets) == 2 and len(_Bus.made) == 2


def test_release_hands_the_port_back_and_next_use_reopens(monkeypatch):
    br, resets = _bridge(monkeypatch)
    b1 = br.servo_bus()
    br.release_servo("follow5")        # 팀원 코드가 포트를 쓴다
    assert b1.closed and br._bus is None
    br.release_servo()                 # 두 번 놓아도 괜찮다
    b2 = br.servo_bus()
    assert b2 is not b1 and len(resets) == 2


def test_fake_modes_never_touch_the_port(monkeypatch):
    br, resets = _bridge(monkeypatch)
    br.a.video = "clip.mp4"
    assert isinstance(br.servo_bus(), AB.SC.FakeBus) and not resets and not _Bus.made


def test_warm_servo_connects_in_the_background_before_any_command(monkeypatch):
    br, resets = _bridge(monkeypatch)
    br.a.camera_only, br.a.warm_servo = False, True
    br.warm_servo()
    for _ in range(100):
        if br.servo_state == "ready":
            break
        time.sleep(0.01)
    assert br.servo_state == "ready" and len(resets) == 1
    assert br.servo_bus() is _Bus.made[0] and len(resets) == 1  # 누른 뒤에는 리셋 없이 바로


def test_health_check_reconnects_a_dead_bus_while_idle(monkeypatch):
    br, resets = _bridge(monkeypatch)
    br.a.camera_only, br.a.warm_servo = False, True
    b1 = br.servo_bus()
    br.servo_health()                  # 살아 있다: 아무것도 안 한다
    assert br._bus is b1 and len(resets) == 1
    b1.alive = False
    br._t_health = 0.0
    br.servo_health()                  # 답이 없다: 놓고 뒤에서 다시 잡는다
    for _ in range(100):
        if br.servo_state == "ready" and br._bus is not b1:
            break
        time.sleep(0.01)
    assert b1.closed and br._bus is not b1 and br.servo_state == "ready" and len(resets) == 2


def test_no_warm_flag_means_no_background_reset(monkeypatch):
    br, resets = _bridge(monkeypatch)
    br.a.camera_only, br.a.warm_servo = False, False
    br.warm_servo()
    br.servo_health()
    time.sleep(0.05)
    assert not resets and br._bus is None
