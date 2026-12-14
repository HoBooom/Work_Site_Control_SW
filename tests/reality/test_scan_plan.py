"""작업 전 둘러보기(ADR 0019): 동작 계획·눈금 변환·실행(가짜 서보)·시뮬 부딪힘 검사"""
import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "arm-bridge"))
sys.path.insert(0, str(ROOT / "reality"))
import arm_scan as S  # noqa: E402

# 실물 팔에서 쓰던 자세(서보 눈금): 팀원 관측·쉬는 자세, 2026-12-03 0점 맞춘 날 마지막 자세
STARTS = {"observe": [2121, 1664, 2379, 1919, 88], "rest": [2148, 1266, 2941, 1907, 92], "jog-last": [2152, 2083, 2367, 1962, 112]}


def test_plan_has_rings_and_returns_home():
    q0 = [0, -42, 40, 95, 2]
    steps = S.plan(q0, "sparse")
    views = [s for s in steps if s[2]]
    assert [s[0] for s in views].count("near") == 7 and [s[0] for s in views].count("far") == 7 and [s[0] for s in views].count("up") == 3
    assert views[0][0] == views[-1][0] == "home" and views[0][1] == views[-1][1] == q0
    assert len(S.plan(q0, "quick")) < len(steps)


def test_dense_plan_overlaps_and_stays_on_the_sparse_path():
    """촘촘한 둘러보기(기본): 세 줄 × 밑동 10°마다 = 57곳 + 시작·끝. 이웃 시점은 밑동 10°만 다르다(겹침).
    2026-12-08 실물: 30°마다 19곳은 겹침이 적어 다시점 모델이 시점끼리 잇지 못했다"""
    q0 = [0, -42, 40, 95, 2]
    views = [s for s in S.plan(q0) if s[2]]
    rings = [s[0] for s in views]
    assert len(views) == 59 and rings.count("near") == rings.count("mid") == rings.count("far") == 19 and "up" not in rings
    for a, b in zip(views[1:-1], views[2:-1]):
        if a[0] == b[0]:
            assert abs(a[1][0] - b[1][0]) == 10.0 and a[1][1:] == b[1][1:]
    # 지나는 자세는 예전 길의 범위 안: 밑동 ±90°, 손목 60~92°, 같은 자세(stance)
    for ring, q, view in S.plan(q0)[2:-2]:
        assert -90 <= q[0] <= 90 and 60 <= q[3] <= 92 and tuple(q[1:3]) == S.STANCE


def test_laser_off_scan_skips_laser_guard_and_marks_views():
    """레이저를 끄고 둘러본다: 레이저 근접 감시는 쉬고(부하만), 시점마다 laser=off, laser_px 없음"""
    close = _spot(800, 470)  # 켜져 있었다면 멈출 만큼 가깝다
    sc, sent = _scanner(S.FakeBus(ticks=STARTS["observe"]), lambda: close)
    sc.laser_state = lambda: "off"
    ok, why = sc.run("scan-t", "quick")
    assert ok, why
    assert all(b["laser"] == "off" and b["laser_px"] is None for b in sent)


def test_chase_plan_adds_a_high_ring_on_top_of_around():
    """chase = around 그대로 + 높은 줄 10곳(20°마다, far 줄이 끝난 +90°에서 되짚어 온다). 높은 줄의 카메라가 far 줄보다 높다"""
    q0 = [0.0, -100.0, 90.0, 60.0, 0.0]
    a, c = S.plan(q0, "around"), S.plan(q0, "chase")
    assert [x for x in c if x[0] != "high" and x[2]] == [x for x in a if x[2]]
    high = [q for r, q, v in c if r == "high" and v]
    assert len(high) == 10 and [q[0] for q in high] == [90.0 - 20.0 * k for k in range(10)]
    assert sum(1 for _, _, v in c if v) == 69
    sys.path.insert(0, str(ROOT / "reality"))
    from kinematics import Arm
    arm = Arm()
    z = lambda q: arm.camera_from_deg(dict(zip(S.JOINTS, q)))[2, 3]  # noqa: E731
    far = next(q for r, q, v in c if r == "far")
    assert z(high[0]) > z(far) + 0.06


