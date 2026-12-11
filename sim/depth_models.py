"""공개 깊이 모델로 둘러보기 기록의 깊이를 만든다(ADR 0017, sim/docs/map-experiments.md 실험 3).

Spark(CUDA)에서 돈다. 모델은 Spark에만 두고 맥은 관제 서버로만 쓴다. 설치·실행은 sim/spark/depth.sh.
결과는 기록 폴더 안 pred/<모델>/NNN.npy(float32, m, 원본 해상도)와 info.json(장당 시간, 메모리)이고,
sim/eval_map.py --depth <기록>/pred/<모델> 로 같은 표에 넣는다.

  모델                  가중치(Hugging Face)                  라이선스     입력                    배율
  da3-metric            depth-anything/DA3METRIC-LARGE        Apache-2.0   영상 한 장               미터(초점거리로 환산)
  da3-mono              depth-anything/DA3MONO-LARGE          Apache-2.0   영상 한 장               모름 → 레이저로 맞춘다
  mapanything-pose      facebook/map-anything-apache          Apache-2.0   여러 장 + K + 팔 자세    미터(팔 자세가 준다)
  mapanything           facebook/map-anything-apache          Apache-2.0   여러 장 + K              모델이 추정

  ~/env_depth/bin/python sim/depth_models.py data/scans/pin-s0 --models da3-metric da3-mono
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
from PIL import Image


def device():
    import torch
    if torch.cuda.is_available():
        return "cuda"
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def resize_depth(d: np.ndarray, w: int, h: int) -> np.ndarray:
    """z-깊이는 크기만 바꾸면 값은 그대로다(가로세로 비가 같을 때)"""
    if d.shape == (h, w):
        return d.astype(np.float32)
    return np.array(Image.fromarray(d.astype(np.float32)).resize((w, h), Image.BILINEAR), np.float32)


def peak_gb() -> float | None:
    import torch
    if torch.cuda.is_available():
        return round(torch.cuda.max_memory_allocated() / 2**30, 2)
    if getattr(torch, "mps", None) and hasattr(torch.mps, "driver_allocated_memory"):
        return round(torch.mps.driver_allocated_memory() / 2**30, 2)
    return None


def _stub_export_only_deps() -> None:
    """DA3 api가 내보내기(COLMAP)용으로 pycolmap을 import한다. aarch64 휠이 없고 추론에는 안 쓰므로 빈 모듈로 막는다"""
    import importlib.util
    import sys
    import types
    if "pycolmap" not in sys.modules and importlib.util.find_spec("pycolmap") is None:
        sys.modules.setdefault("pycolmap", types.ModuleType("pycolmap"))


def run_da3(scan: Path, meta: dict, repo: str, metric: bool) -> tuple[list[np.ndarray], dict]:
    _stub_export_only_deps()
    from depth_anything_3.api import DepthAnything3
    dev = device()
    model = DepthAnything3.from_pretrained(repo).to(device=dev)
    w, h = meta["image_size"]
    f = (meta["K"][0][0] + meta["K"][1][1]) / 2
    out, times = [], []
    for row in meta["views"]:
        img = str(scan / f"{row['i']:03d}.png")
        t0 = time.time()
        pred = model.inference([img])
        times.append(time.time() - t0)
        d = np.asarray(pred.depth[0], np.float32)
        if metric:  # 모델 설명: metric = focal(처리한 해상도의 픽셀) × 출력 / 300
            f_proc = f * d.shape[1] / w
            d = d * f_proc / 300.0
        out.append(resize_depth(d, w, h))
    return out, {"device": dev, "ms_per_view": round(1000 * float(np.median(times[1:] or times)), 1)}


def run_mapanything(scan: Path, meta: dict, use_pose: bool, pose: str) -> tuple[list[np.ndarray], dict]:
    import torch
    from mapanything.models import MapAnything
    from mapanything.utils.image import preprocess_inputs
    dev = device()
    model = MapAnything.from_pretrained("facebook/map-anything-apache").to(dev)
    w, h = meta["image_size"]
    K = torch.tensor(meta["K"], dtype=torch.float32)
    views = []
    for row in meta["views"]:
        img = torch.from_numpy(np.array(Image.open(scan / f"{row['i']:03d}.png").convert("RGB"))).float()
        v = {"img": img, "intrinsics": K}
        if use_pose:
            v["camera_poses"] = torch.tensor(row["T_true" if pose == "true" else "T_bel"], dtype=torch.float32)
            v["is_metric_scale"] = torch.tensor([True])
        views.append(v)
    t0 = time.time()
    preds = model.infer(preprocess_inputs(views), memory_efficient_inference=True, use_amp=dev == "cuda",
                        amp_dtype="bf16", apply_mask=True, mask_edges=True)
    dt = time.time() - t0
    out = []
    for p in preds:
        d = p["depth_z"][0, ..., 0].float().cpu().numpy()
        m = p["mask"][0, ..., 0].cpu().numpy() if "mask" in p else np.ones_like(d, bool)
        d[~m.astype(bool)] = 0.0
        out.append(resize_depth(d, w, h))
    return out, {"device": dev, "ms_per_view": round(1000 * dt / len(views), 1), "pose_input": pose if use_pose else None}


MODELS = {
    "da3-metric": lambda s, m, a: run_da3(s, m, "depth-anything/DA3METRIC-LARGE", metric=True),
    "da3-mono": lambda s, m, a: run_da3(s, m, "depth-anything/DA3MONO-LARGE", metric=False),
    "mapanything-pose": lambda s, m, a: run_mapanything(s, m, True, a.pose),
    "mapanything": lambda s, m, a: run_mapanything(s, m, False, a.pose),
}


def main() -> None:
    ap = argparse.ArgumentParser(description="공개 깊이 모델로 둘러보기 기록의 깊이를 만든다")
    ap.add_argument("scans", nargs="+")
    ap.add_argument("--models", nargs="+", default=list(MODELS), choices=list(MODELS))
    ap.add_argument("--pose", choices=["true", "bel"], default="bel", help="자세를 넣는 모델에 줄 자세(실물은 bel뿐)")
    a = ap.parse_args()
    for s in a.scans:
        scan = Path(s)
        meta = json.loads((scan / "meta.json").read_text())
        for name in a.models:
            import torch
            if torch.cuda.is_available():
                torch.cuda.reset_peak_memory_stats()  # 모델마다 따로 잰다
            depths, info = MODELS[name](scan, meta, a)
            out = scan / "pred" / name
            out.mkdir(parents=True, exist_ok=True)
            for row, d in zip(meta["views"], depths):
                np.save(out / f"{row['i']:03d}.npy", d)
            info.update(model=name, views=len(depths), peak_gb=peak_gb())
            (out / "info.json").write_text(json.dumps(info, indent=1))
            print(scan.name, name, info, flush=True)


if __name__ == "__main__":
    main()
