"""지금 카메라 영상 N장과 팔 상태를 폴더에 남긴다(듣기만 한다)"""
import json, sys, time
from pathlib import Path
import paho.mqtt.client as mqtt
out = Path(sys.argv[1]); n = int(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
base = "innoworks/ship-block/spider-1/"
st = {"k": 0, "status": None}
def on_message(c, u, m):
    name = m.topic[len(base):]
    if name == "arm/status":
        st["status"] = json.loads(m.payload)
    elif name == "arm/frame" and st["k"] < n:
        (out / f"{st['k']:03d}.jpg").write_bytes(m.payload)
        (out / f"{st['k']:03d}.json").write_text(json.dumps({"t": time.time(), "status": st["status"]}))
        st["k"] += 1
    elif name == "world" and not (out / "world.json").exists():
        (out / "world.json").write_bytes(m.payload)
c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2); c.on_message = on_message
c.connect(__import__("os").environ.get("MIC_HOST", "localhost"), 1883, 30)
for t in ("arm/frame", "arm/status", "world"): c.subscribe(base + t)
c.loop_start()
t0 = time.time()
while st["k"] < n and time.time() - t0 < 60: time.sleep(0.2)
c.loop_stop(); print("saved", st["k"], out, st["status"])
