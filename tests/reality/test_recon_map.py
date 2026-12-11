"""둘러보기 지도 2판의 뒷부분(ADR 0020): 채우기 맞추기·작업대에 붙이기·투표·물체 합치기, 그리고 가상 팔 Mock으로 끝까지.
모델(RoMa·MoGe-2·Grounding DINO·SAM)은 Spark에만 있다. 여기는 그 자리에 가상 팔의 렌더러 깊이를 쓴다"""
import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "reality"))

import recon_map as RM  # noqa: E402


def test_align_depth_fills_a_hole_the_sparse_points_do_not_cover():
    """한 장 깊이가 길이 1.6배·화면 따라 기울어 틀렸어도, 둘레의 드문 깊이에 맞추면 가운데 빈 곳도 맞는다"""
    rng = np.random.default_rng(0)
    H, W = 240, 320
    vs, us = np.mgrid[0:H, 0:W]
    true = 300.0 + 0.3 * us + 0.2 * vs                      # mm
    D = true / 1600.0 * (1.0 + 0.1 * (us / W - 0.5))         # 모델: 단위도 다르고 좌우로 10% 기울었다
    px = np.stack([rng.uniform(0, W, 4000), rng.uniform(0, H, 4000)], 1)
    hole = (np.abs(px[:, 0] - 160) < 60) & (np.abs(px[:, 1] - 120) < 45)
    px = px[~hole]
    z = true[px[:, 1].astype(int), px[:, 0].astype(int)] * (1 + rng.normal(0, 0.003, len(px)))
    Z, sup, rep = RM.align_depth(D, px, z)
    err = np.abs(Z - true) / true
    assert np.median(err[75:165, 100:220]) < 0.01, rep       # 가린 곳
    assert sup[120, 160] < sup[120, 40]                       # 받침은 점이 있는 곳이 크다
    assert RM.align_depth(D, px[:10], z[:10]) is None         # 점이 모자라면 맞추지 않는다


