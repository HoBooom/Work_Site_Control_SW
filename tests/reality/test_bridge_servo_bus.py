"""브리지가 서보 연결을 한 번 열고 쥐고 있는가(리셋은 처음과, 연결이 답하지 않을 때만). 실물 포트 없이 가짜 버스로 본다"""
import sys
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