def test_refind_plan_is_a_subset_of_around():
    """refind(대상이 사라졌을 때 다시 둘러보기, ADR 0031): around의 near·mid 줄에서 20°마다 20곳. 서는 자세는 모두 around에 있는 자세다"""
    q0 = [0.0, -100.0, 90.0, 60.0, 0.0]
    a, r = S.plan(q0, "around"), S.plan(q0, "refind")
    va = {(ring, tuple(q)) for ring, q, v in a if v}
    vr = [(ring, tuple(q)) for ring, q, v in r if v]
    assert len(vr) == 22 and all(x in va for x in vr)
    n = lambda ring: [q[0] for rr, q in vr if rr == ring]  # noqa: E731
    assert n("near") == [-90.0 + 20.0 * k for k in range(10)] and n("mid") == [90.0 - 20.0 * k for k in range(10)]
    assert not n("far") and r[0][0] == r[-1][0] == "home"


def test_outer_pan_limits_only_the_far_and_high_rings():
    """한쪽에 가까운 물체가 있으면 바깥·높은 줄만 그쪽을 뺀다: near·mid는 그대로, far 13곳(−90~+30), high 7곳(+30~−90)"""
    q0 = [0.0, -100.0, 90.0, 60.0, 0.0]
    c = S.plan(q0, "chase", (-90, 30))
    n = lambda r: [q[0] for rr, q, v in c if rr == r and v]  # noqa: E731
    assert len(n("near")) == 19 and len(n("mid")) == 19
    assert n("far") == [float(p) for p in range(-90, 31, 10)]
    assert n("high") == [30.0, 10.0, -10.0, -30.0, -50.0, -70.0, -90.0]
    assert S.plan(q0, "around", None) == S.plan(q0, "around")


def test_chunks_never_exceed_ten_degrees():
    a, b = [0, -42, 40, 95, 2], [-90, -79, 41, 92, 2]
    prev = a
    for q in S.chunks(a, b):
        assert max(abs(x - y) for x, y in zip(q, prev)) <= S.CHUNK_DEG + 1e-9
        prev = q
    assert prev == b


def test_calib_round_trip_and_clamp():
    cal = S.Calib()
    for t in STARTS.values():
        q = cal.to_deg(t)
        cal2 = S.Calib()
        cal2.allow(q)
        assert cal2.to_ticks(q) == t  # 시작 자세로는 정확히 돌아간다(범위 밖이어도)
    assert cal.to_ticks([200, 0, 0, 0, 0])[0] == cal.to_ticks([110, 0, 0, 0, 0])[0]  # 모델 범위로 자른다


def _scanner(bus, frames=None, stop=None):
    sent = []
    img = np.full((600, 960, 3), 120, np.uint8)
    sc = S.Scanner(bus, S.Calib(), lambda: img if frames is None else frames(), lambda body, f: sent.append(body),
                   lambda *a: None, lambda: stop() if stop else None, log=lambda *a: None, trip_dir=None)
    sc.laser_line = None  # 합성 영상의 점은 실물 레이저 선 위에 있지 않다
    return sc, sent


def _spot(x, y):
    """레이저 점(빨간 둘레 + 하얀 심)이 (x, y)에 있는 영상"""
    im = np.full((600, 960, 3), 120, np.uint8)
    im[y - 12:y + 12, x - 12:x + 12] = (40, 40, 255)
    im[y - 4:y + 4, x - 4:x + 4] = (250, 250, 255)
    return im


def test_fake_run_sends_every_view_and_ends_where_it_started():
    bus = S.FakeBus(ticks=STARTS["jog-last"])
    sc, sent = _scanner(bus)
    ok, why = sc.run("scan-t", "around")
    assert ok and why is None
    assert [b["seq"] for b in sent] == list(range(59)) and sent[-1]["last"] and sent[0]["ring"] == "home"
    assert all(b["laser"] == "always_on" for b in sent)  # 스위치가 없으면 켜진 채 찍었다고 적는다
    assert bus.positions() == STARTS["jog-last"]
    for b in sent:
        json.dumps(b)
        assert set(b["joints_deg"]) == set(S.JOINTS)


