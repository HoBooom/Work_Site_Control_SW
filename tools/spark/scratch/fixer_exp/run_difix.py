"""difix_ref (Difix3D+ reference-conditioned one-step fixer) on our held / chase renders.

  ~/env_fixer/bin/python run_difix.py [--size 960x600] [--tag difix] [--dtype fp32]

Reads   ~/welding-hitl/reality/docs/img/v6/{held,chase}, ~/welding-hitl/data/chase/s6/{images,cams.json}
Writes  ~/welding-hitl/data/chase/s6/fixer/{held,chase}/…, run-<tag>.json (refs, timing, memory)
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import torch
from PIL import Image

HOME = Path.home()
EXP = HOME / "src/fixer_exp"
V6 = HOME / "welding-hitl/reality/docs/img/v6"
S6 = HOME / "welding-hitl/data/chase/s6"
OUT = S6 / "fixer"
sys.path.insert(0, str(EXP / "Difix3D/src"))


def pick_refs(cams):
    views = {v["i"]: v for v in cams["views"]}
    held = set(cams["conditions"]["ring"])
    C = {i: np.array(v["cam_to_world"])[:3, 3] for i, v in views.items()}
    F = {i: np.array(v["cam_to_world"])[:3, 2] for i, v in views.items()}
    ang = lambda a, b: float(np.degrees(np.arccos(np.clip(a @ b / np.linalg.norm(a) / np.linalg.norm(b), -1, 1))))
    refs = {}
    for h in sorted(held):
        cand = [(float(np.linalg.norm(C[h] - C[c])), ang(F[h], F[c]), c) for c in views if c not in held]
        near = [t for t in cand if t[1] < 35.0] or cand          # similar viewing direction first, then closest centre
        d, a, c = min(near)
        refs[h] = {"ref": c, "dist_mm": round(d * 1000, 1), "angle_deg": round(a, 1), "flip": views[h]["flip"], "ref_flip": views[c]["flip"],
                   "ring": views[h]["ring"], "ref_ring": views[c]["ring"]}
    chase = {}
    for n, (name, vm) in enumerate(cams["chase"].items()):
        Tcw = np.linalg.inv(np.array(vm))
        f, c0 = Tcw[:3, 2], Tcw[:3, 3]
        a, d, c = min((ang(f, F[c]), float(np.linalg.norm(c0 - C[c])), c) for c in views)
        chase[n] = {"name": name, "ref": c, "angle_deg": round(a, 1), "dist_mm": round(d * 1000, 1), "ref_flip": views[c]["flip"], "ref_ring": views[c]["ring"]}
    return refs, chase


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--size", default="960x600")
    ap.add_argument("--tag", default="difix")
    ap.add_argument("--dtype", default="fp32")
    ap.add_argument("--timestep", type=int, default=199)
    ap.add_argument("--only-timing", action="store_true")
    a = ap.parse_args()
    W, H = (int(x) for x in a.size.split("x"))
    cams = json.loads((S6 / "cams.json").read_text())
    refs, chase = pick_refs(cams)
    (OUT / "held").mkdir(parents=True, exist_ok=True)
    (OUT / "chase").mkdir(parents=True, exist_ok=True)

    from pipeline_difix import DifixPipeline  # noqa: PLC0415
    t0 = time.time()
    pipe = DifixPipeline.from_pretrained(str(EXP / "models/difix_ref"), trust_remote_code=True)
    if a.dtype == "fp16":
        pipe.to(torch.float16)
    pipe.to("cuda")
    pipe.set_progress_bar_config(disable=True)
    torch.cuda.synchronize()
    load_s = time.time() - t0
    print("load", round(load_s, 1), "s", flush=True)

    times = []

    def fix(img: Image.Image, ref: Image.Image | None, timed=True):
        size0 = img.size
        if (W, H) != size0:
            img = img.resize((W, H), Image.LANCZOS)
        if ref is not None and ref.size != (W, H):
            ref = ref.resize((W, H), Image.LANCZOS)
        torch.cuda.synchronize()
        t = time.perf_counter()
        with torch.no_grad():
            out = pipe("remove degradation", image=img, ref_image=ref, num_inference_steps=1, timesteps=[a.timestep], guidance_scale=0.0).images[0]
        torch.cuda.synchronize()
        if timed:
            times.append(time.perf_counter() - t)
        if out.size != size0:
            out = out.resize(size0, Image.LANCZOS)
        return out

    rot = lambda im: im.transpose(Image.ROTATE_180)
    real = lambda i: Image.open(S6 / "images" / f"{i:03d}.jpg").convert("RGB")
    rep = {"model": "nvidia/difix_ref", "size_run": [W, H], "dtype": a.dtype, "timestep": a.timestep, "load_s": round(load_s, 2), "refs_held": refs, "refs_chase": chase,
           "torch": torch.__version__, "gpu": torch.cuda.get_device_name(0)}
    try:
        rep["gpu_util_before"] = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader"], capture_output=True, text=True).stdout.strip()
    except Exception as e:  # noqa: BLE001
        rep["gpu_util_before"] = str(e)

    # warm-up (not timed)
    h0 = sorted(h for h in refs if (V6 / "held" / f"{h:03d}-H.png").exists())[0]
    x0 = Image.open(V6 / "held" / f"{h0:03d}-H.png").convert("RGB")
    for _ in range(3):
        fix(x0, real(refs[h0]["ref"]), timed=False)
    torch.cuda.reset_peak_memory_stats()
    base_alloc = torch.cuda.memory_allocated()

    sfx = "" if a.tag == "difix" else f"-{a.tag}"
    for h, r in refs.items():
        if not (V6 / "held" / f"{h:03d}-H.png").exists():      # some held views had too few pixels to score and were not written
            continue
        ref = real(r["ref"])
        for src in ("H", "B2"):
            x = Image.open(V6 / "held" / f"{h:03d}-{src}.png").convert("RGB")
            y = fix(x, ref)
            y.save(OUT / "held" / f"{h:03d}-{src}-difix{sfx}-asis.png")
            if a.only_timing:
                continue
            # upright variant: every image that came from an upside-down camera is turned 180 deg first, the result is turned back
            if r["flip"] or r["ref_flip"]:
                xi = rot(x) if r["flip"] else x
                ri = rot(ref) if r["ref_flip"] else ref
                yo = fix(xi, ri)
                yo = rot(yo) if r["flip"] else yo
                yo.save(OUT / "held" / f"{h:03d}-{src}-difix{sfx}-upright.png")
            # self reference (the render itself as the reference = no outside information)
            fix(x, x).save(OUT / "held" / f"{h:03d}-{src}-difix{sfx}-selfref.png")
        print("held", h, r, flush=True)

    rep["frames_timed"] = len(times)
    rep["sec_per_frame_mean"] = round(float(np.mean(times)), 4)
    rep["sec_per_frame_median"] = round(float(np.median(times)), 4)
    rep["sec_per_frame_min"] = round(float(np.min(times)), 4)
    rep["sec_per_frame_max"] = round(float(np.max(times)), 4)
    rep["sec_per_frame_std"] = round(float(np.std(times)), 4)
    rep["peak_gpu_alloc_gb"] = round(torch.cuda.max_memory_allocated() / 2**30, 2)
    rep["peak_gpu_reserved_gb"] = round(torch.cuda.max_memory_reserved() / 2**30, 2)
    rep["weights_gpu_alloc_gb"] = round(base_alloc / 2**30, 2)
    print(json.dumps({k: v for k, v in rep.items() if not k.startswith("refs")}), flush=True)

    if not a.only_timing:
        # identity test: a clean real photo of the pin goes in (reference = the next real view); a careful fixer should leave it alone
        (OUT / "identity").mkdir(exist_ok=True)
        views = {v["i"]: v for v in cams["views"]}
        for i in (8, 9, 10):
            x, ref = real(i), real(i + 2)
            fix(x, ref, timed=False).save(OUT / "identity" / f"{i:03d}-difix{sfx}-asis.png")
            if views[i]["flip"]:
                rot(fix(rot(x), rot(ref), timed=False)).save(OUT / "identity" / f"{i:03d}-difix{sfx}-upright.png")
            fix(x, x, timed=False).save(OUT / "identity" / f"{i:03d}-difix{sfx}-selfref.png")
        # chase renders: with the nearest-direction real view as reference, upright reference, self reference; and try no reference at all
        try:
            xx = Image.open(V6 / "chase" / "H-0.png").convert("RGB")
            y = fix(xx, None, timed=False)
            y.save(OUT / "chase" / f"H-0-difix{sfx}-noref.png")
            rep["noref"] = "ran"
        except Exception as e:  # noqa: BLE001
            rep["noref"] = f"failed: {type(e).__name__}: {str(e)[:400]}"
        print("noref:", rep["noref"], flush=True)
        for n, r in chase.items():
            ref = real(r["ref"])
            for src in ("H", "B2", "B0", "A"):
                p = V6 / "chase" / f"{src}-{n}.png"
                if not p.exists():
                    continue
                x = Image.open(p).convert("RGB")
                fix(x, ref, timed=False).save(OUT / "chase" / f"{src}-{n}-difix{sfx}-asis.png")
                if r["ref_flip"]:
                    fix(x, rot(ref), timed=False).save(OUT / "chase" / f"{src}-{n}-difix{sfx}-upright.png")
                fix(x, x, timed=False).save(OUT / "chase" / f"{src}-{n}-difix{sfx}-selfref.png")
                if src in ("H", "B2"):                       # extra: a near-ring photo that actually shows the pin (view 9, turned upright) as the reference
                    fix(x, rot(real(9)), timed=False).save(OUT / "chase" / f"{src}-{n}-difix{sfx}-pinref.png")
            print("chase", n, r, flush=True)
    (OUT / f"run-{a.tag}.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1))
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
