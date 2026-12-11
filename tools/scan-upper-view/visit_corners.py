"""프레임 모서리 차례로 바라보기(MIC, 2026-12-11 scan-upper-view). world/joints(retained)의 corner_order대로
arm/look을 보내 각 모서리를 손목 카메라 가운데에 두고 한 장씩 찍은 뒤(브리지가 ring look으로 낸다) 시작 자세로 돌아온다.
자세는 Spark가 둘러보기에서 실제로 다닌 범위 안에서만 고른 것(frame_joints.corner_look). 브리지의 길·감시(10°씩, 부하, 레이저 근접)는 그대로.

  python3 ~/scan-upper-view/visit_corners.py [--only C1] [--dry-run]
"""
import argparse
import json
import sys
import time

import paho.mqtt.client as mqtt

ap = argparse.ArgumentParser()
ap.add_argument("--broker", default="localhost")
ap.add_argument("--base", default="innoworks/ship-block/spider-up/")
ap.add_argument("--only", default="", help="이 모서리만(쉼표)")
ap.add_argument("--timeout-s", type=float, default=90.0)
ap.add_argument("--dry-run", action="store_true")
a = ap.parse_args()
B = a.base
got = {}


def on_msg(_c, _u, m):
    try:
        got[m.topic[len(B):]] = json.loads(m.payload)
    except ValueError:
        pass


c = mqtt.Client(client_id="visit-corners-%d" % (int(time.time()) % 10000))
c.on_message = on_msg
c.connect(a.broker, 1883, 30)
c.subscribe([(B + "world/joints", 1), (B + "arm/status", 0)])
c.loop_start()
t0 = time.time()
while ("world/joints" not in got or "arm/status" not in got) and time.time() - t0 < 6:
    time.sleep(0.1)
W, st = got.get("world/joints"), got.get("arm/status")
if not W or not st:
    sys.exit("world/joints 또는 arm/status가 없다")
corners = {k["id"]: k for k in W.get("corners") or []}
order = [k for k in W.get("corner_order") or [] if not a.only or k in a.only.split(",")]
home = st.get("joints_deg")
print("둘러보기", W["map_id"], "모서리 차례", order, "시작 자세", home, flush=True)
if not order or not home:
    sys.exit("갈 모서리가 없다")


def wait_idle(after_ts):
    t = time.time()
    seen_move = False
    while time.time() - t < a.timeout_s:
        s = got.get("arm/status") or {}
        if s.get("phase") == "scanning":
            seen_move = True
        if seen_move and s.get("phase") in ("searching", "waiting"):
            return True, s
        if not seen_move and time.time() - t > 8:
            return False, s
        time.sleep(0.1)
    return False, got.get("arm/status")


def look(scan_id, q, label):
    msg = {"v": 1, "ts": int(time.time() * 1000), "scan_id": scan_id, "joints_deg": q, "label": label}
    print(time.strftime("%H:%M:%S"), "→", label, q, flush=True)
    if a.dry_run:
        return True
    c.publish(B + "arm/look", json.dumps(msg), qos=1)
    ok, s = wait_idle(msg["ts"])
    print(time.strftime("%H:%M:%S"), "  ", "닿음" if ok else "안 닿음", s.get("step") if s else None, (s or {}).get("joints_deg"), flush=True)
    return ok and "그만" not in str((s or {}).get("step", ""))


for cid in order:
    k = corners[cid]
    if not k.get("look") or k["look"]["center_err_px"] > 60:
        print("  %s 바라보기 자세 없음, 건너뜀" % cid)
        continue
    if not look("%s-%s" % (W["map_id"], cid), k["look"]["joints_deg"], "모서리 %s" % cid):
        print("멈춤: 시작 자세로 돌아간다")
        break
    time.sleep(1.0)
look("%s-home" % W["map_id"], home, "시작 자세")
c.loop_stop()