def test_laser_too_close_aborts_and_goes_back():
    bus = S.FakeBus(ticks=STARTS["observe"])
    n = {"k": 0}
    near = np.full((600, 960, 3), 120, np.uint8)
    near[556:580, 856:880] = (40, 40, 255)  # 가운데서 멀리 레이저 점(빨간 둘레 + 하얀 심) = 앞의 면이 가깝다
    near[564:572, 864:872] = (250, 250, 255)

    def frames():
        n["k"] += 1
        return near if n["k"] > 30 else np.full((600, 960, 3), 120, np.uint8)

    sc, sent = _scanner(bus, frames)
    ok, why = sc.run("scan-t", "around")
    assert not ok and "가깝다" in why
    assert bus.positions() == STARTS["observe"]


def test_stalled_camera_never_moves_the_arm():
    """카메라가 새 영상을 못 주면(None) 한 장도 내지 않고, 팔도 움직이지 않는다(2026-12-09 둘러보기 7번: 멈춘 영상 59장)"""
    bus = S.FakeBus(ticks=STARTS["observe"])
    goals = []
    goal0 = bus.goal
    bus.goal = lambda ticks: (goals.append(list(ticks)), goal0(ticks))[1]
    sc, sent = _scanner(bus, lambda: None)
    ok, why = sc.run("scan-t", "around")
    assert not ok and "카메라" in why
    assert sent == []
    # 받은 목표는 '시작 자세로 돌아가기' 하나뿐이다(관절 각 ↔ 틱 왕복의 반올림 몇 틱 안): 시작 자세를 떠나지 않는다
    assert all(max(abs(g - t) for g, t in zip(goal, STARTS["observe"])) <= 4 for goal in goals)
    assert bus.positions() == STARTS["observe"]


def test_camera_stalling_mid_scan_aborts_and_goes_back():
    """둘러보는 중에 영상이 멈추면 그 자리에서 그만두고 시작 자세로 되짚어 돌아온다(보지 않고 계속 가지 않는다)"""
    bus = S.FakeBus(ticks=STARTS["observe"])
    n = {"k": 0}

    def frames():
        n["k"] += 1
        return None if n["k"] > 30 else np.full((600, 960, 3), 120, np.uint8)

    sc, sent = _scanner(bus, frames)
    ok, why = sc.run("scan-t", "around")
    assert not ok and "카메라" in why
    assert 0 < len(sent) < 59
    assert bus.positions() == STARTS["observe"]


def test_near_guard_follows_home_spot_and_needs_repeats():
    """실물 첫 둘러보기(2026-12-08): 쉬는 자세에서 이미 299px, 가는 길에 320px 한 장으로 멈췄다.
    문턱은 시작 자세 + 30px이고, 두 장 연달아 넘어야 멈춘다"""
    home, once, close = _spot(749, 431), _spot(770, 440), _spot(800, 470)  # 가운데서 299px, 320px(문턱 329 안), 360px
    seq = {"k": 0}

    def frames_once():  # 시작 자세 + 문턱을 한 장만 넘는다(반사)
        seq["k"] += 1
        return close if seq["k"] == 20 else (once if seq["k"] % 7 == 0 else home)

    sc, sent = _scanner(S.FakeBus(ticks=STARTS["observe"]), frames_once)
    ok, why = sc.run("scan-t", "around")
    assert ok, why
    assert 325 < sc.near_limit < 335

    seq["k"] = 0

    def frames_close():  # 스무 장째부터 계속 가깝다
        seq["k"] += 1
        return close if seq["k"] >= 20 else home

    sc, sent = _scanner(S.FakeBus(ticks=STARTS["observe"]), frames_close)
    ok, why = sc.run("scan-t", "around")
    assert not ok and "2번 연달아" in why


def test_laser_line_rejects_brass_glint():
    """2026-12-08 실물: 둘러보기를 멈춘 것은 놋쇠 핀 끝의 반사(866,224)였다. 레이저 선(실물 두 점)에서 235px 떨어져 버린다"""
    line = S.load_laser_line()
    assert line is not None
    glint, real = _spot(866, 224), _spot(558, 354)
    assert S.find_laser(glint, line=line) is None
    assert S.find_laser(glint) is not None  # 선 없이는 잡혔다
    x, y = S.find_laser(real, line=line)
    assert abs(x - 558) < 3 and abs(y - 354) < 3


