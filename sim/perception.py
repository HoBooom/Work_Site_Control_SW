"""이음선 인식(ADR 0015): 손목 카메라 영상 → 이음선 확률 지도 → 픽셀 경로.

    Perceiver("model/seam_unet.onnx")   학습한 모델. onnxruntime이 있으면 ONNX로, 없으면 같은 이름의 .npz 가중치를
                                        numpy로 돌린다(새 의존성 없이 맥 CPU에서). MIC는 TensorRT로 따로 잰다(edge/bench_trt.py)
    Perceiver(None)                     모델이 없을 때: 장면 정답을 그린 마스크(시연 대비용, model_version "oracle-gt")

확률 지도에서 경로를 뽑는 규칙은 둘 다 같다(path_from_prob).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
MODEL_DIR = HERE / "model"
DEFAULT_ONNX = MODEL_DIR / "seam_unet.onnx"


class NumpyUNet:
    """train_seam.SeamUNet과 같은 계산을 numpy로(추론만). 가중치는 state_dict를 그대로 담은 .npz.
    BatchNorm은 읽을 때 앞 합성곱에 접어 넣는다. 3×3 합성곱은 창을 펼쳐 행렬곱 하나로 한다"""

    def __init__(self, npz: Path, eps: float = 1e-5):
        w = dict(np.load(npz))
        n = len({k.split(".")[1] for k in w if k.startswith("downs.")})

        def block(prefix):
            out = []
            for c, b in ((0, 1), (3, 4)):
                W = w[f"{prefix}.{c}.weight"].astype(np.float32)
                g = w[f"{prefix}.{b}.weight"] / np.sqrt(w[f"{prefix}.{b}.running_var"] + eps)
                out.append(((W * g[:, None, None, None]).reshape(W.shape[0], -1).T.copy(),
                            (w[f"{prefix}.{b}.bias"] - w[f"{prefix}.{b}.running_mean"] * g).astype(np.float32)))
            return out

        self.downs = [block(f"downs.{i}") for i in range(n)]
        self.mid = block("mid")
        self.ups = [(w[f"ups.{i}.weight"].astype(np.float32), w[f"ups.{i}.bias"].astype(np.float32)) for i in range(n)]
        self.fuse = [block(f"fuse.{i}") for i in range(n)]
        self.head = (w["head.weight"][:, :, 0, 0].T.astype(np.float32), w["head.bias"].astype(np.float32))

    @staticmethod
    def _conv3(x, Wt, b):
        c, h, wd = x.shape
        xp = np.pad(x, ((0, 0), (1, 1), (1, 1)))
        cols = np.lib.stride_tricks.sliding_window_view(xp, (3, 3), axis=(1, 2))  # c, h, w, 3, 3
        cols = cols.transpose(1, 2, 0, 3, 4).reshape(h * wd, c * 9)
        y = cols @ Wt + b
        return np.maximum(y, 0).T.reshape(-1, h, wd)

    def _block(self, x, blk):
        for Wt, b in blk:
            x = self._conv3(x, Wt, b)
        return x

    def __call__(self, x: np.ndarray) -> np.ndarray:
        """x: 3×H×W(정규화한 것) → logit H×W"""
        skips = []
        for blk in self.downs:
            x = self._block(x, blk)
            skips.append(x)
            c, h, wd = x.shape
            x = x.reshape(c, h // 2, 2, wd // 2, 2).max((2, 4))
        x = self._block(x, self.mid)
        for (W, b), blk, s in zip(self.ups, self.fuse, reversed(skips)):
            c, h, wd = x.shape
            co = W.shape[1]
            y = (x.reshape(c, -1).T @ W.reshape(c, -1)).reshape(h, wd, co, 2, 2)
            y = y.transpose(2, 0, 3, 1, 4).reshape(co, 2 * h, 2 * wd) + b[:, None, None]
            x = self._block(np.concatenate([y, s], 0), blk)
        Wh, bh = self.head
        c, h, wd = x.shape
        return (x.reshape(c, -1).T @ Wh + bh).reshape(h, wd)


class Perceiver:
    def __init__(self, onnx_path: str | Path | None = "auto", threads: int = 4):
        self.net = None
        self.backend = "oracle"
        self.version = "oracle-gt"
        self.input_size = None
        path = DEFAULT_ONNX if onnx_path == "auto" else onnx_path
        path = Path(path) if path else None
        if path and (path.exists() or path.with_suffix(".npz").exists()):
            meta = path.with_suffix(".json")
            info = json.loads(meta.read_text("utf-8")) if meta.exists() else {}
            try:
                import onnxruntime as ort

                opts = ort.SessionOptions()
                opts.intra_op_num_threads = threads
                sess = ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])
                name = sess.get_inputs()[0].name
                self.net = lambda x: sess.run(None, {name: x[None]})[0][0, 0]
                self.backend = "onnxruntime"
            except ImportError:
                if not path.with_suffix(".npz").exists():
                    raise RuntimeError(f"onnxruntime이 없고 {path.with_suffix('.npz').name}도 없다") from None
                self.net = NumpyUNet(path.with_suffix(".npz"))
                self.backend = "numpy"
            shape = info.get("input", [1, 3, 240, 320])
            self.input_size = (int(shape[3]), int(shape[2]))  # (w, h)
            self.version = info.get("model_version", "seam-unet")
            self.mean = np.array(info.get("mean", [0.485, 0.456, 0.406]), np.float32)
            self.std = np.array(info.get("std", [0.229, 0.224, 0.225]), np.float32)
        self.last_ms = 0.0

    @property
    def learned(self) -> bool:
        return self.net is not None

    def prob(self, rgb: np.ndarray, oracle_mask: np.ndarray | None = None) -> np.ndarray:
        """영상(H×W×3 uint8) → 이음선 확률(H×W float32, 0~1)"""
        t = time.perf_counter()
        if self.net is None:
            if oracle_mask is None:
                raise ValueError("모델이 없으면 정답 마스크(oracle_mask)를 준다")
            out = oracle_mask.astype(np.float32)
        else:
            from PIL import Image

            h, w = rgb.shape[:2]
            iw, ih = self.input_size
            img = rgb if (w, h) == (iw, ih) else np.array(Image.fromarray(rgb).resize((iw, ih), Image.BILINEAR))
            x = ((img.astype(np.float32) / 255 - self.mean) / self.std).transpose(2, 0, 1)
            logit = self.net(np.ascontiguousarray(x, np.float32))
            p = 1 / (1 + np.exp(-logit))
            out = p if (w, h) == (iw, ih) else np.array(Image.fromarray(p.astype(np.float32)).resize((w, h), Image.BILINEAR))
        self.last_ms = (time.perf_counter() - t) * 1000
        return out.astype(np.float32)


def path_from_prob(prob: np.ndarray, thr: float = 0.5, bins: int = 24, min_px: int = 40,
                   prior_uv: np.ndarray | None = None, sigma_px: float = 25.0) -> tuple[list[list[float]], float]:
    """확률 지도에서 이음선 경로(픽셀 꺾은선)와 신뢰도. 못 찾으면 ([], 0).

    이음선 픽셀을 주성분 축으로 펴서 구간마다 가운데를 잡는다(직선, 위에서 본 원 이음 모두 한 방향으로 길다).
    prior_uv: 지도에서 찾은 이음선을 이 화면에 투영한 꺾은선. 주면 그 근처 픽셀만 쓴다(화면에 비슷한 선이 여럿일 때
    지도가 고른 것을 따른다: 넓은 맥락은 지도, 정밀한 자리는 가까운 영상).
    """
    ys, xs = np.nonzero(prob >= thr)
    if prior_uv is not None and len(prior_uv) >= 2 and len(xs):
        Pp = np.stack([xs, ys], 1).astype(np.float64)
        A, B = np.asarray(prior_uv[:-1], float), np.asarray(prior_uv[1:], float)
        AB = B - A
        t = np.clip(((Pp[:, None, :] - A[None]) * AB[None]).sum(-1) / ((AB * AB).sum(-1)[None] + 1e-9), 0, 1)
        d = np.linalg.norm(Pp[:, None, :] - (A[None] + t[..., None] * AB[None]), axis=-1).min(1)
        near = d < 2.5 * sigma_px
        ys, xs = ys[near], xs[near]
    if len(xs) < min_px:
        return [], 0.0
    w = prob[ys, xs]
    P = np.stack([xs, ys], 1).astype(np.float64)
    c = (P * w[:, None]).sum(0) / w.sum()
    cov = np.cov((P - c).T, aweights=w)
    evals, evecs = np.linalg.eigh(cov)
    axis, perp = evecs[:, 1], evecs[:, 0]
    if axis[0] < 0:  # 왼쪽 → 오른쪽으로 일정하게
        axis = -axis
    s, t = (P - c) @ axis, (P - c) @ perp
    edges = np.linspace(s.min(), s.max(), bins + 1)
    out = []
    for a, b in zip(edges[:-1], edges[1:]):
        k = (s >= a) & (s <= b)
        if k.sum() < 3:
            continue
        sm = float(np.average(s[k], weights=w[k]))
        tm = float(np.average(t[k], weights=w[k]))
        out.append((c + sm * axis + tm * perp).tolist())
    if len(out) < 2:
        return [], 0.0
    # 신뢰도: 선 위 픽셀의 평균 확률 × 선이 얼마나 가는가(굵게 퍼지면 낮다)
    thin = float(np.clip(1.0 - (np.sqrt(evals[0]) - 2.0) / 20.0, 0.0, 1.0))
    conf = float(np.clip(w.mean() * thin, 0.0, 1.0))
    return [[round(x, 1), round(y, 1)] for x, y in out], conf
