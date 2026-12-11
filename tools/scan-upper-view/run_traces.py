"""프레임 모서리 용접선을 레이저로 차례로 따라가기(MIC, 2026-12-11 scan-upper-view).
traces.json(reality/frame_trace.py)의 모서리마다: arm/look(바라보기 자세) → 선마다 arm/decision.trace(점마다 서며 레이저, 끝나면 바라보기 자세로)
→ 다음 모서리 → 쉬는 자세. 브리지가 점마다 영상·레이저 점을 ~/data/robot/weld-traces/에 남긴다.

  python3 ~/scan-upper-view/run_traces.py traces.json [--order C2,C1] [--only C2-S1]
"""
import argparse
import json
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
ap.add_argument("--rest", default="", help="쉬는 자세 5개(쉼표). 없으면 ~/data/robot/rest_q.json")
a = ap.parse_args()
B = a.base
J = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll")
tr = json.load(open(a.traces))
rest = [float(v) for v in a.rest.split(",")] if a.rest else json.load(open(__import__("os").path.expanduser("~/data/robot/rest_q.json")))
st = {}
c = mqtt.Client(client_id="run-traces-%d" % (int(time.time()) % 10000))
c.on_message = lambda _c, _u, m: st.update(json.loads(m.payload))
c.connect("localhost", 1883, 30)
c.subscribe(B + "arm/status", 0)
c.loop_start()
time.sleep(1.5)
if st.get("phase") not in ("searching", "waiting") or st.get("servo") != "ready":
    sys.exit("팔이 쉬고 있지 않거나 서보가 준비되지 않았다: %s %s" % (st.get("phase"), st.get("servo")))


def at(q, tol=3.0):
    now = st.get("joints_deg") or {}
    return all(n in now and abs(now[n] - v) <= tol for n, v in zip(J, q))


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
        pid = "frame-%s-all-%d" % (corner, int(time.time()) % 100000)
        msg = {"v": 1, "ts": int(time.time() * 1000), "plan_id": pid, "task_id": "frame-trace", "approve": True,
               "trace": {"label": "%s 모서리" % corner, "joints_path": cp["joints_path"], "return_deg": tr[corner]["look_deg"],
                         "step_ms": a.step_ms, "dwell_ms": 1200}}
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
