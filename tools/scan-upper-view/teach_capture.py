"""손으로 막대기 끝을 경로 점에 대고 2초 멈추면 자동으로 사진 + 관절 각을 남긴다(2026-12-12 가르치기).
서보 힘을 뺀 채로 브리지(arm/servo id 5 torque false → arm/servo_state)로 관절 각을 0.3초마다 읽는다.
  python3 teach_capture.py C1          → ~/scan-upper-view/data/robot/teach/<시각>-C1/points.jsonl (+ arm/camera 사진 이름)
  Ctrl-C 또는 --max-points로 끝
"""
import argparse
import json
import math
import os
import time

import paho.mqtt.client as mqtt

ap = argparse.ArgumentParser()
ap.add_argument("corner")
ap.add_argument("--base", default="innoworks/ship-block/spider-up/")
ap.add_argument("--still-s", type=float, default=1.8)
ap.add_argument("--still-deg", type=float, default=0.6, help="이만큼 안에서 움직이면 멈춘 것")
ap.add_argument("--min-move-deg", type=float, default=1.5, help="앞 점에서 이만큼은 움직여야 새 점")
ap.add_argument("--max-points", type=int, default=40)
a = ap.parse_args()
B = a.base
out = os.path.expanduser("~/scan-upper-view/data/robot/teach/%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), a.corner))
os.makedirs(out, exist_ok=True)
last = {"q": None}
c = mqtt.Client(client_id="teach-%d" % (int(time.time()) % 10000))
c.on_message = lambda _c, _u, m: last.update(q=json.loads(m.payload).get("joints_deg"), t=time.time())
c.connect("localhost", 1883, 30)
c.subscribe(B + "arm/servo_state", 0)
c.loop_start()


def d(p, q):
    return max(abs(x - y) for x, y in zip(p[:4], q[:4]))


hist, pts, still_from = [], [], None
ref = None  # 시작 자세: 여기서 min_move_deg 넘게 움직인 뒤부터 찍는다(가만히 놓인 자세를 찍지 않게)
print("시작: 막대기 끝을 점에 대고 %.1f초 멈추면 찍는다. 폴더 %s" % (a.still_s, out), flush=True)
try:
    while len(pts) < a.max_points:
        c.publish(B + "arm/servo", json.dumps({"id": 5, "torque": False}), qos=0)
        time.sleep(0.3)
        q = last["q"]
        if not q:
            continue
        hist.append((time.time(), q))
        hist = [h for h in hist if time.time() - h[0] <= a.still_s]
        span = max(d(h[1], q) for h in hist)
        full = time.time() - hist[0][0] >= a.still_s - 0.35
        if ref is None:
            ref = q
        prev = pts[-1]["q"] if pts else ref
        if full and span <= a.still_deg and d(prev, q) >= a.min_move_deg:
            k = len(pts)
            sid = "teach-%s-%02d" % (a.corner, k)
            c.publish(B + "arm/camera", json.dumps({"exposure": "auto", "snap_id": sid, "settle_s": 0.3}), qos=1)
            pts.append({"k": k, "t": int(time.time() * 1000), "q": [round(v, 2) for v in q], "snap": sid})
            open(os.path.join(out, "points.jsonl"), "a").write(json.dumps(pts[-1]) + "\n")
            print("%s 점 %d 찍음 %s" % (time.strftime("%H:%M:%S"), k, pts[-1]["q"]), flush=True)
            hist = []
except KeyboardInterrupt:
    pass
print("끝: 점 %d, %s" % (len(pts), out), flush=True)