def test_laser_line_rejects_lamp_beyond_far_end():
    """2026-12-11 실물: 위를 보는 둘러보기를 멈춘 것은 천장 조명 테두리였다. 레이저 선 위지만 '무한히 먼 자리'를 지나 440~530px.
    실물 레이저 점(시작 자세 752,398 · 가운데 줄 526,347)은 그대로 잡는다"""
    line = S.load_laser_line()
    assert line is not None and len(line) == 4
    for x, y in ((58, 172), (132, 140), (136, 218), (82, 136)):  # 멈춘 영상들의 잡힌 자리
        assert S.find_laser(_spot(x, y), line=line) is None
    for x, y in ((752, 398), (526, 347), (557, 353)):
        got = S.find_laser(_spot(x, y), line=line)
        assert got is not None and abs(got[0] - x) < 3 and abs(got[1] - y) < 3


def test_look_route_direct_for_small_moves_at_same_stance():
    """모서리를 여러 각도로: 위팔·아래팔이 같고 밑동·손목만 조금 다르면 내려갔다 오지 않고 바로 간다. 그 밖은 서기 → 밑동 → 자세 그대로"""
    a = [15.0, -50.4, -13.5, 36.4, -5.5]
    assert S.look_route(a, [21.0, -50.4, -13.5, 30.4, -5.5]) == [[21.0, -50.4, -13.5, 30.4, -5.5]]
    assert len(S.look_route(a, [-37.0, -50.4, -13.5, 36.4, -5.5])) == 3  # 밑동 52°: 예전 길
    assert len(S.look_route([-1.3, -113.6, 90.1, 90.8, -5.5], a)) == 3


def _red(im, x, y, s=5):
    im[y - s:y + s, x - s:x + s] = (30, 30, 230)
    return im


def test_red_laser_on_beam_line_nearest_expected():
    """위를 볼 때: 번져 빨간 덩어리가 둘이면 레이저 선 위이고 겨눈 자리에 가까운 것. 선 밖(빨간 반사)·멀리 있는 것은 버린다"""
    line = S.load_laser_line()
    im = np.full((600, 960, 3), 90, np.uint8)
    _red(im, 578, 357)          # 진짜(선에서 4px)
    _red(im, 640, 382, 9)       # 번짐(선 위지만 겨눈 자리에서 65px)
    _red(im, 300, 100, 12)      # 선에서 먼 빨간 것
    x, y = S.find_laser_red(im, line, expect=(580, 355))
    assert abs(x - 578) < 2 and abs(y - 357) < 2
    assert S.find_laser_red(im, line, expect=(800, 440)) is None  # 겨눈 자리 둘레에 없으면 없다(천장으로 나감)
    im2 = np.full((600, 960, 3), 90, np.uint8)
    _red(im2, 300, 100, 12)
    assert S.find_laser_red(im2, line) is None


def test_red_laser_split_on_crease_is_one_dot():
    """이음새에 걸쳐 두 면으로 갈라진 점: 두 반쪽의 가운데(꺾인 곳)를 낸다"""
    line = S.load_laser_line()
    im = np.full((600, 960, 3), 90, np.uint8)
    _red(im, 571, 359, 4)
    _red(im, 587, 355, 4)
    x, y = S.find_laser_red(im, line, expect=(575, 358))
    assert abs(x - 579) < 2 and abs(y - 357) < 2


def test_roll_near_tick_wrap_never_turns_around():
    """손목 돌림이 눈금 경계 너머(351°로 읽힘)에 있을 때 −5.5°를 시켜도 한 바퀴 돌지 않는다(2026-12-11 줄 꼬임)"""
    cal = S.Calib()
    q0 = [-10.9, -114.2, 90.4, 90.4, 351.1]
    cal.allow(q0)
    now = cal.to_ticks(q0)[4]
    goal = cal.to_ticks([-37.3, -50.6, -12.6, 36.9, -5.5])[4]
    assert abs(goal - now) * 360.0 / cal.tpr < 10.0
    assert goal == now  # 돌림은 지금 자리를 쥔다
    cal2 = S.Calib()
    cal2.allow([0, -50, -12, 37, 358.8])
    assert cal2.to_ticks([0, -50, -12, 37, -5.5])[4] == cal2.to_ticks([0, -50, -12, 37, 358.8])[4]


