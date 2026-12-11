"""한 장면을 끝까지(ADR 0018): 영상 + 모델 깊이 → map(phase live) 메시지. 모델·MQTT 없이 돈다(검사는 tests/reality/).

보낼 점은 둘이다. 용접할 대상은 정확히(점 구름 전부, 제 색), 작업판은 성기게(바닥 결을 보여 주려고).
그 밖의 물체는 점을 보내지 않고 윤곽과 높이만 보낸다(웹이 회색 덩어리로 그린다. 테슬라 화면의 다른 차처럼).
"""

from __future__ import annotations

import math
import time
import uuid
from dataclasses import dataclass, field

import numpy as np

from perceive import (SitePlace, find_laser, fit_plane, ground_frame, laser_depth, live_message, objects_from_points,
                      overlay_mask, overlay_path, pick_target, strip_mask, unproject)


@dataclass
class Config:
    baseline_mm: float = 28.0  # 레이저와 카메라 사이(광축과 나란하다고 본다). sim/arm/tool.json 어림값. 실물 보정 뒤 바꾼다
    stride: int = 2  # 깊이 픽셀을 몇 칸마다 점으로
    ground_every: int = 3  # 작업판 점은 그중 몇 개마다 하나 보낸다
    plane_tol_rel: float = 0.02  # 평면에 맞았다고 볼 거리(카메라 높이의 비율)
    min_h_rel: float = 0.05  # 물체로 볼 높이(카메라 높이의 비율)
    cell_rel: float = 0.04  # 물체 격자 칸(카메라 높이의 비율)
    # 카메라 높이의 이 비율보다 높이 솟은 덩어리를 팔에 달린 도구로 보고 뺀다. 기본은 끈다(None): 실물 영상의 주황 원기둥을
    # 도구로 잘못 봤다가 사용자 확인으로 옆에 세워 둔 물체임을 알았다(2026-12-08). 도구가 정말 화면에 들어오면 그때 켠다
    ego_rel: float | None = None
    on_plate_rel: float = 0.06  # 레이저 점 깊이가 평면에서 이 비율 안이면 레이저가 작업판에 닿았다고 본다
    strip_mm: float = 12.0  # 경로에서 이만큼 안의 작업판 점은 촘촘히(용접할 자리)
    scale_alpha: float = 0.3  # 레이저 배율 지수 평균(로그)
    scale_hold_s: float = 30.0  # 레이저가 안 보여도 이만큼은 마지막 배율을 쓴다
    max_points: int = 30000


@dataclass
class Result:
    body: dict
    info: dict = field(default_factory=dict)


def _ray(uv, K) -> np.ndarray:
    return np.array([(uv[0] - K[0, 2]) / K[0, 0], (uv[1] - K[1, 2]) / K[1, 1], 1.0])


def _ring_median(d: np.ndarray, uv, r0: float = 16.0, r1: float = 40.0) -> float | None:
    """레이저 점 둘레 고리의 깊이 중앙값. 점 한가운데는 너무 밝아 깊이 모델이 볼록하게 낸다(실물 영상에서 12% 가깝게)"""
    h, w = d.shape
    u, v = uv
    y0, y1, x0, x1 = int(max(0, v - r1)), int(min(h, v + r1 + 1)), int(max(0, u - r1)), int(min(w, u + r1 + 1))
    vv, uu = np.mgrid[y0:y1, x0:x1]
    rr = np.hypot(uu - u, vv - v)
    p = d[y0:y1, x0:x1][(rr >= r0) & (rr < r1)]
    p = p[np.isfinite(p) & (p > 0)]
    return float(np.median(p)) if len(p) else None


