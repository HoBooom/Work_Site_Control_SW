"""둘러보기 뒤 대상(연결핀)을 바라보는 팔 자세(ADR 0029). numpy + scipy, world.py가 지도를 세운 뒤 부른다.

  solve(rig, A, aim_mm, q0)  → 관절 각(모델 이름, deg)과 그 자세의 카메라 자리·거리·기운 각, 못 찾으면 None

바라보는 점(aim, 작업대 좌표 mm)이 손목 카메라 영상 가운데에 오고, 카메라가 그 점에서 DIST_MM 떨어져
DOWN_DEG만큼 내려다보는 자세를 찾는다. 손목 돌림(wrist_roll)은 시작 자세 그대로 둔다(영상이 돌지 않게).

관절은 둘러보기가 실제로 다닌 범위 안에서만 고른다(BOUNDS: 위팔·아래팔은 둘러보기 자세 둘 사이, 손목은 위·아래 줄 사이).
팔이 그 자세로 가는 길도 둘러보기와 같다(arm_scan.look_route: 둘러보기 자세로 서서 → 밑동 → 그 자세). 그래서 처음 가 보는 자세가 아니다.
팔 마디(손목·카메라)가 작업대 위 MIN_LINK_MM보다 낮으면 버린다.
"""
from __future__ import annotations

import math

import numpy as np

JOINTS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll")
# 둘러보기가 다닌 범위(tools/arm-bridge/arm_scan.py: 서는 자세 위팔 −79·아래팔 41, 높은 자세 −50·−15, 손목 25~92)
BOUNDS = np.array([[-90.0, 90.0], [-79.0, -50.0], [-15.0, 41.0], [25.0, 92.0]])
DIST_MM = (190.0, 230.0, 270.0, 160.0)  # 앞의 것부터: 핀(약 45mm)이 화면 세로의 1/4쯤
DOWN_DEG = 45.0
MAX_CENTER_PX = 40.0
MAX_DIST_ERR_MM = 50.0
MIN_CAM_MM = 70.0   # 카메라 높이(작업대 위)
MIN_LINK_MM = 30.0  # 손목 마디 높이


def link_points_mm(arm, q_deg: dict, rig_p: np.ndarray | None = None) -> np.ndarray:
    """관절 마디 자리들(밑동 좌표 mm). kinematics.Arm.camera_gl과 같은 사슬을 따라가며 관절마다 자리를 남긴다"""
    import kinematics as KM  # noqa: PLC0415

    q = dict(q_deg)
    if rig_p is not None:
        q["shoulder_lift"] += float(rig_p[0])
        q["elbow_flex"] += float(rig_p[1])
    T = np.eye(4)
    out = []
    for c in arm.chain:
        T = T @ KM._tf(KM.quat_to_R(c["quat_wxyz"]), c["pos"])
        if c.get("joint"):
            p = np.asarray(c["anchor"], float)
            R = KM.axis_angle(c["axis"], math.radians(q[c["joint"]]))
            T = T @ KM._tf(R, p - R @ p)
            out.append((T @ np.r_[p, 1.0])[:3])
    return np.array(out) * 1000.0


def _q(x, roll: float) -> dict:
    return dict(zip(JOINTS, [float(v) for v in x] + [float(roll)]))


def measure(rig, A: np.ndarray, aim: np.ndarray, q: dict) -> dict:
    """그 자세에서 본 바라보는 점: 영상 자리(px), 거리, 광축이 내려다보는 각, 카메라·마디 높이(작업대 좌표)"""
    T = A @ rig.pose(q)
    R, t = T[:3, :3], T[:3, 3]
    Pc = R.T @ (aim - t)
    px = rig.project(Pc[None])[0] if Pc[2] > 1.0 else np.array([1e4, 1e4])
    zc = R[:, 2]
    links = (A[:3, :3] @ link_points_mm(rig.arm, q, rig.p).T).T + A[:3, 3]
    return {"px": px, "front": float(Pc[2]), "dist": float(np.linalg.norm(aim - t)), "down": math.degrees(math.asin(max(-1.0, min(1.0, -zc[2])))),
            "cam": t, "link_min": float(links[2:, 2].min()) if len(links) > 2 else float("inf")}


def _residual(x, rig, A, aim, roll, d, down):
    m = measure(rig, A, aim, _q(x, roll))
    c = np.array(rig.size, float) / 2.0
    e = (m["px"] - c) / 40.0 if m["front"] > 1.0 else np.array([50.0, 50.0])
    return np.r_[e, (m["dist"] - d) / 25.0, (m["down"] - down) / 15.0,
                 max(0.0, MIN_CAM_MM - m["cam"][2]) / 5.0, max(0.0, MIN_LINK_MM - m["link_min"]) / 5.0]


def solve(rig, A: np.ndarray, aim_mm, q0: dict, dists=DIST_MM, down: float = DOWN_DEG) -> dict | None:
    """aim_mm(작업대 좌표)을 바라보는 자세. q0 = 지금(시작) 자세(손목 돌림을 그대로 쓴다)"""
    from scipy.optimize import least_squares  # noqa: PLC0415

    aim = np.asarray(aim_mm, float)
    roll = float(q0["wrist_roll"])
    lo, hi = BOUNDS[:, 0], BOUNDS[:, 1]
    # 처음 값: 거친 격자에서 비용이 작은 것 몇 개
    grid = [np.array([p, l, e, w]) for p in np.arange(-90.0, 91.0, 6.0) for l, e in ((-79.0, 41.0), (-64.0, 13.0), (-50.0, -15.0))
            for w in (60.0, 76.0, 92.0)]
    for d in dists:
        cost = [float(np.sum(_residual(x, rig, A, aim, roll, d, down) ** 2)) for x in grid]
        best = None
        for k in np.argsort(cost)[:4]:
            r = least_squares(_residual, grid[k], bounds=(lo, hi), args=(rig, A, aim, roll, d, down), x_scale=10.0, max_nfev=200)
            if best is None or r.cost < best.cost:
                best = r
        q = _q(best.x, roll)
        m = measure(rig, A, aim, q)
        err = float(np.linalg.norm(m["px"] - np.array(rig.size, float) / 2.0))
        if (m["front"] > 1.0 and err <= MAX_CENTER_PX and abs(m["dist"] - d) <= MAX_DIST_ERR_MM
                and m["cam"][2] >= MIN_CAM_MM and m["link_min"] >= MIN_LINK_MM):
            return {"joints_deg": {k: round(v, 2) for k, v in q.items()}, "camera_mm": m["cam"], "distance_mm": round(m["dist"], 1),
                    "down_deg": round(m["down"], 1), "center_err_px": round(err, 1), "want_mm": d}
    return None