def test_trace_refuses_far_first_point():
    """이음선 따라가기는 첫 점까지 10°씩 바로 간다. 지금 자세에서 25° 넘게 먼 첫 점(쉬는 자세 → 위 모서리)은 움직이지 않고 거절"""
    bus = S.FakeBus(ticks=STARTS["rest"])
    sc, _ = _scanner(bus)
    q0 = sc.q_now()
    far = [q0[0] - 30.0, -50.6, -12.6, 36.5, q0[4]]
    ok, why = sc.trace([far, far], q0)
    assert not ok and "먼저 바라보기" in why
    assert max(abs(a - b) for a, b in zip(sc.q_now(), q0)) < 0.5
    near = [q0[0] + 5.0, q0[1] + 3.0, q0[2], q0[3], q0[4]]
    ok, why = sc.trace([near, [near[0] + 1.0] + near[1:]], q0)
    assert ok, why


def test_goto_returns_to_rest_beyond_model_range():
    """2026-12-11 실물: 모서리 바라보기 뒤 쉬는 자세로 돌아올 때 위팔이 모델 범위 끝에 잘렸다. 둘러보기 시작 자세(rest)면 끝까지 간다.
    rest가 아닌 범위 밖 목표는 여전히 잘린다"""
    for rest_given, want_cut in ((True, False), (False, True)):
        bus = S.FakeBus(ticks=STARTS["rest"])
        sc, _ = _scanner(bus)
        rest = sc.q_now()
        lo = sc.cal.range[1][0]
        assert rest[1] < lo  # 쉬는 자세는 범위 밖
        up = [rest[0], -60.0, 20.0, 40.0, rest[4]]
        sc.goto(up, "up")
        sc.cal = S.Calib()  # 새 브리지 동작처럼 범위를 처음으로
        ok, _why = sc.goto(rest, "home", rest=rest if rest_given else None)
        got = sc.q_now()
        assert ok
        assert (abs(got[1] - rest[1]) > 3.0) == want_cut, (rest_given, got[1], rest[1])


def test_plan_is_collision_free_in_sim():
    """시뮬 팔(같은 모델)에서 10°씩 지나는 모든 자세: 작업대·자기 몸에 닿지 않는다(쉬는 자세는 원래 받침에 닿아 있어 빼고 본다)"""
    pytest.importorskip("mujoco")
    sys.path.insert(0, str(ROOT / "sim"))
    from demo_scene import DemoScene
    ds = DemoScene("scene_pin")
    cal = S.Calib()
    for name, t, preset in [(n, t, p) for n, t in STARTS.items() for p in (("around",), ("chase",), ("chase", (-90, 30)), ("refind",))]:
        q0 = cal.to_deg(t)
        ds.set_pose(np.radians(q0))
        touching0 = ds.s.in_collision()
        cur, hits, minz = q0, 0, 9.0
        for ring, q, _view in S.plan(q0, *preset):
            for qq in S.chunks(cur, q):
                ds.set_pose(np.radians(qq))
                d = max(abs(a - b) for a, b in zip(qq, q0))
                if not (touching0 and d < 10.5):  # 쉬는 자세 바로 옆(첫 걸음)은 받침에 닿은 채다
                    hits += ds.s.in_collision()
                minz = min(minz, ds.cam_pose()[0][2])
            cur = q
        assert hits == 0, name
        if name != "rest":
            assert minz > 0.08, (name, minz)


