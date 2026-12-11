import json, sys, time
import paho.mqtt.client as mqtt
base = "innoworks/ship-block/spider-1/"
out = {"live": [], "tg": []}
def on_message(c, u, m):
    n = m.topic[len(base):]
    if n == "arm/frame":
        open("/tmp/peek.jpg", "wb").write(m.payload)
    elif n == "world/live":
        d = json.loads(m.payload); st = d.get("stats") or {}
        out["live"].append((d["status"], d.get("message"), st.get("align_err_mm"), st.get("judged"), st.get("fit_share"), [(c["kind"], round(c["area_mm2"]), c.get("object_id")) for c in d["changes"]], bool(d.get("footprint_mm"))))
    elif n == "world/target":
        d = json.loads(m.payload); out["tg"].append((d["status"], d.get("message")))
    elif n == "world":
        d = json.loads(m.payload); out["world"] = (d.get("map_id"), [(o["id"], o["kind"], o.get("label"), round(o["height_mm"]), [round(v) for v in map(lambda i: sum(p[i] for p in o["footprint_mm"]) / len(o["footprint_mm"]), (0, 1))]) for o in d.get("objects") or []])
c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
c.on_message = on_message
c.connect(__import__("os").environ.get("MIC_HOST", "localhost"), 1883, 30)
for t in ("arm/frame", "world/live", "world/target", "world"):
    c.subscribe(base + t)
c.loop_start(); time.sleep(float(sys.argv[1]) if len(sys.argv) > 1 else 6); c.loop_stop()
print(out.get("world"))
for r in out["live"][-14:]: print(r)
print(out["tg"])
