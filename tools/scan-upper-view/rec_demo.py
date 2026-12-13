"""사람이 막대기를 잡고 대기·미끄러지기를 직접 보여 주면 관절 각을 계속 기록한다(2026-12-13, C 코너).
관절 1~4 힘을 빼고(사람이 팔을 잡고 있어야 한다) --secs 동안 0.2초마다 arm/servo_state를 받아 적는다. 끝나면 그 자리에서 힘을 다시 준다.
  python3 rec_demo.py C --secs 60   → ~/scan-upper-view/data/robot/teach/<시각>-C-demo/demo.jsonl
"""
import argparse, json, os, time
import paho.mqtt.client as mqtt

ap = argparse.ArgumentParser()
ap.add_argument("corner")
ap.add_argument("--secs", type=float, default=60)
ap.add_argument("--dt", type=float, default=0.2)
ap.add_argument("--enter", action="store_true", help="Enter로 시작(힘 뺌)·끝(힘 줌)을 사람이 정한다")
ap.add_argument("--hover", default="", help="먼저 이 자세로(관절 5개, 쉼표)")
ap.add_argument("--base", default="innoworks/ship-block/spider-up/")
a = ap.parse_args()
B = a.base
out = os.path.expanduser("~/scan-upper-view/data/robot/teach/%s-%s-demo" % (time.strftime("%Y%m%d-%H%M%S"), a.corner))
os.makedirs(out, exist_ok=True)
rows = []
c = mqtt.Client(client_id="recdemo-%d" % (int(time.time()) % 10000))
c.on_message = lambda _c, _u, m: rows.append({"t": int(time.time() * 1000), "q": json.loads(m.payload).get("joints_deg")})
c.connect("localhost", 1883, 30)
c.subscribe(B + "arm/servo_state", 0)
c.loop_start()
servo = lambda i, on: c.publish(B + "arm/servo", json.dumps({"id": i, "torque": on}), qos=1)
if a.hover:
    if a.enter:
        input("Enter → 팔이 C 위로 갑니다 ")
    J = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"]
    c.publish(B + "arm/look", json.dumps({"v": 1, "ts": int(time.time() * 1000), "scan_id": "trace-demo", "label": "demo",
                                         "joints_deg": dict(zip(J, [float(v) for v in a.hover.split(",")]))}), qos=1)
    print("C 위로 가는 중...", flush=True); time.sleep(10)
if a.enter:
    input("팔을 잡고 Enter → 힘을 뺍니다 ")
c.publish(B + "arm/camera", json.dumps({"exposure": "auto", "snap_id": "demo-%s-start" % a.corner, "settle_s": 0.3}), qos=1)
time.sleep(1.5)
for i in (4, 3, 2, 1):
    servo(i, False); time.sleep(0.15)
print("%s 힘 뺌: 기록 시작" % time.strftime("%H:%M:%S") + (" (끝나면 팔을 잡은 채 Enter)" if a.enter else ""), flush=True)
t0 = time.time()
stop = [False]
if a.enter:
    import threading
    a.secs = 1e9
    threading.Thread(target=lambda: (input(), stop.__setitem__(0, True)), daemon=True).start()
try:
    while time.time() - t0 < a.secs and not stop[0]:
        servo(4, False)  # 답(servo_state)에 지금 관절 각이 온다
        time.sleep(a.dt)
except KeyboardInterrupt:
    pass
time.sleep(0.5)
for i in (1, 2, 3, 4):
    servo(i, True); time.sleep(0.15)
time.sleep(1)
with open(os.path.join(out, "demo.jsonl"), "w") as f:
    for r in rows:
        if r["q"]:
            f.write(json.dumps(r) + "\n")
print("%s 힘 줌: 기록 %d줄, %s" % (time.strftime("%H:%M:%S"), len(rows), out), flush=True)
