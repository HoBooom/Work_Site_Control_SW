"""둘러보기 지도 2판(ADR 0020): 대응점의 에피폴라 오차로 팔-카메라 보정, 삼각측량, 작업대 면.
합성 장면: 참 보정 값이 다른 팔로 촘촘한 둘러보기 자세에서 점들을 찍어 대응점을 만들고, 0에서 시작해 되찾는지 본다"""
import math
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "reality"))
sys.path.insert(0, str(ROOT / "tools" / "arm-bridge"))
pytest.importorskip("scipy")
import arm_scan as S  # noqa: E402
import recon as RC  # noqa: E402

TRUE = np.array([0.0, 0.0, 6.0, -5.0, 4.0, 6.0, -25.0, 12.0, math.log(600 / 640), 0.06])  # 관절 0점은 맞고, 카메라 장착이 모델과 다르다


def scene(seed=0):
    """작업대(z=0) 위 점 + 솟은 물체 몇 개 + 작업대 너머 바닥(z=-700)"""
    rng = np.random.default_rng(seed)
    a, r = rng.uniform(-2.2, 2.2, 5000), rng.uniform(120, 620, 5000)
    table = np.stack([r * np.cos(a), r * np.sin(a), np.zeros(5000)], 1)
    box = np.stack([rng.uniform(240, 300, 600), rng.uniform(-40, 40, 600), rng.uniform(0, 45, 600)], 1)
    a, r = rng.uniform(-2.2, 2.2, 2500), rng.uniform(700, 1800, 2500)
    floor = np.stack([r * np.cos(a), r * np.sin(a), np.full(2500, -700.0)], 1)
    return np.concatenate([table, box, floor])


BEAM = (np.array([30.0, 5.0, 0.0]), np.array([-0.02, 0.05, 1.0]))  # 레이저 줄기(카메라 좌표): 지나는 점 mm, 방향


def synth(noise_px=0.3, seed=0, wobble=None):
    """wobble (시점 수, 6): 시점마다 참 자세가 관절 자세에서 벗어난 양(카메라 좌표 회전 도 3 + 옮김 mm 3). 주면 레이저 점도 찍는다"""
    P = scene(seed)
    rng = np.random.default_rng(seed + 1)
    true = RC.Rig(roll_deg=180.0, p=TRUE.copy())
    q0 = [0.0, -42.5, 40.2, 92.0, 0.0]
    frames = [{"seq": k, "ring": ring, "joints_deg": S.joints_dict(q), "laser_px": None, "laser": "off"}
              for k, (ring, q, view) in enumerate(s for s in S.plan(q0) if s[2]) if ring in RC.RINGS]
    vis = []
    for k, f in enumerate(frames):
        T = true.pose(f["joints_deg"])
        if wobble is not None:
            D = np.eye(4)
            D[:3, :3], D[:3, 3] = RC.rodrigues(wobble[k, :3]), wobble[k, 3:]
            T = T @ D
            f["T_true"] = T
            a, d = T[:3, :3] @ BEAM[0] + T[:3, 3], T[:3, :3] @ BEAM[1]
            if d[2] < -1e-3:  # 레이저 줄기가 작업대(z=0)와 만나는 점
                hit = a + d * (-a[2] / d[2])
                pc = (hit - T[:3, 3]) @ T[:3, :3]
                lp = true.project(pc[None])[0] + rng.normal(0, 0.3, 2)
                if 5 < lp[0] < 955 and 5 < lp[1] < 595:
                    f["laser_px"], f["laser"] = [float(lp[0]), float(lp[1])], "always_on"
        Pc = (P - T[:3, 3]) @ T[:3, :3]
        px = true.project(np.where(Pc[:, 2:3] > 1, Pc, [[0, 0, 1.0]]))
        ok = (Pc[:, 2] > 30) & (px[:, 0] > 5) & (px[:, 0] < 955) & (px[:, 1] > 5) & (px[:, 1] < 595)
        vis.append((ok, px + rng.normal(0, noise_px, px.shape)))
    M = {}
    for i, j in RC.pair_list(frames):
        both = vis[i][0] & vis[j][0]
        if both.sum() >= 30:
            M[(i, j)] = (vis[i][1][both], vis[j][1][both], np.ones(int(both.sum())))
    return true, frames, M, P


def test_pairs_cover_neighbours_in_and_across_rings():
    _, frames, M, _ = synth()
    pairs = RC.pair_list(frames)
    assert len(frames) == 57 and 180 < len(pairs) < 260
    assert len(M) > 150  # 이웃 시점은 정말 겹친다


def test_calibration_recovers_mount_and_focal_from_matches():
    true, frames, M, _ = synth()
    rig = RC.Rig(roll_deg=180.0)
    rep = RC.calibrate(rig, frames, M, log=lambda *a: None)
    assert rep["sampson_px_before"][0] > 3.0 and rep["sampson_px_after"][0] < 0.5
    assert abs(rig.f() - true.f()) / true.f() < 0.03
    # 카메라 방향: 시점마다 참 자세와의 회전 차
    err = []
    for f in frames:
        Rt, Re = true.pose(f["joints_deg"])[:3, :3], rig.pose(f["joints_deg"])[:3, :3]
        err.append(math.degrees(math.acos(max(-1, min(1, (np.trace(Rt.T @ Re) - 1) / 2)))))
    assert np.median(err) < 1.5, np.median(err)


