"""Warm per-frame timing of the two fixers on 960x600 inputs, with a record of who else was on the GPU.

  ~/env_fixer/bin/python timing.py difix [fp32|fp16] [WxH]
  (. ./te_real_env.sh; FIXER_TE=real) ~/env_fixer/bin/python timing.py fixer [compile] [WxH]
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

which = sys.argv[1]
opts = sys.argv[2:]
size = next((o for o in opts if "x" in o), None)
HOME = Path.home()
EXP = HOME / "src/fixer_exp"
V6 = HOME / "welding-hitl/reality/docs/img/v6"
S6 = HOME / "welding-hitl/data/chase/s6"
OUT = S6 / "fixer"


def smi():
    q = lambda a: subprocess.run(["nvidia-smi"] + a, capture_output=True, text=True).stdout.strip()
    util = []
    for _ in range(5):
        util.append(q(["--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"]))
        time.sleep(1.0)
    procs = q(["--query-compute-apps=pid,used_memory", "--format=csv,noheader"]).splitlines()
    return {"gpu_util_pct_5x1s": util, "other_compute_procs": [p for p in procs if not p.startswith(str(os.getpid()))]}


before = smi()
if which == "fixer":
    sys.path.insert(0, str(EXP))
    import fixer_env  # noqa: F401
import numpy as np  # noqa: E402
import torch  # noqa: E402
from PIL import Image  # noqa: E402

held = sorted(int(p.name[:3]) for p in (V6 / "held").glob("*-real.png"))
frames = [Image.open(V6 / "held" / f"{h:03d}-{src}.png").convert("RGB") for h in held[:8] for src in ("H", "B2")]      # 16 frames
t0 = time.time()
if which == "difix":
    sys.path.insert(0, str(EXP / "Difix3D/src"))
    from pipeline_difix import DifixPipeline
    dtype = "fp16" if "fp16" in opts else "fp32"
    W, H = (int(x) for x in (size or "960x600").split("x"))
    pipe = DifixPipeline.from_pretrained(str(EXP / "models/difix_ref"))
    if dtype == "fp16":
        pipe.to(torch.float16)
    pipe.to("cuda")
    pipe.set_progress_bar_config(disable=True)
    ref = Image.open(S6 / "images" / "030.jpg").convert("RGB")

    def run(x):
        size0 = x.size
        xi, ri = (x, ref) if (W, H) == size0 else (x.resize((W, H), Image.LANCZOS), ref.resize((W, H), Image.LANCZOS))
        y = pipe("remove degradation", image=xi, ref_image=ri, num_inference_steps=1, timesteps=[199], guidance_scale=0.0).images[0]
        return y if y.size == size0 else y.resize(size0, Image.LANCZOS)
    name = f"difix-{dtype}-{W}x{H}"
else:
    from torchvision import transforms
    import pix2pix_turbo_nocond_cosmos_base_faster_tokenizer as P
    torch.set_grad_enabled(False)
    dt = torch.bfloat16
    W, H = (int(x) for x in (size or "1024x576").split("x"))
    P.config.dit_path = str(EXP / "models/fixer/base/model_fast_tokenizer.pt")
    P.config.tokenizer["vae_pth"] = str(EXP / "models/fixer/base/tokenizer_fast.pth")
    model = P.Pix2Pix_Turbo(pretrained_path=str(EXP / "models/fixer/pretrained/pretrained_fixer.pkl"), timestep=250, vae_skip_connection=False, batch_size=1).to(device="cuda", dtype=dt)
    comp = "compile" in opts
    if comp:
        model = torch.compile(model)

    def run(x):
        size0 = x.size
        c = transforms.Normalize([0.5], [0.5])(transforms.ToTensor()(x.resize((W, H), Image.BILINEAR))).unsqueeze(0).to(device="cuda", dtype=dt)
        with torch.autocast(device_type="cuda", dtype=dt, enabled=True):
            o = model(c)
        return transforms.ToPILImage()(torch.clamp(o.float()[0] * 0.5 + 0.5, 0, 1).cpu()).resize(size0, Image.BILINEAR)
    name = f"fixer-bf16-{W}x{H}" + ("-compiled" if comp else "") + ("-realTE" if os.environ.get("FIXER_TE") == "real" else "-standin")
torch.cuda.synchronize()
load_s = time.time() - t0
with torch.no_grad():
    tw = time.time()
    for _ in range(3 if "compile" not in opts else 8):
        run(frames[0])
    torch.cuda.synchronize()
    warm_s = time.time() - tw
    torch.cuda.reset_peak_memory_stats()
    ts = []
    for x in frames:
        torch.cuda.synchronize()
        t = time.perf_counter()
        run(x)
        torch.cuda.synchronize()
        ts.append(time.perf_counter() - t)
after = smi()
rep = {"name": name, "frames": len(ts), "input": "960x600", "ran_at": [W, H], "sec_per_frame_mean": round(float(np.mean(ts)), 4), "sec_per_frame_median": round(float(np.median(ts)), 4),
       "sec_per_frame_min": round(float(np.min(ts)), 4), "sec_per_frame_max": round(float(np.max(ts)), 4), "load_s": round(load_s, 2), "warmup_s": round(warm_s, 2),
       "peak_gpu_alloc_gb": round(torch.cuda.max_memory_allocated() / 2**30, 2), "peak_gpu_reserved_gb": round(torch.cuda.max_memory_reserved() / 2**30, 2),
       "before": before, "after": after, "when": time.strftime("%Y-%m-%d %H:%M:%S"), "includes": "PIL in -> PIL out (resize, encode, one step, decode, back to PIL)"}
(OUT / "timing").mkdir(exist_ok=True)
(OUT / "timing" / f"{name}-{time.strftime('%H%M%S')}.json").write_text(json.dumps(rep, indent=1))
print(json.dumps(rep))
