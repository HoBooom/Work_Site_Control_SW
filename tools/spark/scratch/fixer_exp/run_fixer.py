"""NVIDIA Fixer (Cosmos-Predict2 0.6B based one-step fixer, no reference image) on our held / chase renders.

  ~/env_fixer/bin/python run_fixer.py [--size 1024x576] [--timestep 250] [--compile]

Follows Fixer/src/inference_pretrained_model.py (bf16 autocast, resize in -> model -> resize back, bilinear), but without the
cosmos container: transformer_engine / megatron / the text encoder are replaced by the stand-ins in fixer_env.py + te_stub/.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.expanduser("~/src/fixer_exp"))
import fixer_env  # noqa: E402,F401

import numpy as np  # noqa: E402
import torch  # noqa: E402
from PIL import Image  # noqa: E402
from torchvision import transforms  # noqa: E402

HOME = Path.home()
EXP = HOME / "src/fixer_exp"
V6 = HOME / "welding-hitl/reality/docs/img/v6"
S6 = HOME / "welding-hitl/data/chase/s6"
OUT = S6 / "fixer"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--size", default="1024x576")
    ap.add_argument("--timestep", type=int, default=250)
    ap.add_argument("--tag", default="fixer")
    ap.add_argument("--compile", action="store_true")
    ap.add_argument("--skip", action="store_true", help="vae skip connection")
    a = ap.parse_args()
    W, H = (int(x) for x in a.size.split("x"))
    torch.set_grad_enabled(False)
    dtype = torch.bfloat16

    t0 = time.time()
    import pix2pix_turbo_nocond_cosmos_base_faster_tokenizer as P  # noqa: PLC0415
    P.config.dit_path = str(EXP / "models/fixer/base/model_fast_tokenizer.pt")
    P.config.tokenizer["vae_pth"] = str(EXP / "models/fixer/base/tokenizer_fast.pth")
    model = P.Pix2Pix_Turbo(pretrained_path=str(EXP / "models/fixer/pretrained/pretrained_fixer.pkl"), timestep=a.timestep,
                            vae_skip_connection=a.skip, batch_size=1).to(device="cuda", dtype=dtype)
    sd = torch.load(str(EXP / "models/fixer/pretrained/pretrained_fixer.pkl"), map_location="cpu")   # the repo loads with strict=False: show what did not match
    for nm, mod in (("unet", model.unet), ("vae", model.vae)):
        r = mod.load_state_dict(sd[f"state_dict_{nm}"], strict=False)
        print(f"state_dict_{nm}: missing {len(r.missing_keys)} {r.missing_keys[:6]} unexpected {len(r.unexpected_keys)} {r.unexpected_keys[:6]}", flush=True)
    del sd
    model.to(device="cuda", dtype=dtype)
    drops = [(n, m.p) for n, m in model.named_modules() if isinstance(m, torch.nn.Dropout) and m.p > 0]
    print("dropout modules with p>0:", drops[:5], len(drops), flush=True)
    if a.compile:
        model = torch.compile(model)
    torch.cuda.synchronize()
    load_s = time.time() - t0
    print("load", round(load_s, 1), "s", flush=True)
    times = []

    def fix(img: Image.Image, timed=True):
        size0 = img.size
        x = img.resize((W, H), Image.BILINEAR)
        torch.cuda.synchronize()
        t = time.perf_counter()
        c = transforms.Normalize([0.5], [0.5])(transforms.ToTensor()(x)).unsqueeze(0).to(device="cuda", dtype=dtype)
        with torch.autocast(device_type="cuda", dtype=dtype, enabled=True):
            o = model(c)
        o = torch.clamp(o.float()[0] * 0.5 + 0.5, 0.0, 1.0).cpu()
        torch.cuda.synchronize()
        if timed:
            times.append(time.perf_counter() - t)
        return transforms.ToPILImage()(o).resize(size0, Image.BILINEAR)

    (OUT / "held").mkdir(parents=True, exist_ok=True)
    (OUT / "chase").mkdir(parents=True, exist_ok=True)
    held = sorted(int(p.name[:3]) for p in (V6 / "held").glob("*-real.png"))
    x0 = Image.open(V6 / "held" / f"{held[0]:03d}-H.png").convert("RGB")
    tw = time.time()
    for _ in range(5 if not a.compile else 12):
        fix(x0, timed=False)
    warm_s = time.time() - tw
    torch.cuda.reset_peak_memory_stats()
    base_alloc = torch.cuda.memory_allocated()
    sfx = a.tag
    for h in held:
        for src in ("H", "B2"):
            fix(Image.open(V6 / "held" / f"{h:03d}-{src}.png").convert("RGB")).save(OUT / "held" / f"{h:03d}-{src}-{sfx}.png")
    rep = {"model": "nvidia/Fixer pretrained_fixer.pkl", "size_run": [W, H], "dtype": "bf16 autocast", "timestep": a.timestep, "compiled": a.compile,
           "vae_skip_connection": a.skip, "load_s": round(load_s, 2), "warmup_s": round(warm_s, 2), "frames_timed": len(times),
           "sec_per_frame_mean": round(float(np.mean(times)), 4), "sec_per_frame_median": round(float(np.median(times)), 4),
           "sec_per_frame_min": round(float(np.min(times)), 4), "sec_per_frame_max": round(float(np.max(times)), 4),
           "peak_gpu_alloc_gb": round(torch.cuda.max_memory_allocated() / 2**30, 2), "peak_gpu_reserved_gb": round(torch.cuda.max_memory_reserved() / 2**30, 2),
           "weights_gpu_alloc_gb": round(base_alloc / 2**30, 2), "torch": torch.__version__,
           "transformer_engine": ("real 2.21.0 built from source on aarch64 (te_real/, needs newer cuBLAS in te_libs/)" if os.environ.get("FIXER_TE") == "real"
                                  else "pure-torch stand-in (te_stub/): RMSNorm, DotProductAttention, apply_rotary_pos_emb"),
           "other_stand_ins": "megatron.core.parallel_state (single process), qwen_vl_utils and imaginaire.models.vlm_qwen* (text encoder, not loaded)"}
    print(json.dumps(rep), flush=True)
    (OUT / "identity").mkdir(exist_ok=True)
    for i in (8, 9, 10):                                     # identity test on clean real photos of the pin
        fix(Image.open(S6 / "images" / f"{i:03d}.jpg").convert("RGB"), timed=False).save(OUT / "identity" / f"{i:03d}-{sfx}.png")
    for n in range(3):
        for src in ("H", "B2", "B0", "A"):
            p = V6 / "chase" / f"{src}-{n}.png"
            if p.exists():
                fix(Image.open(p).convert("RGB"), timed=False).save(OUT / "chase" / f"{src}-{n}-{sfx}.png")
    (OUT / f"run-{a.tag}.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1))
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
