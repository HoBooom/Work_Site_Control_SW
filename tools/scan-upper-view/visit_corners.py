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
ap.add_argument("--views", type=int, default=5, help="모서리마다 찍는 각도 수(가운데 + 밑동 ±, 손목 ±)")
ap.add_argument("--step-deg", type=float, default=7.0, help="밑동·손목을 비트는 각")
ap.add_argument("--poses", default="", help="자세 목록 JSON 파일(관절 dict들). 주면 가운데·밑동·손목 비틀기 대신 이 자세들(시선을 넓게 벌린 다시 찍기)")
ap.add_argument("--wrist-range", default="25.5,50.7", help="둘러보기가 다닌 손목 범위(이 밖으로는 비틀지 않는다)")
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
if not home:  # 브리지를 막 띄우면 관절 각을 모른다: 쉬는 자세로 돌아온다
    try:
        import os
        r = json.load(open(os.path.expanduser("~/data/robot/rest_q.json")))
        r = r if isinstance(r, list) else (r.get("q") or r.get("joints_deg") or r)
        home = dict(zip(["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"], r)) if isinstance(r, list) else r
    except (OSError, ValueError):
        home = None
print("둘러보기", W["map_id"], "모서리 차례", order, "시작 자세", home, flush=True)
if not order or not home:
    sys.exit("갈 모서리가 없다")


def near(s, goal, tol=2.5):
    q = (s or {}).get("joints_deg") or {}
    return all(n in q and abs(q[n] - v) <= tol for n, v in goal.items() if n != "wrist_roll")  # 돌림은 브리지가 쥔다


def wait_idle(after_ts, goal):
    t = time.time()
    seen_move = False
    while time.time() - t < a.timeout_s:
        s = got.get("arm/status") or {}
        if s.get("phase") == "scanning":
            seen_move = True
        idle = s.get("phase") in ("searching", "waiting")
        if idle and (seen_move or (time.time() - t > 1.5 and near(s, goal))):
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
    ok, s = wait_idle(msg["ts"], q)
    print(time.strftime("%H:%M:%S"), "  ", "닿음" if ok else "안 닿음", s.get("step") if s else None, (s or {}).get("joints_deg"), flush=True)
    return ok and "그만" not in str((s or {}).get("step", ""))


for cid in order:
    k = corners[cid]
    if not a.poses and (not k.get("look") or k["look"]["center_err_px"] > 60):
        print("  %s 바라보기 자세 없음, 건너뜀" % cid)
        continue
    q0 = k["look"]["joints_deg"]
    s = a.step_deg
    wlo, whi = [float(v) for v in a.wrist_range.split(",")]
    offs = [(0, 0), (s, 0), (-s, 0), (0, s), (0, -s)][:max(1, a.views)]
    stopped = False
    plist = json.load(open(a.poses)) if a.poses else None
    for n, (dp, dw) in enumerate(offs if plist is None else [(0, 0)] * len(plist)):
        q = plist[n] if plist is not None else dict(q0, shoulder_pan=round(max(-90.0, min(90.0, q0["shoulder_pan"] + dp)), 2),
                 wrist_flex=round(max(wlo, min(whi, q0["wrist_flex"] + dw)), 2))
        if not look("%s-%s%s" % (W["map_id"], cid, "" if n == 0 else "-%d" % n), q, "모서리 %s 각도 %d" % (cid, n)):
            stopped = True
            break
        time.sleep(0.5)
    if stopped:
        print("멈춤: 시작 자세로 돌아간다")
        break
look("%s-home" % W["map_id"], home, "시작 자세")
c.loop_stop()
