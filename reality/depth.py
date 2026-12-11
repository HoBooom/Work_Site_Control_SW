"""영상 한 장 → 깊이(배율 모름) + 안쪽 값 K(ADR 0018). 모델은 Spark에만 둔다(ADR 0017). 맥에서는 flat(Mock)만 쓴다.

  이름         가중치(Hugging Face)              장당(Spark)   K
  mapanything  facebook/map-anything-apache      약 0.3 s      모델이 낸다(실물은 보정 전이라 이것을 쓴다)
  mapanything-mv  (같은 가중치)                  19장 약 3 s   모델이 낸다. 모든 시점 + 관절 자세(미터)를 한 번에 → 배율이 따라온다(둘러보기)
  da3-mono     depth-anything/DA3MONO-LARGE      약 0.1 s      없음 → --fov로 어림
  flat         (없음, Mock)                      0             --fov로 어림. 앞으로 기운 평면 하나
  depthpro2-s|b|l  apple/DepthPro2-S|-B|-L       재 봐야 안다   --fov로 준 초점거리. 미터 깊이(광축 방향), 다른 가상환경 ~/env_dp2(연구용 라이선스)
                   뒤에 -raw를 붙이면 영상을 바로 세우지 않고 넣는다, -stream이면 앞 장들을 기억하며 낸다(연속 영상, 장 사이 흔들림을 줄인다)

모두 (depth (H, W) float32, K 3×3)을 원본 영상 해상도로 돌려준다. 깊이 단위는 모델 마음대로라 배율은 레이저로 다시 잡는다
(pipeline.LiveScene). 설치는 sim/spark/depth.sh setup(같은 가상환경 ~/env_depth).
"""

from __future__ import annotations

import math

import numpy as np
from PIL import Image

from perceive import scale_K


def K_from_fov(w: int, h: int, fov_v_deg: float) -> np.ndarray:
    f = h / 2 / math.tan(math.radians(fov_v_deg) / 2)
    return np.array([[f, 0, w / 2], [0, f, h / 2], [0, 0, 1.0]])


def _resize(d: np.ndarray, w: int, h: int) -> np.ndarray:
    if d.shape == (h, w):
        return d.astype(np.float32)
    return np.array(Image.fromarray(d.astype(np.float32)).resize((w, h), Image.BILINEAR), np.float32)


