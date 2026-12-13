"""프레임 모서리 용접선을 레이저로 차례로 따라가기(MIC, 2026-12-11 scan-upper-view).
traces.json(reality/frame_trace.py)의 모서리마다: arm/look(바라보기 자세) → 선마다 arm/decision.trace(점마다 서며 레이저, 끝나면 바라보기 자세로)
→ 다음 모서리 → 쉬는 자세. 브리지가 점마다 영상·레이저 점을 ~/data/robot/weld-traces/에 남긴다.

  python3 ~/scan-upper-view/run_traces.py traces.json [--order C2,C1] [--only C2-S1]
"""
import argparse
import base64
import json
import os
import sys
import time

import paho.mqtt.client as mqtt

ap = argparse.ArgumentParser()
ap.add_argument("traces")
ap.add_argument("--base", default="innoworks/ship-block/spider-up/")
ap.add_argument("--order", default="C2,C1")
ap.add_argument("--only", default="")
ap.add_argument("--step-ms", type=int, default=400)
ap.add_argument("--per-line", action="store_true", help="예전 방식: 선마다 따로(선 사이에 바라보기 자세로 물러난다)")
ap.add_argument("--exposure", default="20", help="따라가는 동안 카메라 노출(100µs 단위). 20 = 2ms: 점 넓이 자동의 1/3, 번짐 없음(2026-12-11). 0이면 자동 그대로")
ap.add_argument("--smooth", action="store_true", help="점마다 멈추지 않고 잇기(기록은 6점마다)")
ap.add_argument("--waypoint", action="store_true", help="경로를 잘게 자르지 않은 점만 한 번에(관절 빠르기를 나눠 같이 닿게)")
ap.add_argument("--no-align", action="store_true", help="따라가기 전 모서리 맞추기를 하지 않는다")
ap.add_argument("--min-resp", type=float, default=0.10, help="맞추기 상관 세기가 이보다 작으면 고치지 않는다")
ap.add_argument("--max-shift-mm", type=float, default=25.0, help="세상이 이보다 많이 움직였으면 그 모서리를 건너뛴다(다시 둘러보기)")
ap.add_argument("--max-laser-miss", type=int, default=3, help="레이저 점이 이만큼 연달아 안 보이면 브리지가 그만둔다(0이면 안 봄)")
ap.add_argument("--rest", default="", help="쉬는 자세 5개(쉼표). 없으면 ~/data/robot/rest_q.json")
a = ap.parse_args()
B = a.base
J = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll")
tr = json.load(open(a.traces))
rest = [float(v) for v in a.rest.split(",")] if a.rest else json.load(open(__import__("os").path.expanduser("~/data/robot/rest_q.json")))
st = {}
views = {}


def on_msg(_c, _u, m):
    if m.topic.endswith("arm/view"):
        try:
            v = json.loads(m.payload)
            views[v.get("scan_id")] = v
        except ValueError:
            pass
    else:
        st.update(json.loads(m.payload))


c = mqtt.Client(client_id="run-traces-%d" % (int(time.time()) % 10000))
c.on_message = on_msg
c.connect("localhost", 1883, 30)
c.subscribe([(B + "arm/status", 0), (B + "arm/view", 1)])
HERE = os.path.dirname(os.path.abspath(a.traces))
LOGD = os.path.join(HERE, "align-log", time.strftime("%Y%m%d-%H%M%S"))
c.loop_start()
time.sleep(1.5)
if st.get("phase") not in ("searching", "waiting") or st.get("servo") != "ready":
    sys.exit("팔이 쉬고 있지 않거나 서보가 준비되지 않았다: %s %s" % (st.get("phase"), st.get("servo")))


def at(q, tol=4.5):  # 위 자세는 팔꿈치가 무게로 3°쯤 덜 갈 때가 있다(2026-12-12)
    now = st.get("joints_deg") or {}
    # 손목 돌림은 브리지가 지금 자리를 쥔다(HOLD_ROLL, 351°처럼 읽힐 수 있다): 보지 않는다
    return all(n in now and abs(now[n] - v) <= tol for n, v in zip(J[:4], q[:4]))


def log(*x):
    print(time.strftime("%H:%M:%S"), *x, flush=True)


def wait(goal_phases, timeout=120.0, settle_from=("scanning", "running")):
    t, seen = time.time(), False
    phases = []
    while time.time() - t < timeout:
        p = st.get("phase")
        if not phases or phases[-1] != p:
            phases.append(p)
        if p in settle_from or p in ("done", "failed", "stopped"):
            seen = True
        if seen and p in goal_phases:
            return phases
        if not seen and time.time() - t > 8 and p in goal_phases:
            return phases
        time.sleep(0.05)
    return phases + ["timeout"]


