"""실시간 서비스가 내는 map · world/live를 N초 받아 요약한다(읽기만)."""
import json, sys, time
import numpy as np
import paho.mqtt.client as mqtt
tag, secs = sys.argv[1], float(sys.argv[2])
base = "innoworks/ship-block/spider-1/"
maps, lives, st, frames = [], [], [None], [0]
def on_msg(c, u, m):
    t = m.topic[len(base):]
    if t == "arm/frame": frames[0] += 1; open(f"/home/hobong/dp2/live_{tag}.jpg", "wb").write(m.payload); return
    try: b = json.loads(m.payload)
    except ValueError: return
    if m.retain: return
    if t == "map": maps.append((time.time(), b))
    elif t == "world/live": lives.append((time.time(), b))
    elif t == "arm/status": st[0] = b
c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
c.on_connect = lambda cl, *_: [cl.subscribe(base + x) for x in ("map", "world/live", "arm/status", "arm/frame")]
c.on_message = on_msg
c.connect(__import__("os").environ.get("MIC_HOST", "localhost"), 1883, 30); c.loop_start(); time.sleep(secs); c.loop_stop()
now_ms = lambda t: t * 1000
lat = [now_ms(t) - b["ts"] for t, b in maps if "ts" in b]
out = {"tag": tag, "secs": secs, "camera_fps": round(frames[0] / secs, 1), "map_fps": round(len(maps) / secs, 2), "live_fps": round(len(lives) / secs, 2),
       "latency_ms_med": round(float(np.median(lat))) if lat else None, "latency_ms_p90": round(float(np.percentile(lat, 90))) if lat else None,
       "arm": {k: (st[0] or {}).get(k) for k in ("phase", "joints_deg")}}
if maps:
    b = maps[-1][1]
    out["map_last"] = {k: b.get(k) for k in ("phase", "scale_source", "laser_spot_mm", "tracking", "age_s") if k in b}
    out["map_keys"] = sorted(b.keys())
    out["objects"] = [len(b.get("objects") or []) for _, b in maps][-5:]
    out["points"] = [len((b.get("points") or {}).get("xyz", "")) if isinstance(b.get("points"), dict) else None for _, b in maps][-1]
if lives:
    S = [b.get("stats") or {} for _, b in lives]
    stt = [b.get("status") for _, b in lives]
    err = [s["align_err_mm"] for s in S if s.get("align_err_mm") is not None]
    ch = [b.get("changes") or [] for _, b in lives]
    out["rewatch"] = {"n": len(lives), "status": {k: stt.count(k) for k in set(stt)}, "judged_pct": round(100 * np.mean([bool(s.get("judged")) for s in S]), 1),
                      "align_err_mm_med": round(float(np.median(err)), 2) if err else None, "align_err_mm_p90": round(float(np.percentile(err, 90)), 2) if err else None,
                      "ms_med": round(float(np.median([s["ms"] for s in S if s.get("ms") is not None])), 1),
                      "scale_med": round(float(np.median([s["align_scale"] for s in S if s.get("align_scale")])), 1),
                      "scale_cv_pct": round(100 * float(np.std([s["align_scale"] for s in S if s.get("align_scale")]) / np.mean([s["align_scale"] for s in S if s.get("align_scale")])), 2),
                      "changes_n_med": float(np.median([len(x) for x in ch])),
                      "added_area_mm2_med": float(np.median([sum(c["area_mm2"] for c in x if c["kind"] == "added") for x in ch])),
                      "removed_area_mm2_med": float(np.median([sum(c["area_mm2"] for c in x if c["kind"] == "removed") for x in ch])),
                      "seen_med": float(np.median([(b.get("view") or {}).get("seen", 0) for _, b in lives])),
                      "stats_keys": sorted(S[-1].keys())}
    json.dump(lives[-1][1], open(f"/home/hobong/dp2/live_{tag}_last.json", "w"))
json.dump(out, open(f"/home/hobong/dp2/live_{tag}.json", "w"), ensure_ascii=False, indent=1)
print(json.dumps(out, ensure_ascii=False))