def test_numpy_kinematics_matches_mujoco():
    pytest.importorskip("mujoco")
    sys.path.insert(0, str(ROOT / "sim"))
    from demo_scene import DemoScene
    from kinematics import Arm
    ds, arm = DemoScene("scene_pin"), Arm()
    rng = np.random.default_rng(1)
    for _ in range(10):
        q = rng.uniform(-1.4, 1.4, 5)
        ds.set_pose(q)
        with ds.truth():
            eye, R = ds.cam_pose()
        T = arm.camera_gl(q)
        assert np.allclose(T[:3, 3], eye, atol=1e-9) and np.allclose(T[:3, :3], R, atol=1e-9)
    assert math.isclose(arm.fovy_deg, 60.0)


def test_laser_finder_on_real_frame_skips_red_reflection():
    """실물 영상: 레이저(하얀 심 + 빨간 둘레, 618,364 근처)를 찾고, 원기둥 위 붉은 반사(536,525)는 빼야 한다"""
    from PIL import Image
    rgb = np.array(Image.open(ROOT / "tests" / "reality" / "data" / "arm-frame.jpg").convert("RGB"))
    spot = S.find_laser(rgb[..., ::-1].copy())
    assert spot is not None and abs(spot[0] - 618) < 8 and abs(spot[1] - 364) < 8


# ── 서지 않고 지나며 찍기(ADR 0032) ──
class _Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class _MovingBus(S.FakeBus):
    """가짜 시계에 맞춰 목표로 일정한 빠르기로 가는 버스(지나며 찍기 검사용)"""
    instant = False

    def __init__(self, clock, ticks):
        super().__init__(ticks=ticks)
        self.clock, self.pos, self.goal_t, self.t_last, self.speed = clock, [float(v) for v in ticks], [float(v) for v in ticks], 0.0, 300.0

    def _step(self):
        dt, self.t_last = self.clock.t - self.t_last, self.clock.t
        for i, g in enumerate(self.goal_t):
            d = g - self.pos[i]
            self.pos[i] += math.copysign(min(abs(d), self.speed * dt), d)

    def positions(self):
        self._step()
        return [int(round(v)) for v in self.pos]

    def moving(self):
        self._step()
        return any(abs(g - p) > 0.5 for g, p in zip(self.goal_t, self.pos))

    def set_speed(self, speed=300, accel=20):
        self._step()
        self.speed = float(speed)

    def goal(self, ticks):
        self._step()
        self.goals.append([int(v) for v in ticks])
        self.goal_t = [float(v) for v in ticks]


def _sweep_scanner(camera_dies_at=None):
    clock = _Clock()
    bus = _MovingBus(clock, STARTS["observe"])
    sent, img = [], np.full((600, 960, 3), 120, np.uint8)

    def grab():  # 카메라 30장/초: 다음 영상이 올 때까지 기다린다
        clock.t += 1.0 / 30.0
        return None if camera_dies_at is not None and clock.t > camera_dies_at else img

    sc = S.Scanner(bus, S.Calib(), grab, lambda body, f: sent.append(body), lambda *a: None, lambda: None, log=lambda *a: None,
                   trip_dir=None, clock=clock)
    sc.laser_line = None
    sc._wait_real = sc._wait

    def wait(target, timeout=5.0):  # 서서 가는 구간: 가짜 시계를 돌려 닿게 한다
        for _ in range(400):
            if not bus.moving():
                break
            clock.t += 0.02
        return bus.positions()

    sc._wait = wait
    return sc, sent, bus, clock


def test_runs_finds_the_rings_and_estimates_time():
    q0 = [0, -42, 40, 95, 2]
    st = S.plan(q0, "around")
    rn = S.runs(st)
    assert [(st[k][0], j - k + 1) for k, j in rn.items()] == [("near", 19), ("mid", 19), ("far", 19)]
    assert [(S.plan(q0, "refind")[k][0], j - k + 1) for k, j in S.runs(S.plan(q0, "refind")).items()] == [("near", 10), ("mid", 10)]
    assert S.runs(S.plan(q0, "quick")) == {2: 4} and S.runs([("home", q0, True)]) == {}
    # 실물 59곳은 139초였다(2026-12-10). 어림이 그 둘레이고, 지나며 찍으면 절반 아래
    stop, sweep = S.estimate_s(st), S.estimate_s(st, "sweep")
    assert 125 < stop < 150 and sweep < 0.55 * stop
    T, at = S.sweep_profile(180.0, 15.0)
    assert math.isclose(at(T)[0], 180.0) and math.isclose(at(T / 2)[1], 15.0) and math.isclose(at(S.crossing_time(at, T, 90.0))[0], 90.0, abs_tol=0.01)


