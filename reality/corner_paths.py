"""둘러보기에서 찾은 프레임 코너마다 용접 경로(이음새)를 자동으로 어림한다(2026-12-13, 브랜치 scan-upper-view).

frame_joints.py가 낸 코너 자리(밑동 mm)를 받아:
  1. 코너가 화면 가운데 가까이 보이는 시점 셋을 고른다(관절 자세 + 보정한 손목 카메라로 되투영).
  2. 시점마다 코너 둘레 창에서 곧은 모서리(Canny + 확률 Hough)를 찾고, 선의 두 끝을 코너 높이의 수평면으로 되돌려 3D 방향을 낸다.
     코너에서 25mm 안을 지나는 긴 선만 = 코너에 붙은 바(프로파일)의 모서리.
  3. 방향을 180°로 접어 모은 덩어리 = 바 방향. 바가 코너에서 뻗어 나가는 쪽(선 길이가 많은 쪽)을 고른다.
  4. 이음새 = 코너 마디에서 바 방향으로 L mm(브래킷 길이, C1 사람 레이블 18~20mm).
C1은 사람이 그은 이음새(seams.json)와 각도로 견준다.

  python reality/corner_paths.py data/scans/<scan_id> --corners "C1:241,278,7;C2:262,169,20;C3:358,-183,7" --out <폴더>
결과: <out>/corner_paths.json, <out>/<코너>_found.jpg(인지한 코너), <out>/<코너>_path.jpg(추정 경로)
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import recon  # noqa: E402


def to_cam(rig, joints, P):
    T = np.linalg.inv(rig.pose(joints))
    return T[:3, :3] @ np.asarray(P, float) + T[:3, 3]


def proj(rig, joints, P):
    Pc = to_cam(rig, joints, P)
    if Pc[2] <= 1.0:
        return None
    return rig.project(Pc[None])[0]


def ray_plane(rig, joints, px, z):
    T = rig.pose(joints)
    d = T[:3, :3] @ rig.rays(np.asarray([px], float))[0]
    o = T[:3, 3]
    if abs(d[2]) < 1e-6:
        return None
    t = (z - o[2]) / d[2]
    return None if t <= 0 else o + t * d


def best_views(rig, frames, P, w, h, k=3):
    sc = []
    for i, f in enumerate(frames):
        uv = proj(rig, f["joints_deg"], P)
        if uv is None or not (60 < uv[0] < w - 60 and 60 < uv[1] < h - 60):
            continue
        dist = float(np.linalg.norm(to_cam(rig, f["joints_deg"], P)))
        sc.append((np.hypot(uv[0] - w / 2, uv[1] - h / 2) / w + dist / 2000.0, i, uv))
    sc.sort(key=lambda x: x[0])
    return sc[:k]


def bar_lines(rig, f, P, uv, win=170, near_mm=25.0):
    """코너 둘레 창의 곧은 모서리 → [(3D 단위 방향(코너에서 나가는 쪽), 길이 mm, 화면 선)]"""
    img = f["rgb"]
    h, w = img.shape[:2]
    x0, y0 = int(max(0, uv[0] - win)), int(max(0, uv[1] - win))
    x1, y1 = int(min(w, uv[0] + win)), int(min(h, uv[1] + win))
    g = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_RGB2GRAY)
    e = cv2.Canny(cv2.GaussianBlur(g, (5, 5), 0), 40, 120)
    L = cv2.HoughLinesP(e, 1, np.pi / 180, 50, minLineLength=70, maxLineGap=8)
    out = []
    if L is None:
        return out
    z = float(P[2])
    for x_a, y_a, x_b, y_b in L[:, 0]:
        A = ray_plane(rig, f["joints_deg"], (x_a + x0, y_a + y0), z)
        B = ray_plane(rig, f["joints_deg"], (x_b + x0, y_b + y0), z)
        if A is None or B is None:
            continue
        v = B - A
        n = np.linalg.norm(v[:2])
        if n < 15:
            continue
        u = v / np.linalg.norm(v)
        # 코너에서 이 선(무한)까지의 수평 거리
        r = np.asarray(P) - A
        dist = abs(r[0] * u[1] - r[1] * u[0])
        if dist > near_mm:
            continue
        # 코너에서 나가는 쪽: 선의 가운데가 코너 어느 쪽에 있나
        mid = (A + B) / 2
        s = np.sign(np.dot(mid[:2] - np.asarray(P)[:2], u[:2])) or 1.0
        out.append((u * s, float(n), ((x_a + x0, y_a + y0), (x_b + x0, y_b + y0))))
    return out


def cluster_dirs(items, tol_deg=15.0):
    """방향(나가는 쪽 그대로)을 tol 안에서 모아 길이 가중 평균. 길이 합 큰 순"""
    groups = []
    for u, n, seg in items:
        a = math.degrees(math.atan2(u[1], u[0]))
        for gr in groups:
            if abs((a - gr["a"] + 180) % 360 - 180) < tol_deg:
                gr["items"].append((u, n, seg))
                vs = sum(x[0] * x[1] for x in gr["items"])
                gr["a"] = math.degrees(math.atan2(vs[1], vs[0]))
                gr["len"] += n
                break
        else:
            groups.append({"a": a, "items": [(u, n, seg)], "len": n})
    groups.sort(key=lambda g: -g["len"])
    return groups


def draw_up(img, pts_uv, color, w, h, th=3):
    """원본(거꾸로) 좌표 → 바로 세운 화면에 그리기"""
    p = [(int(w - 1 - x), int(h - 1 - y)) for x, y in pts_uv]
    for a, b in zip(p[:-1], p[1:]):
        cv2.line(img, a, b, color, th, cv2.LINE_AA)
    return p


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("scan")
    ap.add_argument("--corners", required=True, help="C1:x,y,z;C2:...")
    ap.add_argument("--rings", default="near,mid")
    ap.add_argument("--seam-mm", type=float, default=35.0)
    ap.add_argument("--max-bars", type=int, default=2)
    ap.add_argument("--vertical", action="store_true", help="세운 기둥 이음새도 낸다(가정)")
    ap.add_argument("--labels", default=None, help="사람이 그은 이음새 seams.json(견주기)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    scan, out = Path(a.scan), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rings = set(a.rings.split(","))
    frames = [f for f in recon.load_frames(scan) if f["ring"] in rings]
    rig = recon.real_rig(scan)
    h, w = frames[0]["rgb"].shape[:2]
    corners = []
    for part in a.corners.split(";"):
        name, xyz = part.split(":")
        corners.append((name.strip(), np.array([float(v) for v in xyz.split(",")])))
    human = json.load(open(a.labels)) if a.labels else {}
    result = {}
    for name, P in corners:
        views = best_views(rig, frames, P, w, h)
        items = []
        segs_by_view = {}
        for _, i, uv in views:
            got = bar_lines(rig, frames[i], P, uv)
            items += got
            segs_by_view[i] = [g[2] for g in got]
        groups = cluster_dirs(items)[: a.max_bars]
        seams = []
        for g in groups:
            vs = sum(x[0] * x[1] for x in g["items"])
            u = vs / np.linalg.norm(vs)
            u[2] = 0.0
            u /= np.linalg.norm(u)
            seams.append({"dir": [round(float(v), 3) for v in u], "angle_deg": round(g["a"], 1), "support_mm": round(g["len"], 1),
                          "lines": len(g["items"]), "start_mm": [round(float(v), 1) for v in P],
                          "end_mm": [round(float(v), 1) for v in P + u * a.seam_mm]})
        if a.vertical:  # 세운 기둥: 이 틀은 코너마다 기둥이 서 있다(사진으로 확인). 둘러보기는 위에서 봐서 기둥 모서리를 Hough로 잡기 어렵다
            seams.append({"dir": [0.0, 0.0, 1.0], "angle_deg": None, "support_mm": None, "lines": 0, "assumed": True,
                          "start_mm": [round(float(v), 1) for v in P], "end_mm": [round(float(v), 1) for v in P + np.array([0, 0, a.seam_mm])]})
        rec = {"node_mm": [round(float(v), 1) for v in P], "views": [int(i) for _, i, _ in views], "seams": seams}
        # 사람 레이블과 각도 견주기
        if name in human and seams:
            hs = human[name]
            node = np.array(hs.get("node_mm", P))
            comp = []
            for s in hs.get("seams", []):
                pts = np.array(s["points_mm"] if "points_mm" in s else [s["start_mm"], s["end_mm"]], float)
                far = pts[np.argmax(np.linalg.norm(pts - node, axis=1))]
                hv = far - node
                ha = math.degrees(math.atan2(hv[1], hv[0]))
                best = min(abs((sm["angle_deg"] - ha + 180) % 360 - 180) for sm in seams)
                comp.append({"human_angle_deg": round(ha, 1), "err_deg": round(best, 1)})
            rec["vs_human"] = comp
        result[name] = rec
        # 그림 1: 인지한 코너(시점 셋, 바로 세움)
        tiles, tiles2 = [], []
        for _, i, uv in views:
            f = frames[i]
            img = cv2.rotate(cv2.cvtColor(f["rgb"], cv2.COLOR_RGB2BGR), cv2.ROTATE_180)
            im2 = img.copy()
            c = (int(w - 1 - uv[0]), int(h - 1 - uv[1]))
            cv2.circle(img, c, 38, (0, 220, 255), 3, cv2.LINE_AA)
            cv2.putText(img, "%s" % name, (c[0] + 44, c[1] - 20), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 220, 255), 3, cv2.LINE_AA)
            cv2.putText(img, "view %d  (%.0f, %.0f, %.0f) mm" % (f["seq"], *P), (16, 36), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2, cv2.LINE_AA)
            tiles.append(img)
            # 그림 2: 추정 경로(쓴 모서리 선은 옅게, 이음새는 굵게)
            for (pa, pb) in segs_by_view.get(i, []):
                draw_up(im2, [pa, pb], (120, 120, 120), w, h, 1)
            for k, s in enumerate(seams):
                pts = [proj(rig, f["joints_deg"], np.array(s["start_mm"]) + (np.array(s["end_mm"]) - np.array(s["start_mm"])) * t / 10) for t in range(11)]
                pts = [p for p in pts if p is not None]
                if len(pts) > 1:
                    col = [(255, 200, 0), (0, 140, 255), (120, 255, 120)][k % 3]
                    q = draw_up(im2, pts, col, w, h, 5)
                    cv2.putText(im2, "S%d" % (k + 1), (q[-1][0] + 8, q[-1][1]), cv2.FONT_HERSHEY_SIMPLEX, 0.9, col, 2, cv2.LINE_AA)
            cv2.circle(im2, c, 7, (0, 0, 255), -1, cv2.LINE_AA)
            cv2.putText(im2, "%s estimated weld path  view %d" % (name, f["seq"]), (16, 36), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2, cv2.LINE_AA)
            tiles2.append(im2)
        if tiles:
            cv2.imwrite(str(out / ("%s_found.jpg" % name)), np.hstack([cv2.resize(t, (640, 400)) for t in tiles]))
            cv2.imwrite(str(out / ("%s_path.jpg" % name)), np.hstack([cv2.resize(t, (640, 400)) for t in tiles2]))
        print(name, json.dumps(rec, ensure_ascii=False))
    (out / "corner_paths.json").write_text(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
