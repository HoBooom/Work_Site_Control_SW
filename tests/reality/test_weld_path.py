"""지도로 낸 이음선 경로(ADR 0030): 레이저 줄기 맞추기, 칼라 끝 찾기, 점마다 관절 풀기, 가짜 서보로 따라가기, 기록 재기"""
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
import eval_weld as EW  # noqa: E402
import recon as RC  # noqa: E402
import weld_path as WP  # noqa: E402

DATA = ROOT / "tests" / "reality" / "data" / "weld"  # 2026-12-10 실물 둘러보기(scan-…-160641-1)의 바라보기 한 장 + 지도 일부(git 제외)
BEAM = {"x_inf": np.array([-0.0211, 0.0579]), "b_mm": np.array([29.72, 5.56])}  # 실물에서 맞춘 줄기(22시점, 0.37px)


def beam_px(rig, A, q, beam):
    """줄기가 작업대(높이 0)에 맺는 점의 영상 자리"""
    T = A @ rig.pose(q)
    R, t = T[:3, :3], T[:3, 3]
    xi, b = beam["x_inf"], beam["b_mm"]
    o, d = t + R @ np.array([b[0], b[1], 0.0]), R @ np.array([xi[0], xi[1], 1.0])
    z = -o[2] / d[2]
    return rig.project(np.array([[xi[0] * z + b[0], xi[1] * z + b[1], z]]))[0]


def test_beam_from_scan_views_recovers_the_beam():
    rig, A = RC.real_rig(), np.eye(4)
    rng = np.random.default_rng(0)
    views = []
    for _ in range(24):
        q = {"shoulder_pan": rng.uniform(-60, 60), "shoulder_lift": rng.uniform(-95, -60), "elbow_flex": rng.uniform(20, 80),
             "wrist_flex": rng.uniform(70, 95), "wrist_roll": 2.55}
        views.append({"joints_deg": q, "laser_px": (beam_px(rig, A, q, BEAM) + rng.normal(0, 0.3, 2)).tolist(), "ring": "near"})
    views.append({"joints_deg": views[0]["joints_deg"], "laser_px": [10.0, 10.0], "ring": "home"})  # 시작 자세는 쓰지 않는다
    fit = WP.beam_from_views(rig, A, views)
    assert fit is not None and fit["views"] >= 20 and fit["res_px"] < 1.0
    assert np.allclose(fit["b_mm"], BEAM["b_mm"], atol=1.5) and np.allclose(fit["x_inf"], BEAM["x_inf"], atol=0.004)


def test_ray_cylinder_and_axis_helpers():
    pin = WP.Pin([0.0, 0.0, 20.0], [1.0, 0.0, 0.0], 18.0)
    X = EW.ray_cylinder(np.array([5.0, 0.0, 200.0]), np.array([0.0, 0.0, -1.0]), pin)
    assert np.allclose(X, [5.0, 0.0, 38.0]), "위에서 내려다본 빛줄기는 꼭대기에서 만난다"
    assert EW.ray_cylinder(np.array([5.0, 40.0, 200.0]), np.array([0.0, 0.0, -1.0]), pin) is None
    ss = np.arange(-10, 10.1, 0.5)
    flag = (ss > -4) & (ss < 6)
    flag[12] = False  # 한 칸 끊김은 잇는다
    run = WP._longest_run(flag, ss, 5.0, 35.0)
    assert run is not None and ss[run[0]] == -3.5 and ss[run[1]] == 5.5
    assert WP._longest_run(flag, ss, 15.0, 35.0) is None, "칼라 너비보다 짧으면 칼라가 아니다"
    edge = np.zeros(len(ss))
    edge[10] = 5.0
    assert WP._peak_near(edge, ss, 12, -3.0, 1.5) == 10


def test_laser_mask_covers_the_dot():
    img = np.full((60, 80, 3), 90, np.uint8)
    img[28:33, 38:43] = (255, 40, 40)
    m = WP.laser_mask(img, None, grow_px=4)
    assert m[30, 40] and m[30, 46] and not m[5, 5]
    assert WP.laser_mask(img * 0 + 90, [10, 10], grow_px=4)[10, 10], "알려 준 점 자리는 빨간 점이 안 보여도 가린다"


