"""Fixer on its own example images: does the stand-in stack load and give a sane picture?"""
import os, sys, time
sys.path.insert(0, os.path.expanduser("~/src/fixer_exp"))
import fixer_env  # noqa
import torch
import numpy as np
import transformer_engine as _te
TAG = os.environ.get("FIXER_TE", "stub")
print("transformer_engine from", _te.__file__, flush=True)
from PIL import Image
from torchvision import transforms
EXP = os.path.expanduser("~/src/fixer_exp")
torch.set_grad_enabled(False)
dtype = torch.bfloat16
t0 = time.time()
import pix2pix_turbo_nocond_cosmos_base_faster_tokenizer as P
P.config.dit_path = f"{EXP}/models/fixer/base/model_fast_tokenizer.pt"
P.config.tokenizer["vae_pth"] = f"{EXP}/models/fixer/base/tokenizer_fast.pth"
model = P.Pix2Pix_Turbo(pretrained_path=f"{EXP}/models/fixer/pretrained/pretrained_fixer.pkl", timestep=250, vae_skip_connection=False, batch_size=1).to(device="cuda", dtype=dtype)
print("load", time.time() - t0, flush=True)
os.makedirs(f"{EXP}/smoke", exist_ok=True)
for n in ("0", "1", "2"):
    im = Image.open(f"{EXP}/Fixer/examples/{n}.png").convert("RGB")
    x = im.resize((1024, 576), Image.BILINEAR)
    c = transforms.Normalize([0.5], [0.5])(transforms.ToTensor()(x)).unsqueeze(0).to(device="cuda", dtype=dtype)
    t = time.time()
    with torch.autocast(device_type="cuda", dtype=dtype, enabled=True):
        o = model(c)
    torch.cuda.synchronize()
    print(n, im.size, "sec", round(time.time() - t, 3), "out", tuple(o.shape), float(o.float().min()), float(o.float().max()), flush=True)
    np.save(f"{EXP}/smoke/fixer-{n}-{TAG}.npy", o.float().cpu().numpy())
    y = transforms.ToPILImage()(torch.clamp(o.float()[0] * 0.5 + 0.5, 0, 1).cpu())
    w = Image.new("RGB", (2048, 576)); w.paste(x, (0, 0)); w.paste(y, (1024, 0)); w.save(f"{EXP}/smoke/fixer-{n}-{TAG}.jpg", quality=85)
print("peak GB", torch.cuda.max_memory_allocated() / 2**30)