def test_flat_pixels_snap_to_table_but_not_where_points_say_raised():
    H, W = 120, 160
    h = np.full((H, W), 6.0)                 # 모델이 작업대를 6mm 뜨게 냈다
    dot = np.full((H, W), 0.995)             # 법선은 작업대와 나란하다
    h[:, 120:] = 40.0                        # 오른쪽은 솟은 물체
    dot[:40, :40] = 0.7                      # 왼쪽 위는 기운 면
    spx = np.array([[60.0 + k % 5, 100.0 + k // 5] for k in range(20)])  # 한 칸에 삼각측량 점 20개: 9mm 솟았다(낮은 물체)
    snap = RM.flat_on_table(h, dot, spx, np.full(20, 9.0))
    assert snap[60, 100] and not snap[60, 130] and not snap[10, 10]
    assert not snap[100, 60]                 # 점이 솟았다고 한 칸은 붙이지 않는다


def test_assemble_drops_single_view_fill_and_flattens_a_noisy_slab():
    rng = np.random.default_rng(1)
    xy = rng.uniform(-100, 100, (20000, 2))
    tri = np.c_[rng.uniform(-100, 100, (3000, 2)), rng.normal(0, 0.5, 3000)]
    fills = [(np.c_[xy, rng.normal(0, 1.0, len(xy)) + dz], np.full((len(xy), 3), 200, np.uint8)) for dz in (-2.0, 0.0, 2.0)]  # 시점마다 2mm씩 어긋난 작업대
    ghost = (np.c_[rng.uniform(40, 60, (500, 2)), rng.uniform(60, 80, 500)], np.full((500, 3), 255, np.uint8))  # 한 시점만 본 뜬 점
    P, C, st = RM.assemble(tri, np.full((3000, 3), 100, np.uint8), fills + [ghost], radius=200)
    assert not (P[:, 2] > 40).any()                           # 뜬 점은 사라졌다
    cols = np.unique(np.floor(P[:, :2] / 4.0), axis=0)
    assert len(P) < 1.15 * len(cols)                          # 작업대는 기둥마다 한 점(두꺼운 판이 아니다)
    assert abs(float(np.median(P[:, 2]))) < 1.0


def _box(c, size, n=600, seed=0):
    rng = np.random.default_rng(seed)
    return np.asarray(c, float) + rng.uniform(-0.5, 0.5, (n, 3)) * np.asarray(size, float)


def test_merge_detections_joins_views_and_drops_thin_evidence():
    dets = []
    for v in range(5):  # 연결핀: 다섯 시점, 이름이 두 가지로 갈렸다
        dets.append(RM.Det(v, "metal rod" if v % 2 else "brass cylinder", 0.5, _box([200, 0, 22], [40, 180, 40], seed=v)))
    for v in range(4):  # 의자
        dets.append(RM.Det(v, "chair", 0.45, _box([400, -300, 30], [80, 80, 60], seed=10 + v)))
    for v in range(2):  # 두 시점에서만 잡힌 이름(틀린 것)
        dets.append(RM.Det(v, "laptop", 0.6, _box([300, 300, 10], [60, 60, 20], seed=20 + v)))
    dets.append(RM.Det(7, "cup", 0.2, _box([0, 300, 10], [30, 30, 20], seed=30)))
    objs = RM.merge_detections(dets, target=("metal rod", "brass cylinder"))
    assert sorted(o.label for o in objs) == ["brass cylinder", "chair"] or sorted(o.label for o in objs) == ["chair", "metal rod"]
    pin = next(o for o in objs if o.label != "chair")
    assert pin.views == 5 and abs(pin.score - 0.5) < 1e-6
    hull, h = RM.obj_shape(pin.P)
    assert 35 < h < 50 and 150 < np.ptp(hull[:, 1]) < 210


def test_table_snap_takes_a_far_table_that_floats_but_keeps_objects():
    """먼 작업대가 통째로 14mm 떠 있고 기울어도(한 장 깊이의 느린 오차) 조각 단위로 붙인다. 위에 놓인 물체와 솟았다는 칸은 남긴다"""
    H, W = 240, 320
    vs, us = np.mgrid[0:H, 0:W]
    h = 14.0 + 6.0 * (us / W - 0.5)                    # 작업대인데 11~17mm 떠 있다
    dot = np.full((H, W), 0.995)
    h[60:120, 200:280] = 60.0                           # 상자(윗면도 평평하다)
    lab = np.ones((H, W), int)
    lab[60:120, 200:280] = 2
    lab[58:122, 198] = lab[58:122, 281] = lab[58, 198:282] = lab[121, 198:282] = 0
    rng = np.random.default_rng(0)
    spx = np.stack([rng.uniform(0, 150, 60), rng.uniform(0, H, 60)], 1)   # 작업대 높이의 삼각측량 점(먼 곳이라 ±5mm 흔들린다)
    sh = rng.normal(0, 5.0, 60)
    snap, info, _ = RM.table_snap(h, dot, lab, np.ones((H, W), bool), spx, sh, np.full(60, 400.0))
    assert snap[200, 100] and snap[20, 300]             # 떠 있던 작업대가 붙었다
    assert not snap[90, 240]                            # 상자 윗면은 남는다
    assert RM.flat_on_table(h, dot, spx, sh)[200, 100] == False  # noqa: E712  픽셀마다 보던 예전 규칙은 못 붙였다
    assert {r["as"] for r in info} == {"table", "far"}


def test_table_surface_measures_a_slow_bow_and_ignores_objects():
    """작업대가 밑동 가까이에서 6mm 높게 휘어 나왔다 → 그 휨을 1mm 안으로 잰다. 위에 놓인 상자(40mm)와 낮은 판(10mm)에 끌리지 않는다"""
    rng = np.random.default_rng(0)
    xy = rng.uniform(-500, 500, (200000, 2))
    bow = 6.0 * np.exp(-(np.hypot(xy[:, 0], xy[:, 1]) / 250.0) ** 2)
    z = bow + rng.normal(0, 1.5, len(xy))
    box = (np.abs(xy[:, 0] - 200) < 50) & (np.abs(xy[:, 1] - 100) < 60)
    z[box] += 40.0
    slab = (np.abs(xy[:, 0] + 250) < 30) & (np.abs(xy[:, 1] + 150) < 30)
    z[slab] += 10.0
    S, info = RM.table_surface(np.c_[xy, z])
    q = np.array([[0.0, 0.0], [150.0, 0.0], [400.0, 0.0], [200.0, 100.0], [-250.0, -150.0]])
    want = 6.0 * np.exp(-(np.hypot(q[:, 0], q[:, 1]) / 250.0) ** 2)
    assert np.abs(S(q) - want).max() < 1.2, (S(q), want)
    assert info["near_mm"] > 3.0 and abs(info["far_mm"]) < 1.0 and info["covered"] >= 1


def test_height_grid_keeps_shape_and_needs_two_views():
    """ㄱ자 물체: 격자가 ㄱ자 그대로 나오고(볼록 껍질이 아니다), 한 시점만 본 칸은 뺀다"""
    rng = np.random.default_rng(0)
    a = np.c_[rng.uniform(0, 80, 4000), rng.uniform(0, 16, 4000), rng.uniform(28, 30, 4000)]
    b = np.c_[rng.uniform(0, 16, 4000), rng.uniform(0, 80, 4000), rng.uniform(28, 30, 4000)]
    P = np.concatenate([a, b, a, b])
    view = np.concatenate([np.zeros(8000, int), np.ones(8000, int)])
    stray = np.c_[rng.uniform(60, 80, 300), rng.uniform(60, 80, 300), rng.uniform(28, 30, 300)]  # 한 시점만 본 뜬 조각
    g = RM.height_grid(np.concatenate([P, stray]), np.concatenate([view, np.full(300, 2)]), need=2)
    hh = g["h"]
    assert hh.shape == (20, 20) and abs(float(np.median(hh[hh > 0])) - 29.5) < 1.0
    assert (hh[1, 2:18] > 0).all() and (hh[2:18, 1] > 0).all()   # ㄱ자의 두 팔
    assert not (hh[8:, 8:] > 0).any()                             # 안쪽 빈 곳과 뜬 조각은 비었다
    hull, top = RM.grid_outline(g)
    assert 28 < top < 31 and RM.hull_area(hull) > 1.5 * (hh > 0).sum() * 16.0


def test_merge_leaves_the_name_empty_when_views_disagree():
    """재단기를 시점마다 전화기·노트북·모니터로 달리 부른다 → 틀린 이름 대신 이름을 비운다. 2등 이름도 반대표다"""
    dets = []
    for v, lb in enumerate(["phone", "laptop", "phone", "monitor", "laptop"]):
        dets.append(RM.Det(v, lb, 0.4, _box([300, 100, 30], [120, 80, 60], seed=v)))
    for v in range(4):  # 한 이름으로 봤지만 2등이 바짝 붙었다
        dets.append(RM.Det(v, "power strip", 0.42, _box([100, -200, 20], [150, 50, 40], seed=40 + v), alt="paper cutter", alt_score=0.40))
    for v in range(4):
        dets.append(RM.Det(v, "chair", 0.5, _box([400, -300, 30], [80, 80, 60], seed=10 + v), alt="box", alt_score=0.05))
    objs = RM.merge_detections(dets, keep_unnamed=True)
    assert sorted(str(o.label) for o in objs) == ["None", "None", "chair"]
    assert all(len(o.members) >= 4 for o in objs)
    assert [o.label for o in RM.merge_detections(dets)] == ["chair"]   # keep_unnamed가 아니면 버린다


# ── 가상 팔로 끝까지(Mock) ──
def _sim():
    pytest.importorskip("mujoco")
    import test_world as TW  # noqa: PLC0415
    return TW.sim_views("around"), TW.CLUTTER


def test_recon_world_on_sim_scan_matches_scene_and_contract():
    jsonschema = pytest.importorskip("jsonschema")
    pytest.importorskip("scipy")
    (views, place), clutter = _sim()
    wb = RM.ReconWorld(place, RM.SimMatcher(), mono=RM.SimDepth(), log=lambda *a: None)
    mid = None
    for k, v in enumerate(views):
        wb.add(v)
        if k == 20:
            mid = wb.message("scanning")
    assert wb.done and mid["count"] > 1000 and "objects" not in mid   # 둘러보는 동안은 삼각측량 점만
    body = wb.message("ready")
    schema = json.loads((ROOT / "contracts" / "schemas" / "map.schema.json").read_text())
    jsonschema.validate(dict(v=1, ts=1, **body), schema)
    jsonschema.validate(dict(v=1, ts=1, **mid), schema)
    rep = wb.report
    assert rep["sampson_px"] < 0.5 and abs(rep["table"]["z_mm"]) < 1.5 and rep["table"]["tilt_deg"] < 0.5
    assert rep["fill"]["resid_pct_median"] < 1.5 and rep["fill"]["snapped_to_table"] > 10000
    assert body["scale_source"] == "arm" and len(body["view_poses"]) == 57
    objs = body["objects"]
    cents = [np.mean(place.to_base(np.array(o["footprint_mm"]))[:, :2], axis=0) for o in objs]
    for kind, size, pos in clutter:
        d = [np.linalg.norm(c - np.array(pos[:2]) * 1000.0) for c in cents]
        i = int(np.argmin(d))
        assert d[i] < 25, (pos, d[i])
        assert abs(objs[i]["height_mm"] - size[2 if kind == "box" else 1] * 2000.0) < 8, (pos, objs[i]["height_mm"])
    assert sum(o["kind"] == "target" for o in objs) == 1      # 시작 자세 아래의 작업물
    P = wb.final["P"]
    table = P[(np.hypot(P[:, 0], P[:, 1]) < 400) & (np.abs(P[:, 2]) < 6)]
    assert len(table) > 5000 and float(np.std(table[:, 2])) < 1.0
    assert math.isclose(wb.home_drift()[0], 0.0, abs_tol=0.01)


def test_recon_world_takes_the_high_ring_of_a_chase_scan():
    """chase 둘러보기(높은 줄 10곳을 더한 69장, ADR 0024)도 끝까지 간다: 높은 시점들이 짝지어지고, 지도의 작업대·물체가 그대로다"""
    pytest.importorskip("mujoco")
    pytest.importorskip("scipy")
    import test_world as TW  # noqa: PLC0415
    views, place = TW.sim_views("chase")
    assert sum(v["ring"] == "high" for v in views) == 10
    wb = RM.ReconWorld(place, RM.SimMatcher(), mono=RM.SimDepth(), log=lambda *a: None)
    for v in views:
        wb.add(v)
    body = wb.message("ready")
    rep = wb.report
    assert wb.done and len(body["view_poses"]) == 67
    hi = {i for i, f in enumerate(wb.frames) if f["ring"] == "high"}
    assert sum(1 for a, b in wb.M if a in hi or b in hi) >= 10        # 높은 줄이 far 줄·이웃과 짝지어졌다
    assert rep["sampson_px"] < 0.5 and abs(rep["table"]["z_mm"]) < 1.5 and rep["table"]["tilt_deg"] < 0.5
    cents = [np.mean(place.to_base(np.array(o["footprint_mm"]))[:, :2], axis=0) for o in body["objects"]]
    for _kind, _size, pos in TW.CLUTTER:
        assert min(np.linalg.norm(c - np.array(pos[:2]) * 1000.0) for c in cents) < 25, pos


def test_align_segments_fits_a_desk_and_the_chair_below_it_separately():
    """책상(가깝다)과 그 아래 의자(멀다)의 거리 비율을 한 장 깊이가 1.6배 틀리면, 화면 전체 식 하나는 점이 많은 의자를 따르고 책상이 꺼진다.
    깊이가 끊긴 조각마다 따로 맞추면 둘 다 2% 안으로 맞는다"""
    rng = np.random.default_rng(0)
    H, W = 240, 320
    vs, us = np.mgrid[0:H, 0:W]
    desk = us > 200
    true = np.where(desk, 180.0 + 0.1 * vs, 520.0 + 0.2 * us)
    D = np.where(desk, true * 1.6, true) / 1000.0            # 책상만 1.6배 멀게 냈다
    lab = np.where(desk, 2, 1)
    lab[:, 200] = 0
    px = np.concatenate([np.stack([rng.uniform(0, 199, 3000), rng.uniform(0, H, 3000)], 1),     # 의자: 점이 많다
                         np.stack([rng.uniform(202, W, 500), rng.uniform(0, H, 500)], 1)])       # 책상: 점이 적다
    z = true[px[:, 1].astype(int), px[:, 0].astype(int)] * (1 + rng.normal(0, 0.003, len(px)))
    Z, _, _ = RM.align_depth(D, px, z)
    before = np.median(np.abs(Z[desk] - true[desk]) / true[desk])
    info = RM.align_segments(D, Z, px, z, lab)
    after = np.median(np.abs(Z[desk] - true[desk]) / true[desk])
    assert before > 0.2 and after < 0.02, (before, after)
    assert np.median(np.abs(Z[~desk & (lab > 0)] - true[~desk & (lab > 0)]) / true[~desk & (lab > 0)]) < 0.02
    assert len(info) == 2 and max(abs(r["shift_pct"]) for r in info) > 30


def test_table_snap_drops_a_segment_whose_fill_contradicts_the_table_anchors():
    """삼각측량 점은 '여기는 작업대(높이 0)'라는데 채운 깊이가 한쪽으로 30° 기울었다(점이 한쪽에만 있어 기울기를 잘못 뻗었다) → 붙이지도 쓰지도 않는다"""
    H, W = 240, 320
    vs, us = np.mgrid[0:H, 0:W]
    xy = np.stack([us * 1.0, vs * 1.0], -1)                   # 1px = 1mm
    h = 0.58 * (us - 20.0)                                     # 30° 기운 면
    rng = np.random.default_rng(0)
    spx = np.stack([rng.uniform(0, 40, 200), rng.uniform(0, H, 200)], 1)
    sh = rng.normal(0, 1.5, 200)
    snap, info, drop = RM.table_snap(h, np.full((H, W), 0.99), np.ones((H, W), int), np.ones((H, W), bool), spx, sh, np.full(200, 300.0), xy=xy)
    assert info[0]["as"] == "conflict" and drop.all() and not snap.any()
    flat = np.zeros((H, W)) + 3.0                              # 같은 점, 평평한 면 → 작업대
    snap, info, drop = RM.table_snap(flat, np.full((H, W), 0.99), np.ones((H, W), int), np.ones((H, W), bool), spx, sh, np.full(200, 300.0), xy=xy)
    assert info[0]["as"] == "table" and not drop.any() and snap.mean() > 0.9


def test_object_shape_comes_from_triangulated_points_when_there_are_enough():
    """누운 원기둥(지름 42.7mm). 채운 점은 등이 납작하고(39.5mm) 폭이 넓다(56mm). 삼각측량 점은 둥근 등을 따라간다 → 그것으로 모양을 만든다.
    삼각측량 점이 모자라면(무늬 없는 물체) 채운 점 그대로"""
    rng = np.random.default_rng(0)
    r = 21.35
    y = rng.uniform(0, 160, 40000)
    x = rng.uniform(-r + 0.5, r - 0.5, 40000)
    tri = np.c_[x, y, r + np.sqrt(r * r - x * x) + rng.normal(0, 1.2, len(x))]
    fx, fy = rng.uniform(-28, 28, 60000), rng.uniform(0, 160, 60000)
    fill = np.c_[fx, fy, np.full(60000, 39.5) - 6.0 * (np.abs(fx) / 28.0) ** 4]
    vw = rng.integers(0, 8, len(fill))
    g, src = RM.ReconWorld._shape(None, fill, vw, tri)
    assert src == "tri"
    xs = g["x0"] + (np.arange(g["h"].shape[1]) + 0.5) * g["cell"]
    prof = np.array([np.median(c[c > 0]) if (c > 0).any() else np.nan for c in g["h"].T])
    want = r + np.sqrt(np.maximum(r * r - xs * xs, 0))
    inner = np.abs(xs) < 17
    assert np.nanmax(np.abs(prof[inner] - want[inner])) < 1.5, (prof, want)
    assert 40 <= g["h"].shape[1] * g["cell"] <= 48  # 폭 42.7mm(칸 4mm 눈금에 걸쳐 44~48)
    g2, src2 = RM.ReconWorld._shape(None, fill, vw, tri[:120])
    assert src2 == "fill" and g2["h"].shape[1] * g2["cell"] >= 56 and abs(float(np.percentile(g2["h"][g2["h"] > 0], 95)) - 39.5) < 1.0


def test_sparse_depths_marks_points_that_came_from_object_pixels():
    sys.path.insert(0, str(ROOT / "tests" / "reality"))
    import test_recon as TR
    true, frames, M, _ = TR.synth()
    keep = dict(list(M.items())[:6])
    nt = {i: np.zeros((600, 960), bool) for i in range(len(frames))}
    i0 = next(iter(keep))[0]
    nt[i0][:, :480] = True  # 한 시점의 왼쪽 절반이 물체다
    sd = RM.sparse_depths(true, frames, keep, not_table=nt)
    assert len(sd["obj"]) == len(sd["P"]) and 0.05 < sd["obj"].mean() < 0.6
    assert not RM.sparse_depths(true, frames, keep)["obj"].any()


# ── 서지 않고 지나며 찍은 둘러보기(ADR 0032) ──
def test_time_offset_is_solved_for_a_sweep_scan_and_stop_scans_are_untouched():
    """가상 팔이 줄을 서지 않고 지나며 찍는다. 관절 각은 영상보다 60ms 늦게 읽힌다(밑동 0.9°, 줄 사이 1.8°).
    지도는 그 차이를 스스로 풀어(−60ms) 서서 찍은 지도와 같은 결과를 낸다. 서서 찍은 둘러보기는 그대로다"""
    pytest.importorskip("mujoco")
    pytest.importorskip("scipy")
    import eval_sweep as ES  # noqa: PLC0415
    views, place, info = ES.sim_scan("refind", "sweep", 15.0, lag_ms=60.0)
    moving = [v for v in views if v.get("motion") == "sweep"]
    assert len(views) == 22 and len(moving) == 16 and all(abs(v["joint_rate_deg_s"]["shoulder_pan"]) > 10 for v in moving)
    schema = json.loads((ROOT / "contracts" / "schemas" / "arm-view.schema.json").read_text())
    pytest.importorskip("jsonschema").validate(dict(v=1, ts=1, **{k: v for k, v in moving[0].items()}), schema)
    wb, body, _ = ES.build(views, place)
    to = wb.report["time_offset"]
    assert abs(to["dt_ms"] + 60.0) <= 3.0 and to["px_before"] > 5.0 and to["px_after"] < 0.5
    assert wb.report["sampson_px"] < 0.5 and abs(wb.report["table"]["z_mm"]) < 1.5 and wb.report["table"]["tilt_deg"] < 0.5
    assert all("joints_read" in f for f in wb.frames if f.get("rate"))         # 읽은 값은 남겨 둔다
    off, _, _ = ES.build(views, place, time_fix=False)                         # 풀지 않으면 에피폴라 오차가 남는다
    assert off.report["sampson_px"] > 1.8 * wb.report["sampson_px"]
    stop_views, place2, _ = ES.sim_scan("refind", "stop")
    wb2, body2, _ = ES.build(stop_views, place2)
    assert "time_offset" not in wb2.report
    box = lambda b: [0.5 * (np.array(o["footprint_mm"]).min(0) + np.array(o["footprint_mm"]).max(0))[:2] for o in b["objects"]]  # noqa: E731
    assert len(body["objects"]) == len(body2["objects"]) >= 3
    for c in box(body):   # 물체마다 서서 찍은 지도의 같은 자리(격자 한 칸 4mm 안)에 있다
        assert min(float(np.linalg.norm(c - c2)) for c2 in box(body2)) <= 4.5


def test_time_offset_stays_zero_when_nothing_tells():
    """같은 줄의 시점끼리는 함께 돌 뿐이라 시각 차이를 알 수 없다 → 0으로 둔다(아무 값이나 고르지 않는다)"""
    import recon as RC  # noqa: PLC0415
    frames = [{"joints_deg": {"shoulder_pan": 10.0 * i, "shoulder_lift": -79.0, "elbow_flex": 41.0, "wrist_flex": 92.0, "wrist_roll": 0.0},
               "rate": {"shoulder_pan": 15.0}} for i in range(5)]
    rng = np.random.default_rng(0)
    M = {(i, i + 1): (rng.uniform(100, 800, (200, 2)), rng.uniform(100, 800, (200, 2)), np.ones(200)) for i in range(4)}
    dt, rep = RC.time_offset(None, frames, M)
    assert dt == 0.0 and "skipped" in rep
    assert RC.time_offset(None, [dict(f, rate=None) for f in frames], M)[0] is None
    assert RC.shifted(frames[1], -100.0)["shoulder_pan"] == 8.5 and RC.shifted(dict(frames[1], rate=None), -100.0)["shoulder_pan"] == 10.0


def test_poly_centroid_does_not_move_when_vertices_bunch_up():
    """같은 네모 윤곽에 한쪽 변에만 꼭짓점이 더 찍혀도 가운데는 그대로다(꼭짓점 평균은 그쪽으로 끌려간다)"""
    sq = np.array([[0, 0], [60, 0], [60, 200], [0, 200]], float)
    more = np.array([[0, 0], [20, 0], [40, 0], [50, 0], [60, 0], [60, 200], [0, 200]], float)
    assert np.allclose(RM.poly_centroid(sq), [30, 100]) and np.allclose(RM.poly_centroid(more), [30, 100])
    assert np.linalg.norm(more.mean(0) - [30, 100]) > 40                     # 꼭짓점 평균은 43mm 끌려간다
    assert np.allclose(RM.poly_centroid(sq[::-1]), [30, 100])                # 도는 방향과 상관없다
    assert np.allclose(RM.poly_centroid(np.array([[5.0, 5.0], [5.0, 5.0], [7.0, 5.0]])), [17 / 3, 5])   # 넓이가 없으면 평균
