"""After eval_fixer.py: choose the Difix orientation rule by the mean over all held views (one global rule, not per view),
copy the chosen outputs to the plain names (held/NNN-{H,B2}-difix.png, chase/{src}-{n}-difix.png) and pick the three figure views.

  ~/env_fixer/bin/python finalize.py
"""
import json
import shutil
from pathlib import Path

import numpy as np

OUT = Path.home() / "welding-hitl/data/chase/s6/fixer"
res = json.loads((OUT / "results.json").read_text())
S = res["summary"]
mean2 = lambda v: float(np.mean([S[f"{src}_{v}"]["psnr"] for src in ("H", "B2") if f"{src}_{v}" in S]))
cands = [v for v in ("difix-asis", "difix-upright") if f"H_{v}" in S]
orient = {v: round(mean2(v), 3) for v in cands}
best = max(cands, key=mean2)
res["orientation_rule"] = {"mean_psnr_H_and_B2": orient, "chosen": best,
                           "note": "every view of this scan has flip=true, so 'upright' = input and reference both turned 180 deg, result turned back"}
res["chosen"] = {"difix": best, "fixer": "fixer" if "H_fixer" in S else None}
res["chosen_chase"] = "difix-upright"            # chase renders are upright, the reference photo is stored upside down: turn the reference
for p in list((OUT / "held").glob(f"*-{best}.png")):
    shutil.copyfile(p, p.with_name(p.name.replace(f"-{best}.png", "-difix.png")))
for p in list((OUT / "chase").glob("*-difix-upright.png")):
    shutil.copyfile(p, p.with_name(p.name.replace("-difix-upright.png", "-difix.png")))
d = sorted((r[f"H_{best}"]["psnr"] - r["H_before"]["psnr"], k) for k, r in res["held"].items() if f"H_{best}" in r)
res["figure_views"] = [d[-1][1], d[len(d) // 2][1], d[0][1]]          # most improved, median, most damaged (by H PSNR change)
res["figure_views_note"] = "chosen by the change in H PSNR with Difix: largest gain, median, largest loss"
(OUT / "results.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
print(json.dumps({k: res[k] for k in ("orientation_rule", "chosen", "figure_views")}, ensure_ascii=False))
