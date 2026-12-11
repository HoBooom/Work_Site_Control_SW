"""지도 평가(ADR 0017, sim/docs/map-experiments.md 실험 2): 둘러보기 기록(sim/scan.py)으로 지도를 다시 쌓고 이음선 자리 오차를 잰다.

무엇으로 쌓을지를 바꿔 가며 같은 기록을 비교한다.
  --depth gt                  깊이 정답(렌더러). 기준선: 평가 코드가 맞으면 이음선 오차가 렌더 정답과 거의 같다
  --depth <폴더>               모델이 낸 깊이 NNN.npy(float32, m). Spark에서 sim/spark/depth_models.py가 만든다
  --depth synth:S,W,B         모델 흉내: 시점마다 배율이 표준편차 S만큼 틀리고(단안 모델의 배율 모름), 낮은 주파수로 W만큼 휘고,
                              경계가 B픽셀 흐려진 깊이. 모델을 받기 전에 배율 맞추기·지도 쌓기가 버티는지 본다
  --pose true | bel            진짜 카메라 자세 / 우리가 믿는 자세(서보·핸드-아이 오차가 들어간 것). 실물은 bel뿐이다
  --scale none | laser | oracle
                              모델 깊이의 배율 맞추기. laser: 레이저 점 하나(화면 가운데 근처, 거리를 아는 점)로 시점마다 배율을 맞춘다.
                              oracle: 깊이 정답의 중앙값으로 맞춘다(실물에는 없다. 배율만 틀린 경우의 상한을 보려고)

  uv run --project sim python sim/eval_map.py data/scans/pin-s0
  uv run --project sim python sim/eval_map.py data/scans/pin-s0 --depth data/scans/pin-s0/pred/da3 --scale laser
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from live_map import SeamVote, VoxelMap  # noqa: E402

# MuJoCo 없이 돈다(Spark의 깊이 모델 가상환경에서도): numpy·pillow만 쓴다


def densify(points: np.ndarray, step: float) -> np.ndarray:
    """꺾은선을 step(m) 간격으로 촘촘히(demo_scene.densify와 같다)"""
    out = [points[0]]
    for a, b in zip(points[:-1], points[1:]):
        n = max(1, int(np.ceil(np.linalg.norm(b - a) / step)))
        out.extend(a + (b - a) * (k / n) for k in range(1, n + 1))
    return np.array(out)


class Cam:
    """VoxelMap.integrate가 쓰는 카메라(안쪽 값 K, 카메라→세계 4×4 OpenCV 축)"""

    def __init__(self, K, T):
        self.K, self.T = np.asarray(K, float), np.asarray(T, float)

    def project(self, P: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """세계 점들 → 픽셀(u, v)과 카메라 앞 거리(m). SeamVote가 쓴다"""
        Ti = np.linalg.inv(self.T)
        c = np.atleast_2d(P) @ Ti[:3, :3].T + Ti[:3, 3]
        z = c[:, 2]
        with np.errstate(divide="ignore", invalid="ignore"):
            uv = np.stack([self.K[0, 0] * c[:, 0] / z + self.K[0, 2], self.K[1, 1] * c[:, 1] / z + self.K[1, 2]], 1)
        return uv, z

    def unproject(self, uv: np.ndarray, depth: np.ndarray) -> np.ndarray:
        uv = np.atleast_2d(uv).astype(float)
        z = np.atleast_1d(depth).astype(float)
        fx, fy, cx, cy = self.K[0, 0], self.K[1, 1], self.K[0, 2], self.K[1, 2]
        rel = np.stack([(uv[:, 0] - cx) / fx * z, (uv[:, 1] - cy) / fy * z, z], 1)
        return rel @ self.T[:3, :3].T + self.T[:3, 3]


def plane_depth(K, T, shape: tuple[int, int], z0: float = 0.0) -> np.ndarray:
    """세계 z = z0 평면(작업판)까지의 z-깊이를 픽셀마다(T: 카메라→세계, OpenCV 축). 평면에 안 닿는 픽셀은 0"""
    h, w = shape
    K, T = np.asarray(K, float), np.asarray(T, float)
    u, v = np.meshgrid(np.arange(w), np.arange(h))
    ray = np.stack([(u - K[0, 2]) / K[0, 0], (v - K[1, 2]) / K[1, 1], np.ones_like(u, float)], -1)  # z=1 인 카메라 광선
    dz = ray @ T[2, :3]  # 세계 z 성분
    with np.errstate(divide="ignore", invalid="ignore"):
        t = (z0 - T[2, 3]) / dz
    return np.where(np.isfinite(t) & (t > 0), t, 0.0)


def fit_laser_plane(d: np.ndarray, zp: np.ndarray, u: int, v: int, z_laser: float, tol: float = 0.003,
                    step: int = 4) -> tuple[float, float, float]:
    """모델 깊이 d를 a·d + b 로 고친다. 레이저 점(u, v)에서 정확히 맞게 하고(b = z_L − a·d_L),
    a는 작업판 평면 깊이 zp와 tol 안으로 맞는 픽셀이 가장 많은 값으로 고른다(평면이 아닌 작업물 픽셀은 저절로 빠진다).
    돌려주는 값: a, b, 평면에 맞은 픽셀 비율"""
    dl = float(np.median(d[max(0, v - 2):v + 3, max(0, u - 2):u + 3]))
    if dl <= 0:
        return 1.0, 0.0, 0.0
    dd, zz = d[::step, ::step].ravel(), zp[::step, ::step].ravel()
    k = (zz > 0) & (dd > 0)
    dd, zz = dd[k], zz[k]
    if len(dd) < 50:
        return z_laser / dl, 0.0, 0.0
    a0 = z_laser / dl
    best = (a0, z_laser - a0 * dl, -1)
    for a in a0 * np.geomspace(0.2, 5.0, 400):
        b = z_laser - a * dl
        n = int(np.count_nonzero(np.abs(a * dd + b - zz) < tol))
        if n > best[2]:
            best = (float(a), float(b), n)
    # 고른 a의 평면 픽셀로 최소제곱을 다시 푼다(레이저 점을 지나는 직선: a·(d − d_L) = z − z_L)
    a, b, n = best
    inl = np.abs(a * dd + b - zz) < tol
    x, y = dd[inl] - dl, zz[inl] - z_laser
    if inl.sum() >= 50 and float(x @ x) > 1e-12:
        a = float(x @ y / (x @ x))
        b = z_laser - a * dl
    return a, b, n / len(dd)


def synth_depth(gt: np.ndarray, rng: np.random.Generator, scale_sd: float, warp: float, blur: int) -> np.ndarray:
    """깊이 정답을 단안 모델처럼 망가뜨린다: 전체 배율, 낮은 주파수 휨(상대 크기 warp), 경계 흐림(상자 필터 blur 픽셀)"""
    h, w = gt.shape
    d = gt.astype(np.float64).copy()
    bg = (d <= 0.02) | (d >= 0.45)
    d[bg] = np.median(d[~bg]) if (~bg).any() else 0.3
    if blur > 1:
        k = blur
        c = np.cumsum(np.cumsum(np.pad(d, ((k, k), (k, k)), mode="edge"), 0), 1)
        c = np.pad(c, ((1, 0), (1, 0)))
        d = (c[2 * k + 1:, 2 * k + 1:] - c[:-2 * k - 1, 2 * k + 1:] - c[2 * k + 1:, :-2 * k - 1] + c[:-2 * k - 1, :-2 * k - 1])[:h, :w] / (2 * k + 1) ** 2
    if warp:
        yy, xx = np.mgrid[0:h, 0:w] / max(h, w)
        a = rng.normal(0, 1, 4)
        d *= 1 + warp * (a[0] * (xx - 0.5) + a[1] * (yy - 0.5) + a[2] * np.sin(3 * xx + a[3]))
    d *= float(np.exp(rng.normal(0, scale_sd))) if scale_sd else 1.0
    d[bg] = gt[bg]
    return d.astype(np.float32)


def depth_metrics(pred: np.ndarray, gt: np.ndarray) -> dict:
    k = (gt > 0.02) & (gt < 0.45) & np.isfinite(pred) & (pred > 0)
    if k.sum() < 10:
        return {}
    p, g = pred[k], gt[k]
    ratio = np.maximum(p / g, g / p)
    s = float(np.median(g / p))  # 이 시점에서 가장 좋은 배율 하나: 곱하고 남는 것이 모양 오차다
    return {"abs_mm": float(np.median(np.abs(p - g)) * 1000), "abs_rel": float(np.mean(np.abs(p - g) / g)),
            "delta_1_05": float(np.mean(ratio < 1.05)), "delta_1_25": float(np.mean(ratio < 1.25)),
            "scale_ratio": 1.0 / s, "shape_abs_mm": float(np.median(np.abs(p * s - g)) * 1000),
            "shape_abs_rel": float(np.mean(np.abs(p * s - g) / g))}


def evaluate_vote(scan: Path, pose: str = "true", voxel_mm: float = 2.5, grow: int = 2, rel: float = 0.7,
                  min_views: int = 6, prob_from: str = "prob") -> dict:
    """깊이 없이 이음선 자리를 찾는다(live_map.SeamVote, 실험 3): 작업판 위 칸마다 모든 시점에 비춰 이음선 확률을 평균한다.
    자세를 아는 카메라라서 가능하다. 깊이는 화면용 지도에만 필요하고, 이음선 자리에는 필요 없다는 것을 시험한다"""
    meta = json.loads((scan / "meta.json").read_text())
    b = np.array(meta["map_bounds_m"], float)
    b[0, 2] = max(b[0, 2], 0.002)  # 작업판 바로 위부터
    sv = SeamVote(b, voxel_mm=voxel_mm, grow_px=grow, rel=rel, min_views=min_views)
    for row in meta["views"]:
        prob = np.array(Image.open(scan / f"{row['i']:03d}_{prob_from}.png")).astype(np.float32) / 255
        sv.add(Cam(meta["K"], row["T_true"] if pose == "true" else row["T_bel"]), prob)
    out = {"scan": scan.name, "scene": meta["scene"], "views": len(meta["views"]), "noise": meta["noise"],
           "depth": "vote", "pose": pose, "scale": "-", "vote": {"grow_px": grow, "rel": rel, "min_views": min_views}}
    found = sv.seams()
    if found:
        G = np.vstack([densify(np.array(C), 0.0002) for C in meta["seam_gt_m"]])
        dist = np.array([np.min(np.linalg.norm(G - p, axis=1)) for p in found[0][0]]) * 1000
        out.update(seam_median_mm=float(np.median(dist)), seam_p95_mm=float(np.percentile(dist, 95)), seams_found=len(found))
    return out


def evaluate(scan: Path, depth: str = "gt", pose: str = "true", scale: str = "none", voxel_mm: float = 2.5,
             prob_from: str = "prob") -> dict:
    meta = json.loads((scan / "meta.json").read_text())
    K = meta["K"]
    vm = VoxelMap(voxel_mm=voxel_mm, bounds=meta["map_bounds_m"])
    dmet, scales = [], []
    affine = None  # laser+plane: 앞 시점의 (a, b)
    rng = np.random.default_rng(0)
    synth = [float(v) for v in depth[6:].split(",")] if depth.startswith("synth:") else None
    for row in meta["views"]:
        i = row["i"]
        rgb = np.array(Image.open(scan / f"{i:03d}.png").convert("RGB"))
        prob = np.array(Image.open(scan / f"{i:03d}_{prob_from}.png")).astype(np.float32) / 255
        gt_path = scan / f"{i:03d}_depth.npy"
        gt = np.load(gt_path) if gt_path.exists() else None
        if depth == "gt":
            d = gt
        elif synth:
            d = synth_depth(gt, rng, synth[0], synth[1], int(synth[2]))
        else:
            d = np.load(Path(depth) / f"{i:03d}.npy").astype(np.float32)
        if d.shape != prob.shape:  # 모델 해상도가 다르면 맞춘다
            d = np.array(Image.fromarray(d).resize(prob.shape[::-1], Image.BILINEAR))
        s = 1.0
        if scale == "oracle" and gt is not None:
            k = (gt > 0.02) & (gt < 0.45) & (d > 0)
            s = float(np.median(gt[k] / d[k]))
        elif scale == "laser":
            # 레이저 점: 영상에서 찾은 픽셀과 삼각측량 깊이(sim/scan.py). 없으면(점을 못 찾은 시점) 이 시점은 배율을 앞 시점 값으로
            L = row.get("laser")
            if L:
                u, v = int(round(L["px"][0])), int(round(L["px"][1]))
                r = 2
                m = np.median(d[max(0, v - r):v + r + 1, max(0, u - r):u + r + 1])
                s = float(L["depth_m"] / m) if m > 0 else 1.0
            else:
                s = scales[-1] if scales else 1.0
        elif scale == "laser+plane":
            # 레이저 점 하나는 배율만 고친다. 단안 깊이는 밀림(shift)도 틀리므로, 알고 있는 작업판 평면(세계 z=0, 믿는 자세로 계산)을 둘째 조건으로 쓴다
            L = row.get("laser")
            if L:
                T_use = row["T_true"] if pose == "true" else row["T_bel"]
                affine = fit_laser_plane(d, plane_depth(K, T_use, d.shape), int(round(L["px"][0])), int(round(L["px"][1])),
                                         L["depth_m"])[:2]
            elif affine is None:
                affine = (1.0, 0.0)
            d = np.where(d > 0, affine[0] * d + affine[1], 0.0)
        if scale != "laser+plane":
            d = d * s
        scales.append(s)
        if gt is not None and depth != "gt":
            dmet.append(depth_metrics(d, gt))
        T = row["T_true"] if pose == "true" else row["T_bel"]
        vm.integrate(Cam(K, T), rgb, d, prob)
    G = np.vstack([densify(np.array(C), 0.0002) for C in meta["seam_gt_m"]])
    out = {"scan": scan.name, "scene": meta["scene"], "views": len(meta["views"]), "noise": meta["noise"],
           "depth": depth if depth == "gt" or synth else Path(depth).name, "pose": pose, "scale": scale}
    found = vm.seams()
    if found:
        seam, conf = found[0]
        dist = np.array([np.min(np.linalg.norm(G - p, axis=1)) for p in seam]) * 1000
        out.update(seam_median_mm=float(np.median(dist)), seam_p95_mm=float(np.percentile(dist, 95)),
                   seam_confidence=round(conf, 3), seams_found=len(found))
    else:
        out["seams_found"] = 0
    if dmet:
        keys = dmet[0].keys()
        out["depth_metrics"] = {k: float(np.median([m[k] for m in dmet if k in m])) for k in keys}
    if scale != "none":
        out["scale_spread"] = float(np.std(scales) / (np.mean(scales) + 1e-12))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="둘러보기 기록으로 지도를 다시 쌓고 이음선 자리 오차를 잰다")
    ap.add_argument("scan")
    ap.add_argument("--depth", default="gt")
    ap.add_argument("--pose", choices=["true", "bel"], default="true")
    ap.add_argument("--scale", choices=["none", "laser", "laser+plane", "oracle"], default="none")
    ap.add_argument("--voxel-mm", type=float, default=2.5)
    ap.add_argument("--prob", default="prob", help="이음선 확률 파일 꼬리(prob: 기록 때 인식 결과, mask: 정답)")
    a = ap.parse_args()
    r = evaluate(Path(a.scan), a.depth, a.pose, a.scale, a.voxel_mm, a.prob)
    print(json.dumps(r, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
