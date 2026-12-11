"""프레임 이음부 찾기(2026-12-11, 브랜치 scan-upper-view).

알루미늄 프로파일 프레임에서 바 두 개가 맞닿는 자리(브래킷이 붙은 이음부)를 둘러보기 사진들로 찾아 팔 밑동 좌표(mm)로 낸다.
용접(레이저 추종)할 대상 목록의 첫 단계다. 지도(recon)는 작업대(높이 0) 근처만 남겨서 팔보다 위의 프레임을 버리므로 따로 둔다.

  1. 시점마다 MM-Grounding-DINO로 이음부 상자를 찾는다(영상을 바로 세워 넣고 상자를 원래 영상 좌표로 되돌린다)
  2. 상자 가운데 → 밑동 좌표 빛줄기(관절 자세 + 보정한 손목 카메라, recon.Rig)
  3. 다른 시점의 빛줄기 둘이 tol_mm 안에서 만나면 그 가운데를 후보로, 후보를 radius_mm로 모은다
  4. 모은 것마다 가까이 지나는 빛줄기로 최소제곱 한 점 → 셋 넘는 시점이 본 것만 이음부

  python reality/frame_joints.py data/scans/<scan_id> [--prompts "metal corner bracket,aluminum frame joint"] [--out 폴더]
결과: <out>/frame_joints.json(이음부 목록), <out>/frame_joints.jpg(시점마다 상자와 되투영한 이음부)
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import recon  # noqa: E402

PROMPTS = ["metal corner bracket", "aluminum frame joint"]


def flip_box(b, w: int, h: int) -> list[float]:
    """바로 세운(180° 돌린) 영상의 상자 → 원래 영상 상자"""
    x0, y0, x1, y1 = b
    return [w - x1, h - y1, w - x0, h - y0]


def ray_world(rig: recon.Rig, joints_deg: dict, px) -> tuple[np.ndarray, np.ndarray]:
    """픽셀 → (원점, 단위 방향) 밑동 좌표 mm"""
    T = rig.pose(joints_deg)
    d = T[:3, :3] @ rig.rays(np.asarray([px], float))[0]
    return T[:3, 3].copy(), d / np.linalg.norm(d)


def closest(o1, d1, o2, d2) -> tuple[np.ndarray, float, float, float] | None:
    """두 빛줄기의 가장 가까운 두 점 가운데, 그 거리, 각 빛줄기의 깊이. 거의 나란하면 None"""
    w = o1 - o2
    b = float(d1 @ d2)
    den = 1.0 - b * b
    if den < 1e-4:  # 0.6° 안쪽으로 나란하다
        return None
    t1 = (b * float(d2 @ w) - float(d1 @ w)) / den
    t2 = (float(d2 @ w) - b * float(d1 @ w)) / den
    p1, p2 = o1 + t1 * d1, o2 + t2 * d2
    return (p1 + p2) / 2.0, float(np.linalg.norm(p1 - p2)), t1, t2


def ls_point(O: np.ndarray, D: np.ndarray) -> np.ndarray:
    """빛줄기들에 가장 가까운 한 점"""
    A = np.zeros((3, 3))
    b = np.zeros(3)
    for o, d in zip(O, D):
        P = np.eye(3) - np.outer(d, d)
        A += P
        b += P @ o
    return np.linalg.solve(A, b)


def ray_dist(P: np.ndarray, o: np.ndarray, d: np.ndarray) -> tuple[float, float]:
    """점과 빛줄기 거리, 깊이"""
    v = P - o
    t = float(v @ d)
    return float(np.linalg.norm(v - t * d)), t


def detect_all(frames: list[dict], det, prompts: list[str], threshold: float, log=print) -> list[dict]:
    out = []
    for f in frames:
        rgb = f["rgb"]
        h, w = rgb.shape[:2]
        up = np.ascontiguousarray(rgb[::-1, ::-1])  # 실물 카메라는 180° 돌아 달렸다: 모델에는 바로 세워 넣는다
        got = det(up, prompts, threshold=threshold)
        for lb, sc, box, _, _ in got:
            b = flip_box(box, w, h)
            bw, bh = b[2] - b[0], b[3] - b[1]
            if bw * bh > 0.25 * w * h:  # 화면 넷 중 하나보다 큰 상자는 프레임 전체·배경이다
                continue
            out.append({"seq": f["seq"], "label": lb, "score": round(sc, 3), "box": [round(v, 1) for v in b],
                        "px": [(b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0]})
        log("시점 %d(%s): 상자 %d" % (f["seq"], f["ring"], sum(1 for d in out if d["seq"] == f["seq"])))
    return out


def find_joints(rig: recon.Rig, frames: list[dict], dets: list[dict], tol_mm: float = 12.0, radius_mm: float = 35.0,
                min_views: int = 3, near_mm: float = 60.0, far_mm: float = 1500.0) -> list[dict]:
    by_seq = {f["seq"]: f for f in frames}
    R = []
    for d in dets:
        o, v = ray_world(rig, by_seq[d["seq"]]["joints_deg"], d["px"])
        R.append((o, v))
    # 1. 다른 시점끼리 만나는 빛줄기 짝 → 후보 점
    cand = []
    for i in range(len(dets)):
        for j in range(i + 1, len(dets)):
            if dets[i]["seq"] == dets[j]["seq"]:
                continue
            c = closest(R[i][0], R[i][1], R[j][0], R[j][1])
            if c is None:
                continue
            P, gap, t1, t2 = c
            if gap <= tol_mm and near_mm <= t1 <= far_mm and near_mm <= t2 <= far_mm:
                cand.append(P)
    if not cand:
        return []
    cand = np.array(cand)
    # 2. 후보가 많이 모인 곳부터 하나씩: 그 둘레의 빛줄기로 한 점을 풀고, 쓴 상자는 뺀다
    used = np.zeros(len(dets), bool)
    joints = []
    alive = np.ones(len(cand), bool)
    while alive.any():
        C = cand[alive]
        cnt = ((C[:, None, :] - C[None, :, :]) ** 2).sum(-1) < radius_mm ** 2
        k = int(cnt.sum(1).argmax())
        P = C[cnt[k]].mean(0)
        idx = np.flatnonzero(alive)
        alive[idx[cnt[k]]] = False  # 이 묶음의 후보는 다시 쓰지 않는다(풀린 점이 옮겨 가도 고리가 끝나게)
        for _ in range(3):  # 가까이 지나는 빛줄기로 다시 풀기
            mem = []
            for i, (o, v) in enumerate(R):
                if used[i]:
                    continue
                dist, t = ray_dist(P, o, v)
                if dist <= radius_mm and near_mm <= t <= far_mm:
                    mem.append(i)
            # 한 시점에서는 가장 가까이 지나는 상자 하나만
            best = {}
            for i in mem:
                dist, _ = ray_dist(P, *R[i])
                s = dets[i]["seq"]
                if s not in best or dist < best[s][0]:
                    best[s] = (dist, i)
            mem = [i for _, i in best.values()]
            if len(mem) < 2:
                break
            P = ls_point(np.array([R[i][0] for i in mem]), np.array([R[i][1] for i in mem]))
        alive &= ((cand - P) ** 2).sum(-1) >= radius_mm ** 2
        if len(mem) < min_views:
            continue
        res = [ray_dist(P, *R[i])[0] for i in mem]
        used[mem] = True
        joints.append({"xyz_mm": [round(float(v), 1) for v in P], "views": sorted(int(dets[i]["seq"]) for i in mem),
                       "n_views": len(mem), "ray_resid_mm": round(float(np.median(res)), 1),
                       "score": round(float(np.mean([dets[i]["score"] for i in mem])), 3),
                       "labels": sorted({dets[i]["label"] for i in mem})})
    joints.sort(key=lambda j: (-j["n_views"], j["ray_resid_mm"]))
    for n, j in enumerate(joints):
        j["id"] = "J%d" % (n + 1)
    return joints


def group_corners(joints: list[dict], link_mm: float = 80.0) -> list[dict]:
    """이음부(브래킷 하나하나)를 프레임 모서리로 묶는다: link_mm 안으로 이어지는 것끼리 한 모서리.
    모서리 자리 = 본 시점 수로 무게를 준 평균. 실물(2026-12-11 frame): 브래킷 11개 → 오른쪽·왼쪽 위 모서리 둘(+ 외톨이)"""
    n = len(joints)
    P = [np.array(j["xyz_mm"], float) for j in joints]
    group = list(range(n))

    def root(i):
        while group[i] != i:
            group[i] = group[group[i]]
            i = group[i]
        return i
    for i in range(n):
        for k in range(i + 1, n):
            if np.linalg.norm(P[i] - P[k]) <= link_mm:
                group[root(i)] = root(k)
    out: dict[int, list[int]] = {}
    for i in range(n):
        out.setdefault(root(i), []).append(i)
    corners = []
    for members in sorted(out.values(), key=lambda m: -sum(joints[i]["n_views"] for i in m)):
        w = np.array([joints[i]["n_views"] for i in members], float)
        xyz = (np.array([P[i] for i in members]) * w[:, None]).sum(0) / w.sum()
        corners.append({"id": "C%d" % (len(corners) + 1), "xyz_mm": [round(float(v), 1) for v in xyz],
                        "joints": [joints[i]["id"] for i in members], "n_views": int(w.sum()),
                        "spread_mm": round(float(max(np.linalg.norm(P[i] - xyz) for i in members)), 1)})
    return corners


def corner_look(rig: recon.Rig, xyz_mm, frames: list[dict], step: float = 0.5) -> dict | None:
    """모서리를 손목 카메라 가운데에 두는 자세. 둘러보기가 실제로 다닌 자세 안에서만 고른다:
    위팔·아래팔·손목 돌림은 위를 본 시점들 그대로, 밑동·손목 굽힘은 그 시점들이 다닌 범위 안(그래서 프레임에 처음 다가가는 자세가 아니다)"""
    up = [f["joints_deg"] for f in frames]
    if not up:
        return None
    names = list(up[0])
    fixed = {n: float(np.median([q[n] for q in up])) for n in ("shoulder_lift", "elbow_flex", "wrist_roll")}
    pans = [q["shoulder_pan"] for q in up]
    wrs = [q["wrist_flex"] for q in up]
    P = np.asarray(xyz_mm, float)
    c = np.array(rig.size, float) / 2.0
    best = None
    for pan in np.arange(min(pans), max(pans) + 1e-6, step):
        for wr in np.arange(min(wrs), max(wrs) + 1e-6, step):
            q = dict(fixed, shoulder_pan=float(pan), wrist_flex=float(wr))
            T = rig.pose(q)
            Pc = T[:3, :3].T @ (P - T[:3, 3])
            if Pc[2] <= 1.0:
                continue
            err = float(np.linalg.norm(rig.project(Pc[None])[0] - c))
            if best is None or err < best[0]:
                best = (err, q, float(np.linalg.norm(P - T[:3, 3])))
    if best is None:
        return None
    err, q, dist = best
    return {"joints_deg": {n: round(q[n], 2) for n in names}, "center_err_px": round(err, 1), "distance_mm": round(dist, 1)}


def overlay(rig: recon.Rig, frames: list[dict], dets: list[dict], joints: list[dict], path: Path, cols: int = 4) -> None:
    from PIL import Image, ImageDraw
    tiles = []
    for f in frames:
        im = Image.fromarray(f["rgb"]).copy()
        w, h = im.size
        dr = ImageDraw.Draw(im)
        for d in dets:
            if d["seq"] == f["seq"]:
                dr.rectangle(d["box"], outline=(255, 160, 0), width=2)
        T = np.linalg.inv(rig.pose(f["joints_deg"]))
        for j in joints:
            Pc = T[:3, :3] @ np.array(j["xyz_mm"]) + T[:3, 3]
            if Pc[2] <= 0:
                continue
            u, v = rig.project(Pc[None])[0]
            if 0 <= u < w and 0 <= v < h:
                r = 9
                dr.ellipse([u - r, v - r, u + r, v + r], outline=(0, 255, 255), width=3)
                dr.text((u + 11, v - 6), j["id"], fill=(0, 255, 255))
        im = im.rotate(180)  # 사람이 보게 바로 세운다
        ImageDraw.Draw(im).text((8, 8), "%03d %s" % (f["seq"], f["ring"]), fill=(255, 255, 0))
        tiles.append(im.resize((w // 2, h // 2)))
    if not tiles:
        return
    tw, th = tiles[0].size
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (tw * cols, th * rows))
    for k, t in enumerate(tiles):
        sheet.paste(t, ((k % cols) * tw, (k // cols) * th))
    sheet.save(path, quality=85)


def main() -> None:
    ap = argparse.ArgumentParser(description="프레임 이음부 찾기(둘러보기 사진 → 이음부 3D 자리)")
    ap.add_argument("scan", help="둘러보기 폴더(views.jsonl과 NNN.jpg)")
    ap.add_argument("--prompts", default=",".join(PROMPTS), help="쉼표로 나눈 찾을 이름")
    ap.add_argument("--threshold", type=float, default=0.25)
    ap.add_argument("--tol-mm", type=float, default=12.0, help="두 빛줄기가 이만큼 안에서 만나야 후보")
    ap.add_argument("--radius-mm", type=float, default=35.0, help="한 이음부로 모으는 반지름")
    ap.add_argument("--min-views", type=int, default=3)
    ap.add_argument("--rings", default="up,up2,up3", help="쓸 줄(쉼표)")
    ap.add_argument("--out", help="결과 폴더(기본: 둘러보기 폴더)")
    a = ap.parse_args()
    scan = Path(a.scan)
    out = Path(a.out) if a.out else scan
    out.mkdir(parents=True, exist_ok=True)
    rings = set(a.rings.split(","))
    frames = [f for f in recon.load_frames(scan) if f["ring"] in rings]
    rig = recon.real_rig(scan)
    print("시점 %d, 카메라 f %.0fpx, 이름 %s" % (len(frames), rig.f(), a.prompts))
    from recon_map import Detector
    det = Detector()
    dets = detect_all(frames, det, [s.strip() for s in a.prompts.split(",") if s.strip()], a.threshold)
    joints = find_joints(rig, frames, dets, tol_mm=a.tol_mm, radius_mm=a.radius_mm, min_views=a.min_views)
    body = {"scan": scan.name, "frames": len(frames), "detections": len(dets), "prompts": a.prompts,
            "params": {"threshold": a.threshold, "tol_mm": a.tol_mm, "radius_mm": a.radius_mm, "min_views": a.min_views},
            "joints": joints, "detections_list": dets}
    (out / "frame_joints.json").write_text(json.dumps(body, ensure_ascii=False, indent=1))
    overlay(rig, frames, dets, joints, out / "frame_joints.jpg")
    print("상자 %d → 이음부 %d" % (len(dets), len(joints)))
    for j in joints:
        print("  %s  %s mm  시점 %d %s  빛줄기 어긋남 %.1fmm  점수 %.2f" % (j["id"], j["xyz_mm"], j["n_views"], j["views"],
                                                                 j["ray_resid_mm"], j["score"]))


if __name__ == "__main__":
    main()
