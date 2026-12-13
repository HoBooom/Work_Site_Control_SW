"""한 코너 둘레를 가까이서 몇 자세로 찍는다(2026-12-13, C 이음새 근거 보태기). MIC에서.
자세마다 arm/look(브리지의 안전한 길·감시) → 닿으면 arm/camera 스냅(camera-snaps/<시각>-<이름>-k.jpg·json, 관절 각 포함) → 마지막에 쉬는 자세.
  python3 close_shots.py poses.json --name cclose [--rest -11.25,-113.91,23.12,111.18]
"""
import argparse, json, time
import paho.mqtt.client as mqtt

ap = argparse.ArgumentParser()
ap.add_argument("poses")
ap.add_argument("--name", default="close")
ap.add_argument("--base", default="innoworks/ship-block/spider-up/")
ap.add_argument("--rest", default="-11.25,-113.91,23.12,111.18")
a = ap.parse_args()
B, st = a.base, {}
J = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"]
c = mqtt.Client(client_id="close-shots-%d" % (int(time.time()) % 10000))
c.on_message = lambda _c, _u, m: st.update(json.loads(m.payload))
c.connect("localhost", 1883, 30)
c.subscribe(B + "arm/status", 0)
c.loop_start()


def look(q, label):
    print(time.strftime("%H:%M:%S"), "→", label, [round(q[k], 1) for k in J[:4]], flush=True)
    st.clear()
    c.publish(B + "arm/look", json.dumps({"v": 1, "ts": int(time.time() * 1000), "scan_id": "close-" + label, "joints_deg": q, "label": label}), qos=1)
    t0 = time.time()
    seen_move = False
    while time.time() - t0 < 120:
        ph = st.get("phase")
        if ph == "scanning":
            seen_move = True
        if seen_move and ph in ("searching", "waiting"):
            break
        time.sleep(0.2)
    time.sleep(1.0)
    jd = st.get("joints_deg") or {}
    ok = seen_move and all(abs(jd.get(k, 999) - q[k]) < 4 for k in J[:4])
    print("   ", st.get("phase"), "닿음" if ok else "안 닿음", {k: jd.get(k) for k in J[:4]}, flush=True)
    return ok


for k, q in enumerate(json.load(open(a.poses))):
    if look(q, "%s-%d" % (a.name, k)):
        c.publish(B + "arm/camera", json.dumps({"snap_id": "%s-%d" % (a.name, k), "settle_s": 0.6}), qos=1)
        time.sleep(2.0)
    else:
        print("    이 자세는 건너뛴다", flush=True)
r = [float(v) for v in a.rest.split(",")]
look(dict(zip(J, r + [-6.15])), "쉬는 자세")
c.loop_stop()