class Flat:
    """Mock: 광축이 수평에서 pitch_deg 아래를 보고 height_mm 위에 있는 카메라 앞의 평면. 모델 없이 끝까지 돌려 보려고"""
    name, version = "flat", "flat-1"

    def __init__(self, fov_v_deg: float = 63.0, pitch_deg: float = 65.0, height_mm: float = 90.0,
                 bumps: tuple = ()):
        """bumps: (v0, v1, u0, u1, 높이 mm)를 원본 영상 크기 비율(0~1)로. 그 칸의 깊이를 줄여 물체처럼 솟게 한다"""
        self.fov, self.tilt, self.h, self.bumps = fov_v_deg, pitch_deg, height_mm, bumps

    def __call__(self, rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        h, w = rgb.shape[:2]
        K = K_from_fov(w, h, self.fov)
        vs, us = np.mgrid[0:h, 0:w]
        ry = (vs - K[1, 2]) / K[1, 1]
        t = math.radians(self.tilt)
        # 카메라 축: z 앞, y 아래. 아래 방향(카메라 좌표) = (0, cos t, sin t) → 광선 (x, y, 1)·z가 높이 h만큼 내려가는 깊이
        down = np.array([0.0, math.cos(t), math.sin(t)])
        denom = ry * down[1] + down[2]
        d = np.where(denom > 1e-3, (self.h / 1000.0) / np.maximum(denom, 1e-3), 0.0)
        for v0, v1, u0, u1, hb in self.bumps:
            d[int(v0 * h):int(v1 * h), int(u0 * w):int(u1 * w)] *= (self.h - hb) / self.h
        return d.astype(np.float32) * 3.0, K  # 일부러 배율을 틀리게(레이저가 고친다)


# 맥 Mock(--depth flat)의 물체 둘: 실물 영상(tests/reality/data/arm-frame.jpg)의 노란 선 바로 위에 상자(용접할 대상),
# 오른쪽 위에 낮은 덩어리(주변 물체). 화면이 대상·물체를 어떻게 그리는지 모델 없이 본다
DEMO_BUMPS = ((0.50, 0.61, 0.06, 0.21, 18.0), (0.20, 0.33, 0.62, 0.80, 10.0))


class MapAnything:
    """한 장만 넣는다(K도 모델이 낸다). 실물 카메라는 보정 전이라 모델 K를 쓴다. 장면 사이 K는 live.py가 고르게 한다"""
    name = "mapanything"
    version = "facebook/map-anything-apache"

    def __init__(self, device: str = "cuda"):
        import torch
        from mapanything.models import MapAnything as M
        from mapanything.utils.image import preprocess_inputs
        self.torch, self.pre, self.dev = torch, preprocess_inputs, device
        self.m = M.from_pretrained("facebook/map-anything-apache").to(device)

    def __call__(self, rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        torch = self.torch
        h, w = rgb.shape[:2]
        v = [{"img": torch.from_numpy(np.ascontiguousarray(rgb)).float()}]
        with torch.no_grad():
            p = self.m.infer(self.pre(v), memory_efficient_inference=True, use_amp=self.dev == "cuda", amp_dtype="bf16",
                             apply_mask=True, mask_edges=True)[0]
        d = p["depth_z"][0, ..., 0].float().cpu().numpy()
        if "mask" in p:
            d[~p["mask"][0, ..., 0].cpu().numpy().astype(bool)] = 0.0
        K = p["intrinsics"][0].float().cpu().numpy()
        # 모델은 영상을 잘라 내지 않고 크기만 바꿔 넣는다(실물 영상에서 확인: 크기만 바꾼 영상과 픽셀 차 0)
        return _resize(d, w, h), scale_K(K, (d.shape[1], d.shape[0]), (w, h))


class MapAnythingMV(MapAnything):
    """둘러보기(ADR 0019): 시점 여러 장을 관절 자세(카메라→밑동, OpenCV 축)와 함께 한 번에 넣는다. 자세가 미터라 깊이 배율이 따라오고,
    시점끼리 같은 곳을 같은 자리에 두려 한다. K는 모델이 내고(실물 카메라는 보정 전) 시점들의 중앙값으로 고르게 한다.
    돌려주는 값: [(depth (H, W) m, K 3×3)] 원본 해상도"""
    name = "mapanything-mv"
    multiview = True

    def __call__(self, rgbs: list, Ts_mm: list) -> list:  # type: ignore[override]
        torch = self.torch
        views = []
        for rgb, T in zip(rgbs, Ts_mm):
            Tm = np.array(T, float).copy()
            Tm[:3, 3] /= 1000.0
            views.append({"img": torch.from_numpy(np.ascontiguousarray(rgb)).float(),
                          "camera_poses": torch.from_numpy(Tm).float(), "is_metric_scale": torch.tensor([True])})
        with torch.no_grad():
            preds = self.m.infer(self.pre(views), memory_efficient_inference=True, use_amp=self.dev == "cuda", amp_dtype="bf16",
                                 apply_mask=True, mask_edges=True)
        out, Ks = [], []
        for rgb, p in zip(rgbs, preds):
            h, w = rgb.shape[:2]
            d = p["depth_z"][0, ..., 0].float().cpu().numpy()
            if "mask" in p:
                d[~p["mask"][0, ..., 0].cpu().numpy().astype(bool)] = 0.0
            Ks.append(scale_K(p["intrinsics"][0].float().cpu().numpy(), (d.shape[1], d.shape[0]), (w, h)))
            out.append(_resize(d, w, h))
        K = np.median(np.array(Ks), axis=0)
        return [(d, K) for d in out]


class DA3Mono:
    name = "da3-mono"
    version = "depth-anything/DA3MONO-LARGE"

    def __init__(self, fov_v_deg: float = 63.0, device: str = "cuda"):
        import sys
        import types
        import importlib.util
        if "pycolmap" not in sys.modules and importlib.util.find_spec("pycolmap") is None:
            sys.modules.setdefault("pycolmap", types.ModuleType("pycolmap"))  # 내보내기용 의존(추론에는 안 쓴다)
        from depth_anything_3.api import DepthAnything3
        self.m = DepthAnything3.from_pretrained(self.version).to(device=device)
        self.fov = fov_v_deg

    def __call__(self, rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        h, w = rgb.shape[:2]
        pred = self.m.inference([Image.fromarray(rgb)])
        d = np.asarray(pred.depth[0], np.float32)
        return _resize(d, w, h), K_from_fov(w, h, self.fov)


class DepthPro2:
    """Apple Depth Pro 2(2026-11, arXiv 2611.26603): 한 장 또는 연속 영상 → 미터 깊이. 초점거리는 우리가 준다(--fov).
    upright: 실물 카메라는 광축 둘레로 180° 돌아 달렸다(real_camera.json). 바로 세워 넣고 깊이를 다시 돌려 준다.
    stream: 장마다 앞의 window−1장을 함께 본다(unbuffered). 카메라가 이어서 찍는 실시간에만 쓴다(둘러보기 시점처럼 뛰는 영상에는 안 쓴다)"""

    def __init__(self, size: str = "S", fov_v_deg: float = 63.0, upright: bool = True, stream: bool = False, window: int = 8,
                 device: str = "cuda"):
        import torch
        from depth_pro_2 import DepthPro2 as M
        from depth_pro_2.model import to_normalized_tensor
        self.torch, self.dev, self.to_t = torch, torch.device(device), to_normalized_tensor
        self.version = f"apple/DepthPro2-{size.upper()}"
        self.name = f"depthpro2-{size.lower()}"
        self.m = M.from_pretrained(self.version, precision=torch.bfloat16, fov=False).to(self.dev).eval()
        self.fov, self.upright, self.window = fov_v_deg, upright, window
        self.s = None
        self.stream = stream

    def __call__(self, rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        torch = self.torch
        h, w = rgb.shape[:2]
        K = K_from_fov(w, h, self.fov)
        img = np.ascontiguousarray(rgb[::-1, ::-1]) if self.upright else np.ascontiguousarray(rgb)
        with torch.no_grad():
            x = self.to_t(img, self.dev)
            if self.stream:
                if self.s is None:
                    self.s = self.m.stream(window=self.window, f_px=float(K[0, 0]), mode="unbuffered")
                out = self.s.step(x)
                d = out[-1]["depth"]
            else:
                d = self.m.infer(x, f_px=float(K[0, 0]))["depth"]
            d = d.float().cpu().numpy()
        d = np.where(np.isfinite(d), d, 0.0).astype(np.float32)
        if self.upright:
            d = np.ascontiguousarray(d[::-1, ::-1])
        return _resize(d, w, h), K


def make(name: str, fov_v_deg: float = 63.0):
    if name.startswith("depthpro2-"):
        parts = name.split("-")[1:]
        return DepthPro2(parts[0], fov_v_deg, upright="raw" not in parts, stream="stream" in parts)
    if name == "flat":
        return Flat(fov_v_deg, bumps=DEMO_BUMPS)
    if name == "mapanything":
        return MapAnything()
    if name == "mapanything-mv":
        return MapAnythingMV()
    if name == "da3-mono":
        return DA3Mono(fov_v_deg)
    raise ValueError(name)