def test_sweep_shoots_while_moving_and_reports_rate():
    """한 줄을 서지 않고 지난다: 처음·끝은 서서, 사이는 움직이는 중에. 사이 시점은 밑동이 그 각을 막 지난 영상이고 빠르기가 실린다.
    줄마다 도는 방향이 반대다(지도가 영상 ↔ 관절 각 시각 차이를 풀 수 있는 까닭)"""
    sc, sent, bus, clock = _sweep_scanner()
    ok, why = sc.run("scan-t", "refind", motion="sweep", sweep_deg_s=15)
    assert ok, why
    assert [b["seq"] for b in sent] == list(range(22)) and sent[-1]["last"] and sc.missed == 0
    for ring, sign in (("near", 1.0), ("mid", -1.0)):   # near는 −90 → +90, mid는 +90 → −90
        vs = [b for b in sent if b["ring"] == ring]
        assert len(vs) == 10 and "motion" not in vs[0] and "motion" not in vs[-1]
        for b, pan in zip(vs[1:-1], (S.PANS_HIGH if ring == "mid" else tuple(reversed(S.PANS_HIGH)))[1:-1]):
            assert b["motion"] == "sweep"
            r = b["joint_rate_deg_s"]["shoulder_pan"]
            assert math.isclose(r, sign * 15.0, abs_tol=1.5) and abs(b["joints_deg"]["shoulder_pan"] - pan) < 0.9
            assert (b["joints_deg"]["shoulder_pan"] - pan) * sign >= -S.SWEEP_EARLY_DEG - 0.1   # 그 각을 지난 뒤의 첫 영상
            assert all(abs(v) < 0.5 for k, v in b["joint_rate_deg_s"].items() if k != "shoulder_pan")
    assert bus.speed == 300.0                                 # 줄이 끝나면 둘러보기 속도로 되돌린다
    assert bus.positions() == list(STARTS["observe"])          # 시작 자세로 돌아왔다


def test_sweep_with_an_instant_bus_falls_back_to_stopping():
    sc, sent = _scanner(S.FakeBus(ticks=STARTS["observe"]))
    ok, why = sc.run("scan-t", "refind", motion="sweep")
    assert ok and len(sent) == 22 and all("motion" not in b for b in sent)


def test_sweep_holds_and_goes_back_when_the_camera_stalls():
    """지나는 중에 영상이 끊기면 그 자리에 서고(보지 않고 움직이지 않는다) 그만둔 뒤 되짚어 돌아온다"""
    sc, sent, bus, clock = _sweep_scanner(camera_dies_at=9.0)
    held = []
    bus.hold = lambda: (bus._step(), held.append(list(bus.pos)), setattr(bus, "goal_t", list(bus.pos)))
    sc.home_near_limit = lambda: (S.NEAR_R_PX, None)
    ok, why = sc.run("scan-t", "refind", motion="sweep")
    assert not ok and "카메라" in why and held
    assert 2 <= len(sent) < 22 and bus.positions() == list(STARTS["observe"])


