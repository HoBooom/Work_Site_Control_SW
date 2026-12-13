"""둘러보기 녹화의 관절 기록을 arm/joints로 다시 흘린다(ADR 0041). 실물 팔 없이 화면의 팔 모델이 따라 움직이는지 볼 때 쓴다.

  uv run --with paho-mqtt python tools/arm-bridge/joints_replay.py data/scan-videos/<rec> --broker <MIC> [--loop]

팔을 움직이지 않는다: 화면만 듣는 토픽(arm/joints, source replay)에 녹화된 시각 간격 그대로 낸다.
"""
import argparse
import json
import time
from pathlib import Path

import paho.mqtt.client as mqtt

JOINTS = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("rec")
    ap.add_argument("--broker", required=True)
    ap.add_argument("--site", default="ship-block")
    ap.add_argument("--cell", default="spider-1")
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--seconds", type=float, default=0.0, help="이만큼만 흘리고 끝낸다(0이면 끝까지)")
    a = ap.parse_args()
    rows = [json.loads(x) for x in (Path(a.rec) / "joints.jsonl").read_text().splitlines()]
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    host, _, port = a.broker.partition(":")
    c.connect(host, int(port or 1883), keepalive=30)
    c.loop_start()
    topic = f"innoworks/{a.site}/{a.cell}/arm/joints"
    t_start = time.time()
    while True:
        t0, w0 = rows[0]["t_ms"], time.time()
        for r in rows:
            wait = (r["t_ms"] - t0) / 1000.0 - (time.time() - w0)
            if wait > 0:
                time.sleep(wait)
            q = list(r["deg"])
            if abs(q[4]) > 360:
                q[4] = (q[4] + 180.0) % 360.0 - 180.0
            c.publish(topic, json.dumps({"v": 1, "ts": int(time.time() * 1000), "joints_deg": dict(zip(JOINTS, (round(float(v), 2) for v in q))), "source": "replay"}), qos=0)
            if a.seconds and time.time() - t_start > a.seconds:
                c.loop_stop()
                return
        if not a.loop:
            break
    c.loop_stop()


if __name__ == "__main__":
    main()
