"""사람이 그은 용접선(레이블) → 3D 용접선(2026-12-11, 브랜치 scan-upper-view).

레이블: {사진 이름: [[[x0,y0],[x1,y1]], ...]} 바로 세운(180° 돌린) 960×600 영상 좌표, 사진마다 같은 번호 = 같은 이음선.
사진 이름(C1, C1-1 …)의 관절 각은 <corners>/<이름>.json. 선마다 시점들의 평면(선분 + 카메라 중심)이 모두 담는 3D 선을
최소제곱으로 풀고, 두 끝은 시점마다 끝점 빛줄기가 그 선에 가장 가까운 자리의 가운데 값. 되비춤 오차(px)도 낸다.

  python reality/frame_seam_labels.py data/scans/<id>/corners labels.json  → <corners>/seams.json
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import recon  # noqa: E402
import frame_seams as FS  # noqa: E402
import frame_joints as FJ  # noqa: E402


def to_raw(p, size):
    return [size[0] - p[0], size[1] - p[1]]


def solve_line(rig, obs):
    """obs = [(T, (a, b) raw px)] → (점, 방향, 끝 두 점, 되비춤 오차 px)"""
    N, O = [], []
    for T, (a, b) in obs:
        o, n = FS.plane(rig, T, [*a, *b])
        N.append(n)
        O.append(o)
    N = np.array(N)
    u = np.linalg.svd(N)[2][-1]  # 모든 평면 법선에 수직
    # 점: 평면들까지 거리 제곱 합 최소 + u 방향 자유도는 0으로
    A = np.vstack([N, u[None]])
    bvec = np.array([n @ o for n, o in zip(N, O)] + [0.0])
    p = np.linalg.lstsq(A, bvec, rcond=None)[0]
    ends = []
    for T, (a, b) in obs:
        ts = []
        for px in (a, b):
            d = T[:3, :3] @ rig.rays(np.array([px], float))[0]
            d /= np.linalg.norm(d)
            m = FJ.closest(T[:3, 3], d, p, u)
            if m is not None:
                ts.append(float((m[0] - p) @ u))
        if len(ts) == 2:
            ends.append(sorted(ts))
    ends = np.array(ends)
    t0, t1 = float(np.median(ends[:, 0])), float(np.median(ends[:, 1]))
    P0, P1 = p + t0 * u, p + t1 * u
    err = []
    for T, (a, b) in obs:
        ab = FS.project_line(rig, T, (P0 + P1) / 2, u, max(5.0, 0.5 * float(np.linalg.norm(P1 - P0))))
        v = ab[1] - ab[0]
        nrm = np.array([-v[1], v[0]]) / np.linalg.norm(v)
        err += [abs(float((np.array(q) - ab[0]) @ nrm)) for q in (a, b)]
    return P0, P1, u, float(np.mean(err)), float(np.max(err))


def ray(rig, T, px):
    d = T[:3, :3] @ rig.rays(np.array([px], float))[0]
    return T[:3, 3].copy(), d / np.linalg.norm(d)


def solve_node_seams(rig, Ts, labels, names, size):
    """모서리 이음선들이 한 점(마디)에서 만난다고 두고 푼다. 사진마다 선분 끝들 가운데 서로 가장 가까운 끝들의 평균 = 마디 픽셀,
    마디 = 그 빛줄기들의 최소제곱 점. 선마다: 방향 = 시점 평면 법선들에 가장 수직, 마디에서 출발, 길이 = 먼 끝 빛줄기들이 닿는 자리의 가운데 값"""
    node_rays, per_line, from_node = [], {}, {}
    for n in names:
        segs = [(to_raw(a, size), to_raw(b, size)) for a, b in labels[n]]
        ends = np.array([e for sg in segs for e in sg])
        # 마디 픽셀: 끝점마다 다른 선분 끝까지의 거리 합이 가장 작은 끝들(선분마다 하나)
        pick = []
        for k, (a, b) in enumerate(segs):
            others = [np.array(e) for j, sg in enumerate(segs) if j != k for e in sg]
            da = min(np.linalg.norm(np.array(a) - o) for o in others) if others else 0
            db = min(np.linalg.norm(np.array(b) - o) for o in others) if others else 0
            pick.append((a, b) if da <= db else (b, a))  # (마디 쪽, 먼 쪽)
            from_node.setdefault(k, []).append(da <= db)  # 사람이 마디에서부터 그었나(첫 클릭 = 용접 시작점)
        node_px = np.mean([np.array(p[0]) for p in pick], axis=0)
        node_rays.append(ray(rig, Ts[n], node_px))
        for k, (near, far) in enumerate(pick):
            per_line.setdefault(k, []).append((Ts[n], near, far))
    O = np.array([o for o, _ in node_rays])
    D = np.array([d for _, d in node_rays])
    node = FJ.ls_point(O, D)
    node_err = float(np.mean([FJ.ray_dist(node, o, d)[0] for o, d in node_rays]))
    seams = []
    for k, obs in sorted(per_line.items()):
        N = np.array([FS.plane(rig, T, [*a, *b])[1] for T, a, b in obs])
        u = np.linalg.svd(N)[2][-1]
        ts = []
        for T, a, far in obs:
            o, d = ray(rig, T, far)
            m = FJ.closest(o, d, node, u)
            if m is not None:
                ts.append(float((m[0] - node) @ u))
        t = float(np.median(ts))
        if t < 0:
            u, t = -u, -t
        P1 = node + t * u
        err = []
        for T, a, far in obs:
            ab = FS.project_line(rig, T, node + 0.5 * t * u, u, 0.5 * t)
            v = ab[1] - ab[0]
            nrm = np.array([-v[1], v[0]]) / np.linalg.norm(v)
            err += [abs(float((np.array(q) - ab[0]) @ nrm)) for q in (a, far)]
        seams.append((node, P1, u, float(np.mean(err)), float(np.max(err)), len(obs), sum(from_node[k]) * 2 >= len(from_node[k])))
    return node, node_err, seams


def main():
    folder, labels = sys.argv[1], json.load(open(sys.argv[2], encoding="utf-8"))
    rig = recon.real_rig()
    size = tuple(rig.size)
    out = {}
    for corner in sorted({n.split("-")[0] for n in labels}):
        names = [n for n in labels if n.split("-")[0] == corner and labels[n]]
        Ts = {n: rig.pose(json.load(open(os.path.join(folder, n + ".json"), encoding="utf-8"))["joints_deg"]) for n in names}
        node, node_err, solved = solve_node_seams(rig, Ts, labels, names, size)
        seams = [{"id": "%s-S%d" % (corner, k + 1), "p0_mm": P0.round(1).tolist(), "p1_mm": P1.round(1).tolist(),
                  "length_mm": round(float(np.linalg.norm(P1 - P0)), 1), "views": nv,
                  "reproj_px_mean": round(e_mean, 1), "reproj_px_max": round(e_max, 1),
                  "start": "node" if fn else "end"}  # 용접 시작점: 사람이 처음 찍은 쪽(p0 = 마디, p1 = 바깥 끝)
                 for k, (P0, P1, u, e_mean, e_max, nv, fn) in enumerate(solved)]
        print(corner, "마디", node.round(1).tolist(), "빛줄기 어긋남 %.1fmm" % node_err)
        out[corner] = {"node_mm": node.round(1).tolist(), "node_ray_err_mm": round(node_err, 2), "seams": seams}
        for s in seams:
            print(s)
    json.dump(out, open(os.path.join(folder, "seams.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
