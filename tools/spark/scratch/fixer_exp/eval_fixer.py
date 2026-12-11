"""Score fixer outputs on the held far-ring views (masked PSNR / SSIM / LPIPS, object vs desk regions, pin crops).

  ~/env_fixer/bin/python eval_fixer.py            -> ~/welding-hitl/data/chase/s6/fixer/results.json

Rule (same before and after): gain = median over the mask of real_luma / max(render_luma, 1); render * gain, clip; then score on mask pixels.
"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import torch
from PIL import Image
from skimage.metrics import structural_similarity

HOME = Path.home()
V6 = HOME / "welding-hitl/reality/docs/img/v6"
S6 = HOME / "welding-hitl/data/chase/s6"
OUT = S6 / "fixer"
CROP = 200

try:
    import lpips  # noqa: PLC0415
    LP = lpips.LPIPS(net="alex").cuda().eval()
except Exception as e:  # noqa: BLE001
    LP = None
    print("lpips unavailable:", e)


def load(p):
    return np.asarray(Image.open(p).convert("RGB")).astype(np.float32)


def gain_of(img, real, m):
    return float(np.median(real[m].mean(-1) / np.maximum(img[m].mean(-1), 1.0)))


def psnr(a, b, m):
    if m.sum() < 50:
        return None
    mse = float(((a[m] - b[m]) ** 2).mean())
    return float(10 * np.log10(255.0 ** 2 / max(mse, 1e-9)))


def scores(img, real, m, regions):
    g = gain_of(img, real, m)
    a = np.clip(img * g, 0, 255)
    out = {"gain": round(g, 4), "psnr": round(psnr(a, real, m), 3)}
    _, smap = structural_similarity(a, real, channel_axis=-1, data_range=255.0, full=True, gaussian_weights=True, sigma=1.5, use_sample_covariance=False)
    out["ssim"] = round(float(smap.mean(-1)[m].mean()), 4)
    if LP is not None:
        comp = np.where(m[..., None], a, real)                 # outside the mask both images are the real photo
        ta = torch.from_numpy(comp).permute(2, 0, 1)[None].cuda() / 127.5 - 1
        tb = torch.from_numpy(real).permute(2, 0, 1)[None].cuda() / 127.5 - 1
        with torch.no_grad():
            out["lpips"] = round(float(LP(ta, tb).item()), 4)
    for name, rm in regions.items():
        v = psnr(a, real, rm)
        out[f"psnr_{name}"] = None if v is None else round(v, 3)
    return out


def pin_pixel(cams, view, pin_mm):
    K = np.array(cams["K"])
    T = np.array(view["world_to_cam"])
    X = T[:3, :3] @ (np.array(pin_mm) / 1000.0) + T[:3, 3]
    if X[2] <= 0:
        return None
    u = K @ (X / X[2])
    return float(u[0]), float(u[1])


def crop_box(uv, W, H, s=CROP):
    x0 = int(np.clip(round(uv[0] - s / 2), 0, W - s))
    y0 = int(np.clip(round(uv[1] - s / 2), 0, H - s))
    return x0, y0, x0 + s, y0 + s


def best_box(score, s=CROP):
    """top-left corner of the s x s window with the largest sum of `score`"""
    ii = cv2.boxFilter(score.astype(np.float32), -1, (s, s), normalize=False, anchor=(0, 0), borderType=cv2.BORDER_CONSTANT)
    ii = ii[: score.shape[0] - s + 1, : score.shape[1] - s + 1]
    y, x = np.unravel_index(int(np.argmax(ii)), ii.shape)
    return int(x), int(y), int(x) + s, int(y) + s


def sharp(g):
    return float(cv2.Laplacian(g, cv2.CV_32F).var())


def main():
    cams = json.loads((S6 / "cams.json").read_text())
    views = {v["i"]: v for v in cams["views"]}
    objs = json.loads((S6 / "objects.json").read_text())["objects"]
    pin = None
    for o in objs:
        print("object", o["k"], o.get("label"), o["center_mm"], o["height_mm"], o["seen_views"])
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    pin_k = int(args[0]) if args else None
    for o in objs:
        if (pin_k is not None and o["k"] == pin_k) or (pin_k is None and o.get("label") and any(w in o["label"].lower() for w in ("pin", "brass", "connector", "joint"))):
            pin = o
            break
    pin_mm = [pin["center_mm"][0], pin["center_mm"][1], pin["height_mm"] / 2] if pin else None
    print("pin:", pin and (pin["k"], pin.get("label"), pin_mm))

    held = sorted(int(p.name[:3]) for p in (V6 / "held").glob("*-real.png"))
    variants = sorted({p.name.split("-", 2)[2][:-4] for p in (OUT / "held").glob("*-H-*.png")})
    print("held", held, "variants", variants)
    res = {"held": {}, "pin_object": pin and {"k": pin["k"], "label": pin.get("label"), "center_mm": pin_mm}, "variants": variants}
    (OUT / "crops").mkdir(exist_ok=True)
    for i in held:
        real = load(V6 / "held" / f"{i:03d}-real.png")
        m = np.asarray(Image.open(V6 / "held" / f"{i:03d}-mask.png").convert("L")) > 127
        Hh, Ww = m.shape
        regions = {}
        dp = S6 / "depth" / f"{i:03d}.npy"
        if dp.exists():
            z = np.load(dp).astype(np.float64)
            K = np.array(cams["K"])
            Tcw = np.array(views[i]["cam_to_world"])
            vs, us = np.mgrid[0:Hh, 0:Ww]
            Xc = np.stack([(us - K[0, 2]) / K[0, 0] * z, (vs - K[1, 2]) / K[1, 1] * z, z], -1)
            hgt = (Xc @ Tcw[:3, :3].T + Tcw[:3, 3])[..., 2] * 1000.0
            known = z > 0
            regions["object"] = m & known & (hgt > 8.0)          # non-desk: more than 8 mm above the desk plane
            regions["desk"] = m & known & (hgt <= 8.0)
        row = {"flip": views[i]["flip"], "ring": views[i]["ring"], "pan_deg": views[i]["pan_deg"], "mask_px": int(m.sum()),
               "object_px": int(regions["object"].sum()) if regions else None, "desk_px": int(regions["desk"].sum()) if regions else None}
        # the pin is outside every far-ring frame, so the held crop is the most detailed 200x200 window that has ground truth:
        # the window with the most non-desk (object) pixels inside the mask, or, with no object, the most image gradient inside the mask
        gray = cv2.cvtColor(real.astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32)
        if regions and regions["object"].sum() >= 2000:
            box, row["crop_kind"] = best_box(regions["object"]), "object"
        else:
            gm = np.hypot(cv2.Sobel(gray, cv2.CV_32F, 1, 0), cv2.Sobel(gray, cv2.CV_32F, 0, 1))
            box, row["crop_kind"] = best_box(gm * m), "detail"
        row["pin_box"] = list(box)
        pm = np.zeros_like(m)
        pm[box[1]:box[3], box[0]:box[2]] = True
        regions["pincrop"] = m & pm
        row["crop_mask_px"] = int(regions["pincrop"].sum())
        Image.fromarray(real[box[1]:box[3], box[0]:box[2]].astype(np.uint8)).save(OUT / "crops" / f"{i:03d}-real.png")
        for src in ("H", "B2"):
            before = load(V6 / "held" / f"{i:03d}-{src}.png")
            row[f"{src}_before"] = scores(before, real, m, regions)
            if box:
                Image.fromarray(before[box[1]:box[3], box[0]:box[2]].astype(np.uint8)).save(OUT / "crops" / f"{i:03d}-{src}-before.png")
                gb = cv2.cvtColor(before[box[1]:box[3], box[0]:box[2]].astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32)
                gr = cv2.cvtColor(real[box[1]:box[3], box[0]:box[2]].astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32)
                row[f"{src}_before"]["crop_sharp"] = round(sharp(gb), 1)
                row["crop_sharp_real"] = round(sharp(gr), 1)
            for v in variants:
                p = OUT / "held" / f"{i:03d}-{src}-{v}.png"
                if not p.exists():
                    continue
                after = load(p)
                r = scores(after, real, m, regions)
                if box:
                    ga = cv2.cvtColor(after[box[1]:box[3], box[0]:box[2]].astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32)
                    (dx, dy), resp = cv2.phaseCorrelate(gb, ga, cv2.createHanningWindow((CROP, CROP), cv2.CV_32F))
                    r["crop_shift_px"] = [round(dx, 2), round(dy, 2)]
                    r["crop_sharp"] = round(sharp(ga), 1)
                    Image.fromarray(after[box[1]:box[3], box[0]:box[2]].astype(np.uint8)).save(OUT / "crops" / f"{i:03d}-{src}-{v}.png")
                row[f"{src}_{v}"] = r
        res["held"][f"{i:03d}"] = row
        print(i, {k: (v["psnr"], v["ssim"]) for k, v in row.items() if isinstance(v, dict) and "psnr" in v}, flush=True)

    # ---- pin checks. (1) identity: clean real near-view photos through the fixer. (2) chase renders: before / after crops around the pin (no ground truth)
    def crop_stats(a, b, box):
        ga = cv2.cvtColor(a[box[1]:box[3], box[0]:box[2]].astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32)
        gb = cv2.cvtColor(b[box[1]:box[3], box[0]:box[2]].astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32)
        (dx, dy), _ = cv2.phaseCorrelate(ga, gb, cv2.createHanningWindow((CROP, CROP), cv2.CV_32F))
        return {"shift_px": [round(dx, 2), round(dy, 2)], "sharp_in": round(sharp(ga), 1), "sharp_out": round(sharp(gb), 1)}

    res["identity"] = {}
    for p in sorted((OUT / "identity").glob("*.png")) if (OUT / "identity").exists() else []:
        i, var = int(p.name[:3]), p.name[4:-4]
        real = load(S6 / "images" / f"{i:03d}.jpg")
        out = load(p)
        Hh, Ww = real.shape[:2]
        allm = np.ones((Hh, Ww), bool)
        uv = pin_pixel(cams, views[i], pin_mm)
        box = crop_box(uv, Ww, Hh)
        pm = np.zeros((Hh, Ww), bool)
        pm[box[1]:box[3], box[0]:box[2]] = True
        g = gain_of(out, real, allm)
        a = np.clip(out * g, 0, 255)
        r = {"gain": round(g, 4), "psnr_full": round(psnr(a, real, allm), 3), "psnr_pincrop": round(psnr(a, real, pm), 3), "pin_box": list(box), **crop_stats(real, out, box)}
        Image.fromarray(real[box[1]:box[3], box[0]:box[2]].astype(np.uint8)).save(OUT / "crops" / f"identity-{i:03d}-real.png")
        Image.fromarray(out[box[1]:box[3], box[0]:box[2]].astype(np.uint8)).save(OUT / "crops" / f"identity-{i:03d}-{var}.png")
        res["identity"].setdefault(f"{i:03d}", {})[var] = r
        print("identity", i, var, r, flush=True)
    res["chase_pin"] = {}
    Kc = np.array(cams["chase_K"])
    for n, (name, vm) in enumerate(cams["chase"].items()):
        T = np.array(vm)
        X = T[:3, :3] @ (np.array(pin_mm) / 1000.0) + T[:3, 3]
        u = Kc @ (X / X[2])
        box = crop_box((float(u[0]), float(u[1])), 960, 600)
        for src in ("H", "B2"):
            bp = V6 / "chase" / f"{src}-{n}.png"
            if not bp.exists():
                continue
            before = load(bp)
            Image.fromarray(before[box[1]:box[3], box[0]:box[2]].astype(np.uint8)).save(OUT / "crops" / f"chase-{src}-{n}-before.png")
            for p in sorted((OUT / "chase").glob(f"{src}-{n}-*.png")):
                var = p.name[len(f"{src}-{n}-"):-4]
                after = load(p)
                Image.fromarray(after[box[1]:box[3], box[0]:box[2]].astype(np.uint8)).save(OUT / "crops" / f"chase-{src}-{n}-{var}.png")
                res["chase_pin"].setdefault(f"{src}-{n}", {"pin_box": list(box), "pin_dist_mm": round(float(X[2]) * 1000)})[var] = crop_stats(before, after, box)

    # means and win / loss counts per variant
    summ = {}
    keys = ["psnr", "ssim", "lpips", "psnr_object", "psnr_desk", "psnr_pincrop"]
    for src in ("H", "B2"):
        for v in ["before"] + variants:
            rows = [(k, r[f"{src}_{v}"], r[f"{src}_before"]) for k, r in res["held"].items() if f"{src}_{v}" in r]
            if not rows:
                continue
            s = {"views": len(rows)}
            for key in keys:
                vals = [(a.get(key), b.get(key)) for _, a, b in rows if a.get(key) is not None and b.get(key) is not None]
                if not vals:
                    continue
                s[key] = round(float(np.mean([x[0] for x in vals])), 4)
                s[key + "_before_same_views"] = round(float(np.mean([x[1] for x in vals])), 4)
                better = (lambda x: x[0] < x[1]) if key == "lpips" else (lambda x: x[0] > x[1])
                s[key + "_improved"] = int(sum(better(x) for x in vals))
                s[key + "_worse"] = int(sum((not better(x)) and x[0] != x[1] for x in vals))
                s[key + "_n"] = len(vals)
            summ[f"{src}_{v}"] = s
    res["summary"] = summ
    for f in sorted(OUT.glob("run-*.json")):
        res[f.stem] = json.loads(f.read_text())
    (OUT / "results.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    for k, s in summ.items():
        print(k, json.dumps(s))


if __name__ == "__main__":
    main()
