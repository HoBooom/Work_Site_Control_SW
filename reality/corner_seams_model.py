"""코너마다 용접 경로를 학습한 이음새 모델로 추정(2026-12-13, 브랜치 scan-upper-view). 세로(기둥) 이음새는 뺀다.

  1. 코너가 잘 보이는 시점 셋(corner_paths.best_views)
  2. 모델 확률 지도 → 코너 둘레 창(반지름 90px, 960x600 기준)의 이음새 픽셀
  3. 코너에서 본 픽셀 방향을 히스토그램 → 봉우리 = 가지(이음새)
  4. 세로 가지 빼기: 코너에서 위(+z 30mm)로 되투영한 화면 방향과 25° 안의 가지
  5. 남은 가지마다 픽셀로 직선(주성분) → 두 가지 직선의 교점 = 마디, 가지 끝 = 픽셀 90% 거리
  6. 마디·끝을 코너 높이 수평면으로 되돌려 mm

  python reality/corner_seams_model.py data/scans/<id> --weights <pt> --corners "C1:x,y,z;..." --out <폴더>
결과: <out>/<코너>_found.jpg, <out>/<코너>_path.jpg, <out>/corners_C1_C2_C3_found.jpg, <out>/corners_C1_C2_C3_path.jpg, <out>/paths.json
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np
import torch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "sim")]
import recon  # noqa: E402
from corner_paths import best_views, proj, ray_plane  # noqa: E402
from train_seam import SeamUNet, norm  # noqa: E402

COL = [(255, 200, 0), (0, 140, 255), (120, 255, 120), (255, 120, 255)]


def up(p, w, h):
    return np.array([w - 1 - p[0], h - 1 - p[1]], float)


def branches(prob, node, vert_dir, r=90, thr=0.5, vert_tol=25.0):
    ys, xs = np.nonzero(prob > thr)
    P = np.stack([xs, ys], 1).astype(float)
    d = P - node
    dist = np.linalg.norm(d, axis=1)
    keep = (dist < r) & (dist > 6)
    P, d, dist = P[keep], d[keep], dist[keep]
    if len(P) < 20:
        return [], None
    ang = np.degrees(np.arctan2(d[:, 1], d[:, 0])) % 360
    hist, _ = np.histogram(ang, bins=72, range=(0, 360), weights=np.minimum(dist, 40))
    hs = np.convolve(np.r_[hist[-3:], hist, hist[:3]], np.ones(5) / 5, "same")[3:-3]
    peaks = []
    for i in np.argsort(-hs):
        if hs[i] < 0.12 * hs.max():
            break
        a = i * 5 + 2.5
        if all(abs((a - b + 180) % 360 - 180) > 35 for b in peaks):
            peaks.append(a)
        if len(peaks) == 3:
            break
    va = math.degrees(math.atan2(vert_dir[1], vert_dir[0])) % 360
    out = []
    for a in peaks:
        sel = np.abs((ang - a + 180) % 360 - 180) < 20
        if sel.sum() < 8:
            continue
        Q = P[sel]
        c = Q.mean(0)
        u = np.linalg.svd(Q - c)[2][0]
        if np.dot(u, [math.cos(math.radians(a)), math.sin(math.radians(a))]) < 0:
            u = -u
        vert = abs((a - va + 180) % 360 - 180) < vert_tol
        out.append({"angle": a, "c": c, "u": u, "far": float(np.percentile(dist[sel], 90)), "n": int(sel.sum()), "vertical": bool(vert)})
    # 세로 가지: 위로 되투영한 방향과 가장 가까운 가지 하나(45° 안). 코너 높이 오차로 되투영 방향이 틀어져도 잡게
    if out:
        diffs = [abs((b["angle"] - va + 180) % 360 - 180) for b in out]
        k = int(np.argmin(diffs))
        for j, b in enumerate(out):
            b["vertical"] = bool(j == k and diffs[k] < 45)
    hz = [b for b in out if not b["vertical"]]
    nd = None
    if len(hz) >= 2:  # 두 가로 가지 직선의 교점
        A = np.array([hz[0]["u"], -hz[1]["u"]]).T
        try:
            t = np.linalg.solve(A, hz[1]["c"] - hz[0]["c"])
            nd = hz[0]["c"] + t[0] * hz[0]["u"]
            if np.linalg.norm(nd - node) > r:
                nd = None
        except np.linalg.LinAlgError:
            nd = None
    return out, nd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scan")
    ap.add_argument("--weights", required=True)
    ap.add_argument("--corners", required=True)
    ap.add_argument("--rings", default="near,mid")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    scan, out = Path(a.scan), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    frames = [f for f in recon.load_frames(scan) if f["ring"] in set(a.rings.split(","))]
    rig = recon.real_rig(scan)
    h, w = frames[0]["rgb"].shape[:2]
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    m = SeamUNet().to(dev)
    m.load_state_dict(torch.load(a.weights, map_location=dev))
    m.eval()
    res, F_rows, P_rows = {}, [], []
    for part in a.corners.split(";"):
        name, xyz = part.split(":")
        P = np.array([float(v) for v in xyz.split(",")])
        views = best_views(rig, frames, P, w, h)
        tiles_f, tiles_p, per_view = [], [], []
        for _, i, uv in views:
            f = frames[i]
            img = cv2.rotate(cv2.cvtColor(f["rgb"], cv2.COLOR_RGB2BGR), cv2.ROTATE_180)
            x = cv2.cvtColor(cv2.resize(img, (384, 240), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)
            with torch.no_grad():
                pr = torch.sigmoid(m(norm(torch.from_numpy(x).permute(2, 0, 1)[None].float().div(255).to(dev))))[0, 0].cpu().numpy()
            prob = cv2.resize(pr, (w, h))
            node = up(uv, w, h)
            top = proj(rig, f["joints_deg"], P + np.array([0, 0, 30.0]))
            vdir = (up(top, w, h) - node) if top is not None else np.array([0, -1.0])
            br, nd = branches(prob, node, vdir)
            nd = nd if nd is not None else node
            seams = []
            for b in [b for b in br if not b["vertical"]]:
                end = nd + b["u"] * b["far"]
                # mm: 바로 세운 픽셀 → 원래 픽셀 → 코너 높이 평면
                A = ray_plane(rig, f["joints_deg"], (w - 1 - nd[0], h - 1 - nd[1]), P[2])
                B = ray_plane(rig, f["joints_deg"], (w - 1 - end[0], h - 1 - end[1]), P[2])
                seams.append({"start_px": [round(float(v), 1) for v in nd], "end_px": [round(float(v), 1) for v in end],
                              "len_px": round(b["far"], 1), "pixels": b["n"],
                              "start_mm": None if A is None else [round(float(v), 1) for v in A],
                              "end_mm": None if B is None else [round(float(v), 1) for v in B]})
            per_view.append({"view": f["seq"], "seams": seams, "dropped_vertical": int(sum(b["vertical"] for b in br))})
            # 그림 1: 인지한 코너
            fi = img.copy()
            c = tuple(int(v) for v in node)
            cv2.circle(fi, c, 38, (0, 220, 255), 3, cv2.LINE_AA)
            cv2.putText(fi, name, (c[0] + 44, c[1] - 20), 0, 1.2, (0, 220, 255), 3, cv2.LINE_AA)
            cv2.putText(fi, "%s  view %d" % (name, f["seq"]), (16, 40), 0, 1.0, (255, 255, 255), 2, cv2.LINE_AA)
            tiles_f.append(cv2.resize(fi, (640, 400)))
            # 그림 2: 추정 경로(세로 뺌)
            pi = img.copy()
            for k, s in enumerate(seams):
                p0 = tuple(int(v) for v in s["start_px"])
                p1 = tuple(int(v) for v in s["end_px"])
                cv2.arrowedLine(pi, p0, p1, COL[k % 4], 4, cv2.LINE_AA, tipLength=0.18)
                cv2.putText(pi, "path %d" % (k + 1), (p1[0] + 6, p1[1] + 6), 0, 0.8, COL[k % 4], 2, cv2.LINE_AA)
            cv2.circle(pi, tuple(int(v) for v in nd), 6, (0, 0, 255), -1, cv2.LINE_AA)
            cv2.putText(pi, "%s weld path (vertical excluded)  view %d" % (name, f["seq"]), (16, 40), 0, 0.9, (255, 255, 255), 2, cv2.LINE_AA)
            tiles_p.append(cv2.resize(pi, (640, 400)))
        while len(tiles_f) < 3:
            tiles_f.append(np.zeros((400, 640, 3), np.uint8))
            tiles_p.append(np.zeros((400, 640, 3), np.uint8))
        F_rows.append(np.hstack(tiles_f))
        P_rows.append(np.hstack(tiles_p))
        cv2.imwrite(str(out / ("%s_found.jpg" % name)), F_rows[-1])
        cv2.imwrite(str(out / ("%s_path.jpg" % name)), P_rows[-1])
        res[name] = {"node_mm": P.tolist(), "views": per_view}
        print(name, [(v["view"], len(v["seams"]), v["dropped_vertical"], [s["len_px"] for s in v["seams"]]) for v in per_view])
    tag = "_".join(res)
    cv2.imwrite(str(out / ("corners_%s_found.jpg" % tag)), np.vstack(F_rows))
    cv2.imwrite(str(out / ("corners_%s_path.jpg" % tag)), np.vstack(P_rows))
    json.dump({"scan": scan.name, "weights": a.weights, "vertical_excluded": True, "corners": res},
              open(out / "paths.json", "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
