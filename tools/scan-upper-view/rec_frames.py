"""arm/frame(손목 카메라)을 받는 대로 모두 jpg + 시각으로 남긴다(2026-12-13, A·B·C 연속 실행 전체 영상).
  python3 rec_frames.py <폴더>   → <폴더>/NNNNNN.jpg, frames.jsonl(받은 시각 ms). SIGTERM/Ctrl-C로 끝
"""
import json, os, signal, sys, time
import paho.mqtt.client as mqtt
out = sys.argv[1]; os.makedirs(out, exist_ok=True)
B = "innoworks/ship-block/spider-up/"
n = [0]; log = open(os.path.join(out, "frames.jsonl"), "a")
def on_msg(_c, _u, m):
    t = int(time.time() * 1000)
    if m.topic.endswith("arm/frame"):
        open(os.path.join(out, "%06d.jpg" % n[0]), "wb").write(m.payload)
        log.write(json.dumps({"i": n[0], "t": t}) + "\n"); n[0] += 1
    else:
        log.write(json.dumps({"t": t, "topic": m.topic[len(B):], "msg": m.payload.decode("utf-8", "replace")[:300]}) + "\n")
    log.flush()
c = mqtt.Client(client_id="recframes-%d" % (int(time.time()) % 10000)); c.on_message = on_msg
c.connect("localhost", 1883, 30); c.subscribe(B + "arm/frame", 0); c.subscribe(B + "arm/status", 0); c.loop_start()
stop = [False]; signal.signal(signal.SIGTERM, lambda *_: stop.__setitem__(0, True))
try:
    while not stop[0]: time.sleep(0.2)
except KeyboardInterrupt: pass
c.loop_stop(); print("frames", n[0], flush=True)
