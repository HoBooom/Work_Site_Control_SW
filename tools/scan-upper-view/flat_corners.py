import json, sys, time
sys.path.insert(0, "reality")
import numpy as np, recon, frame_joints as FJ, frame_joints_live as FL
D = sys.argv[1] if len(sys.argv) > 1 else "data/scans/scan-spider-up-20261212-144040-flat"
J = json.load(open(D + "/frame_joints.json"))
joints = J["joints"] if isinstance(J, dict) else J
views = [json.loads(l) for l in open(D + "/views.jsonl")]
for rings in (["near"], ["mid"], ["near", "mid"]):
    frames = [{"joints_deg": v["joints_deg"]} for v in views if v.get("ring") in rings]
    print(rings, len(frames))
rig = recon.real_rig(D)
frames = [{"joints_deg": v["joints_deg"]} for v in views if v.get("ring") in ("near", "mid")]
corners = FJ.group_corners([j for j in joints if j["n_views"] >= 8], 40)
for c in corners:
    c["look"] = FJ.corner_look(rig, c["xyz_mm"], frames)
    print(c["id"], [round(v) for v in c["xyz_mm"]], {k: c[k] for k in c if k not in ("xyz_mm", "look", "members")}, c["look"])
order = FL.weld_order(corners)
print("order", order)
msg = {"v": 1, "ts": int(time.time() * 1000), "map_id": D.rstrip("/").split("/")[-1], "status": "ok", "joints": joints, "order": [],
       "corners": corners, "corner_order": order, "note": "flat frame, rings near+mid (offline)"}
json.dump(msg, open(D + "/world_joints_flat.json", "w"), ensure_ascii=False)
