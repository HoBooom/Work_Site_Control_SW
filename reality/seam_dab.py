"""3D 이음선(frame_seam_labels seams.json) → 막대기 끝으로 세 점 찍고 들기 관절 경로(2026-12-12).
세 점 = 첫 선의 먼 끝 → 마디 → 둘째 선의 먼 끝. 점마다 위 lift mm → 닿음(touch_gap mm 위) → hold초 → 위.
  python reality/seam_dab.py <corners> --corner C1 --look -49.3,-79.1,42.1,76.7,-5.9 → <corners>/<corner>_dab.json
"""
import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import recon  # noqa: E402
from frame_rod import solve, tip_world  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("corners")
    ap.add_argument("--corner", default="C1")
    ap.add_argument("--look", required=True, help="바라보기 자세(관절 5개, 풀이 시작점)")
    ap.add_argument("--tip-px", default="588,380")
    ap.add_argument("--tip-depth", type=float, default=116.0)
    ap.add_argument("--tip-cam", default="", help="막대기 끝 카메라 좌표 x,y,z mm(손으로 대 본 평균). 주면 tip-px·depth 대신")
    ap.add_argument("--lift", type=float, default=30.0)
    ap.add_argument("--touch-gap", type=float, default=0.0, help="닿는 자세에서 끝을 이만큼 위에(mm, 처음엔 띄워 보기)")
    ap.add_argument("--hold", type=float, default=1.5)
    a = ap.parse_args()
    rig = recon.real_rig()
    S = json.load(open(os.path.join(a.corners, "seams.json"), encoding="utf-8"))
    seams = S[a.corner]["seams"]
    s1, s2 = seams[0], seams[1]
    node = np.array(S[a.corner]["node_mm"])
    pts = [np.array(s1["p1_mm"]), node, np.array(s2["p1_mm"])]
    xn = rig.rays(np.array([[float(v) for v in a.tip_px.split(",")]]))[0][:2]
    tip_cam = a.tip_depth * np.array([xn[0], xn[1], 1.0])
    if a.tip_cam:
        tip_cam = np.array([float(v) for v in a.tip_cam.split(",")])
    q = np.array([float(v) for v in a.look.split(",")])
    look = q.copy()
    path, kinds, dwell = [], [], []
    for i, P in enumerate(pts):
        # 팔이 거의 다 뻗는 자리라 시작점에 따라 위팔이 한계(0°)에 걸린다 → 여러 시작점 중 가장 잘 맞는 것
        seeds = [q, look, np.array([look[0], -79.0, 42.0, 77.0, look[4]]), np.array([look[0], -42.0, 31.0, 80.0, look[4]])]
        qt, et = min((solve(rig, s0, tip_cam, P + np.array([0, 0, a.touch_gap]), s0, w_ref=0.02) for s0 in seeds), key=lambda r: r[1])
        qu, eu = solve(rig, qt, tip_cam, P + np.array([0, 0, a.lift]), qt, w_ref=0.05)
        print("점 %d %s 닿음 %s(%.2fmm) 위 %s(%.2fmm)" % (i, P.round(1).tolist(), qt[:4].round(1).tolist(), et, qu[:4].round(1).tolist(), eu))
        for qq, kd, dw in ((qu, "lift", 0.0), (qt, "touch", a.hold), (qu, "lift", 0.0)):
            path.append([round(float(v), 2) for v in qq])
            kinds.append(kd)
            dwell.append(dw)
        q = qt
    n = len(path)
    out = {a.corner: {"look_deg": path[0], "path": {"joints_path": path, "kinds": kinds, "dwell_s": dwell, "seam": ["%s-dab" % a.corner] * n,
           "order": ["%s-dab" % a.corner], "ok": True, "vis": None},
           "dab": {"points_mm": [p.round(2).tolist() for p in pts], "tip_px": a.tip_px, "tip_depth_mm": a.tip_depth, "tip_cam_mm": tip_cam.round(1).tolist(), "lift_mm": a.lift, "touch_gap_mm": a.touch_gap}}}
    f = os.path.join(a.corners, "%s_dab.json" % a.corner)
    json.dump(out, open(f, "w", encoding="utf-8"), ensure_ascii=False)
    print("경로 %d점 → %s" % (n, f))


if __name__ == "__main__":
    main()
