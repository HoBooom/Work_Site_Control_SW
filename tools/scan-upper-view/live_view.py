"""MIC 화면에 팔 카메라 실시간(arm/frame, 바로 세움) + 상태 한 줄. q로 끝.
  DISPLAY=:0 python3 live_view.py"""
import json
import time

import cv2
import numpy as np
import paho.mqtt.client as mqtt

B = "innoworks/ship-block/spider-up/"
st = {"raw": None, "status": "", "n": 0}


def on_msg(_c, _u, m):
    if m.topic.endswith("arm/frame"):
        st["raw"] = m.payload  # 디코딩은 화면 쪽에서 가장 새 것만(밀리면 렉)
        st["n"] += 1
    else:
        try:
            s = json.loads(m.payload)
            j = s.get("joints_deg") or {}
            st["status"] = "%s %s  %s" % (s.get("phase", ""), s.get("step", "") or "", " ".join("%.1f" % v for v in list(j.values())[:4]))
        except Exception:
            pass


c = mqtt.Client(client_id="mic-live-%d" % (int(time.time()) % 10000))
c.on_message = on_msg
c.connect("localhost", 1883, 30)
c.subscribe([(B + "arm/frame", 0), (B + "arm/status", 0)])
c.loop_start()
cv2.namedWindow("arm camera", cv2.WINDOW_AUTOSIZE)
shown = 0
while True:
    if st["raw"] is not None and st["n"] != shown:
        shown = st["n"]
        im = cv2.imdecode(np.frombuffer(st["raw"], np.uint8), cv2.IMREAD_REDUCED_COLOR_2)
        im = cv2.rotate(im, cv2.ROTATE_180)
        cv2.putText(im, st["status"], (8, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 2)
        cv2.imshow("arm camera", im)
    if cv2.waitKey(30) & 0xFF == ord("q"):
        break
