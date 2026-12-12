"""손으로 가르친 막대기 경로(teach_capture.py points.jsonl)를 되짚는 관절 경로로(2026-12-12).
가르친 점은 끝이 닿아 있다: 끝을 막대기 축 방향으로 hover_mm 물린 자리에 오게 관절을 다시 풀고(가르친 각 근처에서), 사이를 잘게 잇는다.
바라보기(접근) 자세 = 첫 점에서 approach_mm 더 물린 자리.
  python reality/teach_replay.py points.jsonl --corner C1 --drop 3 --hover 8 → teach_traces.json
"""
import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import recon  # noqa: E402
from frame_rod import solve, tip_world  # noqa: E402
from frame_trace import JOINTS  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("points")
    ap.add_argument("--corner", default="C1")
    ap.add_argument("--drop", default="", help="뺄 점 번호(쉼표)")
    ap.add_argument("--tip-px", default="602,455")
    ap.add_argument("--tip-depth", type=float, default=100.0)
    ap.add_argument("--hover", type=float, default=8.0)
    ap.add_argument("--approach", type=float, default=40.0)
    ap.add_argument("--step-deg", type=float, default=0.5)
    ap.add_argument("--out", default="teach_traces.json")
    ap.add_argument("--rod-dir", default="0.86,0.51", help="원본 영상에서 끝 → 막대기 뿌리 방향")
    ap.add_argument("--waypoint", action="store_true", help="사이를 잇지 않고 가르친 점만(브리지 waypoint 모드와 함께)")
    a = ap.parse_args()
    rig = recon.real_rig()
    drop = {int(x) for x in a.drop.split(",") if x}
    P = [json.loads(l) for l in open(a.points)]
    P = [p for p in P if p["k"] not in drop]
    xn = rig.rays(np.array([[float(v) for v in a.tip_px.split(",")]]))[0][:2]
    tip_cam = a.tip_depth * np.array([xn[0], xn[1], 1.0])
    axis_cam = tip_cam / np.linalg.norm(tip_cam)
    hov, touch = [], []
    for p in P:
        q = np.array(p["q"], float)
        T = rig.pose(dict(zip(JOINTS, q)))
        t = tip_world(rig, q, tip_cam)
        ax = T[:3, :3] @ axis_cam
        touch.append(t)
        qh, e = solve(rig, q, tip_cam, t - a.hover * ax, q, w_ref=0.05)
        hov.append(qh)
        print("점 %d 끝 %s → %.0fmm 물림, 맞춤 %.2fmm, 관절 차이 %.1f°" % (p["k"], t.round(1), a.hover, e, np.abs(qh[:4] - q[:4]).max()))
    T0 = rig.pose(dict(zip(JOINTS, hov[0])))
    ax0 = T0[:3, :3] @ axis_cam
    look, e = solve(rig, hov[0], tip_cam, tip_world(rig, hov[0], tip_cam) - a.approach * ax0, hov[0], w_ref=0.05)
    path = [hov[0]]
    for qa, qb in zip(hov, hov[1:]):
        if a.waypoint:
            path.append(qb)
            continue
        n = max(1, int(np.ceil(np.abs(qb[:4] - qa[:4]).max() / a.step_deg)))
        path += [qa + (qb - qa) * (i / n) for i in range(1, n + 1)]
    path = [[round(float(v), 2) for v in q] for q in path]
    n = len(path)
    vis = None
    if a.waypoint and all(p.get("file") for p in P):
        # 사진 보정용: 가르친 사진(MIC 경로), 화면 가운데 장면 점이 관절 1°에 몇 px 움직이나(2×4, 대고 있던 깊이에 장면이 있다고 본다)
        center = np.array([520.0, 260.0])
        cn = rig.rays(center[None])[0][:2]
        Js = []
        for p, qh in zip(P, hov):
            q = np.array(p["q"], float)
            T = rig.pose(dict(zip(JOINTS, q)))
            z = (T[:3, :3].T @ (touch[len(Js)] - T[:3, 3]))[2]
            X = T[:3, :3] @ (z * np.array([cn[0], cn[1], 1.0])) + T[:3, 3]

            def px(qq):
                Tq = rig.pose(dict(zip(JOINTS, qq)))
                return rig.project((Tq[:3, :3].T @ (X - Tq[:3, 3]))[None])[0]
            J = np.zeros((2, 4))
            for j in range(4):
                d = np.zeros(5)
                d[j] = 0.5
                J[:, j] = (px(qh + d) - px(qh - d)) / 1.0
            Js.append(J.round(2).tolist())
        vis = {"ref": [p["file"] for p in P], "J": Js, "tip_px": [float(v) for v in a.tip_px.split(",")], "rod_dir": [float(v) for v in a.rod_dir.split(",")], "center": center.tolist()}
    out = {a.corner: {"look_deg": [round(float(v), 2) for v in look], "path": {"joints_path": path, "kinds": ["weld"] * n, "seam": ["%s-teach" % a.corner] * n,
           "order": ["%s-teach" % a.corner], "ok": True, "vis": vis}, "teach": {"points": P, "touch_mm": [t.round(2).tolist() for t in touch], "hover_mm": a.hover,
           "tip_px": a.tip_px, "tip_depth_mm": a.tip_depth}}}
    json.dump(out, open(a.out, "w", encoding="utf-8"), ensure_ascii=False)
    print("경로 %d점, 접근 자세 %s, 첫 점까지 %.1f° → %s" % (n, out[a.corner]["look_deg"], np.abs(np.array(path[0][:4]) - look[:4]).max(), a.out))


if __name__ == "__main__":
    main()
