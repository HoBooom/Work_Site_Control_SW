"""Picture for the feed-forward start test: one (or two) held far-ring views, real | model zero-shot | ff after training | dense after training.

  cd ~/welding-hitl && PATH=$HOME/env_depth/bin:/usr/local/cuda/bin:$PATH python ~/src/ff/fig_ff.py data/scans/<scan> \
      --init-npz data/chase/s6/ff/resplat-ring.npz --out reality/docs/img/v6/41-ff-held.jpg [--model ReSplat --infer-s 1.2]

Same training calls as reality/exp/chase_ff.py (ff: near 0.005, scene_by depth, densify off, init_g; dense: devfig_chase.DENSE).
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path.home() / "welding-hitl/reality"))
import splat as SP  # noqa: E402
from devfig_chase import DENSE, conditions  # noqa: E402
from devfig_look import build  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scan")
    ap.add_argument("--cond", default="ring")
    ap.add_argument("--init-npz", required=True)
    ap.add_argument("--cap", type=int, default=300_000)
    ap.add_argument("--steps", type=int, default=2000)
    ap.add_argument("--model", default="ReSplat")
    ap.add_argument("--infer-s", type=float, default=0.0)
    ap.add_argument("--rows", type=int, default=2)
    ap.add_argument("--out", required=True)
    ap.add_argument("--stats", required=True)
    ap.add_argument("--extra-cap", type=int, default=0, help="also train from the model's Gaussians cut to this many (control for the count), curve into the stats")
    ap.add_argument("--reuse", action="store_true", help="draw again from the Gaussians saved by the last run")
    a = ap.parse_args()
    wb, _ = build(Path(a.scan))
    look = wb.look
    data = SP.prepare(look["rig"], look["frames"], look["Zs"], look["S"], fill_max_mm=look["fill_max_mm"])
    hold = conditions(look["frames"])[a.cond]
    seen = SP.seen_masks(data, hold)
    P = np.asarray(look["P"], float).copy()
    P[:, 2] += look["S"](P[:, :2])
    C = np.asarray(look["C"])
    z = np.load(a.init_npz)
    g0 = SP.clip_zone({k: np.asarray(z[k], np.float32) for k in ("means", "scales", "quats", "opacities", "colors")})
    if len(g0["means"]) > a.cap:
        keep = np.argsort(-g0["opacities"])[: a.cap]
        g0 = {k: v[keep] for k, v in g0.items()}
    quiet = lambda *x: None  # noqa: E731
    keep_dir = Path(a.stats).parent
    if a.reuse and (keep_dir / "trained-ff.npz").exists():
        g_ff, g_dn = ({k: v for k, v in np.load(keep_dir / f"trained-{n}.npz").items()} for n in ("ff", "dense"))
        old = json.loads(Path(a.stats).read_text())
        rep_ff, rep_dn = {"seconds": old["seconds"]["ff_train"], "count": old["count"]["ff"]}, {"seconds": old["seconds"]["dense_train"], "count": old["count"]["dense"]}
    else:
        g_ff, rep_ff = SP.train(data, P, C, steps=a.steps, hold=hold, init_g=g0, near=0.005, scene_by="depth", densify=False, log=quiet)
        g_dn, rep_dn = SP.train(data, P, C, steps=a.steps, hold=hold, log=quiet, **dict(DENSE))
        np.savez(keep_dir / "trained-ff.npz", **g_ff)
        np.savez(keep_dir / "trained-dense.npz", **g_dn)
    extra = None
    if a.extra_cap:
        keep = np.argsort(-g0["opacities"])[: a.extra_cap]
        gc = {k: v[keep] for k, v in g0.items()}
        zero_c = SP.evaluate(gc, data, hold, near=0.005, seen=seen)
        _, rep_c = SP.train(data, P, C, steps=a.steps, hold=hold, init_g=gc, near=0.005, scene_by="depth", densify=False, log=quiet, eval_at=(250, 500, 1000, 2000), eval_seen=seen)
        extra = {"cap": a.extra_cap, "zero": zero_c, "curve": rep_c["curve"]}
        print("extra", json.dumps(extra), flush=True)
    ev = {n: SP.evaluate(g, data, hold, near=0.005, seen=seen) for n, g in (("zero", g0), ("ff", g_ff), ("dense", g_dn))}
    print("eval", json.dumps(ev), "seconds ff", rep_ff["seconds"], "dense", rep_dn["seconds"], flush=True)
    # held views with enough pixels the training views saw, spread over the pan range
    held_k = [k for k, i in enumerate(data["idx"]) if i in hold and k in seen and ((data["cls"][k] == SP.IN) & seen[k]).sum() > 60_000]
    pick = [held_k[int(round(f * (len(held_k) - 1)))] for f in ((0.5,) if a.rows == 1 else np.linspace(0.2, 0.8, a.rows))]
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(len(pick), 4, figsize=(15.6, 2.95 * len(pick)), dpi=110, squeeze=False)
    names = [("real (far ring, held out)", None),
             (f"{a.model} zero-shot ({len(g0['means']) // 1000}k Gaussians)", g0),
             (f"{a.model} start + {a.steps} steps", g_ff),
             (f"our depth start + {a.steps} steps", g_dn)]
    for r, k in enumerate(pick):
        m = (data["cls"][k] == SP.IN) & seen[k]
        flip = bool(look["frames"][data["idx"][k]].get("flip"))
        up = (lambda x: x[::-1, ::-1]) if flip else (lambda x: x)     # the camera is mounted upside down: show upright
        for c, (title, g) in enumerate(names):
            ax = axes[r, c]
            if g is None:
                ax.imshow(up(data["rgb"][k]))
                ax.set_title(f"{title} · view {data['idx'][k]}", fontsize=9, loc="left")
            else:
                img, _, _ = SP.render(g, data["viewmat"][k], data["K"], data["size"], near=0.005)
                ax.imshow(up(img))
                ax.set_title(f"{title} · {SP.psnr_gain(img, data['rgb'][k], m):.1f} dB", fontsize=9, loc="left")
            ax.axis("off")
    fig.suptitle(f"held-out far ring, PSNR on pixels the training views saw · all 17 views: zero-shot {ev['zero']['seen_psnr']} / {a.model} start {ev['ff']['seen_psnr']} / depth start {ev['dense']['seen_psnr']} dB", fontsize=10, x=0.01, ha="left")
    fig.tight_layout()
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(a.out, pil_kwargs={"quality": 90})
    Path(a.stats).write_text(json.dumps({"eval": ev, "seconds": {"ff_train": rep_ff["seconds"], "dense_train": rep_dn["seconds"], "infer": a.infer_s},
                                                            "count": {"zero": len(g0["means"]), "ff": rep_ff["count"], "dense": rep_dn["count"]}, "views": [int(data["idx"][k]) for k in pick], "extra_cap": extra}, indent=1))
    print("figure", a.out)


if __name__ == "__main__":
    main()