@pytest.mark.skipif(not (DATA / "scan.json").exists(), reason="실물 바라보기 한 장이 없다(tests/reality/data/weld, git 제외)")
def test_real_look_frame_finds_collar_and_plans():
    """2026-12-10 실물: 레이저 점이 핀 위에 있는데도 칼라(굵은 구간)를 찾고, 왼쪽 끝 둘레를 22mm 넘게 따라갈 관절 경로를 낸다"""
    from PIL import Image

    d = json.loads((DATA / "scan.json").read_text())
    rig, A = RC.Rig.from_json(d["rig"]), np.array(d["A"])
    beam = WP.beam_from_views(rig, A, d["views"])
    assert beam is not None and 29.0 < float(np.linalg.norm(beam["b_mm"])) < 32.0
    im = Image.open(DATA / "look.jpg")
    q = d["look"]["joints_deg"]
    pin, rep = WP.fit_pin(rig, A, d["target"], np.asarray(im.convert("L"), float), q,
                          mask=WP.laser_mask(np.asarray(im.convert("RGB")), d["look"]["laser_px"]))
    assert pin is not None and rep["collar_from"] == "outline", rep
    assert 18.0 <= pin.seams[1] - pin.seams[0] <= 27.0 and 15.0 < pin.r < 20.0
    R, t = WP._camera(rig, A, q)
    P, _ = pin.ring(pin.seams[0], pin.r, np.array([0.0]))
    u = WP._proj(rig, R, t, P)[0][0]
    assert 380 < u[0] < 425, f"칼라 왼쪽 끝은 영상에서 x≈405 둘레다({u})"
    r = WP.plan(rig, A, beam, pin, q, seam=0)
    assert r["status"] == "ok" and r["length_mm"] >= WP.MIN_LENGTH_MM
    J = np.asarray(r["joints"])
    assert np.abs(np.diff(J, axis=0)).max() <= WP.MAX_JUMP_DEG
    assert r["perp_mm"] <= WP.MAX_PERP_MM and r["clear_mm"] >= WP.MIN_CLEAR_MM and r["link_min_mm"] >= WP.MIN_LINK_MM
    assert all(abs(s - WP.STANDOFF_MM) <= 25 for s in r["standoff_mm"])
    lo, hi = WP.BOUNDS[:, 0], WP.BOUNDS[:, 1]
    assert ((J[:, :4] >= lo - 1e-6) & (J[:, :4] <= hi + 1e-6)).all()


def _scanner(bus, stop=lambda: None, steps=None):
    img = np.full((600, 960, 3), 120, np.uint8)
    sc = S.Scanner(bus, S.Calib(), lambda: img, lambda *a: None, (lambda ph, p, st: steps.append((ph, st))) if steps is not None else (lambda *a: None),
                   stop, log=lambda *a: None, trip_dir=None)
    sc.laser_line = None
    sc.stop_requested = stop
    return sc


LOOK = [-28.0, -74.7, 43.0, 92.1, 2.55]
PATH = [[-13.4 + 0.2 * k, -87.7 + 0.1 * k, 62.1 + 0.1 * k, 79.5 + 0.06 * k, 2.55] for k in range(8)]


def test_fake_trace_follows_every_point_and_returns():
    cal = S.Calib()
    bus = S.FakeBus(ticks=cal.to_ticks(LOOK))
    steps, rec = [], []
    sc = _scanner(bus, steps=steps)
    ok, why = sc.trace(PATH, LOOK, step_s=0.0, dwell_s=0.0, record=lambda k, n, qt, qr: rec.append((k, n, qr)))
    assert ok and why is None
    assert [k for k, _, _ in rec] == list(range(len(PATH))) and all(n == len(PATH) for _, n, _ in rec)
    assert all(max(abs(a - b) for a, b in zip(qr[:4], PATH[k][:4])) < 0.3 for k, _, qr in rec), "점마다 눈금 3 안에 선다"
    assert max(abs(a - b) for a, b in zip(sc.q_now(), LOOK)) < 0.3, "끝나면 바라보기 자세로 물러난다"
    names = [st for _, st in steps]
    assert names[0] == "approach" and "weld" in names and names[-1] == "retract"


def test_fake_trace_stop_holds_in_place():
    cal = S.Calib()
    bus = S.FakeBus(ticks=cal.to_ticks(LOOK))
    n = {"k": 0}

    def stop():
        n["k"] += 1
        return "정지 명령(pause)" if n["k"] > 6 else None

    sc = _scanner(bus, stop=stop)
    ok, why = sc.trace(PATH, LOOK, step_s=0.0, dwell_s=0.0)
    assert not ok and "정지" in why, "일시정지·긴급정지면 물러나지도 않고 그 자리에 선다"


def test_eval_edge_offset_on_a_synthetic_step():
    """레이저 점에서 칼라 쪽으로 30px 떨어진 밝기 계단 → 30px, px/mm로 나눈 mm"""
    rig = RC.real_rig()
    A = np.eye(4)
    q = dict(zip(WP.JOINTS, LOOK))
    R, t = WP._camera(rig, A, q)
    pin = WP.Pin([200.0, 0.0, 18.0], [1.0, 0.0, 0.0], 18.0)
    X = pin.ring(0.0, pin.r, np.array([0.0]))[0][0]
    a = WP._proj(rig, R, t, np.array([X, X + pin.u]))[0]
    d = (a[1] - a[0]) / np.linalg.norm(a[1] - a[0])
    H, W = rig.size[1], rig.size[0]
    yy, xx = np.mgrid[:H, :W]
    along = (xx - a[0][0]) * d[0] + (yy - a[0][1]) * d[1]
    gray = np.where(along > 30.0, 200.0, 60.0)
    e = EW.edge_offset(rig, R, t, pin, X, gray, a[0], toward=1.0)
    assert e is not None and abs(e["edge_px"] - 30.0) <= 1.5
    assert math.isclose(e["err_edge_mm"], e["edge_px"] / e["px_per_mm"], rel_tol=0.02)
