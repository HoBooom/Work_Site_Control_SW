"""둘러보기 뒤 대상(연결핀)을 바라보는 자세(ADR 0029): 자세 풀기, 가는 길, 가짜 서보로 가기, 시뮬 부딪힘"""
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "arm-bridge"))
sys.path.insert(0, str(ROOT / "reality"))
import arm_scan as S  # noqa: E402
import look_pose as LP  # noqa: E402
import recon as RC  # noqa: E402

HOME = {"shoulder_pan": -2.46, "shoulder_lift": -113.2, "elbow_flex": 90.09, "wrist_flex": 91.05, "wrist_roll": 2.55}  # 2026-12-10 실물 시작 자세
A = np.eye(4)  # 실물 지도의 밑동 → 작업대 변환은 거의 단위(기울기 0.3°, 높이 2.8mm)


@pytest.fixture(scope="module")
def rig():
    return RC.real_rig()


def test_pin_from_real_map_is_centred(rig):
    """2026-12-10 실물 둘러보기의 연결핀(윤곽 가운데 223.6·22.7mm, 높이 41mm): 시작 자세에서는 화면 밖(아래), 바라보기 자세에서는 가운데"""
    aim = np.array([223.6, 22.7, 20.5])
    assert LP.measure(rig, A, aim, HOME)["px"][1] > 600, "시작 자세에서는 핀이 화면 아래 밖이다"
    r = LP.solve(rig, A, aim, HOME)
    assert r is not None and r["center_err_px"] <= LP.MAX_CENTER_PX
    assert 110 <= r["distance_mm"] <= 240 and r["down_deg"] > 30
    assert r["joints_deg"]["wrist_roll"] == HOME["wrist_roll"], "손목 돌림은 그대로(영상이 돌지 않게)"
    q = [r["joints_deg"][n] for n in S.JOINTS[:4]]
    assert all(lo - 1e-6 <= v <= hi + 1e-6 for v, (lo, hi) in zip(q, LP.BOUNDS)), "둘러보기가 다닌 범위 안"
    m = LP.measure(rig, A, aim, r["joints_deg"])
    assert m["cam"][2] >= LP.MIN_CAM_MM and m["link_min"] >= LP.MIN_LINK_MM


@pytest.mark.parametrize("xy", [(300, 0), (350, 150), (250, -250), (100, 300)])
def test_targets_around_the_desk(rig, xy):
    r = LP.solve(rig, A, np.r_[xy, 20.0], HOME)
    assert r is not None and r["center_err_px"] <= LP.MAX_CENTER_PX


def test_target_at_the_base_is_unreachable(rig):
    assert LP.solve(rig, A, np.array([60.0, 0.0, 20.0]), HOME) is None, "밑동 바로 앞은 둘러보기 범위의 자세로 바라볼 수 없다"


def test_route_stands_like_the_scan_then_turns():
    home = [HOME[n] for n in S.JOINTS]
    goal = [-18.6, -72.3, 41.0, 92.0, 2.55]
    r = S.look_route(home, goal)
    assert r[0] == [home[0], S.STANCE[0], S.STANCE[1], S.WRIST["near"], home[4]], "먼저 둘러보기 첫 걸음과 같이 선다"
    assert r[1][0] == goal[0] and r[1][1:4] == r[0][1:4], "선 채로 밑동만 돌린다"
    assert r[-1] == goal
    assert S.look_route(goal, goal) == []


def test_fake_goto_reaches_the_pose_and_keeps_it():
    bus = S.FakeBus(ticks=(2133, 1278, 2935, 1908, 112))  # 쉬는 자세 근처(시작 자세)
    img = np.full((600, 960, 3), 120, np.uint8)
    steps = []
    sc = S.Scanner(bus, S.Calib(), lambda: img, lambda *a: None, lambda ph, p, st: steps.append((ph, st)), lambda: None,
                   log=lambda *a: None, trip_dir=None)
    sc.laser_line = None
    goal = [-18.6, -72.3, 41.0, 92.0, 3.0]
    ok, why = sc.goto(goal)
    assert ok and why is None
    q = sc.q_now()
    assert max(abs(a - b) for a, b in zip(q[:4], goal[:4])) < 0.2
    if S.HOLD_ROLL:  # 손목 돌림은 지금 자리를 쥔다(돌림 0점이 눈금 이음매 옆이라 시키면 한 바퀴 돌 수 있다, 2026-12-11)
        assert abs(q[4] - S.Calib().to_deg([2133, 1278, 2935, 1908, 112])[4]) < 0.2
    assert steps and all(ph == "scanning" and st == "look" for ph, st in steps)


def test_fake_goto_stop_goes_back():
    t0 = (2133, 1278, 2935, 1908, 112)
    bus = S.FakeBus(ticks=t0)
    n = {"k": 0}

    def stop():
        n["k"] += 1
        return "정지 명령(estop)" if n["k"] > 3 else None

    img = np.full((600, 960, 3), 120, np.uint8)
    sc = S.Scanner(bus, S.Calib(), lambda: img, lambda *a: None, lambda *a: None, stop, log=lambda *a: None, trip_dir=None)
    sc.laser_line = None
    sc.stop_requested = stop
    ok, why = sc.goto([-60.0, -60.0, 20.0, 80.0, 3.0])
    assert not ok and "정지" in why, "정지 명령이면 그 자리에 선다(둘러보기와 같다)"


def test_route_is_collision_free_in_sim():
    """시뮬 팔(같은 모델): 시작 자세들에서 범위 모서리의 바라보기 자세로 10°씩 가는 모든 자세가 작업대·자기 몸에 닿지 않는다"""
    pytest.importorskip("mujoco")
    sys.path.insert(0, str(ROOT / "sim"))
    from demo_scene import DemoScene
    ds = DemoScene("scene_pin")
    cal = S.Calib()
    starts = {"rest": [2148, 1266, 2941, 1907, 92], "observe": [2121, 1664, 2379, 1919, 88]}
    (p0, p1), (l0, l1), (e0, e1), (w0, w1) = LP.BOUNDS
    goals = [[p, l, e, w] for p in (p0, 0.0, p1) for l in (l0, l1) for e in (e0, e1) for w in (w0, w1)]
    for name, t in starts.items():
        q0 = cal.to_deg(t)
        ds.set_pose(np.radians(q0))
        touching0 = ds.s.in_collision()
        for g in goals:
            goal = g + [q0[4]]
            cur, hits = q0, 0
            for q in S.look_route(q0, goal):
                for qq in S.chunks(cur, q):
                    ds.set_pose(np.radians(qq))
                    if not (touching0 and max(abs(a - b) for a, b in zip(qq, q0)) < 10.5):
                        hits += ds.s.in_collision()
                cur = q
            assert hits == 0, (name, goal)
