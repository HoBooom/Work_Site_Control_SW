"""시점마다의 모델 넷(깊이 · 물체 찾기 · 윤곽 · 대응점)을 빠르게 하는 실험(2026-12-13). Spark에서 돈다.

  python -u reality/exp/opt_bench.py peak                         # 기계 한계: 정밀도별 행렬곱 속도, 메모리 대역폭
  python -u reality/exp/opt_bench.py profile --n 6                # 모델마다 GPU 시간이 어디에 쓰이나
  python -u reality/exp/opt_bench.py bench mono ref,fp32,res7     # 변형마다 속도와 기준과의 차이

기준(ref) = 지금 지도 계산이 쓰는 설정. 변형의 결과를 기준 결과와 견준다(같은 시점 24장 · 쌍 24개):
  깊이: 배율을 맞춘 뒤 상대 오차 중앙값(%) · 법선 각도 차이(°)
  물체 찾기: 기준 상자를 같은 이름 · IoU 0.7 이상으로 다시 찾은 몫, 상자 수
  윤곽: 기준 상자를 넣어 낸 윤곽의 IoU(물체 찾기 차이와 섞이지 않게)
  대응점: 같은 격자 점의 B 픽셀 차이(px, 중앙값 · 90%) · 남은 점 수
결과는 data/rebuild/opt/<모델>.json에 쌓인다(변형마다 덮어쓴다).
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import recon as RC  # noqa: E402
import recon_map as RM  # noqa: E402

SCAN = "data/scans/scan-spider-1-20261213-002834-rec"
OUT = ROOT / "data" / "rebuild" / "opt"


def torch_():
    import torch
    return torch


def sync():
    torch_().cuda.synchronize()


# ── 시점 ──
def load(scan: str, n: int):
    frames = RC.load_frames(ROOT / scan)
    rig = RC.real_rig()
    flip = abs((rig.roll_deg % 360.0) - 180.0) < 45.0
    for f in frames:
        f["flip"] = flip
    pairs_all = RC.pair_list(frames)
    use = [frames[i] for i in np.linspace(0, len(frames) - 1, n).round().astype(int)]
    pairs = [pairs_all[i] for i in np.linspace(0, len(pairs_all) - 1, n).round().astype(int)]
    return frames, use, pairs


def up(f):
    return f["rgb"][::-1, ::-1].copy() if f.get("flip") else f["rgb"]


LABELS = list(RM.PROMPTS["target"]) + list(RM.PROMPTS["objects"])


# ── 기계 한계 ──
def cmd_peak(a):
    torch = torch_()
    res = {}

    def tflops(fn, flop, it=20):
        for _ in range(3):
            fn()
        sync()
        t = time.time()
        for _ in range(it):
            fn()
        sync()
        return flop * it / (time.time() - t) / 1e12

    for n in (4096, 8192):
        flop = 2 * n ** 3
        for name, dt in (("fp32", torch.float32), ("fp16", torch.float16), ("bf16", torch.bfloat16)):
            A, B = torch.randn(n, n, device="cuda", dtype=dt), torch.randn(n, n, device="cuda", dtype=dt)
            torch.backends.cuda.matmul.allow_tf32 = False
            res[f"{name}_{n}"] = round(tflops(lambda: A @ B, flop), 1)
            if dt == torch.float32:
                torch.backends.cuda.matmul.allow_tf32 = True
                res[f"tf32_{n}"] = round(tflops(lambda: A @ B, flop), 1)
                torch.backends.cuda.matmul.allow_tf32 = False
        A8, B8 = torch.randint(-64, 64, (n, n), device="cuda", dtype=torch.int8), torch.randint(-64, 64, (n, n), device="cuda", dtype=torch.int8)
        try:
            res[f"int8_{n}"] = round(tflops(lambda: torch._int_mm(A8, B8.t().contiguous().t()), flop), 1)
        except Exception as e:  # noqa: BLE001
            res[f"int8_{n}"] = repr(e)[:120]
        try:
            Af = torch.randn(n, n, device="cuda").to(torch.float8_e4m3fn)
            Bf = torch.randn(n, n, device="cuda").to(torch.float8_e4m3fn).t()
            one = torch.tensor(1.0, device="cuda")
            res[f"fp8_{n}"] = round(tflops(lambda: torch._scaled_mm(Af, Bf, one, one, out_dtype=torch.bfloat16), flop), 1)
        except Exception as e:  # noqa: BLE001
            res[f"fp8_{n}"] = repr(e)[:120]
        try:  # NVFP4: 16개마다 e4m3 배율(쌓는 모양은 cuBLAS가 바라는 대로: 128×4 묶음)
            Ap = torch.randint(0, 255, (n, n // 2), device="cuda", dtype=torch.uint8).view(torch.float4_e2m1fn_x2)
            Bp = torch.randint(0, 255, (n, n // 2), device="cuda", dtype=torch.uint8).view(torch.float4_e2m1fn_x2)
            sa = torch.ones(n * (n // 16), device="cuda").to(torch.float8_e4m3fn)
            sb = torch.ones(n * (n // 16), device="cuda").to(torch.float8_e4m3fn)
            res[f"nvfp4_{n}"] = round(tflops(lambda: torch._scaled_mm(Ap, Bp.t(), sa, sb, out_dtype=torch.bfloat16), flop), 1)
        except Exception as e:  # noqa: BLE001
            res[f"nvfp4_{n}"] = repr(e)[:160]
        del A, B
        gc.collect()
        torch.cuda.empty_cache()
    x = torch.empty(512 * 2 ** 20, device="cuda", dtype=torch.float32)  # 2GB
    y = torch.empty_like(x)
    for _ in range(3):
        y.copy_(x)
    sync()
    t = time.time()
    for _ in range(10):
        y.copy_(x)
    sync()
    res["copy_GBps"] = round(2 * x.numel() * 4 * 10 / (time.time() - t) / 1e9, 1)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "peak.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))


# ── 모델 만들기(변형) ──
def make(model: str, var: str):
    """→ (부르는 함수, 설명). 함수: mono(f) → (D, N) · det(rgb) → dets · seg(rgb, boxes) → masks · roma(fa, fb) → (xa, xb, c)"""
    torch = torch_()
    opts = set(var.split("+"))
    base = var.split("+")[0]

    if model == "mono":
        repo = {"vitb": "microsoft/moge-2-vitb-normal", "vits": "microsoft/moge-2-vits-normal"}.get(base, "Ruicheng/moge-2-vitl-normal")
        m = RM.MoGe2(repo)
        kw = {"use_fp16": "fp32" not in opts}
        for o in opts:
            if o.startswith("res"):
                kw["resolution_level"] = int(o[3:])
            if o.startswith("tok"):
                kw["num_tokens"] = int(o[3:])
        if "halfw" in opts:
            m.m.half()
        if "bf16w" in opts:  # bf16: 범위는 fp32와 같고 정밀도는 fp16보다 낮다
            m.m.to(torch.bfloat16)
            kw["use_fp16"] = False
        post_build(m.m, opts, model)
        low = "lowcopy" in opts

        def run(f):
            rgb = up(f)
            x = torch.from_numpy(rgb).cuda().permute(2, 0, 1).float() / 255
            if "halfw" in opts:
                with torch.autocast("cuda", dtype=torch.float16):
                    o = m.m.infer(x.half(), **kw)
            elif "bf16w" in opts:
                with torch.autocast("cuda", dtype=torch.bfloat16):
                    o = m.m.infer(x.to(torch.bfloat16), **kw)
            else:
                o = m.m.infer(x, **kw)
            if low:  # 맵이 어차피 fp16 깊이 · int8 법선으로 저장한다: GPU에서 줄여 옮긴다
                dg = o["depth"].masked_fill(~o["mask"], float("nan")).half()
                d = dg.cpu().numpy().astype(np.float32)
                n = (o["normal"].float().clamp(-1, 1) * 127).to(torch.int8).cpu().numpy().astype(np.float32) / 127.0 if "normal" in o else None
                return d, n
            d = o["depth"].float().cpu().numpy()
            d[~o["mask"].cpu().numpy()] = np.nan
            n = o["normal"].float().cpu().numpy() if "normal" in o else None
            return d, n
        return run, m.m

    if model == "det":
        repo = {"base": "openmmlab-community/mm_grounding_dino_base_all", "tiny": "openmmlab-community/mm_grounding_dino_tiny_o365v1_goldg_v3det"}.get(
            base, "openmmlab-community/mm_grounding_dino_large_all")
        short = 640
        for o in opts:
            if o.startswith("s") and o[1:].isdigit():
                short = int(o[1:])
        d = RM.Detector(repo, short_side=short, half="fp32" not in opts)
        if "halfw" in opts:  # 무게를 fp16으로 들고 있는다(autocast가 부를 때마다 fp32 → fp16 복사를 하지 않게)
            d.m.half()
        if "bf16w" in opts:  # 안의 fp16 autocast를 끄고 바깥에서 bf16 autocast
            d.m.to(torch.bfloat16)
            d.half = False
            if "msda" in opts or "msda16" in opts:
                RM.patch_msda(fp16="msda16" in opts)
            else:
                RM.unpatch_msda()
            post_build(d.m, opts, model)

            def run_b(rgb):
                with torch.autocast("cuda", dtype=torch.bfloat16):
                    return d(rgb, LABELS)
            return run_b, d.m
        if "msda" in opts or "msda16" in opts:
            RM.patch_msda(fp16="msda16" in opts)
        else:
            RM.unpatch_msda()
        post_build(d.m, opts, model)
        return (lambda rgb: d(rgb, LABELS)), d.m

    if model == "seg":
        repo = {"bplus": "facebook/sam2.1-hiera-base-plus", "small": "facebook/sam2.1-hiera-small", "tiny": "facebook/sam2.1-hiera-tiny"}.get(
            base, "facebook/sam2.1-hiera-large")
        s = RM.Segmenter(repo, half="fp32" not in opts)
        if "halfw" in opts:
            s.m.half()
        if "bf16w" in opts:
            s.m.to(torch.bfloat16)
            s.half = False
            post_build(s.m, opts, model)

            def run_b(rgb, boxes):
                with torch.autocast("cuda", dtype=torch.bfloat16):
                    return s(rgb, boxes)
            return run_b, s.m
        post_build(s.m, opts, model)
        return s, s.m

    if model == "roma":
        setting = base if base in ("turbo", "fast", "base", "precise") else "base"
        r = RC.RoMa(setting)
        if "fp32" in opts:
            for mod in r.m.modules():
                if hasattr(mod, "enable_amp"):
                    mod.enable_amp = False
                if hasattr(mod, "cfg") and hasattr(mod.cfg, "enable_amp"):
                    mod.cfg.enable_amp = False
        post_build(r.m, opts, model)
        return (lambda fa, fb: RC.match_pair(fa, fb, r)), r.m
    raise SystemExit(f"모르는 모델 {model}")


def post_build(net, opts: set, model: str):
    """컴파일 · 양자화(torchao). opts: compile · int8 · fp8 · nvfp4 · int8w(무게만)"""
    torch = torch_()
    q = [o for o in opts if o in ("int8", "int8w", "fp8", "nvfp4", "mxfp8")]
    if q:
        quantize(net, q[0], model)
    if "compile" in opts and not TRT_OPTS & opts:
        if model == "roma":
            net.compile(dynamic=False)
            return
        target = {"mono": "encoder", "det": "model", "seg": "vision_encoder"}.get(model)
        sub = getattr(net, target, None) if target else None
        if sub is None:
            sub = net
        sub.forward = torch.compile(sub.forward, dynamic=False)


TRT_OPTS = {"trt", "tfp8", "tnvfp4", "tint8"}
TRT_TARGET = {"mono": os.environ.get("TRT_MONO", "encoder") or None, "det": "model", "seg": "vision_encoder", "roma": None}  # None = 모델 전체
QCFG = {"tfp8": "FP8_DEFAULT_CFG", "tnvfp4": "NVFP4_DEFAULT_CFG", "tint8": "INT8_DEFAULT_CFG"}


def trt_finalize(model: str, opts: set, net, calib) -> dict:
    """TensorRT 엔진으로: 몸통을 torch.compile(backend="torch_tensorrt")로 감싼다(못 바꾸는 연산은 PyTorch에 남긴다).
    TensorRT 11은 정밀도 스위치가 없다(그래프의 형이 정밀도다): fp16은 무게를 fp16으로, fp8 · NVFP4 · int8은 ModelOpt로
    양자화 노드를 넣고 보정(calib: 시점 4장)한 뒤 엔진을 만든다"""
    torch = torch_()
    import torch_tensorrt  # noqa: F401
    if model in ("det", "seg"):
        patch_windows()
    tgt = TRT_TARGET[model]
    sub = getattr(net, tgt) if tgt else net
    info = {}
    q = [o for o in opts if o in QCFG]
    if q:
        import modelopt.torch.quantization as mtq
        cfg = getattr(mtq, QCFG[q[0]])
        t = time.time()
        mtq.quantize(sub, cfg, forward_loop=lambda _m: calib())
        info["calib_s"] = round(time.time() - t, 1)
        info["quantized_layers"] = sum(1 for n, m in sub.named_modules() if type(m).__name__.startswith("Quant"))
    prec = {torch.float16, torch.float32, torch.bfloat16}
    if q == ["tfp8"]:
        prec.add(torch.float8_e4m3fn)
    if q == ["tnvfp4"]:
        prec |= {torch.float8_e4m3fn, torch.float4_e2m1fn_x2}
    if q == ["tint8"]:
        prec.add(torch.int8)
    trt_opts = {"enabled_precisions": prec, "min_block_size": 5, "truncate_double": True, "optimization_level": 3,
                "cache_built_engines": False, "reuse_cached_engines": False}
    if q:
        from modelopt.torch.quantization.utils import export_torch_mode
        inner = torch.compile(sub.forward, backend="torch_tensorrt", options=trt_opts, dynamic=False)

        def fwd(*a, **k):
            with export_torch_mode():
                return inner(*a, **k)
        sub.forward = fwd
    else:
        sub.forward = torch.compile(sub.forward, backend="torch_tensorrt", options=trt_opts, dynamic=False)
    return info


def patch_windows():
    """Swin(물체 찾기 몸통) · Hiera(윤곽 몸통)의 창 나누기는 permute().contiguous().view()인데 torch-tensorrt가 contiguous를 지우고
    view에서 막힌다(Cannot view a tensor ...). 같은 계산을 reshape로"""
    import torch.nn.functional as F
    import transformers.models.sam2.modeling_sam2 as S
    import transformers.models.swin.modeling_swin as W

    def w_part(x, ws):
        b, h, w, c = x.shape
        return x.reshape(b, h // ws, ws, w // ws, ws, c).transpose(2, 3).reshape(-1, ws, ws, c)

    def w_rev(win, ws, h, w):
        c = win.shape[-1]
        return win.reshape(-1, h // ws, w // ws, ws, ws, c).transpose(2, 3).reshape(-1, h, w, c)

    def s_part(x, ws):
        b, h, w, c = x.shape
        ph, pw = (-h) % ws, (-w) % ws
        x = F.pad(x, (0, 0, 0, pw, 0, ph))
        H, Wd = h + ph, w + pw
        win = x.reshape(b, H // ws, ws, Wd // ws, ws, c).permute(0, 1, 3, 2, 4, 5).reshape(-1, ws, ws, c)
        return win, (H, Wd)

    def s_unpart(win, ws, pad_hw, hw):
        H, Wd = pad_hw
        h, w = hw
        b = win.shape[0] // (H * Wd // ws // ws)
        x = win.reshape(b, H // ws, Wd // ws, ws, ws, -1).permute(0, 1, 3, 2, 4, 5).reshape(b, H, Wd, -1)
        return x[:, :h, :w, :].contiguous()
    W.window_partition, W.window_reverse = w_part, w_rev
    S.window_partition, S.window_unpartition = s_part, s_unpart


def quantize(net, kind: str, model: str):
    """torchao로 nn.Linear를 바꾼다. 작은 층(입·출력 512 미만)과 머리(head) 층은 두고 몸통만"""
    torch = torch_()
    from torchao.quantization import quantize_
    if kind == "int8":
        from torchao.quantization import Int8DynamicActivationInt8WeightConfig as C
        cfg = C()
    elif kind == "int8w":
        from torchao.quantization import Int8WeightOnlyConfig as C
        cfg = C()
    elif kind == "fp8":
        from torchao.quantization import Float8DynamicActivationFloat8WeightConfig as C, PerRow
        cfg = C(granularity=PerRow())
    elif kind == "nvfp4":
        from torchao.prototype.mx_formats import NVFP4DynamicActivationNVFP4WeightConfig as C
        cfg = C(use_triton_kernel=False)  # 합친 triton 커널은 mslk가 있어야 한다(PyPI에는 빈 껍데기뿐): 활성값 양자화는 PyTorch로, compile이 합친다
    elif kind == "mxfp8":
        from torchao.prototype.mx_formats import MXDynamicActivationMXWeightConfig as C
        cfg = C()
    n = {"ok": 0, "skip": 0}

    def filt(mod, fqn):
        ok = isinstance(mod, torch.nn.Linear) and min(mod.in_features, mod.out_features) >= 512 and mod.in_features % 64 == 0 and mod.out_features % 64 == 0
        n["ok" if ok else "skip"] += isinstance(mod, torch.nn.Linear)
        return ok
    if kind in ("nvfp4", "mxfp8", "fp8"):  # 이 형식들은 bf16 무게를 바란다
        for mod in net.modules():
            if isinstance(mod, torch.nn.Linear):
                mod.to(torch.bfloat16)
        _bf16_inputs(net)
    quantize_(net, cfg, filter_fn=filt)
    print(f"  양자화 {kind}: Linear {n['ok']}개 바꿈 · {n['skip']}개 둠", flush=True)


def _bf16_inputs(net):
    """bf16으로 바꾼 Linear 앞에서 입력을 bf16으로, 뒤에서 원래 형으로"""
    torch = torch_()
    for mod in net.modules():
        if isinstance(mod, torch.nn.Linear):
            def pre(m, args):
                x = args[0]
                m._in_dtype = x.dtype
                return (x.to(torch.bfloat16),) + tuple(args[1:])

            def post(m, args, out):
                return out.to(m._in_dtype) if m._in_dtype in (torch.float32, torch.float16) else out
            mod.register_forward_pre_hook(pre)
            mod.register_forward_hook(post)


# ── 돌리고 견주기 ──
def run_model(model, fn, use, pairs, frames, ref_boxes=None):
    outs = []
    if model == "mono":
        for f in use:
            outs.append(fn(f))
    elif model == "det":
        for f in use:
            outs.append(fn(up(f)))
    elif model == "seg":
        for k, f in enumerate(use):
            b = ref_boxes[k]
            outs.append(fn(up(f), b) if b else None)
    elif model == "roma":
        for i, j in pairs:
            outs.append(fn(frames[i], frames[j]))
    return outs


def timed(model, fn, use, pairs, frames, ref_boxes=None):
    torch = torch_()
    warm = (use[:2], pairs[:2])
    run_model(model, fn, warm[0], warm[1], frames, ref_boxes[:2] if ref_boxes else None)
    sync()
    torch.cuda.reset_peak_memory_stats()
    t = time.time()
    outs = run_model(model, fn, use, pairs, frames, ref_boxes)
    sync()
    wall = time.time() - t
    units = len(pairs) if model == "roma" else len(use)
    return outs, wall / units, torch.cuda.max_memory_allocated() / 2 ** 30


def iou_box(a, b):
    x0, y0, x1, y1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    i = max(0, x1 - x0) * max(0, y1 - y0)
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i
    return i / u if u > 0 else 0.0


def compare(model, ref, out):
    if model == "mono":
        rel, ang = [], []
        for (d0, n0), (d1, n1) in zip(ref, out):
            if d1.shape != d0.shape:
                import cv2
                d1 = cv2.resize(d1, (d0.shape[1], d0.shape[0]), interpolation=cv2.INTER_LINEAR)
                n1 = None if n1 is None else cv2.resize(n1, (d0.shape[1], d0.shape[0]), interpolation=cv2.INTER_LINEAR)
            ok = np.isfinite(d0) & np.isfinite(d1) & (d0 > 0) & (d1 > 0)
            s = np.median(d0[ok] / d1[ok])
            rel.append(np.median(np.abs(d1[ok] * s - d0[ok]) / d0[ok]) * 100)
            if n0 is not None and n1 is not None:
                a = (n0 * n1).sum(-1) / (np.linalg.norm(n0, axis=-1) * np.linalg.norm(n1, axis=-1) + 1e-9)
                ang.append(np.degrees(np.median(np.arccos(np.clip(a[ok], -1, 1)))))
        return {"depth_rel_err_pct": round(float(np.mean(rel)), 2), "normal_deg": round(float(np.mean(ang)), 2) if ang else None}
    if model == "det":
        hit = tot = 0
        n0 = n1 = 0
        for r, o in zip(ref, out):
            n0 += len(r)
            n1 += len(o)
            for lb, sc, b, *_ in r:
                tot += 1
                hit += any(lb == lb2 and iou_box(b, b2) >= 0.7 for lb2, sc2, b2, *_ in o)
        return {"ref_boxes_found_pct": round(100 * hit / max(tot, 1), 1), "boxes_ref": n0, "boxes": n1}
    if model == "seg":
        ious = []
        for r, o in zip(ref, out):
            if r is None:
                continue
            for a, b in zip(r, o):
                u = (a | b).sum()
                if u:
                    ious.append((a & b).sum() / u)
        return {"mask_iou_mean": round(float(np.mean(ious)), 4), "mask_iou_min": round(float(np.min(ious)), 3), "masks": len(ious)}
    if model == "roma":
        from scipy.spatial import cKDTree
        e, kept0, kept1 = [], 0, 0
        for (xa0, xb0, c0), (xa1, xb1, c1) in zip(ref, out):  # 격자가 달라도: A 픽셀이 2px 안인 가장 가까운 기준 점과 B 픽셀을 견준다
            kept0 += len(xa0)
            kept1 += len(xa1)
            if not len(xa0) or not len(xa1):
                continue
            dd, ii = cKDTree(xa0).query(xa1, distance_upper_bound=4.0)
            ok = np.isfinite(dd)
            if ok.any():  # 흐름(B - A)의 차이: A 자리가 조금 달라도 흐름은 이웃끼리 거의 같다
                e.append(np.linalg.norm((xb0[ii[ok]] - xa0[ii[ok]]) - (xb1[ok] - xa1[ok]), axis=1))
        if not e:
            return {"matches_ref": kept0, "matches": kept1, "note": "격자가 달라 점끼리 견줄 수 없다"}
        e = np.concatenate(e)
        return {"endpoint_px_median": round(float(np.median(e)), 3), "endpoint_px_p90": round(float(np.percentile(e, 90)), 2),
                "matches_ref": kept0, "matches": kept1}


def save_ref(model, outs):
    OUT.mkdir(parents=True, exist_ok=True)
    import pickle
    (OUT / f"ref_{model}.pkl").write_bytes(pickle.dumps(outs))


def load_ref(model):
    import pickle
    p = OUT / f"ref_{model}.pkl"
    return pickle.loads(p.read_bytes()) if p.exists() else None


def cmd_bench(a):
    torch = torch_()
    frames, use, pairs = load(a.scan, a.n)
    path = OUT / f"{a.model}.json"
    table = json.loads(path.read_text()) if path.exists() else {}
    ref_boxes = None
    if a.model == "seg":
        rd = load_ref("det")
        if rd is None:
            raise SystemExit("윤곽은 물체 찾기 기준 상자를 쓴다: 먼저 bench det ref")
        ref_boxes = [[d[2] for d in r] for r in rd]
    for var in a.variants.split(","):
        gc.collect()
        torch.cuda.empty_cache()
        t0 = time.time()
        try:
            fn, net = make(a.model, var)
            info = {}
            if TRT_OPTS & set(var.split("+")):
                cal = (use[::6][:4], pairs[::6][:4])
                info = trt_finalize(a.model, set(var.split("+")), net,
                                    lambda: run_model(a.model, fn, cal[0], cal[1], frames, [ref_boxes[k] for k in range(0, len(use), 6)][:4] if ref_boxes else None))
            t1 = time.time()
            run_model(a.model, fn, use[:1], pairs[:1], frames, ref_boxes[:1] if ref_boxes else None)  # 첫 부름: 컴파일 · 엔진 만들기
            sync()
            info["first_call_s"] = round(time.time() - t1, 1)
            build = time.time() - t0
            outs, per, mem = timed(a.model, fn, use, pairs, frames, ref_boxes)
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            table[var] = {"error": repr(e)[:300]}
            print(f"{a.model} {var}: 실패 {repr(e)[:200]}", flush=True)
            path.write_text(json.dumps(table, ensure_ascii=False, indent=1))
            continue
        if var == "ref":
            save_ref(a.model, outs)
        ref = load_ref(a.model)
        row = {"per_unit_s": round(per, 4), "build_s": round(build, 1), "peak_mem_gb": round(mem, 2), **info}
        if ref is not None and var != "ref":
            row.update(compare(a.model, ref, outs))
        if "ref" in table and "per_unit_s" in table["ref"]:
            row["speedup"] = round(table["ref"]["per_unit_s"] / per, 2)
        table[var] = row
        print(f"{a.model} {var}: {json.dumps(row, ensure_ascii=False)}", flush=True)
        path.write_text(json.dumps(table, ensure_ascii=False, indent=1))
        del fn, net, outs
    print("남김:", path)


# ── 프로파일 ──
CATS = [("attention", ("flash", "fmha", "attention", "sdpa", "mha")), ("gemm", ("gemm", "cutlass", "xmma", "nvjet", "cublas", "matmul", "sm80_", "sm90_", "sm100", "sm120")),
        ("conv", ("conv", "implicit", "winograd", "dgrad")), ("sample", ("grid_sampler", "deform", "upsample", "interp", "im2col")),
        ("norm_softmax", ("norm", "softmax")), ("copy_cast", ("copy", "cast", "cat", "fill", "transpose", "permute")),
        ("elementwise", ("elementwise", "vectorized", "reduce", "index", "gelu", "silu", "add", "mul"))]


def cat_of(name: str) -> str:
    n = name.lower()
    for c, keys in CATS:
        if any(k in n for k in keys):
            return c
    return "other"


def prec_of(name: str) -> str:
    n = name.lower()
    for tag, keys in (("bf16", ("bf16", "bfloat")), ("fp16", ("f16", "fp16", "half", "h16", "hgemm", "s16816", "h1688")), ("tf32", ("tf32",)),
                      ("fp32", ("sgemm", "f32", "fp32", "float"))):
        if any(k in n for k in keys):
            return tag
    return "?"


def cmd_profile(a):
    torch = torch_()
    from torch.profiler import ProfilerActivity, profile
    frames, use, pairs = load(a.scan, a.n)
    rd = load_ref("det")
    res = {}
    for model in a.models.split(","):
        gc.collect()
        torch.cuda.empty_cache()
        fn, net = make(model, "ref")
        boxes = [[d[2] for d in r] for r in rd] if (model == "seg" and rd) else None
        if model == "seg" and boxes is None:
            dfn, _ = make("det", "ref")
            boxes = [[d[2] for d in dfn(up(f))] for f in use]
            del dfn
        run_model(model, fn, use[:2], pairs[:2], frames, boxes[:2] if boxes else None)
        sync()
        t = time.time()
        with profile(activities=[ProfilerActivity.CPU, ProfilerActivity.CUDA], with_flops=True) as prof:
            run_model(model, fn, use, pairs, frames, boxes)
            sync()
        wall = time.time() - t
        units = len(pairs) if model == "roma" else len(use)
        ka = prof.key_averages()
        kern = [e for e in ka if getattr(e, "self_device_time_total", 0) > 0 and e.self_cpu_time_total == 0]
        gpu_us = sum(e.self_device_time_total for e in kern)
        by_cat, by_prec, top = {}, {}, []
        for e in kern:
            c = cat_of(e.key)
            by_cat[c] = by_cat.get(c, 0) + e.self_device_time_total
            if c in ("gemm", "attention", "conv"):
                p = prec_of(e.key)
                by_prec[f"{c}:{p}"] = by_prec.get(f"{c}:{p}", 0) + e.self_device_time_total
        for e in sorted(kern, key=lambda e: -e.self_device_time_total)[:12]:
            top.append({"kernel": e.key[:110], "ms_per_unit": round(e.self_device_time_total / 1e3 / units, 2), "calls_per_unit": round(e.count / units, 1)})
        flops = sum(getattr(e, "flops", 0) or 0 for e in ka)
        gemm_us = by_cat.get("gemm", 0) + by_cat.get("attention", 0) + by_cat.get("conv", 0)
        # 같은 일을 프로파일러 없이 다시: 프로파일러 자체의 덧시간을 빼고 GPU가 노는 몫을 본다
        sync()
        t = time.time()
        run_model(model, fn, use, pairs, frames, boxes)
        sync()
        wall_np = (time.time() - t) / units
        res[model] = {
            "units": units, "wall_s_per_unit": round(wall_np, 3), "wall_s_per_unit_profiled": round(wall / units, 3),
            "gpu_kernel_s_per_unit": round(gpu_us / 1e6 / units, 3), "gpu_busy_pct": round(100 * gpu_us / 1e6 / units / wall_np, 1),
            "share_pct": {k: round(100 * v / gpu_us, 1) for k, v in sorted(by_cat.items(), key=lambda kv: -kv[1])},
            "matmul_precision_pct": {k: round(100 * v / gpu_us, 1) for k, v in sorted(by_prec.items(), key=lambda kv: -kv[1])},
            "gflop_per_unit": round(flops / 1e9 / units, 1), "matmul_tflops": round(flops / max(gemm_us, 1) / 1e6, 1) if flops else None,
            "kernels_per_unit": round(sum(e.count for e in kern) / units), "top": top,
        }
        print(model, json.dumps({k: v for k, v in res[model].items() if k != "top"}, ensure_ascii=False), flush=True)
        for t_ in top[:6]:
            print("   ", t_, flush=True)
        del fn, net
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / "profile.json"
    old = json.loads(p.read_text()) if p.exists() else {}
    old.update(res)
    p.write_text(json.dumps(old, ensure_ascii=False, indent=1))
    print("남김:", p)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("peak")
    p.set_defaults(fn=cmd_peak)
    p = sp.add_parser("profile")
    p.add_argument("--models", default="mono,det,seg,roma")
    p.add_argument("--n", type=int, default=8)
    p.add_argument("--scan", default=SCAN)
    p.set_defaults(fn=cmd_profile)
    p = sp.add_parser("bench")
    p.add_argument("model", choices=["mono", "det", "seg", "roma"])
    p.add_argument("variants")
    p.add_argument("--n", type=int, default=24)
    p.add_argument("--scan", default=SCAN)
    p.set_defaults(fn=cmd_bench)
    a = ap.parse_args()
    os.chdir(ROOT)
    a.fn(a)


if __name__ == "__main__":
    main()
