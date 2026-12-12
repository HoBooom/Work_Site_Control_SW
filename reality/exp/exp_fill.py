"""실험(ADR 0020): 채우기 바탕 식 비교. 시점마다 화면 한가운데 320×220px의 삼각측량 깊이를 가리고 한 장 깊이(MoGe-2)를
나머지에 맞춘 뒤, 가린 곳에서 얼마나 틀리나. Spark에서(대응점 matches.npz가 있는 둘러보기 폴더):

  ~/env_depth/bin/python reality/exp/exp_fill.py data/scans/<scan_id>     # → <scan_id>/exp_fill.json, MoGe 깊이는 moge_depth.npz에 남긴다

2026-12-08 실물 57장: local 12.4mm · scale 12.7mm · affine 13.1mm · plane 11.9mm(중앙값) → 식을 바꿔도 12mm 안팎
"""
import sys, json, numpy as np
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import recon as RC, recon_map as RM
scan = Path(sys.argv[1])
frames = RC.load_frames(scan); M = RC.load_matches(scan / "matches.npz", frames); rig = RC.real_rig()
sd = RM.sparse_depths(rig, frames, M)
cache = scan / "moge_depth.npz"
if cache.exists():
    Ds = dict(np.load(cache))
else:
    mono = RM.MoGe2()
    Ds = {str(i): mono(dict(f, flip=abs(rig.roll_deg % 360 - 180) < 45)).astype(np.float32) for i, f in enumerate(frames)}  # 바로 세워 넣는다
    np.savez_compressed(cache, **Ds)
res = {}
for base in ("local", "scale", "affine", "plane"):
    errs, mm, full = [], [], []
    for i, f in enumerate(frames):
        if i not in sd["sparse"]: continue
        px, z = sd["sparse"][i]; D = Ds[str(i)]
        hid = (np.abs(px[:, 0] - 480) < 160) & (np.abs(px[:, 1] - 300) < 110)
        if hid.sum() < 50 or (~hid).sum() < 200: continue
        al = RM.align_depth(D, px[~hid], z[~hid], base=base)
        if al is None: continue
        Z = al[0]; u = np.round(px[hid]).astype(int).clip(0, [959, 599])
        e = np.abs(Z[u[:, 1], u[:, 0]] - z[hid]); e = e[np.isfinite(e)]
        errs.append(np.median(e / z[hid][: len(e)]) * 100); mm.append(np.median(e)); full.append(al[2]["resid_pct"])
    res[base] = {"views": len(errs), "held_out_pct_median": round(float(np.median(errs)), 2), "held_out_pct_p90": round(float(np.percentile(errs, 90)), 2),
                 "held_out_mm_median": round(float(np.median(mm)), 1), "held_out_mm_p90": round(float(np.percentile(mm, 90)), 1), "fit_pct": round(float(np.median(full)), 2)}
    print(base, res[base], flush=True)
(scan / "exp_fill.json").write_text(json.dumps(res, indent=1))
