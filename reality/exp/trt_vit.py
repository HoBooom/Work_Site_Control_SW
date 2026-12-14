"""TensorRT가 가장 유리한 곳만 떼어 정밀도별로 견준다(2026-12-13). Spark에서:

  PYTHONPATH=~/opt/trt python -u reality/exp/trt_vit.py

깊이 모델(MoGe-2 ViT-L)의 몸통 DINOv2 ViT-L만 같은 입력(실물 시점의 크기)으로:
  PyTorch eager fp16 · torch.compile(inductor) fp16 · TensorRT fp16 · TensorRT fp8 · TensorRT NVFP4 · TensorRT int8
엔진은 torch.export로 통째로 내보내 만든다(torch.compile 판처럼 조각나지 않게). 양자화는 ModelOpt(시점 4장으로 보정).
잰다: 한 번 부르는 시간(중앙값 20번), fp32 결과와의 상대 오차(특징 벡터), 엔진 만드는 시간.
"""
from __future__ import annotations

import copy
import json
import sys
import time
from pathlib import Path

import numpy as np
import torch

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "exp"))
import opt_bench as OB  # noqa: E402
import recon_map as RM  # noqa: E402


class Backbone(torch.nn.Module):
    def __init__(self, bb, n):
        super().__init__()
        self.bb, self.n = bb, n

    def forward(self, x):
        out = self.bb.get_intermediate_layers(x, n=self.n, return_class_token=True)
        return tuple(t for pair in out for t in pair)


def timeit(fn, x, it=20):
    for _ in range(3):
        fn(x)
    torch.cuda.synchronize()
    ts = []
    for _ in range(it):
        t = time.time()
        fn(x)
        torch.cuda.synchronize()
        ts.append(time.time() - t)
    return float(np.median(ts))


def rel_err(a, b):
    return float(max(((x.float() - y.float()).norm() / y.float().norm()).item() for x, y in zip(a, b)))


def main():
    frames, use, _ = OB.load(OB.SCAN, 6)
    m = RM.MoGe2()
    enc = m.m.encoder
    xs = []
    orig = enc.backbone.get_intermediate_layers

    def grab(x, *a, **k):
        xs.append(x.detach().clone())
        return orig(x, *a, **k)
    enc.backbone.get_intermediate_layers = grab
    with torch.no_grad():
        for f in use[:5]:
            m(f)
    enc.backbone.get_intermediate_layers = orig
    n = enc.intermediate_layers
    x32 = xs[0].float()
    print("입력", tuple(x32.shape), "토큰", x32.shape[2] // 14 * x32.shape[3] // 14, flush=True)

    bb32 = Backbone(copy.deepcopy(enc.backbone).float(), n).eval()
    with torch.no_grad():
        ref = bb32(x32)
    bb16 = Backbone(copy.deepcopy(enc.backbone).half(), n).eval()
    x16 = x32.half()
    res = {"input_shape": list(x32.shape)}

    def row(name, fn, x, build_s=None):
        with torch.no_grad():
            out = fn(x)
            t = timeit(fn, x)
        r = {"ms": round(t * 1000, 2), "rel_err_vs_fp32": round(rel_err(out, ref), 5)}
        if build_s is not None:
            r["build_s"] = round(build_s, 1)
        res[name] = r
        print(name, r, flush=True)

    row("pytorch fp32", bb32, x32)
    row("pytorch fp16", bb16, x16)
    t = time.time()
    comp = torch.compile(bb16, dynamic=False)
    with torch.no_grad():
        comp(x16)
    row("inductor fp16", comp, x16, time.time() - t)

    import torch_tensorrt as tt
    common = dict(min_block_size=1, truncate_double=True, optimization_level=3, cache_built_engines=False, reuse_cached_engines=False)

    def trt(name, mod, x, prec, quant=None):
        try:
            t = time.time()
            mod = copy.deepcopy(mod)
            if quant:
                import modelopt.torch.quantization as mtq
                from modelopt.torch.quantization.utils import export_torch_mode
                cfg = getattr(mtq, quant)
                mtq.quantize(mod, cfg, forward_loop=lambda mm: [mm(xi.to(x.dtype)) for xi in xs[1:5]])
                with torch.no_grad(), export_torch_mode():
                    ep = torch.export.export(mod, (x,), strict=False)
                    eng = tt.dynamo.compile(ep, inputs=[x], enabled_precisions=prec, **common)
            else:
                with torch.no_grad():
                    ep = torch.export.export(mod, (x,), strict=False)
                    eng = tt.dynamo.compile(ep, inputs=[x], enabled_precisions=prec, **common)
            build = time.time() - t
            row(name, eng, x, build)
        except Exception as e:  # noqa: BLE001
            res[name] = {"error": repr(e)[:300]}
            print(name, "실패", repr(e)[:300], flush=True)

    trt("tensorrt fp16", bb16, x16, {torch.float16})
    trt("tensorrt bf16", Backbone(copy.deepcopy(enc.backbone).to(torch.bfloat16), n).eval(), x32.to(torch.bfloat16), {torch.bfloat16})
    trt("tensorrt fp8", bb16, x16, {torch.float16, torch.float8_e4m3fn}, "FP8_DEFAULT_CFG")
    trt("tensorrt nvfp4", bb16, x16, {torch.float16, torch.float8_e4m3fn, torch.float4_e2m1fn_x2}, "NVFP4_DEFAULT_CFG")
    trt("tensorrt int8", bb16, x16, {torch.float16, torch.int8}, "INT8_DEFAULT_CFG")
    out = ROOT / "data" / "rebuild" / "opt" / "trt_vit.json"
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1))
    print("남김:", out)


if __name__ == "__main__":
    main()
