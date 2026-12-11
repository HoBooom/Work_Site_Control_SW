"""프레임 모서리 가까운 영상들 → 3D 곧은 모서리선 → 프로파일(바) 축 → 용접선(2026-12-11, 브랜치 scan-upper-view).

모서리마다 손목 카메라가 몇 각도(visit_corners: 가운데 + 밑동 ±7° + 손목 ±7°)에서 찍은 영상과 관절 각이 있다.
1) 영상마다 곧은 선분(LSD). 선분 + 카메라 중심 = 3D 평면
2) 다른 두 영상의 평면 둘이 만나는 선 = 3D 선 후보. 모서리 둘레(--radius-mm)를 지나는 것만
3) 남은 영상에 다시 비춰 같은 선분이 있는 영상 수(받침)로 고르고, 겹치는 것은 합친다
4) 방향으로 묶어 바(프로파일) 셋(세로 기둥 + 가로 바 둘)을 찾고, 바마다 모서리선 다발의 가운데 = 축, 폭 = 다발 너비
5) 용접선: 가로 바가 기둥에 닿는 자리에서 가로 바 아랫면을 가로지르는 선분(바 폭), 아래에서 레이저가 닿는 면

  python reality/frame_seams.py data/scans/<id>/corners --corner C1 [--xyz x,y,z]
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import recon  # noqa: E402


def load_views(folder: str, corner: str) -> list[dict]:
    import cv2

    out = []
    for f in [os.path.join(folder, corner + ".jpg")] + sorted(glob.glob(os.path.join(folder, corner + "-*.jpg"))):
        js = f[:-4] + ".json"
        if not os.path.exists(js):
            continue
        meta = json.load(open(js, encoding="utf-8"))
        out.append({"name": os.path.basename(f)[:-4], "bgr": cv2.imread(f), "joints_deg": meta["joints_deg"]})
    return out


def segments(bgr, min_len: float = 50.0) -> np.ndarray:
    """곧은 선분 (N, 4) x0 y0 x1 y1"""
    import cv2

    g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    lsd = cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD)
    s = lsd.detect(g)[0]
    if s is None:
        return np.zeros((0, 4))
    s = s.reshape(-1, 4)
    L = np.hypot(s[:, 2] - s[:, 0], s[:, 3] - s[:, 1])
    return s[L >= min_len]


def plane(rig, T, seg) -> tuple[np.ndarray, np.ndarray]:
    """선분 + 카메라 중심 = 평면 (점, 단위 법선) 밑동 좌표"""
    r = rig.rays(np.array([[seg[0], seg[1]], [seg[2], seg[3]]], float))
    d = (T[:3, :3] @ r.T).T
    n = np.cross(d[0], d[1])
    return T[:3, 3].copy(), n / np.linalg.norm(n)


def meet(p1, n1, p2, n2):
    """두 평면이 만나는 선 (점, 단위 방향). 거의 나란하면 None"""
    u = np.cross(n1, n2)
    s = np.linalg.norm(u)
    if s < math.sin(math.radians(4.0)):
        return None
    u /= s
    A = np.array([n1, n2, u])
    b = np.array([n1 @ p1, n2 @ p2, u @ p1])
    return np.linalg.solve(A, b), u


def line_point_near(P, u, C):
    """선 위에서 C에 가장 가까운 점과 거리"""
    q = P + ((C - P) @ u) * u
    return q, float(np.linalg.norm(C - q))


def project_line(rig, T, q, u, half: float):
    """3D 선(가운데 q, 방향 u, ±half mm)을 영상으로: 두 끝 픽셀 또는 None"""
    R, t = T[:3, :3], T[:3, 3]
    pts = []
    for s in (-half, half):
        Pc = R.T @ (q + s * u - t)
        if Pc[2] <= 5.0:
            return None
        pts.append(rig.project(Pc[None])[0])
    return np.array(pts)


def supports_any(S, a, b, ang_tol=3.0, dist_tol=6.0) -> np.ndarray:
    """supports를 선분 묶음 S (N,4)에 한 번에: 받치는 선분 번호들"""
    v = b - a
    Lv = float(np.linalg.norm(v))
    if Lv < 1 or not len(S):
        return np.zeros(0, int)
    v = v / Lv
    nrm = np.array([-v[1], v[0]])
    p0, p1 = S[:, :2], S[:, 2:]
    w = p1 - p0
    w = w / np.maximum(1e-6, np.linalg.norm(w, axis=1))[:, None]
    ok = np.abs(w @ v) >= math.cos(math.radians(ang_tol))
    ok &= (np.abs((p0 - a) @ nrm) <= dist_tol) & (np.abs((p1 - a) @ nrm) <= dist_tol)
    m = ((p0 + p1) / 2 - a) @ v
    ok &= (m >= -0.1 * Lv) & (m <= 1.1 * Lv)
    return np.nonzero(ok)[0]


def supports(seg_px, a, b, ang_tol=3.0, dist_tol=6.0) -> bool:
    """선분이 영상 위 선 a-b와 같은가(방향 ang_tol°, 두 끝이 선에서 dist_tol px 안, 선분 가운데가 a-b 구간 안)"""
    v = b - a
    Lv = np.linalg.norm(v)
    if Lv < 1:
        return False
    v = v / Lv
    nrm = np.array([-v[1], v[0]])
    p0, p1 = seg_px[:2], seg_px[2:]
    w = (p1 - p0) / max(1e-6, np.linalg.norm(p1 - p0))
    if abs(float(w @ v)) < math.cos(math.radians(ang_tol)):
        return False
    if abs(float((p0 - a) @ nrm)) > dist_tol or abs(float((p1 - a) @ nrm)) > dist_tol:
        return False
    m = float(((p0 + p1) / 2 - a) @ v)
    return -0.1 * Lv <= m <= 1.1 * Lv


def find_lines(rig, views: list[dict], C: np.ndarray, radius_mm=120.0, half_mm=120.0, min_support=3) -> list[dict]:
    """모서리 C 둘레의 3D 곧은 선들. 받침(같은 선분이 보인 영상 수)이 min_support 넘는 것만, 겹치면 받침 큰 것"""
    Ts = [rig.pose(v["joints_deg"]) for v in views]
    segs = []
    for T, v in zip(Ts, views):  # 모서리를 비춘 자리에서 먼 선분(천장 조명 줄)은 뺀다: 선분이 그 자리 둘레 near_px 안을 지나야
        S = segments(v["bgr"])
        Pc = T[:3, :3].T @ (C - T[:3, 3])
        c = rig.project(Pc[None])[0]
        near_px = rig.f() * radius_mm / max(50.0, float(Pc[2]))
        if len(S):
            p0, p1 = S[:, :2], S[:, 2:]
            d = p1 - p0
            t = np.clip(((c - p0) * d).sum(1) / np.maximum(1e-6, (d * d).sum(1)), 0, 1)
            S = S[np.linalg.norm(p0 + t[:, None] * d - c, axis=1) <= near_px]
        segs.append(S)
    planes = [[plane(rig, T, s) for s in S] for T, S in zip(Ts, segs)]
    cand = []
    for i in range(len(views)):
        for j in range(i + 1, len(views)):
            for a, (p1, n1) in enumerate(planes[i]):
                for b, (p2, n2) in enumerate(planes[j]):
                    m = meet(p1, n1, p2, n2)
                    if m is None:
                        continue
                    q, d = line_point_near(m[0], m[1], C)
                    if d > radius_mm:
                        continue
                    cand.append((q, m[1], i, j, a, b))
    out = []
    for q, u, i, j, a, b in cand:
        sup, used = 0, []
        for k, (T, S) in enumerate(zip(Ts, segs)):
            ab = project_line(rig, T, q, u, half_mm)
            if ab is None:
                continue
            hit = supports_any(S, ab[0], ab[1]).tolist()
            if hit:
                sup += 1
                used.append((k, hit))
        if sup >= min_support:
            out.append({"q": q, "u": u, "support": sup, "used": used})
    out.sort(key=lambda r: -r["support"])
    keep = []
    for r in out:  # 겹치는 것: 방향 3° 안, 서로 5mm 안
        if any(abs(float(r["u"] @ k["u"])) > math.cos(math.radians(3.0)) and line_point_near(k["q"], k["u"], r["q"])[1] < 5.0 for k in keep):
            continue
        keep.append(r)
    return keep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--corner", default="C1")
    ap.add_argument("--xyz", default="", help="모서리 자리 mm(없으면 ../frame_joints.json의 corners)")
    ap.add_argument("--radius-mm", type=float, default=120.0)
    a = ap.parse_args()
    rig = recon.real_rig()
    if a.xyz:
        C = np.array([float(v) for v in a.xyz.split(",")])
    else:
        fj = json.load(open(os.path.join(a.folder, "..", "frame_joints.json"), encoding="utf-8"))
        C = np.array(next(c for c in fj["corners"] if c["id"] == a.corner)["xyz_mm"], float)
    views = load_views(a.folder, a.corner)
    lines = find_lines(rig, views, C, a.radius_mm)
    print("모서리", a.corner, C.round(1).tolist(), "영상", len(views), "3D 선", len(lines))
    for r in lines[:40]:
        q, u = r["q"], r["u"]
        if u[2] < 0:
            u = -u
        el = math.degrees(math.asin(max(-1, min(1, u[2]))))
        az = math.degrees(math.atan2(u[1], u[0]))
        print("  받침 %d  방향 az %6.1f el %5.1f  모서리에서 %5.1fmm  점 %s" % (r["support"], az, el, line_point_near(q, u, C)[1],
                                                                  q.round(1).tolist()))


if __name__ == "__main__":
    main()
