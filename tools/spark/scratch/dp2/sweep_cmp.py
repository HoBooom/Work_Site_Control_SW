import json, sys, numpy as np
from pathlib import Path
d = Path(sys.argv[1]); ref_log = Path(sys.argv[2]) if len(sys.argv) > 2 else None
def read(log):
    out = {}
    for ln in Path(log).read_text().splitlines():
        if ln.startswith("{"):
            try: j = json.loads(ln)
            except Exception: continue
            for k in ("summary", "look", "weld"):
                if k in j: out[k] = j[k]
    return out
rows = {}
names = [n for n in ("stop", "sweep", "sweep-recal", "sweep-nofix") if (d / f"{n}.log").exists()]
for n in names:
    r = read(d / f"{n}.log")
    if "summary" not in r or not (d / f"{n}.json").exists():
        continue
    rep = r["summary"]["report"]; vr = rep.get("view_refine", {}); look = r.get("look", {}); weld = r.get("weld", {})
    body = json.loads((d / f"{n}.json").read_text())
    tgt = None
    if body:
        t = [o for o in body.get("objects", []) if o.get("kind") == "target"]
        tgt = t[0] if t else None
    rows[n] = {"time_offset": rep.get("time_offset"), "recalibrated": bool(rep.get("recalibrated")), "matches": rep.get("matches"), "pairs": rep.get("pairs"), "epi_px": rep.get("sampson_px"), "epi_px_refined": vr.get("sampson_px_after"),
               "table_after_mm": vr.get("table_after_mm"), "table_matches": vr.get("table_matches"), "laser": vr.get("laser"),
               "objects": r["summary"].get("objects"), "labelled": r["summary"].get("labelled"), "target": r["summary"].get("target"), "heights": r["summary"].get("heights"),
               "look": look.get("status"), "look_target_mm": look.get("target_mm"), "look_joints": look.get("joints_deg"),
               "weld": weld.get("weld", weld).get("status") if weld else None, "pin": (weld.get("weld", weld).get("pin") if weld else None),
               "snap": (rep.get("fill") or {}).get("snapped_to_table"), "tri_points": rep.get("tri_points"),
               "target_h": tgt.get("height_mm") if tgt else None,
               "target_box": None if not tgt else (0.5 * (np.array(tgt["footprint_mm"]).min(0) + np.array(tgt["footprint_mm"]).max(0))[:2]).round(1).tolist(),
               "target_size": None if not tgt else (np.array(tgt["footprint_mm"]).max(0) - np.array(tgt["footprint_mm"]).min(0))[:2].round(0).tolist()}
    pin = rows[n]["pin"]
    rows[n]["seam_xyz"] = None if not pin else [(np.array(pin["c0_mm"]) + np.array(pin["axis"]) * s_).round(1).tolist() for s_ in pin["seams_s_mm"]]
    rows[n]["plan_seam"] = (weld.get("weld", weld) or {}).get("seam") if weld else None
ref = rows["stop"]
for n, r in rows.items():
    db = dj = ds = None
    if r["target_box"] and ref["target_box"]:
        db = round(float(np.linalg.norm(np.array(r["target_box"]) - np.array(ref["target_box"]))), 1)
    if r["look_joints"] and ref["look_joints"]:
        dj = round(max(abs(r["look_joints"][k] - ref["look_joints"][k]) for k in ref["look_joints"]), 2)
    if r["seam_xyz"] and ref["seam_xyz"]:
        ds = [round(float(np.linalg.norm(np.array(a) - np.array(b))), 1) for a, b in zip(r["seam_xyz"], ref["seam_xyz"])]
    r.update(d_target_box_mm=db, d_look_deg=dj, d_seam_mm=ds)
    print(n, json.dumps({k: r[k] for k in ("time_offset", "recalibrated", "pairs", "matches", "epi_px", "epi_px_refined", "table_after_mm", "objects", "target", "target_h", "target_size", "look", "weld", "plan_seam", "d_target_box_mm", "d_look_deg", "d_seam_mm", "seam_xyz")}, ensure_ascii=False))
json.dump(rows, open(d / "compare.json", "w"), ensure_ascii=False, indent=1)