def test_triangulated_table_is_flat_and_metric():
    true, frames, M, P = synth()
    rig = RC.Rig(roll_deg=180.0)
    RC.calibrate(rig, frames, M, log=lambda *a: None)
    cl = RC.cloud(rig, frames, M)
    assert len(cl["P"]) > 5000
    near = cl["P"][np.hypot(cl["P"][:, 0], cl["P"][:, 1]) < 620]
    n, d, inl, rms = RC.fit_plane(near[near[:, 2] > -200])
    assert math.degrees(math.acos(float(n[2]))) < 1.0 and abs(d) < 3.0 and rms < 2.5  # 작업대 = z 0(2단계가 길이를 정했다)
    # 길이: 삼각측량한 점이 참 점에서 얼마나 먼가(밑동 반경 500mm 안)
    from scipy.spatial import cKDTree
    dist, _ = cKDTree(P).query(near[np.abs(near[:, 2]) < 60][::7])
    assert np.median(dist) < 6.0, np.median(dist)


def test_laser_spot_matches_are_dropped():
    px = np.array([[558.0, 354.0], [100.0, 100.0], [570.0, 360.0]])
    assert RC.laser_keep(px, [558.5, 353.5]).tolist() == [False, True, False]
    assert RC.laser_keep(px, None).all()


def _pair_table(rig, frames, M, T, band=(350.0, 560.0)):
    """쌍마다 삼각측량한 작업대 점(밑동 거리 band)의 높이 중앙값"""
    out = []
    for (i, j), (xa, xb, _) in M.items():
        P, ok, _, _ = RC.triangulate(rig, T[i], T[j], xa, xb)
        r = np.hypot(P[:, 0], P[:, 1])
        m = ok & (r > band[0]) & (r < band[1]) & (np.abs(P[:, 2]) < 25)
        if m.sum() >= 30:
            out.append(float(np.median(P[m, 2])))
    return np.array(out)


def test_view_refine_flattens_a_table_that_floats_pair_by_pair():
    """시점마다 자세가 0.4°·2mm쯤 따로 틀어졌다(서보 유격) → 쌍마다 먼 작업대가 통째로 뜬다. 시점 자세를 다듬으면 가라앉는다.
    참 자세에도 가까워지고, 레이저 줄기의 간격(30.4mm)도 이 둘러보기에서 나온다"""
    rng = np.random.default_rng(5)
    wob = np.c_[rng.normal(0, 0.4, (57, 3)), rng.normal(0, 2.0, (57, 3))]
    true, frames, M, _ = synth(wobble=wob)
    T0 = [true.pose(f["joints_deg"]) for f in frames]
    before = _pair_table(true, frames, M, T0)
    T, rep = RC.refine_views(true, frames, M, log=lambda *a: None)
    after = _pair_table(true, frames, M, T)
    assert np.percentile(np.abs(before), 90) > 4.0, np.percentile(np.abs(before), 90)
    assert np.percentile(np.abs(after), 90) < 0.4 * np.percentile(np.abs(before), 90), (np.percentile(np.abs(after), 90), np.percentile(np.abs(before), 90))
    assert rep["sampson_px_after"] < 0.6 * rep["sampson_px_before"]

    def ang(Ta, Tb):
        return math.degrees(math.acos(max(-1, min(1, (np.trace(Ta[:3, :3].T @ Tb[:3, :3]) - 1) / 2))))

    e0 = np.median([ang(a, f["T_true"]) for a, f in zip(T0, frames)])
    e1 = np.median([ang(a, f["T_true"]) for a, f in zip(T, frames)])
    assert e1 < 0.75 * e0, (e0, e1)  # 참 자세와의 회전 차(중앙): 0.57° → 0.35°
    assert rep["laser"]["views"] >= 10 and abs(rep["laser"]["baseline_mm"] - float(np.hypot(30.0, 5.0))) < 2.0, rep["laser"]


def test_view_refine_leaves_good_poses_alone():
    true, frames, M, _ = synth()
    T, rep = RC.refine_views(true, frames, M, log=lambda *a: None)
    assert rep["rot_deg"][1] < 0.1 and rep["shift_mm"][1] < 0.6, rep


def test_table_pick_takes_the_lowest_wide_surface_not_the_biggest():
    """작업대(+2mm에 떠 보인다)와 그 위의 낮고 넓은 판(+10mm, 점이 더 많다): 작업대는 가장 낮은 넓은 면이다"""
    rng = np.random.default_rng(0)
    h = np.r_[rng.normal(2.0, 0.8, 500), rng.normal(10.0, 0.8, 900), rng.uniform(15, 60, 200)]
    on = RC.table_pick(h, gate=12.0)
    assert on is not None and abs(float(np.median(h[on])) - 2.0) < 0.5 and on[:500].mean() > 0.9 and on[500:1400].mean() < 0.02
    assert RC.table_pick(h[500:], gate=8.0) is None  # 판만 보이고 문턱 밖이다: 작업대로 끌어내리지 않는다


def test_laser_beam_fit_turns_spot_position_into_depth():
    rng = np.random.default_rng(1)
    z = np.r_[rng.uniform(190, 215, 12), rng.uniform(290, 320, 9)]
    x0, b = np.array([-0.022, 0.056]), np.array([29.6, 5.6])
    x = x0 + b / z[:, None] + rng.normal(0, 0.4 / 632.0, (len(z), 2))
    x[3] += 0.02  # 한 점은 물체 위에 맺혔다
    (fx0, fb), res = RC.fit_beam(x, z, 632.0)
    assert np.abs(fb - b).max() < 1.0 and np.abs((fx0 - x0) * 632).max() < 2.5, (fb, fx0)
    zl = RC.beam_depth(x, (fx0, fb))
    ok = np.arange(len(z)) != 3
    assert np.abs(zl[ok] - z[ok]).max() < 4.0 and res[3] > 5.0
    assert RC.fit_beam(x[:12], z[:12] * 0 + 200.0, 632.0) is None  # 깊이가 한 가지뿐이면 줄기를 정할 수 없다
