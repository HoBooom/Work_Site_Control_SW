"""조그로 가르친 닿는 자세들 → 세 점 찍고 들기 경로(2026-12-12). 닿는 자세는 가르친 관절 값 그대로(힘 준 처짐까지 같다),
위로 들기만 모델로: 그 자세에서 막대기 끝을 작업대 위로 lift mm 옮기는 관절(짧은 상대 이동이라 모델 오차가 작다).
  python reality/jog_dab.py <tip x,y,z mm> <저장 json …> [--lift 30 --hold 1.5] → stdout 경로 JSON
"""
import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import recon  # noqa: E402
from frame_rod import JOINTS, solve, tip_world  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("tip")
ap.add_argument("snaps", nargs="+")
ap.add_argument("--lift", type=float, default=30.0)
ap.add_argument("--hold", type=float, default=1.5)
ap.add_argument("--out", required=True)
ap.add_argument("--refs", default="", help="닿는 자세마다 가르친 사진(MIC 경로, 쉼표). 주면 닿은 뒤 사진을 견줘 관절을 고친다(arm_scan._vis_fix)")
ap.add_argument("--tip-px", default="588,381")
ap.add_argument("--descend", type=float, default=0.0, help="0보다 크면 닿는 자세까지 천천히 내려가 부하가 이만큼(퍼센트) 바뀌면 멈춘다")
ap.add_argument("--rod-dir", default="0.97,0.26", help="원본 영상에서 끝 → 막대기 뿌리 방향")
a = ap.parse_args()
rig = recon.real_rig()
tip = np.array([float(v) for v in a.tip.split(",")])
path, kinds, dwell, refs, Js, desc = [], [], [], [], [], []
refl = a.refs.split(",") if a.refs else []
center = np.array([520.0, 260.0])
cn = rig.rays(center[None])[0][:2]


def jac(q):
    """화면 가운데 장면 점(막대기 끝 깊이)이 관절 1°에 몇 px 움직이나(2×4)"""
    T = rig.pose(dict(zip(JOINTS, q)))
    X = T[:3, :3] @ (tip[2] * np.array([cn[0], cn[1], 1.0])) + T[:3, 3]

    def px(qq):
        Tq = rig.pose(dict(zip(JOINTS, qq)))
        return rig.project((Tq[:3, :3].T @ (X - Tq[:3, 3]))[None])[0]
    J = np.zeros((2, 4))
    for j in range(4):
        d = np.zeros(5)
        d[j] = 0.5
        J[:, j] = px(q + d) - px(q - d)
    return J.round(2).tolist()
for n_, f in enumerate(a.snaps):
    jd = json.load(open(f, encoding="utf-8"))["joints_deg"]
    q = np.array([jd[k] for k in JOINTS], float)
    if abs(q[4]) > 200:  # 손목 돌림 읽기 오류(2872°)
        q[4] = -6.15
    up, e = solve(rig, q, tip, tip_world(rig, q, tip) + np.array([0, 0, a.lift]), q, w_ref=0.05)
    print("%s 닿음 %s 위 %s (%.2fmm)" % (os.path.basename(f), q[:4].round(2).tolist(), up[:4].round(2).tolist(), e), file=sys.stderr)
    for qq, kd, dw in ((up, "lift", 0.0), (q, "touch", a.hold), (up, "lift", 0.0)):
        path.append([round(float(v), 2) for v in qq])
        kinds.append(kd)
        dwell.append(dw)
        refs.append(refl[n_] if kd == "touch" and refl else None)
        desc.append({"from": 0.6, "extra": 0.3, "step_deg": 0.25, "jump": a.descend, "lag_deg": 0.8} if kd == "touch" and a.descend > 0 else None)
        Js.append(jac(q) if kd == "touch" and refl else None)
n = len(path)
vis = {"ref": refs, "J": Js, "tip_px": [float(v) for v in a.tip_px.split(",")], "rod_dir": [float(v) for v in a.rod_dir.split(",")],
       "center": center.tolist()} if refl else None
out = {"C1": {"look_deg": path[0], "path": {"joints_path": path, "kinds": kinds, "dwell_s": dwell, "seam": ["C1-jog"] * n, "order": ["C1-jog"],
       "ok": True, "vis": vis, "descend": desc if a.descend > 0 else None}, "jog": {"snaps": [os.path.basename(f) for f in a.snaps], "tip_cam_mm": tip.tolist(), "lift_mm": a.lift}}}
json.dump(out, open(a.out, "w", encoding="utf-8"), ensure_ascii=False)
print("경로 %d점 → %s" % (n, a.out), file=sys.stderr)
