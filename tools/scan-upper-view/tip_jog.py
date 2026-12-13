"""막대기 끝 조이스틱(2026-12-13): 화면 방향으로 막대기 끝을 mm만큼 옮긴다.
웹(tip_jog.html)이 arm/tipjog {"dir": [오른쪽, 화면 위(멀리), 높이 위], "mm": 1}를 내면
지금 목표 관절 각 → 막대기 끝 자리(frame_rod.tip_world) → 화면 방향을 작업대 방향으로 바꿔(손목 카메라 투영의 야코비안)
→ 관절 풀이(frame_rod.solve, 앞 자세 가까이) → 브리지에 arm/servo {"jog_q": 관절 1~4 차이}.
브리지 답(arm/servo_state)이 오기 전에는 다음을 보내지 않고, 밀린 명령은 마지막 것만 남긴다.
  python3 tip_jog.py            (MIC에서, ~/scan-upper-view/reality 에 recon·frame_rod 등)
"""
import json
import os
import sys
import threading
import time

import numpy as np
import paho.mqtt.client as mqtt

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "reality"))
import recon  # noqa: E402
from corner_paths import proj  # noqa: E402
from frame_rod import solve, tip_world  # noqa: E402

B = "innoworks/ship-block/spider-up/"
J = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"]
TIP = np.array([14.9, 13.9, 128.3])
ROLL = -6.15
W, H = 960, 600
rig = recon.real_rig()
st = {"q": None, "goal": None, "busy": 0.0, "pending": None}
lock = threading.Lock()


def log(*x):
    print(time.strftime("%H:%M:%S"), *x, flush=True)


def upright(qd, P):
    p = proj(rig, qd, P)
    return None if p is None else np.array([W - 1 - p[0], H - 1 - p[1]])


def world_dir(q, s):
    """화면 방향 s=(오른쪽, 위) → 작업대 수평 방향(단위). 막대기 끝 둘레 1mm 차분"""
    qd = dict(zip(J, q))
    P = tip_world(rig, np.array(q), TIP)
    u0 = upright(qd, P)
    ux, uy = upright(qd, P + [1, 0, 0]), upright(qd, P + [0, 1, 0])
    if u0 is None or ux is None or uy is None:
        return None
    Jm = np.stack([ux - u0, uy - u0], 1)  # 픽셀 / mm
    want = np.array([s[0], -s[1]], float)  # 화면 위 = 픽셀 y 감소
    d = np.linalg.lstsq(Jm, want, rcond=None)[0]
    n = np.linalg.norm(d)
    return None if n < 1e-9 else d / n


def ask_joints():
    st["goal"] = None
    c.publish(B + "arm/servo", json.dumps({"id": 1, "jog_q": [0, 0, 0, 0], "jog_id": 0}), qos=1)


def step(v):
    """v = 화면 기준 mm [오른쪽, 위, 높이] (밀린 명령을 더한 것)"""
    q = st["goal"] or st["q"]
    if q is None:  # 아직 모름: 0만큼 jog해 브리지가 지금 각을 답하게(자리는 그대로)
        log("관절 각을 묻는다")
        st["pending"] = v
        ask_joints()
        return True
    q = list(q[:4]) + [ROLL]
    d = np.zeros(3)
    h = float(np.hypot(v[0], v[1]))
    if h > 1e-6:
        w = world_dir(q, v[:2])
        if w is None:
            return False
        d[:2] = w * min(h, 5.0)
    d[2] = max(-5.0, min(5.0, float(v[2])))
    P = tip_world(rig, np.array(q), TIP)
    q2, e = solve(rig, np.array(q), TIP, P + d, np.array(q), w_ref=0.05)
    dq = [round(float(a - b), 3) for a, b in zip(q2[:4], q[:4])]
    if e > 1.0 or max(abs(x) for x in dq) > 3.0:
        log("못 감: 오차 %.2fmm, 관절 %s → 지금 각을 다시 묻는다" % (e, dq))
        ask_joints()
        return False
    st["goal"] = [float(x) for x in q2[:4]]
    c.publish(B + "arm/servo", json.dumps({"id": 1, "jog_q": dq, "jog_id": int(time.time() * 1000)}), qos=0)
    log("끝 %s + %s mm, 관절 %s" % (P.round(1).tolist(), d.round(2).tolist(), dq))
    return True


def on_msg(_c, _u, m):
    try:
        handle(m)
    except Exception as e:  # paho 받는 스레드가 죽지 않게
        log("받기 오류", m.topic, repr(e))


def handle(m):
    t = m.topic[len(B):]
    try:
        p = json.loads(m.payload)
    except ValueError:
        return
    if t == "arm/status" and p.get("joints_deg"):
        st["q"] = [p["joints_deg"][n] for n in J[:4]]
        if p.get("phase") not in ("searching", "waiting"):
            st["goal"] = None  # 다른 동작 중: 끝나면 읽은 각에서 다시
    elif t == "arm/servo_state":
        if p.get("joints_deg"):
            st["q"] = list(p["joints_deg"][:4])
        if p.get("goal_deg") and isinstance(p.get("jog"), dict):
            st["goal"] = list(p["goal_deg"][:4])  # 브리지가 실제로 잡은 목표(처짐으로 읽은 각과 다르면 브리지가 다시 맞춤)
        elif p.get("goal_deg") is None and "torque" in p:
            st["goal"] = None
        st["busy"] = 0.0
    elif t == "arm/tipjog":
        if p.get("reset"):
            st["goal"] = None
            return
        dv = p.get("dir", [0, 0, 0])
        mm = max(0.2, min(5.0, float(p.get("mm", 1.0))))
        add = np.array([float(x) for x in dv[:3]]) * mm
        st["pending"] = add if st["pending"] is None else np.clip(st["pending"] + add, -5, 5)
    elif t == "arm/look":
        st["goal"] = None
        st["pending"] = None


c = mqtt.Client(client_id="tipjog-%d" % (int(time.time()) % 10000))
c.on_message = on_msg
c.connect("localhost", 1883, 30)
for tp in ("arm/status", "arm/servo_state", "arm/tipjog", "arm/look"):
    c.subscribe(B + tp, 0)
c.loop_start()
log("막대기 끝 조이스틱 대기: %sarm/tipjog" % B)
while True:
    time.sleep(0.02)
    if st["pending"] is None or (st["busy"] and time.time() - st["busy"] < 2.0):
        continue
    cmd, st["pending"] = st["pending"], None
    try:
        if step(cmd):
            st["busy"] = time.time()
    except Exception as e:
        log("풀이 오류", repr(e))
        st["goal"] = None