def test_sweep_never_commands_far_ahead_and_falls_back_to_late_frames():
    """지나는 동안 목표는 지금 자리에서 SWEEP_AHEAD_DEG 앞까지만: 영상·감시가 끊겨도 팔이 그 안에서 선다(실물 카메라 읽기는 2초까지 막힌다).
    영상이 늘 와 있어 '기다려 받은' 것이 없어도 시점을 놓치지 않고 와 있던 영상을 쓴다"""
    sc, sent, bus, clock = _sweep_scanner()
    cal, ahead = S.Calib(), []
    goal0 = bus.goal

    def goal(ticks):
        ahead.append(abs(cal.to_deg(ticks)[0] - cal.to_deg(bus.positions())[0]))
        goal0(ticks)

    bus.goal = goal
    bus.set_speed(171)  # 지나는 줄의 빠르기에서만 잰다(서서 옮겨 갈 때는 10°씩이다)
    q0 = cal.to_deg(bus.positions())
    qs = [[q0[0] + 10.0 * i] + q0[1:] for i in range(10)]
    went, missed = sc.sweep("scan-t", 0, 10, "near", qs, 15.0)
    assert missed == 0 and len(sent) == 10 and max(ahead) <= S.SWEEP_AHEAD_DEG + 0.2 and len(ahead) > 10

    # 영상이 늘 와 있다(읽기가 기다리지 않는다): 시계는 서보 읽기에서만 간다
    sc, sent, bus, clock = _sweep_scanner()
    img = np.full((600, 960, 3), 120, np.uint8)
    sc.grab = lambda: img
    q_now = sc.q_now
    sc.q_now = lambda: (setattr(clock, "t", clock.t + 0.04), q_now())[1]
    q0 = cal.to_deg(bus.positions())
    qs = [[q0[0] + 10.0 * i] + q0[1:] for i in range(10)]
    went, missed = sc.sweep("scan-t", 0, 10, "near", qs, 15.0)
    assert missed == 0 and len(sent) == 10 and sc.late == 8
    for b, q in zip(sent[1:-1], qs[1:-1]):
        assert 0.9 <= b["joints_deg"]["shoulder_pan"] - q[0] < 2.5   # 찍을 각을 1°쯤 지나서 쓴다


def test_frame_top_adds_one_row_that_sees_just_over_the_frame_top():
    """frame_top(2026-12-12): around 세 줄 + 프레임 상단 줄 19곳. top 줄은 far 줄과 반대 방향이라 지나며 찍기 줄로 잡힌다"""
    q0 = [-12.3, -111.36, 21.53, 110.74, -7.03]
    steps = S.plan(q0, "frame_top")
    shots = [r for r, _, s in steps if s]
    assert len(shots) == 78 and shots.count("top") == 19 and shots.count("far") == 19
    top = [q for r, q, s in steps if r == "top"]
    assert all(q[1:4] == [S.STANCE_TOP[0], S.STANCE_TOP[1], S.WRIST["top"]] for q in top)
    assert top[0][0] == 90.0 and top[-1][0] == -90.0, "far는 −90→+90, top은 +90→−90"
    assert steps[-1][1] == q0 and steps[0][1] == q0
    assert len(S.runs(steps)) == 4


def test_no_laser_state_skips_the_laser_proximity_guard(monkeypatch):
    """막대 끝단(레이저 없음, ADR 0034): 상태 none이면 빨간 물건이 화면 구석에 있어도 근접 감시로 멈추지 않는다. 부하 감시는 남는다"""
    import numpy as np
    import pytest

    import laser as LZ

    sw = LZ.make("absent")
    assert sw.state == "none" and sw.set(True) == "none" and sw.set(False) == "none"

    class Bus:
        def __init__(self, load=0.0):
            self.load, self.held = load, False

        def loads(self):
            return [self.load] * 5

        def hold(self):
            self.held = True

    red = np.zeros((600, 960, 3), np.uint8)
    red[500:530, 915:945] = (40, 40, 255)  # 화면 오른쪽 아래의 빨간 덩어리(BGR)
    sc = S.Scanner.__new__(S.Scanner)
    sc.bus, sc.grab, sc.laser_line, sc.near_limit, sc.near_hits = Bus(), (lambda: red), None, 290.0, 0
    sc.save_trip = lambda *a, **k: None
    watch = sc._guard
    monkeypatch.setattr(S, "find_laser", lambda frame, line=None: (930.0, 515.0))  # 빨간 덩어리를 레이저 점으로 본다(가운데서 499px)
    sc.laser_state = lambda: "always_on"
    with pytest.raises(S.Abort):  # 예전처럼 켜져 있다고 두면 두 번 만에 멈춘다
        for _ in range(4):
            watch(look=True, frame=red)
    sc.near_hits = 0
    sc.laser_state = lambda: "none"
    for _ in range(4):
        watch(look=True, frame=red)
    assert sc.near_hits == 0
    sc.bus = Bus(load=90.0)
    with pytest.raises(S.Abort):
        watch(look=True, frame=red)
