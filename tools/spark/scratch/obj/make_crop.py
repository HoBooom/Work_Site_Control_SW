"""Crops for an object the export skipped (it only crops the six tallest): same rule as reality/exp/chase_export.py, from the exported files.

  ~/env_obj/bin/python ~/src/obj/make_crop.py --data ~/welding-hitl/data/chase/s6 --object 6

Writes <data>/obj/crops/<n>/crop_j.png, view_j.jpg and <data>/obj/objects_plus.json (objects.json + these crops). The table warp S is not exported: height = bench z.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from matplotlib.path import Path as MPath
from PIL import Image

ap = argparse.ArgumentParser()
ap.add_argument("--data", required=True)
ap.add_argument("--object", type=int, required=True)
ap.add_argument("--min-height", type=float, default=3.0, help="mm above bench z = 0")
ap.add_argument("--largest", action="store_true", help="keep only the largest connected piece of the mask (drops table slivers)")
ap.add_argument("--name", default="crop")
a = ap.parse_args()
data = Path(a.data).expanduser()
cams = json.loads((data / "cams.json").read_text())
oj = json.loads((data / "objects.json").read_text())
plus = data / "obj" / "objects_plus.json"
if plus.exists():
    oj = json.loads(plus.read_text())
o = oj["objects"][a.object]
K = np.array(cams["K"], float)
W, H = cams["size"]
vs, us = np.mgrid[0:H, 0:W]
poly = MPath(np.asarray(o["footprint_mm"], float))
cand = []
for v in cams["views"]:
    i = v["i"]
    z = np.load(data / "depth" / f"{i:03d}.npy").astype(float)
    Tcw = np.array(v["cam_to_world"], float)
    X = np.stack([(us - K[0, 2]) / K[0, 0] * z, (vs - K[1, 2]) / K[1, 1] * z, z], -1).reshape(-1, 3) @ Tcw[:3, :3].T + Tcw[:3, 3]
    Xm = X * 1000.0
    m = ((z.ravel() > 0) & poly.contains_points(Xm[:, :2]) & (Xm[:, 2] > a.min_height)).reshape(H, W)
    if a.largest and m.any():
        from scipy import ndimage
        m = ndimage.binary_opening(m, iterations=2)
        lab, nl = ndimage.label(m)
        if nl:
            m = lab == (1 + int(np.argmax(ndimage.sum(m, lab, range(1, nl + 1)))))
            m = ndimage.binary_fill_holes(m)
    if m.sum() < 1500:
        continue
    ys, xs = np.nonzero(m)
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    edge = min(x0, y0, W - 1 - x1, H - 1 - y1)
    cand.append((int(m.sum()) * (1.0 if edge > 8 else 0.3), i, m, (int(x0), int(y0), int(x1), int(y1)), bool(v["flip"]), v["ring"]))
cand.sort(key=lambda t: -t[0])
od = data / "obj" / "crops" / str(a.object)
od.mkdir(parents=True, exist_ok=True)
o["crops"] = []
for j, (_, i, m, (x0, y0, x1, y1), flip, ring) in enumerate(cand[:3]):
    rgb = np.asarray(Image.open(data / "images" / f"{i:03d}.jpg").convert("RGB"))
    pad = int(0.15 * max(x1 - x0, y1 - y0)) + 8
    a0, a1, b0, b1 = max(0, x0 - pad), min(W, x1 + pad + 1), max(0, y0 - pad), min(H, y1 + pad + 1)
    rgba = np.dstack([rgb[b0:b1, a0:a1], (m[b0:b1, a0:a1] * 255).astype(np.uint8)])
    view = rgb[b0:b1, a0:a1]
    if flip:
        rgba, view = rgba[::-1, ::-1], view[::-1, ::-1]
    Image.fromarray(rgba).save(od / f"{a.name}_{j}.png")
    Image.fromarray(view).save(od / f"{a.name}_view_{j}.jpg", quality=95)
    o["crops"].append({"file": f"obj/crops/{a.object}/{a.name}_{j}.png", "view": int(i), "box_xyxy": [a0, b0, a1, b1], "flipped": flip, "mask_px": int(m.sum()), "ring": ring})
    print(j, o["crops"][-1])
plus.write_text(json.dumps(oj, ensure_ascii=False, indent=1))
print("views with the object:", len(cand))
