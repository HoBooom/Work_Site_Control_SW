"""레이저 대신 막대기 끝으로 용접 경로 짚기(2026-12-12, scan-upper-view).

막대기는 카메라에 붙어 있어 끝은 카메라 좌표의 한 점 tip_cam이다(영상 픽셀 + 거리). 레이저는 빛줄기가 이음선을 '지나가기'만 하면 돼서
밑동·손목만 풀었지만, 막대기는 끝이 그 점에 '있어야' 해서 밑동·위팔·아래팔·손목 굽힘 넷을 푼다(돌림은 쥔다).
hover_mm: 이음선 점에서 바라보기 카메라 쪽으로 이만큼 떨어진 곳을 짚는다(막대기가 헐겁게 달려 닿으면 밀린다).

  python reality/frame_rod.py <traces.json> --corner C2 --tip-px 589,344 --tip-depth 155 --hover 15 → <traces>_rod.json
"""
import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import recon  # noqa: E402
from frame_trace import JOINTS  # noqa: E402

LIM = {"shoulder_pan": (-90, 90), "shoulder_lift": (-100, 0), "elbow_flex": (-60, 60), "wrist_flex": (0, 100)}


def tip_world(rig, q, tip_cam):
    T = rig.pose(dict(zip(JOINTS, q)))
    return T[:3, :3] @ tip_cam + T[:3, 3]


def solve(rig, q0, tip_cam, P, q_ref, w_ref=0.02):
    q = np.array(q0, float)
    for _ in range(30):
        r = tip_world(rig, q, tip_cam) - P
        J = np.zeros((3, 4))
        for j in range(4):
            dq = q.copy()
            dq[j] += 0.05
            J[:, j] = (tip_world(rig, dq, tip_cam) - tip_world(rig, q, tip_cam)) / 0.05
        A = np.vstack([J, np.sqrt(w_ref) * np.eye(4)])
        b = np.concatenate([-r, -np.sqrt(w_ref) * (q[:4] - q_ref[:4])])
        step = np.linalg.lstsq(A, b, rcond=None)[0]
        q[:4] += np.clip(step, -3, 3)
        for j, n in enumerate(JOINTS[:4]):
            q[j] = min(max(q[j], LIM[n][0]), LIM[n][1])
        if np.abs(step).max() < 1e-3:
            break
    return q, float(np.linalg.norm(tip_world(rig, q, tip_cam) - P))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("traces")
    ap.add_argument("--corner", default="C2")
    ap.add_argument("--tip-px", default="602,455")  # 2026-12-12 손으로 닿게 한 두 번(605,470 · 600,440)
    ap.add_argument("--tip-depth", type=float, default=100.0)  # 두 번 모두 이 거리에서 끝이 바 윗면(높이 21~22mm)
    ap.add_argument("--hover", type=float, default=15.0)
    a = ap.parse_args()
    rig = recon.real_rig()
    tr = json.load(open(a.traces, encoding="utf-8"))
    px = np.array([[float(v) for v in a.tip_px.split(",")]])
    xn = rig.rays(px)[0][:2]
    tip_cam = a.tip_depth * np.array([xn[0], xn[1], 1.0])
    C = tr[a.corner]
    look = np.array(C["look_deg"], float)
    Tl = rig.pose(dict(zip(JOINTS, look)))
    cam_pos = Tl[:3, 3]
    cp = C["path"]
    pts = np.array(cp["points_mm"], float)
    path, errs, q = [], [], look.copy()
    for P in pts:
        back = (cam_pos - P) / np.linalg.norm(cam_pos - P)  # 이음선 점 → 바라보기 카메라 쪽
        q, e = solve(rig, q, tip_cam, P + a.hover * back, look)
        path.append([round(float(v), 2) for v in q])
        errs.append(e)
    jump = float(np.abs(np.diff(np.array(path), axis=0)).max())
    first = float(np.abs(np.array(path[0][:4]) - look[:4]).max())
    print("%s 막대기 경로: 점 %d, 끝 맞춤 최대 %.2fmm, 한 걸음 최대 %.2f°, 바라보기 → 첫 점 %.1f°, 떨어짐 %.0fmm, tip_cam %s"
          % (a.corner, len(path), max(errs), jump, first, a.hover, tip_cam.round(1)))
    C["rod"] = {"joints_path": path, "kinds": cp["kinds"], "seam": cp["seam"], "tip_px": px[0].tolist(), "tip_depth_mm": a.tip_depth,
                "hover_mm": a.hover, "tip_err_mm": round(max(errs), 2), "max_step_deg": round(jump, 2)}
    out = a.traces.replace(".json", "_rod.json")
    json.dump(tr, open(out, "w", encoding="utf-8"), ensure_ascii=False)
    print("→", out)


if __name__ == "__main__":
    main()
