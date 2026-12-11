import json, numpy as np
d = json.load(open("/home/hobong/dp2/scan_rec.json")); ev = d["events"]
T = {}
for t, k, v in ev:
    if k == "cmd_sent": T["cmd"] = t
    if k == "status" and v["phase"] == "scanning" and "scan0" not in T: T["scan0"] = t
    if k == "status" and v["step"] and str(v["step"]).startswith("home") : T["home"] = t
    if k == "status" and v["step"] == "look" and "look0" not in T: T["look0"] = t
    if k == "world" and not v["retain"] and v.get("phase") == "ready": T["world_ready"] = t
    if k == "scan_phase_end": T["end"] = t
    if k == "world/weld": T["weld"] = t
end = ev[-1][0]
out = {"times_s": T, "segments": {}}
def seg(a, b, name):
    fr = sum(1 for t, k, v in ev if k == "frame" and a <= t < b)
    mp = [v for t, k, v in ev if k == "map" and a <= t < b]
    lv = [v for t, k, v in ev if k == "live" and a <= t < b and not v["retain"]]
    st = {}
    for v in lv: st[v["status"]] = st.get(v["status"], 0) + 1
    err = [v["err"] for v in lv if v["err"] is not None]
    r = {"secs": round(b - a, 1), "camera_fps": round(fr / (b - a), 2), "map_fps": round(len(mp) / (b - a), 2),
         "latency_ms_med": float(np.median([m["lat"] for m in mp])) if mp else None, "latency_ms_p90": float(np.percentile([m["lat"] for m in mp], 90)) if mp else None,
         "live_fps": round(len(lv) / (b - a), 2), "live_status": st, "align_err_mm": round(float(np.median(err)), 2) if err else None,
         "judged_pct": round(100 * float(np.mean([bool(v["judged"]) for v in lv])), 0) if lv else None,
         "objects_med": float(np.median([m["objects"] for m in mp])) if mp else None,
         "added_cm2_med": round(float(np.median([sum(a_ for k_, a_ in v["changes"] if k_ == "added") for v in lv])) / 100, 1) if lv else None,
         "removed_cm2_med": round(float(np.median([sum(a_ for k_, a_ in v["changes"] if k_ == "removed") for v in lv])) / 100, 1) if lv else None}
    out["segments"][name] = r
    print(name, json.dumps(r, ensure_ascii=False))
seg(0, T["cmd"], "before")
seg(T["scan0"], T["home"], "scanning")
seg(T["home"], T["world_ready"], "map_build")
seg(T["look0"], T["end"], "look_move")
seg(T["end"], end, "after_look")
steps = [(t, v["step"]) for t, k, v in ev if k == "status" and v["phase"] == "scanning" and v["step"] and "servo board" in str(v["step"])]
out["servo_board_wait_s"] = [steps[0][0], steps[-1][0]] if steps else None
print("times", T, "servo board wait", out["servo_board_wait_s"])
json.dump(out, open("/home/hobong/dp2/scan_sum.json", "w"), ensure_ascii=False, indent=1)
