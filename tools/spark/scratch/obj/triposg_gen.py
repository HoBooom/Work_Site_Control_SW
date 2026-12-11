"""TripoSG (VAST-AI/TripoSG) image -> mesh for the object crops of one look-around export.

  ~/env_obj/bin/python ~/src/obj/triposg_gen.py --data ~/welding-hitl/data/chase/s6 --objects 0,2 [--crop 0]

Writes <data>/obj/<n>-raw.glb (model frame, unit-less) and <data>/obj/gen.json (seconds, peak GPU memory).
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import torch
import trimesh
from PIL import Image

sys.path.insert(0, str(Path.home() / "src/TripoSG"))
from triposg.pipelines.pipeline_triposg import TripoSGPipeline  # noqa: E402

WEIGHTS = str(Path.home() / "src/weights/TripoSG")


def prepare(path: Path, pad: float = 0.1) -> Image.Image:
    """RGBA crop -> square RGB on white, object centred with 10% padding (what scripts/image_process.py does when alpha is given)"""
    im = np.asarray(Image.open(path).convert("RGBA")).astype(np.float32) / 255.0
    a = im[..., 3:]
    ys, xs = np.nonzero(a[..., 0] > 0)
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    rgb = (im[..., :3] * a + 1.0 * (1 - a))[y0:y1, x0:x1]
    h, w = rgb.shape[:2]
    side = int(max(h, w) * (1 + 2 * pad))
    out = np.ones((side, side, 3), np.float32)
    oy, ox = (side - h) // 2, (side - w) // 2
    out[oy:oy + h, ox:ox + w] = rgb
    return Image.fromarray((out * 255).astype(np.uint8))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--objects", required=True)
    ap.add_argument("--crop", type=int, default=0)
    ap.add_argument("--steps", type=int, default=50)
    ap.add_argument("--guidance", type=float, default=7.0)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--no-warmup", action="store_true")
    ap.add_argument("--suffix", default="", help="output names <n><suffix>-raw.glb, gen<suffix>.json")
    a = ap.parse_args()
    data = Path(a.data).expanduser()
    out = data / "obj"
    out.mkdir(exist_ok=True)
    t0 = time.time()
    pipe = TripoSGPipeline.from_pretrained(WEIGHTS).to("cuda", torch.float16)
    torch.cuda.synchronize()
    rec = {"model": "VAST-AI/TripoSG", "dtype": "float16", "steps": a.steps, "guidance": a.guidance, "seed": a.seed, "load_s": round(time.time() - t0, 1),
           "load_gpu_gb": round(torch.cuda.memory_allocated() / 2**30, 2), "objects": {}}
    print("load", rec["load_s"], "s", rec["load_gpu_gb"], "GB", flush=True)
    names = [int(x) for x in a.objects.split(",")]
    oj = json.loads(((out / "objects_plus.json") if (out / "objects_plus.json").exists() else (data / "objects.json")).read_text())
    runs = ([] if a.no_warmup else [(names[0], True)]) + [(n, False) for n in names]   # first pass = warm-up (not reported as the warm time)
    for n, warmup in runs:
        img = prepare(data / oj["objects"][n]["crops"][a.crop]["file"])
        img.save(out / f"{n}{a.suffix}-input.png")
        torch.cuda.reset_peak_memory_stats()
        torch.cuda.synchronize()
        t = time.time()
        with torch.no_grad():
            o = pipe(image=img, generator=torch.Generator(device="cuda").manual_seed(a.seed), num_inference_steps=a.steps, guidance_scale=a.guidance).samples[0]
        torch.cuda.synchronize()
        dt = time.time() - t
        peak = torch.cuda.max_memory_allocated() / 2**30
        if warmup:
            rec["cold_s"] = round(dt, 2)
            print("warm-up", n, round(dt, 2), "s", flush=True)
            continue
        mesh = trimesh.Trimesh(o[0].astype(np.float32), np.ascontiguousarray(o[1]))
        mesh.export(out / f"{n}{a.suffix}-raw.glb")
        rec["objects"][str(n)] = {"seconds": round(dt, 2), "peak_gpu_gb": round(peak, 2), "verts": int(len(mesh.vertices)), "faces": int(len(mesh.faces)),
                                  "watertight": bool(mesh.is_watertight), "extent": [round(float(x), 4) for x in mesh.extents]}
        print(n, rec["objects"][str(n)], flush=True)
    (out / f"gen{a.suffix}.json").write_text(json.dumps(rec, indent=1))


if __name__ == "__main__":
    main()
