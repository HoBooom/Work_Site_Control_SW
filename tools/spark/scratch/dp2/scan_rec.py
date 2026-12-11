"""둘러보기를 요청하고(cmd/scan) 끝날 때까지 arm/status · map · world/live · world · world/look을 기록한다."""
import json, time, uuid
import paho.mqtt.client as mqtt
base = "innoworks/ship-block/spider-1/"
ev, st = [], {"phase": None, "world0": None, "world": None, "look": None, "t_scan_end": None, "seen_scanning": False}
t0 = time.time()
def on_msg(c, u, m):
    t = m.topic[len(base):]; now = round(time.time() - t0, 2)
    if t == "arm/frame": ev.append((now, "frame", None)); return
    try: b = json.loads(m.payload)
    except ValueError: return
    if t == "arm/status":
        ph = b.get("phase")
        if ph != st["phase"] or b.get("step") != st.get("step"):
            ev.append((now, "status", {"phase": ph, "step": b.get("step"), "message": b.get("message")}))
        if ph == "scanning": st["seen_scanning"] = True
        if st["seen_scanning"] and st["phase"] == "scanning" and ph != "scanning": ev.append((now, "scan_phase_end", ph))
        st["phase"], st["step"] = ph, b.get("step")
    elif t == "map":
        ev.append((now, "map", {"lat": round(time.time() * 1000 - b.get("ts", 0)), "objects": len(b.get("objects") or []), "phase": b.get("phase")}))
    elif t == "world/live":
        s = b.get("stats") or {}
        ev.append((now, "live", {"status": b.get("status"), "pose": b.get("pose_source"), "err": s.get("align_err_mm"), "judged": s.get("judged"),
                                 "seen": (b.get("view") or {}).get("seen"), "changes": [(x["kind"], x["area_mm2"]) for x in b.get("changes") or []], "retain": bool(m.retain)}))
    elif t == "world":
        mid = b.get("map_id")
        if m.retain and st["world0"] is None: st["world0"] = mid
        ev.append((now, "world", {"map_id": mid, "phase": b.get("phase"), "objects": len(b.get("objects") or []), "count": b.get("count"), "retain": bool(m.retain)}))
        if not m.retain: st["world"] = mid
    elif t == "world/look":
        ev.append((now, "look", {k: b.get(k) for k in ("map_id", "status", "distance_mm", "down_deg", "center_err_px")}))
        if not m.retain: st["look"] = b.get("status")
    elif t in ("cmd/scan", "arm/scan", "arm/look", "world/weld"):
        ev.append((now, t, {k: b.get(k) for k in ("scan_id", "preset", "status", "map_id") if k in b}))
c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
c.on_connect = lambda cl, *_: [cl.subscribe(base + x) for x in ("arm/status", "arm/frame", "map", "world/live", "world", "world/look", "arm/scan", "arm/look", "world/weld")]
c.on_message = on_msg
c.connect(__import__("os").environ.get("MIC_HOST", "localhost"), 1883, 30); c.loop_start(); time.sleep(6)
print("before:", st["phase"], "world", st["world0"], flush=True)
if st["phase"] not in ("searching", "waiting"):
    print("팔이 쉬고 있지 않다 → 요청하지 않는다"); raise SystemExit(1)
c.publish(base + "cmd/scan", json.dumps({"v": 1, "ts": int(time.time() * 1000), "cmd_id": str(uuid.uuid4()), "operator": "lab"}), qos=1)
ev.append((round(time.time() - t0, 2), "cmd_sent", None))
done_at = None
while time.time() - t0 < 560:
    time.sleep(1)
    if st["look"] is not None and st["seen_scanning"] and st["phase"] in ("searching", "waiting"):
        done_at = done_at or time.time()
        if time.time() - done_at > 25: break   # 바라보기 자세에서 25초 더 본다
    else: done_at = None
c.loop_stop()
json.dump({"events": ev, "state": st}, open("/home/hobong/dp2/scan_rec.json", "w"), ensure_ascii=False)
print("끝", round(time.time() - t0), "s", st, flush=True)
for e in ev:
    if e[1] in ("status", "world", "look", "arm/scan", "arm/look", "world/weld", "cmd_sent", "scan_phase_end"): print(e)