def align(corner, path):
    """바라보기 자세에서 찍힌 영상(arm/view ring look)을 기준 영상과 맞춰 경로의 밑동·손목을 고친다. (경로, 쓸 수 있나)"""
    import cv2
    import numpy as np
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import frame_align as FA

    al = tr[corner].get("align")
    sid = "trace-모서리 %s" % corner
    t0 = time.time()
    while sid not in views and time.time() - t0 < 5:
        time.sleep(0.05)
    v = views.pop(sid, None)
    ref = cv2.imread(os.path.join(HERE, "refs", al["ref_image"])) if al else None
    if v is None or ref is None:
        log("  맞추기 못 함(%s): 고치지 않고 간다" % ("바라보기 영상 없음" if v is None else "기준 영상 없음"))
        return path, True
    cur = cv2.imdecode(np.frombuffer(base64.b64decode(v["jpeg"]), np.uint8), cv2.IMREAD_COLOR)
    q_now = [v["joints_deg"][n] for n in J]
    dx, dy, resp = FA.shift(ref, cur, al["node_px"], prior=FA.predicted(al, q_now))
    cor = FA.correction(al, q_now, (dx, dy))
    os.makedirs(LOGD, exist_ok=True)
    cv2.imwrite(os.path.join(LOGD, "%s-look.jpg" % corner), cur)
    json.dump(dict(cor, resp=round(resp, 3), q_now=q_now, measured=[round(dx, 1), round(dy, 1)]),
              open(os.path.join(LOGD, "%s-align.json" % corner), "w"), ensure_ascii=False)
    log("  맞추기 %s: 세상이 움직인 몫 %s px ≈ %.1fmm, 상관 %.2f → 밑동 %+.2f° 손목 %+.2f°" % (
        corner, cor["world_px"], cor["world_mm"], resp, cor["d_pan"], cor["d_wrist"]))
    if resp < a.min_resp:
        log("  상관이 약하다: 고치지 않고 간다(레이저 점이 사라지면 브리지가 멈춘다)")
        return path, True
    if cor["world_mm"] > a.max_shift_mm or not cor["ok"]:
        log("  너무 많이 움직였다: 이 모서리는 건너뛴다(다시 둘러보기)", cor["why"] or "")
        return path, False
    return FA.apply(path, cor["d_pan"], cor["d_wrist"]), True


def look(q, label):
    log("→", label, q)
    c.publish(B + "arm/look", json.dumps({"v": 1, "ts": int(time.time() * 1000), "scan_id": "trace-%s" % label,
                                         "joints_deg": dict(zip(J, q)), "label": label}), qos=1)
    ph = wait(("searching", "waiting"))
    time.sleep(0.5)
    ok = "timeout" not in ph and at(q)
    log("  ", ph, "닿음" if ok else "안 닿음", st.get("joints_deg"))
    return ok


ok_all = True
for corner in a.order.split(","):
    if corner not in tr:
        continue
    if not look(tr[corner]["look_deg"], "모서리 %s" % corner):
        ok_all = False
        break
    if not a.per_line and tr[corner].get("path"):  # 모서리 하나를 한 경로로: 선 사이에 물러나지 않고 레이저가 프레임 위로 옮겨 간다
        cp = tr[corner]["path"]
        if not cp["ok"] or not at(tr[corner]["look_deg"]):
            log("  %s 이어 가는 경로를 쓸 수 없다" % corner)
            ok_all = False
            break
        path, usable = (cp["joints_path"], True) if a.no_align else align(corner, cp["joints_path"])
        if not usable:
            continue
        pid = "frame-%s-all-%d" % (corner, int(time.time()) % 100000)
        msg = {"v": 1, "ts": int(time.time() * 1000), "plan_id": pid, "task_id": "frame-trace", "approve": True,
               "trace": {"label": "%s 모서리" % corner, "joints_path": [[round(x, 2) for x in q] for q in path],
                         "return_deg": cp.get("return_deg") or tr[corner]["look_deg"], "step_ms": a.step_ms, "dwell_ms": 1200,
                         "laser_px": cp.get("laser_px"), "max_laser_miss": a.max_laser_miss, "smooth": a.smooth, "waypoint": a.waypoint, "vis": cp.get("vis"), "dwell_s": cp.get("dwell_s"), "descend": cp.get("descend"), "glide": cp.get("glide"), "arc": cp.get("arc"), "glide_lead": cp.get("glide_lead"), "live_interp": cp.get("live_interp"), "beam_px": tr[corner].get("beam_px"),
                         **({"exposure": float(a.exposure)} if a.exposure and float(a.exposure) > 0 else {})}}
        log("  레이저 이어 가기", corner, " → ".join(cp["order"]), "점", len(cp["joints_path"]))
        c.publish(B + "arm/decision", json.dumps(msg), qos=1)
        ph = wait(("searching",), timeout=120.0)
        log("    ", ph, st.get("step"))
        if "done" not in ph:
            ok_all = False
            break
        continue
    for ln in tr[corner]["lines"]:
        if a.only and ln["id"] not in a.only.split(","):
            continue
        if not ln["ok"]:
            log("  %s 경로 안 됨, 건너뜀" % ln["id"])
            continue
        if st.get("phase") not in ("searching", "waiting") or not at(tr[corner]["look_deg"]):
            log("  바라보기 자세가 아니다(%s): 그만" % st.get("phase"))
            ok_all = False
            break
        pid = "frame-%s-%d" % (ln["id"], int(time.time()) % 100000)
        msg = {"v": 1, "ts": int(time.time() * 1000), "plan_id": pid, "task_id": "frame-trace", "approve": True,
               "trace": {"label": ln["id"], "joints_path": ln["joints_path"], "return_deg": tr[corner]["look_deg"],
                         "step_ms": a.step_ms, "dwell_ms": 1200}}
        log("  레이저 따라가기", ln["id"], "점", ln["points"], "%.0fmm" % ln["length_mm"])
        c.publish(B + "arm/decision", json.dumps(msg), qos=1)
        ph = wait(("searching",), timeout=90.0)
        log("    ", ph, st.get("step"))
        if "done" not in ph:
            ok_all = False
            break
    if not ok_all:
        break
look(rest, "쉬는 자세")
log("끝" if ok_all else "멈춤")
