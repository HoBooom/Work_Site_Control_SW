"""ReSplat (cvg/resplat, 16 views 540x960 model) on one look-around export -> Gaussians in the bench frame.

  ~/env_ff/bin/python ~/src/ff/resplat_infer.py --data ~/welding-hitl/data/chase/s6 --out ~/welding-hitl/data/chase/s6/ff/resplat-ring.npz

Held-out views (cams.json conditions[cond]) are never loaded. Model selection (scene scale / near / far) uses only training views.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import torch
from PIL import Image

RS = Path.home() / "src/resplat"
sys.path.insert(0, str(RS))
sys.path.insert(0, str(RS / "scripts"))
os.chdir(RS)
import matplotlib  # noqa: E402
import matplotlib.cm  # noqa: E402
if not hasattr(matplotlib.cm, "get_cmap"):   # removed in new matplotlib; the repo's vis code imports it
    matplotlib.cm.get_cmap = matplotlib.colormaps.get_cmap
import infer_colmap as IC  # noqa: E402

CKPT = str(Path.home() / "src/weights/resplat/resplat-base-dl3dv-540x960-view16-a72dc6d0.pth")
OVERRIDES = ["model.encoder.gaussian_adapter.gaussian_scale_max=3.", "model.encoder.depth_pred_half_res=true"]
HW = (576, 960)  # infer_colmap.compute_target_shape(600, 960, 960): multiple of 64


def pick(views, held, n):
    train = [v for v in views if v["i"] not in held]
    rings = sorted({v["ring"] for v in train})
    per, extra = divmod(n, len(rings))
    out = []
    for r_i, r in enumerate(rings):
        vs = sorted([v for v in train if v["ring"] == r], key=lambda v: v["pan_deg"])
        k = per + (1 if r_i < extra else 0)
        idx = np.unique(np.round(np.linspace(0, len(vs) - 1, k)).astype(int))
        out += [vs[j] for j in idx]
    return out, train


def load_img(data, i):
    im = Image.open(data / "images" / f"{i:03d}.jpg").convert("RGB").resize((HW[1], HW[0]), Image.LANCZOS)
    return torch.from_numpy(np.asarray(im)).permute(2, 0, 1).float() / 255.0


def batch_of(data, ctx, tgt, Kn, s, near, far, dev):
    def pose(vs):
        T = torch.tensor(np.array([v["cam_to_world"] for v in vs]), dtype=torch.float32)
        T[:, :3, 3] *= s
        return T
    ci = torch.stack([load_img(data, v["i"]) for v in ctx])
    ti = torch.stack([load_img(data, v["i"]) for v in tgt])
    K1 = torch.tensor(Kn, dtype=torch.float32)
    b = IC.build_batch(ci, ti, pose(ctx), pose(tgt), K1[None].repeat(len(ctx), 1, 1), K1[None].repeat(len(tgt), 1, 1), near, far, "s6", dev)
    return b


@torch.no_grad()
def infer(encoder, decoder, batch, num_refine):
    torch.cuda.synchronize()
    t0 = time.time()
    out = encoder(batch["context"], global_step=0, deterministic=False, visualization_dump=None)
    g = out["gaussians"] if isinstance(out, dict) else out
    cond = out.get("condition_features") if isinstance(out, dict) else None
    torch.cuda.synchronize()
    t1 = time.time()
    g0 = g
    if num_refine > 0 and cond is not None:
        # target=None: the refinement only renders the context (input) views
        g = encoder.forward_update(batch["context"], None, cond, g, decoder, None)["gaussian"][-1]
    torch.cuda.synchronize()
    t2 = time.time()
    return g, g0, {"encoder_s": round(t1 - t0, 3), "refine_s": round(t2 - t1, 3), "total_s": round(t2 - t0, 3)}


@torch.no_grad()
def render(decoder, g, views):
    cols, deps = [], []
    V = views["extrinsics"].shape[1]
    for i in range(0, V, 8):
        o = decoder.forward(g, views["extrinsics"][:, i:i + 8], views["intrinsics"][:, i:i + 8], views["near"][:, i:i + 8], views["far"][:, i:i + 8], HW, depth_mode=None)
        cols.append(o.color[0])
        deps.append(o.depth[0])
    return torch.cat(cols), torch.cat(deps)


def psnr(a, b):
    return float(-10 * torch.log10(((a.clamp(0, 1) - b) ** 2).mean(dim=(1, 2, 3))).mean())


def to_bench(g, c2w_mid, s):
    """model frame (aligned to the middle context view, lengths x s) -> bench metres. Returns our arrays."""
    R = np.asarray(c2w_mid, np.float64)[:3, :3]
    t = np.asarray(c2w_mid, np.float64)[:3, 3]
    means = g.means[0].double().cpu().numpy() / s @ R.T + t
    from scipy.spatial.transform import Rotation as Rot
    # The renderer draws from world-space covariances (g.scales / g.rotations are camera-local and in another quaternion order),
    # so split the covariance itself: cov = V diag(l) V^T -> scales = sqrt(l), rotation = V.
    cov = R @ g.covariances[0].double().cpu().numpy() @ R.T / (s * s)
    lam, V = np.linalg.eigh(cov)                       # on the CPU: batched eigh on the GPU asks for a 280 GB workspace
    V = V * np.where(np.linalg.det(V) < 0, -1.0, 1.0)[:, None, None]
    scales = np.sqrt(np.maximum(lam, 1e-14))
    qb = Rot.from_matrix(V).as_quat()[:, [3, 0, 1, 2]]   # scipy xyzw -> wxyz
    op = g.opacities[0].double().cpu().numpy()
    col = np.clip(0.5 + 0.28209479177387814 * g.harmonics[0, :, :, 0].double().cpu().numpy(), 0, 1)
    return {"means": means.astype(np.float32), "scales": scales.astype(np.float32), "quats": qb.astype(np.float32),
            "opacities": op.astype(np.float32), "colors": col.astype(np.float32)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--cond", default="ring")
    ap.add_argument("--out", required=True)
    ap.add_argument("--views", type=int, default=16)
    ap.add_argument("--num-refine", type=int, default=2)
    ap.add_argument("--configs", default="1:0.01:200,3:0.01:200,10:0.01:200,30:0.01:200,10:0.2:20,30:0.5:30", help="scale:near:far (model units = metres x scale)")
    ap.add_argument("--stats")
    a = ap.parse_args()
    data = Path(a.data).expanduser()
    cams = json.loads((data / "cams.json").read_text())
    W, H = cams["size"]
    K = np.array(cams["K"], float)
    Kn = K.copy()
    Kn[0] /= W
    Kn[1] /= H
    held = set(cams["conditions"][a.cond])
    ctx, train = pick(cams["views"], held, a.views)
    ctx_i = {v["i"] for v in ctx}
    other = [v for v in train if v["i"] not in ctx_i]
    assert not (ctx_i & held) and not ({v["i"] for v in other} & held)
    print("context", [(v["i"], v["ring"], round(v["pan_deg"])) for v in ctx], "other train", len(other), "held", len(held), flush=True)
    dev = "cuda:0"
    t0 = time.time()
    encoder, decoder, shim = IC.build_model("dl3dv", CKPT, a.num_refine, HW, OVERRIDES, dev, no_strict_load=True)
    torch.cuda.synchronize()
    load_s = time.time() - t0
    print("model load s", round(load_s, 1), flush=True)
    # our metric depth at the context views (for the geometry check)
    D = []
    for v in ctx:
        d = np.load(data / "depth" / f"{v['i']:03d}.npy")
        D.append(torch.from_numpy(d)[None, None])
    D = torch.nn.functional.interpolate(torch.cat(D), size=HW, mode="nearest")[:, 0].to(dev)
    stats = {"context": sorted(ctx_i), "load_s": round(load_s, 1), "image_hw": HW, "num_refine": a.num_refine, "overrides": OVERRIDES, "configs": []}
    best = None
    for n_run, cfg in enumerate(a.configs.split(",")):
        s, near, far = (float(x) for x in cfg.split(":"))
        batch = shim(batch_of(data, ctx, other, Kn, s, near, far, dev))
        torch.cuda.reset_peak_memory_stats()
        g, g0, tm = infer(encoder, decoder, batch, a.num_refine)
        if n_run == 0:   # first call is cold: run again for a warm time
            cold = tm
            g, g0, tm = infer(encoder, decoder, batch, a.num_refine)
            stats["cold"] = cold
        rec = {"scale": s, "near": near, "far": far, **tm, "peak_gb": round(torch.cuda.max_memory_allocated() / 2**30, 2), "count": int(g.means.shape[1])}
        for name, gg in (("refined", g), ("init", g0)):
            col, _ = render(decoder, gg, batch["target"])
            rec[f"other_train_psnr_{name}"] = round(psnr(col, batch["target"]["image"][0]), 2)
            colc, depc = render(decoder, gg, batch["context"])
            rec[f"context_psnr_{name}"] = round(psnr(colc, batch["context"]["image"][0]), 2)
            m = (D > 0) & (depc > 0)
            err = (depc[m] / s - D[m]).abs() * 1000
            rec[f"context_depth_err_mm_{name}"] = round(float(err.median()), 2)
            rec[f"context_depth_ratio_{name}"] = round(float((depc[m] / s / D[m]).median()), 4)
        print(rec, flush=True)
        stats["configs"].append(rec)
        if best is None or rec["other_train_psnr_refined"] > best[0]["other_train_psnr_refined"]:
            best = (rec, g, g0, s)
        del g, g0
        torch.cuda.empty_cache()
    rec, g, g0, s = best
    gb, gb0 = to_bench(g, ctx[len(ctx) // 2]["cam_to_world"], s), to_bench(g0, ctx[len(ctx) // 2]["cam_to_world"], s)
    stats["chosen"] = rec
    # geometry against our map points
    from scipy.spatial import cKDTree
    mp = np.load(data / "map_points.npz")["P"]
    op = gb["opacities"]
    solid = op > 0.5
    d_g2m = cKDTree(mp).query(gb["means"][solid])[0] * 1000
    d_m2g = cKDTree(gb["means"][solid]).query(mp)[0] * 1000
    stats["geometry"] = {"solid_count": int(solid.sum()), "gauss_to_map_mm_median": round(float(np.median(d_g2m)), 2), "gauss_to_map_mm_p90": round(float(np.percentile(d_g2m, 90)), 2),
                         "map_to_gauss_mm_median": round(float(np.median(d_m2g)), 2), "map_to_gauss_mm_p90": round(float(np.percentile(d_m2g, 90)), 2),
                         "scale_mm_median": round(float(np.median(gb["scales"])) * 1000, 3), "opacity_median": round(float(np.median(op)), 3)}
    print("geometry", stats["geometry"], flush=True)
    out = Path(a.out).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez(out, **gb)
    np.savez(out.with_name(out.stem + "-init.npz"), **gb0)
    # check of the conversion: draw the saved arrays with plain gsplat at one context view (bench frame, full size)
    from gsplat import rasterization
    v = ctx[0]
    t = {k: torch.from_numpy(x).to(dev) for k, x in gb.items()}
    for mode in ("antialiased", "classic"):
        o, al, _ = rasterization(t["means"], t["quats"], t["scales"], t["opacities"], t["colors"], torch.tensor(v["world_to_cam"], dtype=torch.float32, device=dev)[None],
                                 torch.tensor(K, dtype=torch.float32, device=dev)[None], W, H, near_plane=0.005, far_plane=5.0, rasterize_mode=mode, eps2d=0.1 if mode == "antialiased" else 0.3)
        real = torch.from_numpy(np.asarray(Image.open(data / "images" / f"{v['i']:03d}.jpg").convert("RGB"))).float().to(dev) / 255
        stats[f"converted_context_psnr_{mode}"] = round(float(-10 * torch.log10(((o[0].clamp(0, 1) - real) ** 2).mean())), 2)
        Image.fromarray((o[0].clamp(0, 1) * 255).byte().cpu().numpy()).save(out.with_name(out.stem + f"-check-{mode}.jpg"))
    print("converted check", {k: v for k, v in stats.items() if k.startswith("converted")}, flush=True)
    Path(a.stats or out.with_suffix(".stats.json")).write_text(json.dumps(stats, indent=1))
    print("saved", out, len(gb["means"]))


if __name__ == "__main__":
    main()