class LiveScene:
    """장면을 한 장씩 받아 map(phase live) 몸통을 낸다. 배율(레이저)만 장면 사이에 이어 간다"""

    def __init__(self, place: SitePlace, cfg: Config | None = None, depth_source: str = "mono-depth"):
        self.place, self.cfg, self.depth_source = place, cfg or Config(), depth_source
        self.map_id = "live-" + uuid.uuid4().hex[:8]
        self.log_scale: float | None = None
        self.t_scale = 0.0

    def _update_scale(self, spot, z_l, d, K, n, dist, now) -> str | None:
        """레이저 삼각측량 깊이 z_l로 모델 깊이의 배율을 잡는다. 점이 작업판 위면 '평면이 레이저 점을 지나게'(점 하나보다
        평면 전체가 덜 흔들린다), 물체 위면 그 자리 깊이로. 돌려주는 값: 이번 장면에서 쓴 방법"""
        cfg = self.cfg
        z_m = _ring_median(d, spot)
        if z_m is None:
            return None
        ray = _ray(spot, K)
        t_plane = -dist / float(n @ ray)  # 모델 깊이에서 그 픽셀 광선이 작업판과 만나는 깊이
        self.last_ratio = z_m / t_plane if t_plane > 0 else None
        if t_plane > 0 and abs(z_m - t_plane) < cfg.on_plate_rel * t_plane:
            s, how = z_l / t_plane, "laser-plane"
        else:
            s, how = z_l / z_m, "laser-point"
        ls = math.log(s)
        self.log_scale = ls if self.log_scale is None else (1 - cfg.scale_alpha) * self.log_scale + cfg.scale_alpha * ls
        self.t_scale = now
        return how

    def _on_ground(self, px: np.ndarray, d: np.ndarray, K: np.ndarray, n: np.ndarray, dist: float, g) -> np.ndarray:
        """픽셀 → 작업판 좌표. 그 자리 깊이가 작업판 평면과 비슷하면 광선과 평면의 교점(종이 위 선은 평면 위에 있다),
        아니면(물체 위) 그 자리 모델 깊이(5×5 중앙값)"""
        out = []
        for uv in np.asarray(px, float):
            ray = _ray(uv, K)
            t = -dist / float(n @ ray)
            z = _ring_median(d, uv, 0.0, 3.0)
            if z is None:
                continue
            if t > 0 and abs(z - t) < self.cfg.on_plate_rel * t:
                z = t
            out.append(ray * z)
        return g.from_cam(np.array(out)) if out else np.zeros((0, 3))

    def step(self, rgb: np.ndarray, depth_m: np.ndarray, K: np.ndarray, path_px: np.ndarray | None = None,
             now: float | None = None, model_version: str | None = None) -> Result | None:
        """rgb (H, W, 3), depth_m: 모델 깊이(배율 모름, 같은 해상도), K: 그 해상도의 안쪽 값.
        path_px: arm/plan 경로(없으면 브리지가 그린 노란 선을 되읽는다)"""
        cfg = self.cfg
        now = time.time() if now is None else now
        mask = overlay_mask(rgb)
        spot = find_laser(rgb, ignore=None)  # 레이저 둘레에 브리지가 노란 원을 그리므로 마스크 전 영상에서 찾는다
        path_from = "plan"
        if path_px is None or len(path_px) < 2:
            path_px, path_from = overlay_path(rgb, spot), "overlay"
        d = depth_m.astype(np.float64) * 1000.0  # 모델 단위 → mm(아직 배율이 틀렸다)
        P, uv = unproject(d, K, cfg.stride, mask)
        if len(P) < 500:
            return None
        # 1) 배율 모르는 채로 작업판 평면부터(평면은 배율과 상관없이 같은 평면이다)
        h0 = float(np.median(P[:, 2]))
        n, dist, _ = fit_plane(P, tol=max(1e-3, cfg.plane_tol_rel * h0))
        # 2) 레이저로 배율
        z_l = laser_depth(spot, K, cfg.baseline_mm) if spot else None
        how = None
        if z_l is not None and 20 < z_l < 1000:
            how = self._update_scale(spot, z_l, d, K, n, dist, now)
        source = "model"
        if self.log_scale is not None and now - self.t_scale < cfg.scale_hold_s:
            s = math.exp(self.log_scale)
            d, P, dist = d * s, P * s, dist * s
            source = "laser"
        on_plane = np.abs(P @ n + dist) < max(0.5, cfg.plane_tol_rel * dist)
        g = ground_frame(n, dist)
        Pg = g.from_cam(P)
        # 3) 솟은 덩어리. 도구 거르기(ego_rel)를 켰을 때만 카메라 바로 앞까지 솟은 것을 뺀다
        blobs = objects_from_points(Pg, cell_mm=max(1.0, cfg.cell_rel * g.height), min_h=max(1.5, cfg.min_h_rel * g.height))
        ego = [b for b in blobs if cfg.ego_rel is not None and b.height > cfg.ego_rel * g.height]
        blobs = [b for b in blobs if not (cfg.ego_rel is not None and b.height > cfg.ego_rel * g.height)]
        spot_g = None
        if spot is not None and source == "laser" and z_l is not None:
            spot_g = g.from_cam(_ray(spot, K) * z_l)  # 삼각측량한 점 그대로(점 자리 모델 깊이는 밝아서 볼록하다)
        elif spot is not None:
            spot_g = self._on_ground(np.array([spot]), d, K, n, dist, g)
        path_g = self._on_ground(path_px, d, K, n, dist, g) if path_px is not None and len(path_px) >= 2 else None
        if path_g is not None and len(path_g) < 2:
            path_g = None
        target = pick_target(blobs, path_g, spot_g[0] if spot_g is not None else None)
        # 4) 보낼 점: 용접할 자리(경로 둘레 띠 + 대상 덩어리)는 전부, 작업판은 성기게, 다른 물체·도구는 점 없이
        # 화면용 작업판: 물체 높이(min_h)보다 낮은 점은 작업판으로 치고 z=0에 눕힌다(깊이 모델의 완만한 휨 ±1%가
        # 평면 맞춤 허용치를 넘어 구멍이 숭숭 나지 않게. 높이 판정은 위 덩어리에서 이미 끝났다)
        min_h = max(1.5, cfg.min_h_rel * g.height)
        flat = np.abs(Pg[:, 2]) < min_h
        Pg = Pg.copy()
        Pg[flat, 2] = 0.0
        keep = np.zeros(len(P), bool)
        keep[np.nonzero(flat)[0][::cfg.ground_every]] = True
        if path_g is not None:
            keep |= flat & strip_mask(Pg, path_g, cfg.strip_mm)
        if target is not None:
            keep[blobs[target].idx] = True
        cols = rgb[uv[keep, 1], uv[keep, 0]]
        body = live_message(self.map_id, self.place, g, K, rgb.shape[:2], Pg[keep], cols, blobs, target, path_g, spot_g,
                            source, self.depth_source, model_version, cfg.max_points)
        info = {"camera_height_mm": round(g.height, 1), "objects": len(blobs), "ego": len(ego), "target": target,
                "laser_px": None if spot is None else [round(spot[0], 1), round(spot[1], 1)],
                "laser_depth_mm": None if z_l is None else round(z_l, 1), "scale_how": how, "scale_source": source,
                "path_from": path_from if path_g is not None else None,
                "spot_height_mm": None if spot_g is None else round(float(spot_g[0, 2]), 1),
                "plane_frac": round(float(on_plane.mean()), 3), "flat_frac": round(float(flat.mean()), 3), "points": body["count"]}
        return Result(body, info)
