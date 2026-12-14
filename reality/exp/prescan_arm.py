"""사전 스캔(ADR 0040)에 찍힌 팔을 지우고, 움직이는 팔 둘을 세운다(ADR 0041). 방법 1: 모델 겉면에 모델 색 · 방법 2: 스캔에서 잘라 낸 사진 팔.

  (맥)   reality/exp/arm_assets.py data/phone/arm_links.npz                       마디 뼈대·겉면 점
  (Spark) python reality/exp/prescan_arm.py fit    data/phone/<name>             스캔 속 팔의 관절 각을 맞춘다
  (Spark) python reality/exp/prescan_arm.py render data/phone/<name> --rec data/scan-videos/<rec> --out <dir>
  (맥)   python reality/exp/prescan_arm.py video  <dir> --rec data/scan-videos/<rec> --out x.mp4

fit: 스캔의 파란 가우시안(팔 몸체)이 모델 겉면에 가장 많이 붙는 관절 각을 찾는다(쉬는 자세에서 시작).
render: 팔 가우시안을 가장 가까운 마디에 붙여(겉면 14mm 안) 바탕에서 떼어 내고, 녹화된 관절 기록의 장마다 마디 자세대로 옮겨 그린다.
        방법 1은 같은 마디 자세에 모델 겉면 점을 납작한 원판으로 놓는다(파란 출력물 · 검은 서보 · 막대 · 빨간 끝).
좌표: 팔 모델은 밑동 좌표(= 작업대 좌표, m). 그리기는 폰 좌표에서 한다(스캔 가우시안의 각도별 색을 그대로 쓰려고).
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "exp"))

JOINTS = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"]
REST = {"shoulder_pan": -12.0, "shoulder_lift": -114.0, "elbow_flex": 21.5, "wrist_flex": 111.0, "wrist_roll": -7.0}
NEAR_M = 0.014


def axis_R(axis, th):
    a = np.asarray(axis, float)
    a = a / max(np.linalg.norm(a), 1e-12)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + math.sin(th) * K + (1 - math.cos(th)) * K @ K


def fk(L: dict, q_deg: dict) -> list[np.ndarray]:
    """관절 각(도) → 마디마다 마디→밑동 4×4. MuJoCo와 같다: 부모 · 몸 자리 · (관절 고정점 둘레로 돌림)"""
    out = []
    for k in range(len(L["names"])):
        T = np.eye(4)
        T[:3, :3], T[:3, 3] = L["rot"][k], L["pos"][k]
        jn = str(L["jname"][k])
        if jn:
            J = np.eye(4)
            R = axis_R(L["jaxis"][k], math.radians(float(q_deg.get(jn, 0.0))))
            J[:3, :3], J[:3, 3] = R, L["janchor"][k] - R @ L["janchor"][k]
            T = T @ J
        p = int(L["parent"][k])
        out.append(T if p < 0 else out[p] @ T)
    return out


def arm_points(L: dict, Ts: list[np.ndarray]) -> np.ndarray:
    P = np.zeros((len(L["P"]), 3))
    for k, T in enumerate(Ts):
        m = L["L"] == k
        P[m] = L["P"][m] @ T[:3, :3].T + T[:3, 3]
    return P


def load_scan(root: Path):
    import phone_splat as PS  # noqa: PLC0415

    g = dict(np.load(root / "gauss.npz"))
    al = json.loads((root / "align.json").read_text())
    Pt = PS.to_table_m(g["means"].astype(float), al)
    rgb = np.clip(0.5 + 0.28209479177387814 * g["sh0"][:, 0, :].astype(float), 0, 1)
    op = 1 / (1 + np.exp(-g["opacities"].astype(float)))
    return g, al, Pt, rgb, op


def blue(rgb: np.ndarray) -> np.ndarray:
    return (rgb[:, 2] > rgb[:, 0] + 0.10) & (rgb[:, 2] > rgb[:, 1] + 0.04) & (rgb[:, 2] > 0.25)


def cmd_fit(a) -> None:
    from scipy.optimize import minimize  # noqa: PLC0415
    from scipy.spatial import cKDTree  # noqa: PLC0415

    root = Path(a.dir)
    L = dict(np.load(a.links))
    g, al, Pt, rgb, op = load_scan(root)
    near = (np.hypot(Pt[:, 0], Pt[:, 1]) < 0.42) & (Pt[:, 2] > 0.01) & (Pt[:, 2] < 0.5) & (op > 0.3)
    B = Pt[near & blue(rgb)]
    print(f"팔 둘레의 파란 가우시안 {len(B):,}개")
    if len(B) > 15000:
        B = B[np.random.default_rng(1).choice(len(B), 15000, replace=False)]
    sub = np.random.default_rng(0).choice(len(L["P"]), min(20000, len(L["P"])), replace=False)
    bodyblue = (L["C"][:, 2] > L["C"][:, 0] + 0.2)                      # 모델의 파란 출력물 겉면만 견준다
    sub = sub[bodyblue[sub]]
    Lsub = {**L, "P": L["P"][sub], "L": L["L"][sub]}
    tb = cKDTree(B)

    def cost(x):
        x = np.concatenate([x[:5], [0.0], x[5:7]])   # 밑동 돌림은 풀지 않는다: 밑동 관절(pan)과 구분되지 않는다(첫 판: pan −2.7° + 돌림 9.3°)
        q = dict(zip(JOINTS, x[:5]))
        Ts = fk(L, q)
        M = arm_points(Lsub, Ts)
        M = M @ axis_R([0, 0, 1], math.radians(x[5])).T + np.array([x[6], x[7], 0.0]) / 1000.0   # 밑동 맞추기 오차(돌림 · 옮김)
        d1, _ = tb.query(M)                                              # 모델 → 스캔
        d2, _ = cKDTree(M).query(B)                                      # 스캔 → 모델
        return float(np.minimum(d1, 0.04).mean() + np.minimum(d2, 0.04).mean())

    x0 = np.array([REST[j] for j in JOINTS] + [0.0, 0.0])
    best = None
    for pan0 in (x0[0], 0.0, x0[0] - 15, x0[0] + 15):                   # 밑동 돌림은 몇 군데서 시작해 본다
        s = x0.copy()
        s[0] = pan0
        r = minimize(cost, s, method="Powell", options={"xtol": 0.05, "ftol": 1e-5, "maxiter": 4000})
        if best is None or r.fun < best.fun:
            best = r
    x = np.concatenate([best.x[:5], [0.0], best.x[5:7]])
    q = dict(zip(JOINTS, (round(float(v), 2) for v in x[:5])))
    Ts = fk(L, q)
    M = arm_points(L, Ts) @ axis_R([0, 0, 1], math.radians(x[5])).T + np.array([x[6], x[7], 0.0]) / 1000.0
    d2, _ = cKDTree(M).query(B)
    out = {"joints_deg": q, "base_yaw_deg": round(float(x[5]), 2), "base_shift_mm": [round(float(x[6]), 1), round(float(x[7]), 1)],
           "cost_start": round(cost(x0), 5), "cost": round(float(best.fun), 5), "blue_within_10mm_pct": round(100 * float((d2 < 0.010).mean()), 1),
           "blue_median_mm": round(1000 * float(np.median(d2)), 1)}
    (root / "arm_fit.json").write_text(json.dumps(out))
    print(json.dumps(out, ensure_ascii=False))


def cmd_align(a) -> None:
    """프레임 없이 맞추기: 스캔에 찍힌 팔(파란 출력물)에 팔 모델을 겹쳐 폰 좌표 → 작업대 좌표를 정한다(길이 · 수평 돌림 · 옮김).
    팔은 어느 현장에서나 영상에 찍히고, 치수를 아는 물건이다. 위 방향과 높이 0은 작업대 면(가장 큰 평면)에서"""
    from scipy import ndimage  # noqa: PLC0415
    from scipy.optimize import minimize  # noqa: PLC0415
    from scipy.spatial import cKDTree  # noqa: PLC0415

    import phone_splat as PS  # noqa: PLC0415

    root = Path(a.dir)
    L = dict(np.load(a.links))
    g = np.load(root / "gauss.npz")
    op = 1 / (1 + np.exp(-g["opacities"].astype(float)))
    rgb = np.clip(0.5 + 0.28209479177387814 * g["sh0"][:, 0, :].astype(float), 0, 1)
    P = g["means"].astype(float)
    sj = json.loads((root / "sfm.json").read_text())
    w2c = np.array([v["world_to_cam"] for v in sj["views"]], float)
    cen = -np.einsum("nij,ni->nj", w2c[:, :3, :3], w2c[:, :3, 3])
    fwd = w2c[:, 2, :3]
    A_, b_ = np.zeros((3, 3)), np.zeros(3)
    for c, d in zip(cen, fwd):
        M = np.eye(3) - np.outer(d, d)
        A_ += M
        b_ += M @ c
    mid = np.linalg.solve(A_, b_)                                      # 카메라들이 바라보는 가운데
    rad = float(np.median(np.linalg.norm(cen - mid, axis=1)))
    solid = op > 0.5
    c0, n, share = PS.fit_plane(P[solid & (np.linalg.norm(P - mid, axis=1) < 1.2 * rad)], thr=0.006 * rad)
    if (cen.mean(0) - c0) @ n < 0:
        n = -n
    ex = np.cross(n, [1.0, 0.0, 0.0])
    ex /= np.linalg.norm(ex)
    R0 = np.stack([ex, np.cross(n, ex), n])
    Q = (P - c0) @ R0.T                                                # 폰 단위, 작업대 면이 z = 0
    # 팔: 작업대 위의 파란 가우시안 가운데 가장 큰 덩어리(가운데에서 가까운 것)
    cand = solid & blue(rgb) & (Q[:, 2] > 0.01 * rad) & (np.linalg.norm(Q[:, :2] - ((mid - c0) @ R0.T)[:2], axis=1) < 1.5 * rad)
    Bq = Q[cand]
    vox = 0.03 * rad
    ijk = np.floor((Bq - Bq.min(0)) / vox).astype(int)
    grid = np.zeros(ijk.max(0) + 1, bool)
    grid[tuple(ijk.T)] = True
    lab, nlab = ndimage.label(grid, structure=np.ones((3, 3, 3)))
    which = lab[tuple(ijk.T)]
    big = int(np.argmax(np.bincount(which, minlength=nlab + 1)[1:]) + 1)
    Bq = Bq[which == big]
    q0 = dict(REST if not a.joints else zip(JOINTS, a.joints))
    isb = L["C"][:, 2] > L["C"][:, 0] + 0.2
    sub = np.flatnonzero(isb)
    sub = sub[np.random.default_rng(0).choice(len(sub), min(9000, len(sub)), replace=False)]
    Lsub = {**L, "P": L["P"][sub], "L": L["L"][sub]}
    if len(Bq) > 12000:
        Bq = Bq[np.random.default_rng(1).choice(len(Bq), 12000, replace=False)]

    def place(x):                                                      # 폰(작업대 면) → 작업대 m
        s_, th = math.exp(x[0]), x[1]
        return (Bq * s_) @ axis_R([0, 0, 1], th).T + np.array([x[2], x[3], 0.0])

    def cost(x, q=None):
        Bt = place(x)
        M = arm_points(Lsub, fk(L, q or q0))
        d1, _ = cKDTree(Bt).query(M)
        d2, _ = cKDTree(M).query(Bt)
        return float(np.minimum(d1, 0.05).mean() + np.minimum(d2, 0.05).mean())

    Mrest = arm_points(Lsub, fk(L, q0))
    s0 = float(np.percentile(Mrest[:, 2], 98) / np.percentile(Bq[:, 2], 98))       # 팔 높이로 길이 배율의 첫 어림
    best = None
    for th in np.radians(np.arange(0, 360, 10)):                       # 수평 돌림은 한 바퀴를 훑어 시작점을 고른다
        t0 = Mrest[:, :2].mean(0) - (s0 * Bq[:, :2].mean(0)) @ axis_R([0, 0, 1], th)[:2, :2].T
        x = np.array([math.log(s0), th, t0[0], t0[1]])
        c = cost(x)
        if best is None or c < best[0]:
            best = (c, x)
    r = minimize(cost, best[1], method="Powell", options={"xtol": 1e-3, "ftol": 1e-6, "maxiter": 3000})

    def cost2(y):                                                      # 관절 각도 조금 풀어 준다(쉬는 자세가 정확히 그 값이 아닐 수 있다)
        return cost(y[:4], dict(zip(JOINTS, [q0["shoulder_pan"], *y[4:]])))   # 밑동 관절은 풀지 않는다: 수평 돌림과 구분되지 않는다
    y0 = np.concatenate([r.x, [q0[j] for j in JOINTS[1:]]])
    r2 = minimize(cost2, y0, method="Powell", options={"xtol": 1e-3, "ftol": 1e-6, "maxiter": 6000})
    x, qf = r2.x[:4], dict(zip(JOINTS, (round(float(v), 2) for v in [q0["shoulder_pan"], *r2.x[4:]])))
    arm_only = {"scale_mm_per_unit": round(math.exp(x[0]) * 1000.0, 2), "yaw_deg": round(math.degrees(x[1]), 2)}
    icp = None
    if a.map:
        # 2단계: 로봇이 그 자리에서 둘러보고 만든 지도의 점에 맞춘다. 팔은 작아(25cm) 길이를 5%쯤 틀린다(첫 판: 프레임 자리에서 8cm).
        # 책상 위로 솟은 점들끼리(두 지도 모두 책상 면은 z = 0), 길이 · 수평 돌림 · 옮김만. 프레임이 없어도 된다
        Pm = np.load(a.map)["P"].astype(float) / 1000.0
        Pm = Pm[(Pm[:, 2] > 0.008) & (Pm[:, 2] < 0.45) & (np.hypot(Pm[:, 0], Pm[:, 1]) < 0.55) & (np.hypot(Pm[:, 0], Pm[:, 1]) > 0.14)]
        Pm = Pm[np.random.default_rng(2).choice(len(Pm), min(20000, len(Pm)), replace=False)]
        tm = cKDTree(Pm)
        Qs = Q[solid & (Q[:, 2] > 0.02 * rad / 1.0 * 0.0 + 0.008 / math.exp(x[0]))]   # 책상 위로 솟은 가우시안(폰 단위)

        def cost3(z, cap=0.03):
            s_, th = math.exp(z[0]), z[1]
            T = (Qs * s_) @ axis_R([0, 0, 1], th).T + np.array([z[2], z[3], 0.0])
            r_ = np.hypot(T[:, 0], T[:, 1])
            T = T[(r_ < 0.6) & (r_ > 0.12) & (T[:, 2] < 0.47)]
            if len(T) < 500:
                return 1.0
            T = T[:: max(1, len(T) // 20000)]
            d1, _ = tm.query(T)
            d2_, _ = cKDTree(T).query(Pm)
            return float(np.minimum(d1, cap).mean() + np.minimum(d2_, cap).mean())
        c_before = cost3(x)
        # 넓게 → 좁게: 처음에는 8cm쯤 어긋나 있다. 멀리까지 끌어당기는 잣대(12cm)로 시작해 조여 간다. 단계마다 둘레 몇 곳에서도 시작해 본다
        for cap in (0.12, 0.06, 0.03, 0.015):
            cands = [x] + [x + np.array([ds, dth, 0.0, 0.0]) for ds in (-0.04, 0.04) for dth in np.radians((-3.0, 3.0))]
            sols = [minimize(cost3, c_, args=(cap,), method="Powell", options={"xtol": 1e-4, "ftol": 1e-7, "maxiter": 3000}) for c_ in cands]
            x = min(sols, key=lambda r_: r_.fun).x
        icp = {"cost_before": round(c_before, 5), "cost": round(cost3(x), 5), "map_points": int(len(Pm))}
    s_m, Rz = math.exp(x[0]), axis_R([0, 0, 1], x[1])
    M = arm_points(L, fk(L, qf))
    d2, _ = cKDTree(M).query(place(x))
    al = {"by": "arm+map" if icp else "arm", "arm_only": arm_only, "icp": icp, "scale_mm_per_unit": s_m * 1000.0, "R": (Rz @ R0).tolist(), "c0": c0.tolist(), "t_mm": [x[2] * 1000.0, x[3] * 1000.0, 0.0],
          "plane_share": round(share, 3), "arm_blue_points": int(len(Bq)), "blue_within_10mm_pct": round(100 * float((d2 < 0.010).mean()), 1),
          "blue_median_mm": round(1000 * float(np.median(d2)), 1), "cost": round(float(r2.fun), 5)}
    fit = {"joints_deg": qf, "base_yaw_deg": 0.0, "base_shift_mm": [0.0, 0.0], "cost": al["cost"], "blue_within_10mm_pct": al["blue_within_10mm_pct"],
           "blue_median_mm": al["blue_median_mm"]}
    old = root / "align.json"
    if old.exists() and json.loads(old.read_text()).get("by", "frame") != "arm" and not (root / "align_frame.json").exists():
        (root / "align_frame.json").write_text(old.read_text())        # 프레임으로 맞춘 것은 견주려고 남겨 둔다
    ref = root / "align_frame.json"
    if ref.exists():                                                   # 프레임으로 맞춘 것이 있으면 얼마나 다른지
        rf = json.loads(ref.read_text())
        pick = P[solid][:: max(1, int(solid.sum()) // 20000)]
        d = np.linalg.norm(PS.to_table_m(pick, al) - PS.to_table_m(pick, rf), axis=1) * 1000.0
        zone = np.linalg.norm(PS.to_table_m(pick, rf)[:, :2] - np.array([0.26, 0.03]), axis=1) < 0.6
        al["vs_frame"] = {"scale_ratio": round(al["scale_mm_per_unit"] / rf["scale_mm_per_unit"], 4), "diff_mm_median": round(float(np.median(d[zone])), 1),
                          "diff_mm_p95": round(float(np.percentile(d[zone], 95)), 1)}
    if not a.dry:
        old.write_text(json.dumps(al))
        (root / "arm_fit.json").write_text(json.dumps(fit))
    print(json.dumps({k: v for k, v in al.items() if k not in ("R", "c0")}, ensure_ascii=False), json.dumps(qf))


def quat_mul(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """wxyz 곱(a ⊗ b). a는 (4,) 또는 (N, 4)"""
    aw, ax, ay, az = np.moveaxis(np.broadcast_to(a, b.shape), -1, 0)
    bw, bx, by, bz = np.moveaxis(b, -1, 0)
    return np.stack([aw * bw - ax * bx - ay * by - az * bz, aw * bx + ax * bw + ay * bz - az * by,
                     aw * by - ax * bz + ay * bw + az * bx, aw * bz + ax * by - ay * bx + az * bw], -1)


def quat_of(R: np.ndarray) -> np.ndarray:
    from scipy.spatial.transform import Rotation  # noqa: PLC0415
    q = Rotation.from_matrix(R).as_quat()
    return q[..., [3, 0, 1, 2]]


def disc_quats(n: np.ndarray) -> np.ndarray:
    """법선 (N, 3) → 원판의 방향(로컬 z = 법선), wxyz"""
    z = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
    a = np.where(np.abs(z[:, :1]) < 0.9, np.array([[1.0, 0.0, 0.0]]), np.array([[0.0, 1.0, 0.0]]))
    x = np.cross(a, z)
    x /= np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-9)
    return quat_of(np.stack([x, np.cross(z, x), z], -1))


def look_at(eye, at) -> np.ndarray:
    eye, at = np.asarray(eye, float), np.asarray(at, float)
    f = (at - eye) / np.linalg.norm(at - eye)
    r = np.cross(f, [0.0, 0.0, 1.0])
    r /= np.linalg.norm(r)
    T = np.eye(4)
    T[:3, 0], T[:3, 1], T[:3, 2], T[:3, 3] = r, np.cross(f, r), f, eye
    return T


def cmd_render(a) -> None:
    import torch  # noqa: PLC0415
    from gsplat import rasterization  # noqa: PLC0415
    from PIL import Image  # noqa: PLC0415
    from scipy.spatial import cKDTree  # noqa: PLC0415

    import video_scan as VS  # noqa: PLC0415

    root, out = Path(a.dir), Path(a.out)
    for n_ in ("m1", "m2"):
        (out / n_).mkdir(parents=True, exist_ok=True)
    L = dict(np.load(a.links))
    fit = json.loads((root / "arm_fit.json").read_text())
    g, al, Pt, rgb, op = load_scan(root)
    s_m, Rt, c0, t_m = al["scale_mm_per_unit"] / 1000.0, np.array(al["R"]), np.array(al["c0"]), np.array(al["t_mm"]) / 1000.0
    Sh = np.eye(4)
    Sh[:2, 3] = np.array(fit["base_shift_mm"]) / 1000.0               # 스캔을 우리 좌표에 맞춘 것의 남은 어긋남(밑동 자리)
    T0 = [Sh @ T for T in fk(L, fit["joints_deg"])]                    # 스캔을 찍을 때의 마디 자세(작업대 m)
    M0 = arm_points(L, T0)
    zone = (np.hypot(Pt[:, 0] - 0.26, Pt[:, 1] - 0.03) < 0.85) & (Pt[:, 2] > -0.06) & (Pt[:, 2] < 0.7)
    zone &= (op > 0.1) & (np.exp(g["scales"].astype(float)).max(1) * s_m < 0.04)   # 옅은 것 · 큰 것(방 배경의 얼룩)은 뺀다
    d, j = cKDTree(M0).query(Pt)
    armz = (np.hypot(Pt[:, 0], Pt[:, 1]) < 0.45) & (Pt[:, 2] < 0.55)
    is_arm = zone & armz & (d < NEAR_M) & (op > 0.05)
    link = L["L"][j]
    is_arm &= ~((link == 0) & (Pt[:, 2] < 0.004))                      # 밑동 받침 아래의 책상 면은 바탕에 둔다
    ghost = zone & armz & ~is_arm & blue(rgb) & (Pt[:, 2] > 0.01)       # 팔에 붙지 못한 파란 조각(찍는 동안 움직인 겹)은 지운다
    base = zone & ~is_arm & ~ghost
    body_rgb = np.median(rgb[is_arm & blue(rgb)], axis=0)               # 실물 출력물의 색(스캔에서 잰 것)
    dev = "cuda"
    tt = lambda x: torch.tensor(np.ascontiguousarray(x), dtype=torch.float32, device=dev)  # noqa: E731
    B = {k: tt(g[k][base]) for k in ("means", "quats", "scales", "opacities", "sh0", "shN")}
    # 방법 2: 스캔에서 잘라 낸 팔(폰 좌표 그대로, 마디마다 강체로 옮긴다). 각도별 색은 뺀다(돌리면 방향이 어긋난다)
    A2 = {k: g[k][is_arm].astype(np.float64) for k in ("means", "quats", "scales", "opacities", "sh0")}
    A2["quats"] /= np.maximum(np.linalg.norm(A2["quats"], axis=1, keepdims=True), 1e-9)
    l2 = link[is_arm]
    # 방법 1: 모델 겉면 점을 원판으로. 색은 모델 색인데 파란 출력물만 스캔에서 잰 실물 색으로
    C1 = L["C"].astype(float).copy()
    isb = C1[:, 2] > C1[:, 0] + 0.2
    C1[isb] = body_rgb
    r1 = float(L["spacing"]) * 0.75 / s_m                               # 폰 단위
    sc1 = np.log(np.tile([r1, r1, 0.3 * r1], (len(C1), 1)))
    light = np.array([-0.35, -0.45, 0.82])
    light /= np.linalg.norm(light)
    F, tj, qj, _ = VS.load(Path(a.rec))
    W, H = a.width, a.height
    K = np.array([[a.focal, 0, W / 2], [0, a.focal, H / 2], [0, 0, 1.0]])
    Kt = tt(K)[None]
    bg = torch.tensor([0.90, 0.905, 0.915], device=dev)
    SH0 = 0.28209479177387814
    zN = torch.zeros((1, B["shN"].shape[1], 3), device=dev)
    log = []
    n = len(F) if not a.limit else min(a.limit, len(F))
    for i in range(n):
        q = dict(zip(JOINTS, VS.joints_at(F[i]["t_ms"], tj, qj)))
        Ts = [Sh @ T for T in fk(L, q)]
        # 카메라: 팔 뒤 왼쪽 위에서, 천천히 좌우로
        # --orbits가 있으면 녹화 길이 동안 그만큼 돈다(서라운드). 없으면 좌우로 흔든다
        az = math.radians(a.az + (360.0 * a.orbits * i / max(1, n - 1) if a.orbits else a.sway * math.sin(2 * math.pi * i / 400.0)))
        at = np.array(a.at)
        c2w = look_at(at + a.dist * np.array([math.cos(az) * math.cos(math.radians(a.el)), math.sin(az) * math.cos(math.radians(a.el)), math.sin(math.radians(a.el))]), at)
        Cp = np.eye(4)
        Cp[:3, :3] = Rt.T @ c2w[:3, :3]
        Cp[:3, 3] = Rt.T @ (c2w[:3, 3] - t_m) / s_m + c0
        vm = tt(np.linalg.inv(Cp))[None]
        # 방법 2의 팔
        m2 = np.zeros_like(A2["means"])
        q2 = np.zeros_like(A2["quats"])
        for k in range(len(Ts)):
            sel = l2 == k
            if not sel.any():
                continue
            Mt = Ts[k] @ np.linalg.inv(T0[k])                           # 작업대 좌표의 강체 이동
            Rp = Rt.T @ Mt[:3, :3] @ Rt
            tp = Rt.T @ (Mt[:3, :3] @ t_m + Mt[:3, 3] - t_m) / s_m
            m2[sel] = (A2["means"][sel] - c0) @ Rp.T + tp + c0
            q2[sel] = quat_mul(quat_of(Rp), A2["quats"][sel])
        # 방법 1의 팔
        m1 = np.zeros((len(C1), 3))
        n1 = np.zeros((len(C1), 3))
        for k in range(len(Ts)):
            sel = L["L"] == k
            m1[sel] = L["P"][sel] @ Ts[k][:3, :3].T + Ts[k][:3, 3]
            n1[sel] = L["N"][sel] @ Ts[k][:3, :3].T
        shade = 0.50 + 0.50 * np.clip(n1 @ light, 0, 1) + 0.12 * np.clip(n1[:, 2], 0, 1)
        col1 = np.clip(C1 * shade[:, None], 0, 1)
        m1p = (m1 - t_m) @ Rt / s_m + c0                                 # Rtᵀ(p − t)/s + c0
        q1 = disc_quats(n1 @ Rt)
        for name, mm, qq, sc, opa, sh0 in (("m1", m1p, q1, sc1, np.full(len(m1p), 4.0), ((col1 - 0.5) / SH0)[:, None, :]),
                                           ("m2", m2, q2, A2["scales"], A2["opacities"], A2["sh0"])):
            if a.only and name != a.only:
                continue
            means = torch.cat([B["means"], tt(mm)])
            quats = torch.cat([B["quats"], tt(qq)])
            scales = torch.cat([B["scales"], tt(sc)])
            opac = torch.cat([B["opacities"], tt(opa)])
            colors = torch.cat([torch.cat([B["sh0"], B["shN"]], 1), torch.cat([tt(sh0), zN.expand(len(mm), -1, -1)], 1)])
            with torch.no_grad():
                img, alpha, _ = rasterization(means, quats, torch.exp(scales), torch.sigmoid(opac), colors, vm, Kt, W, H, sh_degree=3, packed=False,
                                              near_plane=0.02 / s_m, far_plane=8.0 / s_m)
                im = (img[0] + (1 - alpha[0]) * bg).clamp(0, 1)
            Image.fromarray((im * 255).byte().cpu().numpy()).save(out / name / f"{i:04d}.jpg", quality=92)
        log.append({"i": i, "t_ms": F[i]["t_ms"], "joints_deg": {k: round(float(v), 2) for k, v in q.items()}, "world_to_cam": np.linalg.inv(c2w).tolist()})
        if i % 100 == 0:
            print(f"{i}/{n}", flush=True)
    (out / "frames.json").write_text(json.dumps({"frames": log, "K": K.tolist(), "size": [W, H], "base": int(base.sum()), "arm_cut": int(is_arm.sum()), "ghost_removed": int(ghost.sum()),
                                                 "model_discs": int(len(C1)), "body_rgb": [round(float(v), 3) for v in body_rgb], "fit": fit,
                                                 "per_link": {str(L["names"][k]): int((l2 == k).sum()) for k in range(len(L["names"]))}}, ensure_ascii=False))
    print(f"끝: 바탕 {int(base.sum()):,} · 잘라 낸 팔 {int(is_arm.sum()):,} · 지운 겹 {int(ghost.sum()):,} · 모델 원판 {len(C1):,}")


def cmd_single(a) -> None:
    """한 방법만 전체 화면으로(서라운드 영상). 로봇 지도의 각재·마디를 얹는다"""
    import subprocess  # noqa: PLC0415

    from PIL import Image, ImageDraw, ImageFont  # noqa: PLC0415

    import frame_fit as FF  # noqa: PLC0415
    import phone_splat as PS  # noqa: PLC0415

    out, rec = Path(a.dir), Path(a.rec)
    fj = json.loads((out / "frames.json").read_text())
    F = [json.loads(x) for x in (rec / "frames.jsonl").read_text().splitlines()]
    Kp, (W, H) = np.array(fj["K"], float), fj["size"]
    fr = FF.fit(np.load(a.map)["P"].astype(float)) if a.map else None
    font = "/System/Library/Fonts/Supplemental/AppleGothic.ttf"
    big, small = ImageFont.truetype(font, 40), ImageFont.truetype(font, 26)
    tmp = out / f"video_{a.method}"
    tmp.mkdir(exist_ok=True)
    rows = fj["frames"]
    t0 = rows[0]["t_ms"]
    for k, r in enumerate(rows):
        im = Image.open(out / a.method / f"{r['i']:04d}.jpg").convert("RGB")
        dr = ImageDraw.Draw(im, "RGBA")
        if fr is not None:
            PS.overlay_frame(dr, np.array(r["world_to_cam"], float), Kp, fr, width=max(2, W // 640), dot=max(6, W // 210))
        raw = Image.open(rec / "frames" / ("%06d.jpg" % F[r["i"]]["i"])).convert("RGB").rotate(180).resize((384, 240))
        im.paste(raw, (W - 384 - 24, 24))
        dr.rectangle([W - 384 - 24, 24, W - 24, 24 + 240], outline=(255, 255, 255, 255), width=3)
        dr.text((W - 384 - 20, 24 + 246), "그 순간 팔 카메라의 실제 영상", font=small, fill=(60, 66, 78, 255))
        j = r["joints_deg"]
        sub = f"{(r['t_ms'] - t0) / 1000:5.1f}초 · 밑동 {j['shoulder_pan']:6.1f}° 위팔 {j['shoulder_lift']:6.1f}° 아래팔 {j['elbow_flex']:5.1f}° 손목 {j['wrist_flex']:5.1f}°"
        bw = max(dr.textlength(a.title, font=big), dr.textlength(sub, font=small)) + 44
        dr.rounded_rectangle([24, 24, 24 + bw, 24 + 112], radius=14, fill=(255, 244, 214, 255))
        dr.text((44, 34), a.title, font=big, fill=(20, 30, 60, 255))
        dr.text((46, 88), sub, font=small, fill=(70, 76, 88, 255))
        im.save(tmp / f"{k:04d}.jpg", quality=93)
    fps = len(rows) / max(1e-6, (rows[-1]["t_ms"] - t0) / 1000.0)
    lst = tmp / "list.txt"
    lst.write_text("".join(f"file '{(tmp / f'{k:04d}.jpg').resolve()}'\nduration {1 / fps:.5f}\n" for k in range(len(rows))))
    enc = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    codec = ["-c:v", "libx264", "-crf", "18"] if "libx264" in enc else ["-c:v", "h264_videotoolbox", "-b:v", "14M"]
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-vf", f"fps={fps:.3f},format=yuv420p",
                    *codec, "-movflags", "+faststart", str(a.out)], check=True)
    print(f"영상 {a.out}: {len(rows) / fps:.1f}초 · {fps:.1f}장/초(실제 속도)")


def cmd_summary(a) -> None:
    """사전 스캔 한 벌의 요약(./x prescan의 끝). 맥에서"""
    d = Path(a.dir)
    al, tr, fit = (json.loads((d / f"{n}.json").read_text()) for n in ("align", "train", "arm_fit"))
    print(f"  사진 {tr['views']}장 · 가우시안 {tr['count']:,} · 남겨 둔 사진 {tr['held_psnr']}dB · 학습 {tr['train_s'] / 60:.1f}분")
    extra = f" · 기둥 어긋남 {al['post_resid_mm']}mm" if al.get("post_resid_mm") else ""
    print(f"  맞추기: {al.get('by', 'frame')} · 1단위 = {al['scale_mm_per_unit']:.1f}mm{extra}")
    print(f"  팔: 파란 부분의 {fit['blue_within_10mm_pct']}%가 모델 겉면 10mm 안 (85% 아래면 팔 자세·맞추기를 의심한다)")


def cmd_video(a) -> None:
    import subprocess  # noqa: PLC0415

    from PIL import Image, ImageDraw, ImageFont  # noqa: PLC0415

    out, rec = Path(a.dir), Path(a.rec)
    fj = json.loads((out / "frames.json").read_text())
    F = [json.loads(x) for x in (rec / "frames.jsonl").read_text().splitlines()]
    font = "/System/Library/Fonts/Supplemental/AppleGothic.ttf"
    big, small = ImageFont.truetype(font, 28), ImageFont.truetype(font, 19)
    W, H, HEAD = 960, 600, 64
    tmp = out / "video"
    tmp.mkdir(exist_ok=True)
    rows = fj["frames"]
    t0 = rows[0]["t_ms"]
    labels = (("m1", "방법 1 · 팔 모델에 실물 색", f"모델 겉면 원판 {fj['model_discs']:,}개 · 파란색은 스캔에서 잰 값"),
              ("m2", "방법 2 · 스캔에서 잘라 낸 사진 팔", f"스캔 가우시안 {fj['arm_cut']:,}개를 마디 여섯에 붙여 옮김"))
    for k, r in enumerate(rows):
        canvas = Image.new("RGB", (2 * W, H + HEAD + 34), (20, 22, 26))
        dr = ImageDraw.Draw(canvas)
        for c, (name, title, sub) in enumerate(labels):
            canvas.paste(Image.open(out / name / f"{r['i']:04d}.jpg").convert("RGB"), (c * W, HEAD))
            dr.rectangle([c * W, 0, (c + 1) * W, HEAD], fill=(255, 255, 255) if c == 0 else (255, 244, 214))
            dr.text((c * W + 16, 4), title, font=big, fill=(20, 30, 60))
            dr.text((c * W + 18, 38), sub, font=small, fill=(70, 76, 88))
        dr.line([(W, 0), (W, H + HEAD)], fill=(20, 22, 26), width=4)
        raw = Image.open(rec / "frames" / ("%06d.jpg" % F[r["i"]]["i"])).convert("RGB").rotate(180).resize((240, 150))
        canvas.paste(raw, (W - 120, HEAD + H - 150 - 10))
        dr.rectangle([W - 120, HEAD + H - 160, W + 120, HEAD + H - 10], outline=(255, 255, 255), width=2)
        j = r["joints_deg"]
        foot = (f"실물 둘러보기 녹화의 관절 기록 그대로 · {(r['t_ms'] - t0) / 1000:5.1f}초 · 밑동 {j['shoulder_pan']:6.1f}° 위팔 {j['shoulder_lift']:6.1f}° "
                f"아래팔 {j['elbow_flex']:5.1f}° 손목 {j['wrist_flex']:5.1f}° · 가운데 작은 창 = 그때 팔 카메라 영상 · 바탕 = 팔을 지운 사전 스캔")
        dr.text((16, HEAD + H + 6), foot, font=small, fill=(210, 214, 222))
        canvas.save(tmp / f"{k:04d}.jpg", quality=92)
    fps = len(rows) / max(1e-6, (rows[-1]["t_ms"] - t0) / 1000.0)
    lst = tmp / "list.txt"
    lst.write_text("".join(f"file '{(tmp / f'{k:04d}.jpg').resolve()}'\nduration {1 / fps:.5f}\n" for k in range(len(rows))))
    enc = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    codec = ["-c:v", "libx264", "-crf", "18"] if "libx264" in enc else ["-c:v", "h264_videotoolbox", "-b:v", "10M"]
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-vf", f"fps={fps:.3f},format=yuv420p,pad=ceil(iw/2)*2:ceil(ih/2)*2",
                    *codec, "-movflags", "+faststart", str(a.out)], check=True)
    print(f"영상 {a.out}: {len(rows) / fps:.1f}초 · {fps:.1f}장/초(실제 속도)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fit")
    f.add_argument("dir")
    f.add_argument("--links", default=str(ROOT / "data" / "phone" / "arm_links.npz"))
    al = sub.add_parser("align")
    al.add_argument("dir")
    al.add_argument("--links", default=str(ROOT / "data" / "phone" / "arm_links.npz"))
    al.add_argument("--joints", type=float, nargs=5, help="찍을 때의 관절 각(도, 밑동 · 위팔 · 아래팔 · 손목 · 손목 돌림). 없으면 쉬는 자세에서 시작해 맞춘다")
    al.add_argument("--map", help="로봇의 둘러보기 지도(world.py --dump). 있으면 팔로 맞춘 뒤 이 지도의 점에 정밀하게 맞춘다")
    al.add_argument("--dry", action="store_true", help="적지 않고 결과만 찍는다(프레임으로 맞춘 것과 견줄 때)")
    r = sub.add_parser("render")
    r.add_argument("dir")
    r.add_argument("--rec", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--links", default=str(ROOT / "data" / "phone" / "arm_links.npz"))
    r.add_argument("--az", type=float, default=-140.0, help="카메라 방위(도): 밑동에서 본 방향")
    r.add_argument("--el", type=float, default=30.0)
    r.add_argument("--dist", type=float, default=0.78)
    r.add_argument("--sway", type=float, default=22.0, help="좌우로 흔드는 폭(도)")
    r.add_argument("--limit", type=int, default=0)
    r.add_argument("--orbits", type=float, default=0.0, help="녹화 길이 동안 장면 둘레를 이만큼 돈다(서라운드)")
    r.add_argument("--at", type=float, nargs=3, default=[0.14, 0.02, 0.14], help="바라보는 점(작업대 m)")
    r.add_argument("--width", type=int, default=960)
    r.add_argument("--height", type=int, default=600)
    r.add_argument("--focal", type=float, default=820.0)
    r.add_argument("--only", choices=["m1", "m2"], help="한 방법만 그린다")
    v = sub.add_parser("video")
    v.add_argument("dir")
    v.add_argument("--rec", required=True)
    v.add_argument("--out", required=True)
    sm = sub.add_parser("summary")
    sm.add_argument("dir")
    sg = sub.add_parser("single")
    sg.add_argument("dir")
    sg.add_argument("--rec", required=True)
    sg.add_argument("--out", required=True)
    sg.add_argument("--method", default="m1")
    sg.add_argument("--map", help="로봇 지도(각재·마디를 얹는다)")
    sg.add_argument("--title", default="사전 스캔 + 움직이는 팔 모델")
    a = ap.parse_args()
    {"fit": cmd_fit, "align": cmd_align, "render": cmd_render, "video": cmd_video, "single": cmd_single, "summary": cmd_summary}[a.cmd](a)


if __name__ == "__main__":
    main()
