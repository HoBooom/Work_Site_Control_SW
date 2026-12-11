"""프레임 모서리 용접선 → 레이저 따라가기 관절 경로(2026-12-11, 브랜치 scan-upper-view).

용접선(frame_seam_labels.py의 seams.json: 모서리마다 마디 + 선 셋)의 점마다 레이저 줄기가 그 점을 지나는 관절 각을 푼다.
움직이는 관절은 밑동·손목 굽힘 둘뿐이고 위팔·아래팔·손목 돌림은 모서리 바라보기 자세 그대로다. 밑동·손목은 둘러보기가 다닌 범위 안.
그래서 팔이 프레임에 둘러보기 때보다 다가가지 않는다(거리는 줄기를 따라 저절로 정해진다, 약 18~20cm).
레이저 줄기 = 둘러보기 작업대 점들로 맞춘 것(weld_path.beam_from_views, 실물 30.2mm·0.48px).

  python reality/frame_trace.py <corners 폴더> [--step-mm 2]  → <corners>/traces.json (모서리별 look 자세와 선별 joints_path)
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import recon  # noqa: E402
import weld_path as WP  # noqa: E402

JOINTS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll")
BEAM = {"x_inf": np.array([-0.02167, 0.0575]), "b_mm": np.array([29.71161, 5.67955])}  # 2026-12-11 17:22 둘러보기(24점, 0.48px)
PAN = (-90.0, 90.0)
WRIST = (25.5, 50.7)  # frame 둘러보기가 다닌 손목 굽힘
MAX_PERP_MM = 0.5


def beam_at(rig, q: dict):
    return WP.beam_world(rig, np.eye(4), BEAM, q)


def perp(rig, q, p):
    o, d = beam_at(rig, q)
    w = p - o
    a = float(w @ d)
    return float(np.linalg.norm(w - a * d)), a


def solve(rig, base: dict, p: np.ndarray, x0):
    from scipy.optimize import least_squares

    def res(x):
        q = dict(base, shoulder_pan=float(x[0]), wrist_flex=float(x[1]))
        o, d = beam_at(rig, q)
        w = p - o
        return (w - (w @ d) * d) / 0.2

    r = least_squares(res, x0, bounds=([PAN[0], WRIST[0]], [PAN[1], WRIST[1]]), x_scale=2.0, max_nfev=200)
    q = dict(base, shoulder_pan=float(r.x[0]), wrist_flex=float(r.x[1]))
    e, along = perp(rig, q, p)
    T = rig.pose(q)
    Pc = T[:3, :3].T @ (p - T[:3, 3])
    px = rig.project(Pc[None])[0]
    return r.x, q, e, along, px


def corner_path(rig, look: dict, S: dict, step_mm: float = 2.0, move_step_mm: float = 3.0) -> dict:
    """모서리 하나를 한 번에 이어 가는 레이저 경로. 선마다 사람이 그은 방향(start: node·end)으로 용접하고,
    다음 선의 시작점이 지금 자리와 다르면 레이저를 프레임 위에 둔 채 앞 선을 따라 마디로 돌아가서 간다(바라보기 자세로 물러나지 않는다:
    2026-12-11 실물에서 선마다 물러났다 다시 오느라 밑동이 6° 흔들려 레이저가 천장으로 나갔다).
    돌려주는 값: joints_path, kinds(weld·move), seam(점마다 선 id), t_mm(그 선 위 마디에서 거리), order"""
    node = np.array(S["node_mm"], float)
    pts, kinds, sids, ts, order = [], [], [], [], []

    def run(sid, A, B, kind, step):
        L = float(np.linalg.norm(B - A))
        n = max(2, int(math.ceil(L / step)) + 1)
        for i, t in enumerate(np.linspace(0, 1, n)):
            if pts and i == 0 and np.linalg.norm(pts[-1] - A) < 0.5:
                continue  # 앞 구간 끝과 같은 점
            pts.append(A + t * (B - A))
            kinds.append(kind)
            sids.append(sid)
            ts.append(None)
    cur = None
    prev_far = None
    for s in S["seams"]:
        far = np.array(s["p1_mm"], float)
        start, end = (node, far) if s.get("start", "node") == "node" else (far, node)
        if cur is not None and np.linalg.norm(cur - start) > 0.5:
            if np.linalg.norm(cur - node) > 0.5:  # 앞 선 바깥 끝 → 마디(앞 선을 따라)
                run(prev_sid, cur, node, "move", move_step_mm)
            if np.linalg.norm(start - node) > 0.5:  # 마디 → 이 선 바깥 끝(이 선을 따라)
                run(s["id"], node, start, "move", move_step_mm)
        run(s["id"], start, end, "weld", step_mm)
        order.append("%s(%s→%s)" % (s["id"], "마디" if start is node else "끝", "마디" if end is node else "끝"))
        cur, prev_sid = end, s["id"]
    x = np.array([look["shoulder_pan"], look["wrist_flex"]])
    path, worst, pxs, alongs = [], 0.0, [], []
    for p in pts:
        x, q, e, along, px = solve(rig, look, p, x)
        path.append([round(q[j], 2) for j in JOINTS])
        worst = max(worst, e)
        pxs.append(px)
        alongs.append(along)
    pxs = np.array(pxs)
    inside = bool(np.all((pxs[:, 0] > 20) & (pxs[:, 0] < rig.size[0] - 20) & (pxs[:, 1] > 20) & (pxs[:, 1] < rig.size[1] - 20)))
    jump = float(np.abs(np.diff(np.array(path), axis=0)).max())
    return {"joints_path": path, "kinds": kinds, "laser_px": [[round(float(v), 1) for v in p] for p in pxs], "seam": sids, "points_mm": [p.round(1).tolist() for p in pts], "order": order,
            "max_perp_mm": round(worst, 2), "max_step_deg": round(jump, 2), "laser_in_image": inside,
            "standoff_mm": [round(min(alongs), 1), round(max(alongs), 1)], "ok": worst <= MAX_PERP_MM and inside}


def beam_px(rig, depths=(40, 50, 60, 70, 85, 100, 120, 140, 160, 180, 200, 230, 260, 300, 350, 420, 500)):
    """레이저 줄기가 영상에 비치는 꺾은선(원본 px, 렌즈 휨 포함). 점은 거리만 바뀌면 이 위로만 움직인다. 브리지가 점을 고를 때 쓴다"""
    x0, b = np.asarray(BEAM["x_inf"], float), np.asarray(BEAM["b_mm"], float)
    P = np.array([[*(x0 + b / z), 1.0] for z in depths]) * np.array(depths, float)[:, None]
    return [[round(float(u), 1), round(float(v), 1)] for u, v in rig.project(P)]


def node_px(rig, q: dict, P) -> np.ndarray:
    T = rig.pose(q)
    return rig.project((T[:3, :3].T @ (np.asarray(P, float) - T[:3, 3]))[None])[0]


def align_data(rig, q_ref: dict, node_mm, corner: str) -> dict:
    """따라가기 전 맞추기(MIC run_traces): 기준 영상(<corner>.jpg, 그 관절 각 q_ref)에서 마디가 비친 자리와,
    관절 1°마다 그 자리가 영상에서 움직이는 양 J(2×4: 밑동·위팔·아래팔·손목 굽힘). MIC는 이 숫자만으로
    '지금 영상이 기준과 어긋난 양 − 관절 각 차이로 생긴 몫 = 세상(프레임·받침)이 움직인 몫'을 내고 밑동·손목을 그만큼 고친다"""
    c0 = node_px(rig, q_ref, node_mm)
    Jm = []
    for j in JOINTS[:4]:
        q = dict(q_ref)
        q[j] += 0.5
        Jm.append((node_px(rig, q, node_mm) - c0) / 0.5)
    T = rig.pose(q_ref)
    depth = float((T[:3, :3].T @ (np.asarray(node_mm, float) - T[:3, 3]))[2])
    return {"ref_image": corner + ".jpg", "q_ref": [round(q_ref[j], 2) for j in JOINTS], "node_px": [round(float(v), 1) for v in c0],
            "J_px_per_deg": np.array(Jm).T.round(3).tolist(), "node_depth_mm": round(depth, 1), "mm_per_px": round(depth / rig.f(), 3)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--step-mm", type=float, default=2.0)
    a = ap.parse_args()
    rig = recon.real_rig()
    seams = json.load(open(os.path.join(a.folder, "seams.json"), encoding="utf-8"))
    out = {}
    for corner, S in seams.items():
        look = json.load(open(os.path.join(a.folder, corner + ".json"), encoding="utf-8"))["joints_deg"]
        x = np.array([look["shoulder_pan"], look["wrist_flex"]])
        lines = []
        for s in S["seams"]:
            P0, P1 = np.array(s["p0_mm"]), np.array(s["p1_mm"])
            n = max(2, int(math.ceil(np.linalg.norm(P1 - P0) / a.step_mm)) + 1)
            path, worst, alongs, pxs = [], 0.0, [], []
            xk = x.copy()
            for t in np.linspace(0, 1, n):
                xk, q, e, along, px = solve(rig, look, P0 + t * (P1 - P0), xk)
                path.append([round(q[j], 2) for j in JOINTS])
                worst, alongs = max(worst, e), alongs + [along]
                pxs.append(px)
            pxs = np.array(pxs)
            inside = bool(np.all((pxs[:, 0] > 20) & (pxs[:, 0] < rig.size[0] - 20) & (pxs[:, 1] > 20) & (pxs[:, 1] < rig.size[1] - 20)))
            jump = float(np.abs(np.diff(np.array(path), axis=0)).max()) if len(path) > 1 else 0.0
            ok = worst <= MAX_PERP_MM and inside
            lines.append({"id": s["id"], "points": n, "length_mm": s["length_mm"], "joints_path": path, "max_perp_mm": round(worst, 2),
                          "standoff_mm": [round(min(alongs), 1), round(max(alongs), 1)], "max_step_deg": round(jump, 2),
                          "laser_in_image": inside, "ok": ok})
            print("%s %s 점 %d 줄기 비킴 최대 %.2fmm 거리 %.0f~%.0fmm 한 걸음 %.2f° 영상 안 %s → %s" % (
                corner, s["id"], n, worst, min(alongs), max(alongs), jump, inside, "OK" if ok else "안 됨"))
        out[corner] = {"look_deg": [round(look[j], 2) for j in JOINTS], "lines": lines, "beam_px": beam_px(rig),
                       "path": corner_path(rig, look, S, a.step_mm), "align": align_data(rig, look, S["node_mm"], corner)}
        cp = out[corner]["path"]
        print("%s 이어 가는 경로: 점 %d(용접 %d·옮김 %d), 줄기 비킴 최대 %.2fmm, 한 걸음 최대 %.2f°, 영상 안 %s, 순서 %s" % (
            corner, len(cp["joints_path"]), cp["kinds"].count("weld"), cp["kinds"].count("move"), cp["max_perp_mm"], cp["max_step_deg"],
            cp["laser_in_image"], " → ".join(cp["order"])))
    json.dump(out, open(os.path.join(a.folder, "traces.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
