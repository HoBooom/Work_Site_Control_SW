"""작업 전 둘러보기 지도(ADR 0019). 팔이 여러 방향에서 찍은 시점(arm/view)을 팔 밑동 좌표 한 곳에 쌓아 주변 지도(world)를 낸다.

시점 한 장마다:
  1 자세   관절 각(arm/view.joints_deg, joint_calib을 거친 모델 각) → reality/kinematics.py → 카메라→밑동.
           가상 팔은 진짜 자세(arm/view.camera)를 준다
  2 깊이   가상 팔은 렌더러 깊이(arm/view.depth_png). 실물은 깊이 모델(MapAnything, Spark)
  3 배율   깊이 모델은 배율을 모른다. 작업대(밑동 좌표 z=0)가 보이면 작업대 맞추기(plane): 모델 깊이에서 찾은 작업대 면의
           기울기를 관절 자세가 말하는 '위'로 돌려 맞추고(시점마다 몇 도씩 틀린 깊이 모델의 기울기를 고친다),
           '카메라 높이 = 작업대까지 거리'로 배율을 잡는다. 안 보이면 레이저 점 삼각측량(laser), 그것도 없으면 앞 시점들의 중앙값.
           다시점 모델(mapanything-mv)은 시점이 올 때마다 그때까지의 모든 시점을 관절 자세와 함께 한 번에 넣고(자세가 미터라
           배율이 따라온다) 처음부터 다시 쌓는다
  4 쌓기   카메라 점 → 밑동 좌표 → 4mm 칸(색 평균)
끝나면 작업대 높이를 다시 맞추고(점들의 바닥 중앙값), 솟은 점을 덩어리로 묶고(perceive.objects_from_points),
첫 시점의 레이저 점에 가장 가까운 덩어리를 대상으로 고른다. 결과는 innoworks/{site}/{cell}/world(map 형식, retained).

실물 카메라는 가상 팔 카메라와 달리 광축 둘레로 180° 돌아 달렸다(reality/real_camera.json, 2026-12-08 실물 둘러보기에서 찾음).
관절 자세로 카메라 자세를 낼 때(실물) 이 돌림을 더한다.

  python reality/world.py --broker MIC주소 --site ship-block --cell spider-1 --depth mapanything-mv   # Spark에서
  uv run --project sim python reality/world.py --broker localhost --site weld-lab                     # 맥 Mock(가상 팔 깊이)
  python reality/world.py --replay data/scans/<scan_id> --site … --depth mapanything                   # 저장한 둘러보기 다시
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

from depth import K_from_fov  # noqa: E402
from kinematics import GL_TO_CV, Arm, axis_angle, quat_to_R  # noqa: E402
from perceive import _b64, find_laser, objects_from_points, quat_xyzw, unproject  # noqa: E402

TOPIC = "innoworks/{site}/{cell}/"
REAL_CAMERA = HERE / "real_camera.json"


def real_camera_roll() -> float:
    """실물 손목 카메라가 가상 팔 카메라에 비해 광축 둘레로 돈 각(도)"""
    return float(json.loads(REAL_CAMERA.read_text("utf-8")).get("roll_deg", 0.0)) if REAL_CAMERA.exists() else 0.0


def rot_between(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """단위 벡터 a를 b로 돌리는 가장 작은 회전"""
    v, c = np.cross(a, b), float(a @ b)
    sn = float(np.linalg.norm(v))
    if sn < 1e-9:
        return np.eye(3)
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + K + K @ K * ((1 - c) / sn ** 2)


def fit_table(P: np.ndarray, tol: float, n_ref: np.ndarray, max_deg: float = 40.0, iters: int = 400,
              seed: int = 0, dist_range: tuple[float, float] | None = None) -> tuple[np.ndarray, float, np.ndarray] | None:
    """작업대 면: 법선이 n_ref(카메라 좌표의 '아래', 관절 자세가 말하는)에서 max_deg 안인 평면 중 점이 가장 많은 것.
    dist_range(모델 단위)를 주면 카메라에서 그 거리 안의 면만 후보다(작업대 너머 바닥·의자 앉는 면을 작업대로 잡지 않게).
    돌려주는 값: n(카메라에서 면 쪽), 거리, 맞은 점 마스크. 없으면 None"""
    rng = np.random.default_rng(seed)
    sub = P if len(P) <= 20000 else P[rng.choice(len(P), 20000, replace=False)]
    cos_max = math.cos(math.radians(max_deg))
    best, best_cnt = None, -1
    for _ in range(iters):
        a, b, c = sub[rng.choice(len(sub), 3, replace=False)]
        n = np.cross(b - a, c - a)
        nn = np.linalg.norm(n)
        if nn < 1e-12:
            continue
        n = n / nn
        if n @ n_ref < 0:
            n = -n
        if n @ n_ref < cos_max:
            continue
        if dist_range is not None and not (dist_range[0] <= float(n @ a) <= dist_range[1]):
            continue
        cnt = int((np.abs(sub @ n - n @ a) < tol).sum())
        if cnt > best_cnt:
            best, best_cnt = (n, float(n @ a)), cnt
    if best is None:
        return None
    inl = np.abs(P @ best[0] - best[1]) < tol
    Q = P[inl]
    c = Q.mean(0)
    n = np.linalg.svd(Q - c, full_matrices=False)[2][2]
    if n @ n_ref < 0:
        n = -n
    if n @ n_ref < cos_max:
        return None
    dist = float(n @ c)
    return n, dist, np.abs(P @ n - dist) < tol


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def site_cell(site: str, cell: str | None) -> dict:
    """site-config의 셀 하나. cell이 없으면 첫 셀(시연대 weld-lab은 arm-1 하나)"""
    cfg = json.loads((ROOT / "digital-twin" / "site-config" / f"{site}.json").read_text("utf-8"))
    cells = {x["id"]: x for x in cfg["cells"]}
    if cell is None:
        return cfg["cells"][0]
    if cell not in cells:
        raise SystemExit(f"{site}에 셀 {cell}이 없다: {', '.join(cells)}")
    return cells[cell]


class BasePlace:
    """팔 밑동 좌표(mm, z 위, 작업대 윗면 z=0) ↔ 사이트 좌표(mm). site-config의 셀 자세 ∘ 로봇 자세(sim/bridge.py SiteFrame과 같다)"""

    def __init__(self, R: np.ndarray, t_mm: np.ndarray):
        self.R, self.t = np.asarray(R, float), np.asarray(t_mm, float)

    @classmethod
    def load(cls, site: str, cell: str) -> "BasePlace":
        c = site_cell(site, cell)

        def tf(p):
            y = math.radians(p.get("yaw_deg", 0.0))
            return np.array([[math.cos(y), -math.sin(y), 0], [math.sin(y), math.cos(y), 0], [0, 0, 1.0]]), np.array(p["position_m"], float)

        Rc, tc = tf(c["pose"])
        Rr, tr = tf((c.get("robot") or {}).get("pose") or {"position_m": [0, 0, 0]})
        return cls(Rc @ Rr, (Rc @ tr + tc) * 1000.0)

    def to_site(self, P: np.ndarray) -> np.ndarray:
        return np.atleast_2d(P) @ self.R.T + self.t

    def to_base(self, P: np.ndarray) -> np.ndarray:
        return (np.atleast_2d(P) - self.t) @ self.R


def decode_rgb(b64: str) -> np.ndarray:
    return np.array(Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB"))


def decode_depth_mm(b64: str) -> np.ndarray:
    return np.array(Image.open(io.BytesIO(base64.b64decode(b64))), dtype=np.float32)


def encode_depth_mm(d_mm: np.ndarray) -> str:
    b = io.BytesIO()
    Image.fromarray(np.clip(np.round(d_mm), 0, 65535).astype(np.uint16)).save(b, "PNG")
    return base64.b64encode(b.getvalue()).decode()


def _ring_median(d: np.ndarray, uv, r0: int = 16, r1: int = 40) -> float | None:
    h, w = d.shape
    vs, us = np.mgrid[max(0, int(uv[1]) - r1):min(h, int(uv[1]) + r1 + 1), max(0, int(uv[0]) - r1):min(w, int(uv[0]) + r1 + 1)]
    rr = np.hypot(us - uv[0], vs - uv[1])
    vals = d[vs, us][(rr >= r0) & (rr <= r1)]
    vals = vals[vals > 0]
    return float(np.median(vals)) if len(vals) > 20 else None


class WorldBuilder:
    def __init__(self, place: BasePlace, arm: Arm | None = None, depth=None, voxel_mm: float = 4.0, radius_mm: float = 520.0,
                 baseline_mm: float = 28.0, stride: int = 3, depth_source: str = "mono-depth", min_views: int = 2,
                 carve_stride: int = 6, free_ratio: float = 1.0, min_h_mm: float | None = None,
                 carve_margin: float = 0.1, camera_roll_deg: float = 0.0, max_tilt_fix_deg: float = 40.0,
                 height_mode: bool = True):
        self.place, self.arm, self.depth = place, arm or Arm(), depth
        # 실물 카메라 장착 돌림(관절 자세 길에만). 가상 팔·진짜 자세(arm/view.camera)에는 쓰지 않는다
        self.roll = axis_angle([0.0, 0.0, 1.0], math.radians(camera_roll_deg)) if camera_roll_deg else None
        self.max_tilt_fix = max_tilt_fix_deg
        self.ratio_band = (0.65, 1.5)  # 다시점: 이 둘러보기의 작업대 비율(면 거리 ÷ 카메라 높이) 둘레로 받아 줄 범위
        self.table_ratio = None  # 다시점 모델이 낸 작업대 거리 ÷ 관절 자세 카메라 높이(실물 19장: 약 1.85 — 가까운 거리를 멀게 본다)
        self.table_band = 2.0 * voxel_mm  # 작업대(z=0)에서 이만큼 안의 칸
        self.keep_diag = False  # 시점마다 깊이·자세를 남긴다(reality/report.py 실패 화면 모음)
        self.height_mode = height_mode  # 작업대 맞춘 시점: 자리는 관절 자세 빛줄기, 모델은 높이만(아니면 모델 기울기로 통째로 돌린다)
        self.voxel, self.radius, self.baseline, self.stride = voxel_mm, radius_mm, baseline_mm, stride
        self.depth_source = depth_source
        # 깊이 모델(실물)은 시점마다 흔들린다: 칸 하나를 min_views 시점 넘게 맞혔고, 그 칸을 '비었다'고 지나간 시점보다
        # 맞힌 시점이 많아야 남긴다(자세를 아니까 빛줄기로 빈 곳을 깎는다). 렌더러 깊이(가상 팔)는 정확해서 그대로 쌓는다
        self.min_views, self.carve_stride, self.free_ratio, self.min_h = min_views, carve_stride, free_ratio, min_h_mm
        self.carve_margin = carve_margin
        r = int(math.ceil(radius_mm / voxel_mm))
        self.g_lo = np.array([-r, -r, int(math.floor(-25 / voxel_mm))])
        self.g_shape = tuple(int(v) for v in np.array([r, r, int(math.ceil(400 / voxel_mm))]) - self.g_lo + 1)
        self.reset(None, 0)

    def reset(self, scan_id: str | None, total: int) -> None:
        self.scan_id, self.total = scan_id, total
        self.raw: list[dict] = []  # 받은 시점(다시점 모델은 시점이 올 때마다 모두 다시 넣는다)
        self.pending: list[dict] = []  # 배율을 몰라 미룬 시점
        self.done = False
        self._clear()

    def _clear(self) -> None:
        self.cells: dict[tuple, np.ndarray] = {}  # 칸 → [Σx, Σy, Σz, Σr, Σg, Σb, n]
        self.hit_views = np.zeros(self.g_shape, np.int16)   # 칸마다 맞힌 시점 수
        self.support = np.zeros(self.g_shape, np.int16)     # 칸 둘레(이웃 26칸 포함)를 맞힌 시점 수: 깊이 모델이 시점마다 한 칸쯤 어긋나도 같은 것으로 센다
        self.free_views = np.zeros(self.g_shape, np.int16)  # 칸마다 빛줄기가 지나간(비었다고 본) 시점 수
        self.views: list[dict] = []
        self.scales: list[float] = []
        self.K_avg = None
        self.home_spot = None

    # ── 시점 하나 ──
    def pose(self, view: dict) -> np.ndarray:
        """카메라→밑동 4×4(OpenCV 축, mm)"""
        if view.get("camera"):
            c = view["camera"]
            x, y, z, w = c["orientation_xyzw"]
            R_site = quat_to_R([w, x, y, z]) @ GL_TO_CV
            T = np.eye(4)
            T[:3, :3] = self.place.R.T @ R_site
            T[:3, 3] = self.place.to_base(np.array(c["position_mm"], float))[0]
            return T
        T = self.arm.camera_from_deg(view["joints_deg"]).copy()
        T[:3, 3] *= 1000.0
        if self.roll is not None:
            T[:3, :3] = T[:3, :3] @ self.roll
        return T

    def _K(self, view: dict, w: int, h: int) -> np.ndarray:
        fov = (view.get("camera") or {}).get("fov_deg") or self.arm.fovy_deg
        return K_from_fov(w, h, fov)

    def add(self, view: dict) -> dict:
        if view["scan_id"] != self.scan_id:
            self.reset(view["scan_id"], int(view.get("total") or 0))
        rec = {"view": view, "rgb": decode_rgb(view["jpeg"]), "T": self.pose(view)}
        self.raw.append(rec)
        if view.get("last"):
            self.done = True
        if getattr(self.depth, "multiview", False) and not view.get("depth_png"):
            # 다시점 모델은 모든 시점을 다시 넣는다. 촘촘한 둘러보기(59곳)에서 시점마다 하면 밀린다 → 여덟 번쯤만, 끝에서는 꼭
            every = max(1, int(self.total or 0) // 8)
            if self.done or len(self.raw) % every == 0 or not self.views:
                return self._rebuild()
            return {"seq": int(view.get("seq") or 0), "ring": view.get("ring"), "cam_height_mm": round(float(rec["T"][2, 3]), 1),
                    "scale": 0.0, "how": "wait", "tilt_fix_deg": 0.0, "points": 0, "cells": len(self.cells)}
        info = self._place(rec, defer=not self.done)
        if info.get("deferred"):  # 배율을 아직 모른다(첫 시점이 작업물로 덮였다): 배율이 생기면 쌓는다
            self.pending.append(rec)
            return info
        while self.pending and (self.scales or self.done):
            self._place(self.pending.pop(0))
        return info

    def _rebuild(self) -> dict:
        """다시점 모델: 지금까지의 모든 시점을 관절 자세와 함께 한 번에 넣고 처음부터 다시 쌓는다"""
        recs = [r for r in self.raw if not r["view"].get("depth_png")]
        preds = self.depth([r["rgb"] for r in recs], [r["T"] for r in recs])
        self._clear()
        for r, (d, K) in zip(recs, preds):
            r["d"], r["K"] = d, K
            r["snap"] = self._snap(d, K, r["T"], r["view"])
        # 작업대 비율: 작업대가 화면 대부분인 시점(가까운·먼 고리)의 첫 면들 중앙값. 그 둘레의 면만 작업대로 다시 고른다
        # (실물 19장: 작업대 1.6~2.4배, 작업대 너머 바닥·의자 앉는 면 3.5~5배)
        ratios = [r["snap"][4] * 1000.0 / r["T"][2, 3] for r in recs
                  if r["snap"] is not None and r["view"].get("ring") in ("near", "far")]
        self.table_ratio = float(np.median(ratios)) if len(ratios) >= 3 else None
        if self.table_ratio is not None:
            rr = (self.table_ratio * self.ratio_band[0], self.table_ratio * self.ratio_band[1])
            for r in recs:
                r["snap"] = self._snap(r["d"], r["K"], r["T"], r["view"], ratio_range=rr)
        self.scales = [r["snap"][0] for r in recs if r["snap"] is not None]
        info = {}
        for r in self.raw:
            info = self._place(r)
        return info

    def _place(self, rec: dict, defer: bool = False) -> dict:
        view, rgb, T = rec["view"], rec["rgb"], rec["T"]
        h, w = rgb.shape[:2]
        R, t = T[:3, :3], T[:3, 3]
        info = {"seq": view.get("seq"), "ring": view.get("ring"), "cam_height_mm": round(float(t[2]), 1)}
        tilt = 0.0
        if view.get("depth_png"):
            d = decode_depth_mm(view["depth_png"])
            if d.shape != (h, w):
                d = np.array(Image.fromarray(d).resize((w, h), Image.NEAREST))
            K, s, how = self._K(view, w, h), 1.0, "sim"
        else:
            if "d" in rec:  # 다시점 모델이 이미 낸 깊이
                d, K, snap = rec["d"], rec["K"], rec["snap"]
            else:
                if self.depth is None:
                    raise RuntimeError("이 시점에는 깊이가 없다: --depth mapanything-mv(Spark)")
                d, K = self.depth(rgb)
                self.K_avg = K.copy() if self.K_avg is None else 0.8 * self.K_avg + 0.2 * K
                K = self.K_avg
                snap = self._snap(d, K, T, view)
                if snap is not None:
                    self.scales.append(snap[0])
            if snap is not None:
                s, Rc, tilt, n_m, dist_m = snap[:5]
                how = "plane"
                if self.height_mode:
                    # 자리는 관절 자세의 빛줄기로, 모델에서는 '작업대 위 높이'만 쓴다. 모델 기울기가 시점마다 10~28° 틀려
                    # 통째로 돌리면 카메라에서 먼 점이 옆으로 밀려 시점끼리 물체가 어긋났다(2026-12-08 실물)
                    d = self._height_depth(d, K, R, t, n_m, dist_m, s)
                    s = 1.0
                else:
                    R = R @ Rc  # 깊이 모델의 기울기를 작업대에 맞춘 만큼 카메라를 돌린 것과 같다
                    T = T.copy()
                    T[:3, :3] = R
            else:
                s, how = self._fallback_scale(d, K, view, R, t)
                if how == "model" and defer:
                    rec["d"], rec["K"], rec["snap"] = d, K, None
                    return dict(info, deferred=True)
            d = d * s
        if self.keep_diag:
            rec["diag"] = {"d": np.asarray(d, np.float32), "K": np.array(K, float), "T": np.array(T, float), "how": how,
                           "tilt": float(tilt), "s": float(s)}
        P, uv = unproject(d, K, stride=self.stride)
        cols = rgb[uv[:, 1], uv[:, 0]]
        Pb = P @ R.T + t
        r = np.hypot(Pb[:, 0], Pb[:, 1])
        keep = (r < self.radius) & (Pb[:, 2] > -25) & (Pb[:, 2] < 400) & (P[:, 2] < 900)
        self._integrate(Pb[keep], cols[keep])
        if how != "sim":
            self._carve(d, K, R, t)
        if view.get("ring") == "home" and self.home_spot is None:
            spot = view.get("laser_px") or find_laser(rgb)
            z = None
            if spot is not None:  # 깊이를 믿을 수 있으면(렌더러·작업대 배율) 점 둘레 깊이, 아니면 레이저 삼각측량
                z = _ring_median(d, spot, r0=4, r1=14) if how in ("sim", "plane", "floor", "median") else None
                z = z or self._laser_z(spot, K)
            if z is not None:  # 레이저 점(삼각측량)
                ray = np.array([(spot[0] - K[0, 2]) / K[0, 0], (spot[1] - K[1, 2]) / K[1, 1], 1.0])
                self.home_spot = (ray * z) @ R.T + t
            elif R[2, 2] < -0.3:  # 레이저가 없으면 시작 자세 카메라가 겨눈 작업대 자리(광축 ∩ z=0)
                self.home_spot = t + R[:, 2] * (-t[2] / R[2, 2])
        self.views.append({"seq": view.get("seq"), "ring": view.get("ring"), "T": T, "fov": math.degrees(2 * math.atan(h / 2 / K[1, 1])),
                           "scale": s, "how": how, "tilt_fix_deg": round(float(tilt), 1), "ts": view.get("ts")})
        info.update(scale=round(float(s), 4), how=how, tilt_fix_deg=round(float(tilt), 1), points=int(keep.sum()), cells=len(self.cells))
        return info

    def _laser_z(self, spot, K) -> float | None:
        f = (K[0, 0] + K[1, 1]) / 2
        r = math.hypot(spot[0] - K[0, 2], spot[1] - K[1, 2])
        return f * self.baseline / r if r > 15 else None

    def _snap(self, d: np.ndarray, K: np.ndarray, T: np.ndarray, view: dict,
              ratio_range: tuple[float, float] | None = None) -> tuple[float, np.ndarray, float] | None:
        """작업대 맞추기: (배율, 카메라 좌표 보정 회전, 고친 기울기 도) 또는 None.
        모델 깊이에서 '아래'(관절 자세가 말하는)에 가까운 가장 큰 면을 찾아, 그 법선을 '아래'로 돌리고 거리를 카메라 높이로.
        시작 자세는 작업물이 화면을 덮어 작업물 윗면을 작업대로 잘못 잡으니 맞추지 않는다"""
        R, t = T[:3, :3], T[:3, 3]
        if view.get("ring") == "home" or t[2] < 20:
            return None
        n_ref = -(R.T @ np.array([0.0, 0.0, 1.0]))  # 카메라 좌표에서 작업대 쪽(아래)
        if n_ref[2] < 0.2:  # 카메라가 아래를 보지 않는다(작업대가 안 보인다)
            return None
        P, _ = unproject(d, K, stride=4)
        if len(P) < 500:
            return None
        # ratio_range: 면까지 거리(모델, m) ÷ 카메라 높이(m)로 받아 줄 범위(_rebuild가 이 둘러보기의 작업대 비율로 정한다).
        # 2026-12-08 실물 19장: 먼 고리는 작업대 너머를 보고, 가장 큰 '아래' 면이 의자 앉는 면·바닥이었다 → 그걸 작업대로 맞춰 바닥이 작업대 위에 펴졌다
        rng_m = None if ratio_range is None else (t[2] / 1000.0 * ratio_range[0], t[2] / 1000.0 * ratio_range[1])
        fit = fit_table(P, 0.012 * float(np.median(P[:, 2])), n_ref, self.max_tilt_fix, dist_range=rng_m)
        if fit is None or fit[2].mean() < (0.08 if rng_m else 0.15):
            return None
        n, dist, _ = fit
        if dist <= 0 or (rng_m and not (rng_m[0] <= dist <= rng_m[1])):
            return None
        tilt = math.degrees(math.acos(min(1.0, float(n @ n_ref))))
        return float(t[2] / dist), rot_between(n, n_ref), tilt, n, dist

    def _height_depth(self, d: np.ndarray, K: np.ndarray, R: np.ndarray, t: np.ndarray, n: np.ndarray, dist: float,
                      s: float) -> np.ndarray:
        """모델 깊이 → '모델 작업대 면 위 높이'(배율 s로 mm) → 관절 자세 빛줄기가 그 높이에 닿는 깊이.
        작업대 픽셀은 정확히 관절 자세의 작업대(z=0)에 앉고, 솟은 픽셀은 빛줄기 위에서 제 높이에 앉는다"""
        h, w = d.shape
        vs, us = np.mgrid[0:h, 0:w]
        rx, ry = (us - K[0, 2]) / K[0, 0], (vs - K[1, 2]) / K[1, 1]
        P = np.stack([rx * d, ry * d, d], -1)
        hgt = np.clip((dist - P @ n) * s, -30.0, 400.0)  # 모델 면에서 카메라 반대쪽(위)으로 잰 높이
        down = rx * R[2, 0] + ry * R[2, 1] + R[2, 2]  # 빛줄기(카메라 z=1)의 밑동 z 성분
        lam = (hgt - t[2]) / np.where(down < -0.05, down, np.nan)
        ok = (d > 0) & np.isfinite(lam) & (lam > 0) & (hgt < t[2] - 5.0)
        out = np.where(ok, lam, 0.0).astype(np.float32)
        return out

    def _fallback_scale(self, d: np.ndarray, K: np.ndarray, view: dict, R: np.ndarray, t: np.ndarray) -> tuple[float, str]:
        """작업대 면을 못 찾은 시점: 아래를 보면 '보이는 가장 낮은 곳 = 작업대'(floor), 아니면 레이저, 아니면 다른 시점들의 중앙값.
        시작 자세는 작업물이 화면을 덮어 면 맞추기가 안 되지만 화면 가장자리에 작업대가 보인다(2026-12-08 실물: 중앙값 배율이면
        화면 100%가 작업대 밑으로 갔다).
        다시점 모델은 시작 자세 말고는 바닥 배율을 쓰지 않는다(작업대 너머를 보는 시점에서 '가장 낮은 곳'은 방바닥이다):
        작업대로 맞춘 시점들의 중앙값, 그것도 없으면 미터 그대로(metric)"""
        if getattr(self.depth, "multiview", False) and view.get("ring") != "home":
            if self.scales:
                return float(np.median(self.scales)), "median"
            return 1000.0, "metric"
        if R[2, 2] < -0.3 and t[2] > 5:
            P, _ = unproject(d, K, stride=6)
            if len(P) > 300:
                a = (P @ R.T)[:, 2]
                lo = float(np.percentile(a, 3))
                if lo < 0:
                    s = -t[2] / lo
                    med = float(np.median(self.scales)) if self.scales else None
                    if med is None or 0.2 < s / med < 5.0:
                        return s, "floor"
        spot = view.get("laser_px") or None
        if spot is not None and not self.scales:
            z = self._laser_z(spot, K)
            ring = _ring_median(d, spot)
            if z and ring:
                return float(z / ring), "laser"
        if self.scales:
            return float(np.median(self.scales)), "median"
        return 1.0, "model"

    def _grid(self, keys: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """칸 번호(정수 3개) → 격자 첨자와 격자 안인지"""
        g = keys - self.g_lo
        ok = np.all((g >= 0) & (g < np.array(self.g_shape)), axis=1)
        return g, ok

    def _carve(self, d: np.ndarray, K: np.ndarray, R: np.ndarray, t: np.ndarray) -> None:
        """이 시점의 빛줄기가 잰 깊이 앞에서 지나간 칸을 '비었다' 한 표(시점당 칸마다 한 번)"""
        h, w = d.shape
        vs, us = np.mgrid[0:h:self.carve_stride, 0:w:self.carve_stride]
        z = d[vs, us].reshape(-1)
        ray = np.stack([(us.reshape(-1) - K[0, 2]) / K[0, 0], (vs.reshape(-1) - K[1, 2]) / K[1, 1], np.ones(z.size)], 1)
        ok = (z > 0) & np.isfinite(z)
        ray, z = ray[ok], z[ok]
        stop = z * (1 - self.carve_margin) - 2 * self.voxel  # 잰 깊이 바로 앞까지만(깊이 모델 오차만큼 남긴다)
        steps = np.arange(30.0, float(np.percentile(stop, 99)) if len(stop) else 0.0, self.voxel)
        free = np.zeros(self.g_shape, bool)
        dirs = ray @ R.T
        for s in steps:
            m = stop > s
            if not m.any():
                break
            g, inside = self._grid(np.floor((t + dirs[m] * s) / self.voxel).astype(np.int32))
            g = g[inside]
            free[g[:, 0], g[:, 1], g[:, 2]] = True
        self.free_views += free

    def _integrate(self, P: np.ndarray, cols: np.ndarray) -> None:
        if not len(P):
            return
        keys = np.floor(P / self.voxel).astype(np.int32)
        uniq, inv = np.unique(keys, axis=0, return_inverse=True)
        g, inside = self._grid(uniq)
        g = g[inside]
        self.hit_views[g[:, 0], g[:, 1], g[:, 2]] += 1
        if len(g):  # 이 시점이 맞힌 칸과 그 이웃(한 칸)을 한 표씩
            lo, hi = np.maximum(g.min(0) - 1, 0), np.minimum(g.max(0) + 2, np.array(self.g_shape))
            box = np.zeros(tuple(hi - lo), bool)
            box[tuple((g - lo).T)] = True
            grown = box.copy()
            for ax in range(3):
                a = grown.copy()
                sl_a, sl_b = [slice(None)] * 3, [slice(None)] * 3
                sl_a[ax], sl_b[ax] = slice(1, None), slice(None, -1)
                a[tuple(sl_a)] |= grown[tuple(sl_b)]
                a[tuple(sl_b)] |= grown[tuple(sl_a)]
                grown = a
            self.support[lo[0]:hi[0], lo[1]:hi[1], lo[2]:hi[2]] += grown
        inv = inv.reshape(-1)
        acc = np.zeros((len(uniq), 7))
        np.add.at(acc[:, 0:3], inv, P)
        np.add.at(acc[:, 3:6], inv, cols.astype(float))
        np.add.at(acc[:, 6], inv, 1.0)
        for k, a in zip(map(tuple, uniq), acc):
            old = self.cells.get(k)
            self.cells[k] = a if old is None else old + a

    # ── 지도 ──
    def points(self) -> tuple[np.ndarray, np.ndarray]:
        if not self.cells:
            return np.zeros((0, 3)), np.zeros((0, 3))
        A = np.array(list(self.cells.values()))
        if self.min_views > 1 and any(v["how"] != "sim" for v in self.views):
            g, inside = self._grid(np.array(list(self.cells.keys()), np.int32))
            g = np.clip(g, 0, np.array(self.g_shape) - 1)
            hv, fv = self.hit_views[g[:, 0], g[:, 1], g[:, 2]], self.free_views[g[:, 0], g[:, 1], g[:, 2]]
            sup = self.support[g[:, 0], g[:, 1], g[:, 2]]
            z = A[:, 2] / A[:, 6]
            # 작업대 칸은 시점마다 작업대에 맞춰 놓았으니 한 시점만 봐도 남긴다. 솟은 칸은 그 칸을 두 시점, 또는 둘레를 세 시점 넘게 봐야 남긴다
            table = np.abs(z) < self.table_band
            A = A[inside & (hv * self.free_ratio >= fv) & (table | (hv >= self.min_views))]
        n = A[:, 6:7]
        return A[:, 0:3] / n, A[:, 3:6] / n

    def plate_offset(self, P: np.ndarray) -> float:
        """작업대 높이 다시 맞추기: z=0 근처(±15mm) 점들의 중앙값(관절 0점 오차·작업대 두께)"""
        low = P[np.abs(P[:, 2]) < 15, 2]
        return float(np.median(low)) if len(low) > 200 else 0.0

    def message(self, phase: str) -> dict:
        P, C = self.points()
        dz = self.plate_offset(P) if len(P) else 0.0
        P = P - np.array([0.0, 0.0, dz])
        model = any(v["how"] != "sim" for v in self.views)
        min_h = self.min_h if self.min_h is not None else (15.0 if model else 8.0)  # 깊이 모델은 작업대가 ±10mm 흔들린다
        blobs = [b for b in objects_from_points(P, cell_mm=6.0, min_h=min_h, min_cells=6)
                 if np.hypot(*b.footprint.mean(0)) > 80.0]  # 밑동 바로 둘레는 팔 자신이다
        spot = None if self.home_spot is None else self.home_spot - np.array([0.0, 0.0, dz])
        target = None
        if blobs and spot is not None:  # 레이저 점(없으면 시작 자세 광축)에 점이 가장 가까이 닿은 덩어리. 껍질(hull)은 흩어진 덩어리면 너무 넓다
            near = [float(np.min(np.hypot(*(P[bl.idx, :2] - spot[:2]).T))) for bl in blobs]
            k = int(np.argmin(near))
            target = k if near[k] < (40.0 if model else 25.0) else None
        site = self.place.to_site(P) if len(P) else np.zeros((0, 3))
        mm = np.round(site).clip(-32768, 32767).astype("<i2")
        body = {"map_id": (self.scan_id or "scan")[:64], "phase": phase, "views": len(self.views), "voxel_mm": self.voxel,
                "count": int(len(mm)), "points": _b64(mm), "colors": _b64(np.clip(C, 0, 255).astype(np.uint8)),
                "depth_source": self.depth_source, "base_mm": [round(float(v), 1) for v in self.place.to_site(np.zeros(3))[0]]}
        if self.total:
            body["views_total"] = self.total
        hows = [v["how"] for v in self.views]
        body["scale_source"] = "sim" if "sim" in hows else ("plane" if "plane" in hows else ("laser" if "laser" in hows else "model"))
        poses = []
        for v in self.views:
            Rs = self.place.R @ v["T"][:3, :3] @ GL_TO_CV
            ps = self.place.to_site(v["T"][:3, 3] - np.array([0.0, 0.0, dz]))[0]
            poses.append({"position_mm": [round(float(x), 1) for x in ps], "orientation_xyzw": quat_xyzw(Rs), "fov_deg": round(v["fov"], 2)})
        if poses:
            body["view_poses"] = poses[:96]  # chase 둘러보기는 67곳(계약 maxItems 96)
            body["camera"] = poses[-1]
        objs = []
        for k, b in enumerate(blobs[:64]):
            fp = self.place.to_site(np.c_[b.footprint, np.zeros(len(b.footprint))])
            if len(fp) >= 3:
                objs.append({"id": f"obj-{k + 1}", "kind": "target" if k == target else "object",
                             "footprint_mm": [[round(float(x), 1) for x in p] for p in fp[:64]], "height_mm": round(max(b.height, 0.0), 1)})
        if objs:
            body["objects"] = objs
        if spot is not None:
            body["laser_spot_mm"] = [round(float(x), 1) for x in self.place.to_site(spot)[0]]
        self.last_summary = {"points": int(len(mm)), "objects": len(objs), "target": target, "plate_dz_mm": round(dz, 1),
                             "heights": [round(b.height) for b in blobs[:8]], "hows": hows,
                             "tilt_fix_deg": [v.get("tilt_fix_deg", 0.0) for v in self.views],
                             "table_ratio": None if self.table_ratio is None else round(self.table_ratio, 2)}
        return body

    def home_drift(self) -> tuple[float, float] | None:
        """첫 시점과 마지막 시점(같은 자세)의 카메라 자세 차이(도, mm). 관절 자세면 반복 정밀도, 영상 자세면 이어 붙이기 흔들림"""
        homes = [v for v in self.views if v["ring"] == "home"]
        if len(homes) < 2:
            return None
        A, B = homes[0]["T"], homes[-1]["T"]
        D = np.linalg.inv(A) @ B
        ang = math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(D[:3, :3]) - 1) / 2))))
        return round(ang, 2), round(float(np.linalg.norm(D[:3, 3])), 1)


def save_view(out: Path, view: dict) -> None:
    out.mkdir(parents=True, exist_ok=True)
    seq = int(view.get("seq") or 0)
    (out / f"{seq:03d}.jpg").write_bytes(base64.b64decode(view["jpeg"]))
    meta = {k: v for k, v in view.items() if k not in ("jpeg", "depth_png")}
    if view.get("depth_png"):
        (out / f"{seq:03d}_depth.png").write_bytes(base64.b64decode(view["depth_png"]))
    with (out / "views.jsonl").open("a") as f:
        f.write(json.dumps(meta, ensure_ascii=False) + "\n")


def frozen_frame(prev: dict | None, view: dict, moved_deg: float = 3.0) -> bool:
    """팔은 움직였는데(관절 각이 moved_deg 넘게 변함) 영상이 앞 시점과 바이트까지 같은가 = 카메라가 멈춰 옛 영상을 보낸다.
    2026-12-09 둘러보기 7번: MIC 카메라가 멈춘 채 59시점이 모두 같은 한 장이었고, 빈 지도가 나갔다"""
    if not prev or prev.get("scan_id") != view.get("scan_id") or prev.get("jpeg") != view.get("jpeg"):
        return False
    a, b = prev.get("joints_deg") or {}, view.get("joints_deg") or {}
    return any(abs(float(b[k]) - float(a[k])) > moved_deg for k in b if k in a)


def load_scan(d: Path) -> list[dict]:
    views = []
    for ln in (d / "views.jsonl").read_text().splitlines():
        v = json.loads(ln)
        seq = int(v.get("seq") or 0)
        v["jpeg"] = base64.b64encode((d / f"{seq:03d}.jpg").read_bytes()).decode()
        dp = d / f"{seq:03d}_depth.png"
        if dp.exists():
            v["depth_png"] = base64.b64encode(dp.read_bytes()).decode()
        views.append(v)
    return views


def make_builder(a, place: "BasePlace"):
    """지도 만드는 쪽. recon·recon-sim = 2판(ADR 0020: 대응점·팔 보정·삼각측량 + 채우기 + 물체 이름표), 나머지 = 1판(ADR 0019)"""
    if a.depth in ("recon", "recon-sim"):
        import recon as RC  # noqa: PLC0415
        import recon_map as RM  # noqa: PLC0415

        prompts = json.loads(Path(a.prompts).read_text("utf-8")) if a.prompts else None
        out = ROOT / a.save_dir if a.save_dir else None
        if a.depth == "recon-sim":  # 맥 Mock: 모델 없이(가상 팔의 렌더러 깊이·진짜 자세로 대응점, 틀어 놓은 깊이로 채우기)
            return RM.ReconWorld(place, RM.SimMatcher(), mono=RM.SimDepth(), voxel_mm=a.voxel_mm, radius_mm=a.radius_mm, prompts=prompts,
                                 out_dir=out, log=log)
        if getattr(a, "cache", False):  # 다시 계산: 저장해 둔 모델 결과가 있으면 모델을 올리지 않는다(처음 쓸 때만 올린다)
            return RM.ReconWorld(place, RM.Lazy(lambda: RC.RoMa(a.roma), "roma"), mono=RM.Lazy(RM.MoGe2, "moge2"),
                                 detector=RM.Lazy(RM.Detector, "detector"), segmenter=RM.Lazy(RM.Segmenter, "segmenter"),
                                 voxel_mm=a.voxel_mm, radius_mm=a.radius_mm, prompts=prompts, out_dir=out, log=log, cache=True)
        log("모델 올리는 중: RoMa v2, MoGe-2, MM-Grounding-DINO, SAM 2.1")
        return RM.ReconWorld(place, RC.RoMa(a.roma), mono=RM.MoGe2(), detector=RM.Detector(), segmenter=RM.Segmenter(),
                             voxel_mm=a.voxel_mm, radius_mm=a.radius_mm, prompts=prompts, out_dir=out, log=log)
    depth, src = make_depth(a.depth)
    return WorldBuilder(place, depth=depth, voxel_mm=a.voxel_mm, radius_mm=a.radius_mm, baseline_mm=a.baseline_mm, depth_source=src,
                        camera_roll_deg=a.camera_roll_deg)


def weld_from_look(a, wb, view: dict, publish) -> dict | None:
    """바라보기 자세의 한 장 → world/weld(ADR 0030). 그 둘러보기의 지도가 끝났을 때만. 영상은 둘러보기 폴더에 look.jpg·look.json으로 남긴다"""
    if a.save_dir:
        out = ROOT / a.save_dir / view["scan_id"]
        out.mkdir(parents=True, exist_ok=True)
        (out / "look.jpg").write_bytes(base64.b64decode(view["jpeg"]))
        (out / "look.json").write_text(json.dumps({k: v for k, v in view.items() if k != "jpeg"}, ensure_ascii=False))
    if not hasattr(wb, "weld_message") or not wb.done or view.get("scan_id") != wb.scan_id:
        log("바라보기 영상: 지도가 없거나 다른 둘러보기라 이음선 경로를 내지 않는다", view.get("scan_id"), wb.scan_id)
        return None
    t0 = time.time()
    try:
        body = wb.weld_message(view)
    except Exception as e:  # noqa: BLE001  경로를 못 내도 지도는 그대로
        body = {"map_id": view["scan_id"][:64], "status": "no_pin", "message": f"이음선 경로 계산 실패: {e}"[:500]}
    publish(body)
    log(f"이음선 경로: {body.get('status')} {body.get('seam') or ''} {body.get('length_mm') or ''}mm {body.get('message') or ''} "
        f"{int((time.time() - t0) * 1000)}ms")
    return body


def make_looks(a, wb, place, publish):
    """보이는 모습(ADR 0023: 사진 지도 world/photo, 스플랫 world/splat)을 뒤에서 만드는 쪽. 2판 지도(recon)에서만"""
    kinds = [k for k in (a.looks or "").split(",") if k]
    if not kinds or not hasattr(wb, "keep_look"):
        return None
    import looks as LK  # noqa: PLC0415

    wb.keep_look = True
    return LK.Looks(publish, place, kinds=kinds, steps=a.splat_steps, log=log)


def make_depth(name: str):
    if name == "none":
        return None, "sim-render"
    import depth as D  # noqa: PLC0415
    m = D.make(name)
    return m, ("multi-view-depth" if getattr(m, "multiview", False) else "mono-depth")


def run(a) -> None:
    import paho.mqtt.client as mqtt

    place = BasePlace.load(a.site, a.cell)
    wb = make_builder(a, place)
    base = TOPIC.format(site=a.site, cell=a.topic_cell or a.cell)
    inbox: list = []
    looks = make_looks(a, wb, place, lambda suffix, body: c.publish(base + suffix, json.dumps(dict(v=1, ts=int(time.time() * 1000), **body)),
                                                                  qos=1, retain=True))
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"world-{a.cell}-{int(time.time()) % 10000}")
    c.on_connect = lambda cl, *_: (cl.subscribe(base + "arm/view", qos=1), log("MQTT 연결:", a.broker, base + "arm/view"))
    c.on_message = lambda _c, _u, m: inbox.append(m.payload)
    host, _, port = a.broker.partition(":")
    c.connect(host, int(port or 1883), keepalive=30)
    c.loop_start()
    log("둘러보기 지도 대기:", a.site, a.cell, "깊이", a.depth)
    prev, frozen = None, 0  # 앞 시점(같은 영상 되풀이를 알아채려고), 되풀이된 횟수
    while True:
        if not inbox:
            time.sleep(0.05)
            continue
        raw = inbox.pop(0)
        try:
            view = json.loads(raw)
        except ValueError:
            continue
        t0 = time.time()
        if view.get("ring") == "look":  # 바라보기 자세에 닿아 찍은 한 장(ADR 0030): 둘러보기에 넣지 않고 이음선 경로를 낸다
            weld_from_look(a, wb, view, lambda body: c.publish(base + "world/weld", json.dumps(dict(v=1, ts=int(time.time() * 1000), **body)),
                                                               qos=1, retain=True))
            continue
        if a.save_dir:
            save_view(ROOT / a.save_dir / view["scan_id"], view)
        if looks and view["scan_id"] != wb.scan_id:
            looks.cancel()  # 새 둘러보기: 앞 지도의 보이는 모습 만들기는 그만둔다
        if frozen_frame(prev, view):
            frozen += 1
            if frozen in (1, 5, 20):
                log(f"⚠ 시점 {view.get('seq')}: 팔은 움직였는데 영상이 앞 시점과 똑같다({frozen}번째). MIC 카메라가 멈췄을 수 있다"
                    "(MIC 기록의 select() timeout, `systemctl --user restart weld-arm-bridge`). 이 지도는 믿을 수 없다")
        elif prev and prev.get("scan_id") != view.get("scan_id"):
            frozen = 0
        prev = {k: view.get(k) for k in ("scan_id", "jpeg", "joints_deg")}
        info = wb.add(view)
        body = wb.message("ready" if wb.done else "scanning")
        c.publish(base + "world", json.dumps(dict(v=1, ts=int(time.time() * 1000), **body)), qos=1, retain=True)
        if wb.done and hasattr(wb, "look_message"):  # 대상을 바라보는 팔 자세(ADR 0029): 서버가 받아 팔에 arm/look으로 보낸다
            try:
                lk = wb.look_message()
            except Exception as e:  # noqa: BLE001  자세를 못 풀어도 지도는 그대로
                lk = {"map_id": body["map_id"], "status": "unreachable", "message": f"자세 계산 실패: {e}"[:500]}
            c.publish(base + "world/look", json.dumps(dict(v=1, ts=int(time.time() * 1000), **lk)), qos=1, retain=True)
            log("바라보기 자세:", lk.get("status"), lk.get("label"), lk.get("joints_deg"), lk.get("distance_mm"), lk.get("center_err_px"), lk.get("message") or "")
        if looks and wb.done:
            looks.start(getattr(wb, "look", None), body["map_id"])  # 지도는 나갔다. 사진 지도·스플랫은 뒤에서 만들어 따로 낸다
        log(f"시점 {info['seq']}({info['ring']}) 카메라 높이 {info['cam_height_mm']}mm 배율 {info['how']} {info['scale']} "
            f"점 {info['points']} → 칸 {info['cells']}  {int((time.time() - t0) * 1000)}ms  {wb.last_summary}")
        if wb.done:
            log("둘러보기 끝:", wb.scan_id, "처음·끝 자세 차이", wb.home_drift(), wb.last_summary)


def main() -> None:
    ap = argparse.ArgumentParser(description="작업 전 둘러보기 지도(ADR 0019)")
    ap.add_argument("--broker", default="localhost", help="host[:port]")
    ap.add_argument("--site", default="ship-block")
    ap.add_argument("--cell", default=None, help="셀 id(기본: 사이트의 첫 셀)")
    ap.add_argument("--topic-cell", default=None,
                    help="토픽에 쓸 셀 id(기본 --cell). 자리(셀 자세)는 --cell 것을 쓰고 듣고 내는 토픽만 바꾼다: 같은 팔로 다른 지도를 따로 만들 때(예 spider-up)")
    ap.add_argument("--depth", default="none", choices=["none", "recon", "recon-sim", "mapanything-mv", "mapanything", "da3-mono", "flat"],
                    help="지도 만드는 법. recon = 2판(실물 기본, ADR 0020: RoMa v2 대응점 + 팔 보정 삼각측량 + MoGe-2 채우기 + "
                         "Grounding DINO·SAM 2.1 물체 이름표), recon-sim = 2판을 모델 없이(가상 팔 Mock), "
                         "mapanything-mv = 1판(모든 시점을 관절 자세와 함께 깊이 모델 하나에), none이면 가상 팔 깊이(depth_png)만")
    ap.add_argument("--roma", default="base", help="RoMa v2 설정(turbo·fast·base·precise)")
    ap.add_argument("--prompts", help="찾을 물체 이름 JSON({target: [...], objects: [...]}). 없으면 recon_map.PROMPTS")
    ap.add_argument("--camera-roll-deg", type=float, default=None,
                    help="실물 카메라 장착 돌림(도). 기본: 깊이 모델로 실물을 계산하면 reality/real_camera.json, 아니면 0")
    ap.add_argument("--voxel-mm", type=float, default=None, help="칸 크기(기본: 렌더러 깊이 4, 깊이 모델 6)")
    ap.add_argument("--radius-mm", type=float, default=520.0, help="밑동에서 이만큼 안의 점만 쌓는다")
    ap.add_argument("--baseline-mm", type=float, default=28.0)
    ap.add_argument("--save-dir", default="data/scans", help="받은 시점을 여기에 남긴다(빈 값이면 안 남긴다)")
    ap.add_argument("--looks", default="photo",
                    help="지도가 끝난 뒤 만들 보이는 모습(쉼표로): photo = 사진 지도(world/photo), splat = 가우시안 스플랫(world/splat, Spark에서만). "
                         "빈 값이면 안 만든다(ADR 0023)")
    ap.add_argument("--splat-steps", type=int, default=2000, help="스플랫 학습 걸음 수")
    ap.add_argument("--replay", help="저장한 둘러보기 폴더를 다시 계산해 요약을 찍는다(--out으로 world 몸통)")
    ap.add_argument("--out")
    ap.add_argument("--cache", action="store_true",
                    help="--replay(recon)에서 시점마다의 모델 결과·대응점을 --save-dir/<scan>/cache에 두고 다시 쓴다(두 번째부터 몇 초)")
    ap.add_argument("--publish", action="store_true", help="--replay 결과를 --broker의 world(retained)로 낸다")
    ap.add_argument("--report", help="--replay 결과를 실패 화면 모음(HTML, 시점마다 원본·깊이·높이·지도 되투영)으로 남긴다")
    ap.add_argument("--no-look", action="store_true", help="--publish에서 world/look·world/weld는 내지 않는다(지도만 다시 낼 때. 팔을 움직일 신호의 재료를 다시 내지 않는다)")
    ap.add_argument("--dump-steps", help="--replay에서 시점이 들어올 때마다(--dump-every) 그때까지의 지도 점(world 몸통의 points·colors)과 걸린 시간을 이 폴더에 남긴다(지도가 자라는 과정, ADR 0039)")
    ap.add_argument("--dump-every", type=int, default=3)
    ap.add_argument("--splat-path", help="--replay(recon) 끝에 스플랫을 배우고 이 길(path.json: path_world_to_cam·K·size, 작업대 m)을 따라 그린다")
    ap.add_argument("--splat-out", help="--splat-path 그림을 둘 폴더")
    ap.add_argument("--dump", help="--replay(recon) 끝 지도 점 전부(작업대 좌표, 솎기 전)·색·카메라 자리·보고를 npz로 남긴다(평가용)")
    ap.add_argument("--as-real", action="store_true",
                    help="--replay에서 가상 팔의 렌더러 깊이·진짜 자세를 버리고 실물처럼(관절 각 + --depth 모델) 계산한다")
    a = ap.parse_args()
    a.cell = a.cell or site_cell(a.site, None)["id"]
    a.voxel_mm = a.voxel_mm or (4.0 if a.depth in ("none", "recon", "recon-sim") else 6.0)
    if a.camera_roll_deg is None:  # 가상 팔 깊이(none)와 가상 팔 기록을 실물처럼 다시 돌리기(--as-real)는 가상 카메라 그대로
        a.camera_roll_deg = real_camera_roll() if a.depth != "none" and not a.as_real else 0.0
    if a.replay:
        place = BasePlace.load(a.site, a.cell)
        wb = make_builder(a, place)
        wb.keep_diag = bool(a.report)
        sent: list = []
        looks = make_looks(a, wb, place, lambda suffix, b: sent.append((suffix, b))) if a.publish or a.out else None
        if a.splat_path and hasattr(wb, "keep_look"):
            wb.keep_look = True
        steps_dir, t_run, steps_log = (Path(a.dump_steps) if a.dump_steps else None), time.time(), []
        if steps_dir is not None:
            steps_dir.mkdir(parents=True, exist_ok=True)
        scan_views = load_scan(Path(a.replay))
        for n, v in enumerate(scan_views):
            if a.as_real:
                v.pop("depth_png", None)
                v.pop("camera", None)
            last_view = n == len(scan_views) - 1
            if last_view:
                t_last = time.time()
            print(json.dumps(wb.add(v), ensure_ascii=False))
            if steps_dir is not None and not last_view and n % max(1, a.dump_every) == 0:
                t_pause = time.time()
                b = wb.message("scanning")
                (steps_dir / f"{n:03d}.json").write_text(json.dumps({"points": b["points"], "colors": b["colors"], "count": b["count"]}))
                steps_log.append({"n": n, "seq": int(v.get("seq") or 0), "view_ts": v.get("ts"), "count": b["count"],
                                  "compute_s": round(t_pause - t_run, 2)})
                t_run += time.time() - t_pause  # 떠 두는 시간은 계산 시간에서 뺀다
        body = wb.message("ready")
        if steps_dir is not None:
            (steps_dir / "final.json").write_text(json.dumps({"points": body["points"], "colors": body["colors"], "count": body["count"]}))
            (steps_dir / "timing.json").write_text(json.dumps({
                "depth": a.depth, "views": len(scan_views), "steps": steps_log, "total_compute_s": round(time.time() - t_run, 2),
                "finish_s": round(time.time() - t_last, 2), "report_seconds": (getattr(wb, "report", None) or {}).get("seconds"),
                "note": "compute_s: 다시 돌리기에서 그 시점까지 걸린 계산 시간(팔을 기다리지 않는다). finish_s: 마지막 시점이 들어온 뒤 지도가 나올 때까지"}, ensure_ascii=False))
        print(json.dumps({"summary": wb.last_summary, "home_drift": wb.home_drift()}, ensure_ascii=False))
        look = wb.look_message() if hasattr(wb, "look_message") else None
        if look:
            print(json.dumps({"look": look}, ensure_ascii=False))
        weld = None
        lj = Path(a.replay) / "look.json"
        if lj.exists() and (Path(a.replay) / "look.jpg").exists() and hasattr(wb, "weld_message"):  # 바라보기 자세의 한 장이 있으면 이음선 경로(ADR 0030)
            lv = json.loads(lj.read_text())
            lv["jpeg"] = base64.b64encode((Path(a.replay) / "look.jpg").read_bytes()).decode("ascii")
            t0 = time.time()
            weld = wb.weld_message(lv)
            print(json.dumps({"weld": {k: v for k, v in weld.items() if k not in ("joints_path", "seam_mm", "path_px")},
                              "points": len(weld.get("joints_path") or []), "seconds": round(time.time() - t0, 1)}, ensure_ascii=False))
        if a.splat_path and getattr(wb, "look", None):
            import looks as LK  # noqa: PLC0415
            import splat as SP  # noqa: PLC0415
            from PIL import Image  # noqa: PLC0415

            t_sp = time.time()
            made = LK.make_splat(wb.look, place, steps=a.splat_steps, log=log)
            pj = json.loads(Path(a.splat_path).read_text())
            sd = Path(a.splat_out or (Path(a.splat_path).parent / "splat"))
            sd.mkdir(parents=True, exist_ok=True)
            if made is not None:
                _, g, srep = made
                train_s = time.time() - t_sp
                import numpy as np  # noqa: PLC0415
                Kp, size = np.array(pj["K"], float), tuple(pj["size"])
                for k, w2c in enumerate(pj["path_world_to_cam"]):
                    rgb, _, _ = SP.render(g, np.array(w2c, float), Kp, size, bg=(0.90, 0.905, 0.915))
                    Image.fromarray(rgb).save(sd / f"{k:04d}.jpg", quality=93)
                (sd / "timing.json").write_text(json.dumps({"train_s": round(train_s, 1), "count": int(len(g["means"])), "report": srep,
                                                            "frames": len(pj["path_world_to_cam"]), "size": list(size)}, default=str))
                print("스플랫을 길 따라 그렸다:", sd, f"{len(pj['path_world_to_cam'])}장, 배우기 {train_s:.0f}초")
        if a.dump and getattr(wb, "final", None) is not None:
            import numpy as np  # noqa: PLC0415
            cams = np.array([(wb.A @ wb.rig.pose(f["joints_deg"]))[:3, 3] for f in wb.frames]) if wb.rig is not None else np.zeros((0, 3))
            np.savez_compressed(a.dump, P=wb.final["P"].astype(np.float32), C=np.asarray(wb.final["C"], np.uint8), cams=cams,
                                rings=np.array([str(f.get("ring")) for f in wb.frames]), A=wb.A,
                                rig=json.dumps(wb.rig.to_json() if wb.rig is not None else {}),
                                report=json.dumps(wb.report, ensure_ascii=False, default=str))
            print("남김:", a.dump)
        if a.out:
            Path(a.out).write_text(json.dumps(dict(v=1, ts=int(time.time() * 1000), **body)))
        if a.report:
            import report  # noqa: PLC0415
            report.write(wb, body, Path(a.report), title=f"{Path(a.replay).name} · {a.depth}")
            print("실패 화면 모음:", a.report)
        if a.publish:  # 고친 계산으로 다시 만든 지도를 관제 화면(/live)에 바로 낸다(retained)
            import paho.mqtt.client as mqtt  # noqa: PLC0415

            c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
            host, _, port = a.broker.partition(":")
            c.connect(host, int(port or 1883), keepalive=30)
            c.loop_start()
            topic = TOPIC.format(site=a.site, cell=a.topic_cell or a.cell) + "world"
            c.publish(topic, json.dumps(dict(v=1, ts=int(time.time() * 1000), **body)), qos=1, retain=True).wait_for_publish(10)
            print("냈다:", topic)
            if a.no_look:
                look = weld = None
            if look:  # 서버는 자기가 방금 시킨 둘러보기의 것만 팔에 보낸다(지난 둘러보기를 다시 내도 팔은 움직이지 않는다)
                c.publish(topic + "/look", json.dumps(dict(v=1, ts=int(time.time() * 1000), **look)), qos=1, retain=True).wait_for_publish(10)
            if weld:  # 서버는 자기가 시킨 둘러보기이고 팔이 바라보기 자세에 쉴 때만 제안으로 낸다
                c.publish(topic + "/weld", json.dumps(dict(v=1, ts=int(time.time() * 1000), **weld)), qos=1, retain=True).wait_for_publish(10)
            if looks:
                looks.start(getattr(wb, "look", None), body["map_id"])
                looks.wait()
                for suffix, b in sent:
                    raw = json.dumps(dict(v=1, ts=int(time.time() * 1000), **b))
                    c.publish(TOPIC.format(site=a.site, cell=a.topic_cell or a.cell) + suffix, raw, qos=1, retain=True).wait_for_publish(60)
                    print("냈다:", suffix, f"{len(raw) / 1e6:.2f}MB")
            c.loop_stop()
        elif looks and a.out:
            looks.start(getattr(wb, "look", None), body["map_id"])
            looks.wait()
            for suffix, b in sent:
                Path(a.out).with_suffix("." + suffix.split("/")[-1] + ".json").write_text(json.dumps(dict(v=1, ts=int(time.time() * 1000), **b)))
        return
    run(a)


if __name__ == "__main__":
    main()
