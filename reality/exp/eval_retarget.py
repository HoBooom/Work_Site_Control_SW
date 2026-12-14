"""대상을 잃었다가 다시 잡기까지의 연동 시간을 잰다(ADR 0031).

브로커의 토픽을 듣고 시각표를 남긴다: 대상 사라짐(world/target lost) → 서버가 다시 둘러보기(arm/scan reason target_lost)
→ 팔 둘러보기 → 지도(world) → 바라보기 자세(world/look → arm/look → 닿음) → 이음선 경로(world/weld) → 제안(task/proposal).
팔을 움직이는 명령은 --scan을 줬을 때 cmd/scan(사람이 누른 것과 같다) 하나뿐이다. 그 밖에는 듣기만 한다.

  uv run --project sim python reality/exp/eval_retarget.py --broker localhost --site weld-lab --cell arm-1 --scan --seconds 240 --out data/retarget/sim.jsonl
  python reality/exp/eval_retarget.py --summary data/retarget/sim.jsonl
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from pathlib import Path

KEEP = ("arm/status", "arm/scan", "arm/look", "arm/decision", "world", "world/look", "world/weld", "world/target", "world/live",
        "task/state", "task/proposal", "alarm", "map")


def brief(name: str, m: dict) -> dict | None:
    """토픽마다 시각표에 남길 것만 추린다. 남길 게 없으면 None"""
    if name == "arm/status":
        return {"phase": m.get("phase"), "step": m.get("step"), "message": m.get("message"), "has_joints": bool(m.get("joints_deg"))}
    if name == "arm/scan":
        return {"scan_id": m.get("scan_id"), "preset": m.get("preset"), "reason": m.get("reason")}
    if name == "arm/look":
        return {"scan_id": m.get("scan_id")}
    if name == "arm/decision":
        return {"approve": m.get("approve"), "trace": bool(m.get("trace"))}
    if name == "world":
        ob = m.get("objects") or []
        tg = next((o for o in ob if o.get("kind") == "target"), None)
        return {"map_id": m.get("map_id"), "objects": len(ob), "target": (tg or {}).get("label") or bool(tg), "target_h": (tg or {}).get("height_mm"),
                "views": (m.get("stats") or {}).get("views"), "build_ms": (m.get("stats") or {}).get("build_ms")}
    if name == "world/look":
        return {"map_id": m.get("map_id"), "status": m.get("status"), "distance_mm": m.get("distance_mm")}
    if name == "world/weld":
        return {"map_id": m.get("map_id"), "status": m.get("status"), "plan_id": m.get("plan_id"), "length_mm": m.get("length_mm")}
    if name == "world/target":
        return {"map_id": m.get("map_id"), "status": m.get("status"), "lost_ts": m.get("lost_ts"), "depth_source": m.get("depth_source"), "message": m.get("message")}
    if name == "world/live":
        st = m.get("stats") or {}
        return {"map_id": m.get("map_id"), "status": m.get("status"), "changes": [(c["kind"], round(c["area_mm2"]), c.get("object_id")) for c in m.get("changes") or []],
                "err": st.get("align_err_mm"), "judged": st.get("judged"), "ms": st.get("ms"), "frame_ts": m.get("ts")}
    if name == "map":
        if m.get("phase") != "live":
            return None
        return {"frame_ts": (m.get("camera") or {}).get("ts") or m.get("ts"), "latency_ms": (m.get("stats") or {}).get("latency_ms")}
    if name == "task/state":
        return {"state": m.get("state"), "task_id": m.get("task_id")}
    if name == "task/proposal":
        return {"task_id": m.get("task_id"), "model": (m.get("model_version") or m.get("source"))}
    if name == "alarm":
        return {"code": m.get("code"), "active": m.get("active"), "message": m.get("message")}
    return None


def record(a) -> None:
    import paho.mqtt.client as mqtt  # noqa: PLC0415

    host, _, port = a.broker.partition(":")
    base = f"innoworks/{a.site}/{a.cell}/"
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    f = out.open("w")
    last: dict[str, str] = {}
    state = {"task": None, "state": None, "rescans": 0, "ready": 0, "t0": time.time(), "connected": False}

    def on_connect(c, *_):
        state["connected"] = True
        for k in KEEP:
            c.subscribe(base + k, qos=0)

    def on_message(c, _u, msg):
        name = msg.topic[len(base):]
        try:
            m = json.loads(msg.payload)
        except ValueError:
            return
        b = brief(name, m)
        if b is None:
            return
        if name == "task/state":
            state["task"], state["state"] = m.get("task_id"), m.get("state")
        if name == "arm/scan" and m.get("reason") == "target_lost":
            state["rescans"] += 1
        if name == "task/proposal" and state["rescans"] and not msg.retain:
            state["ready"] += 1
        key = json.dumps({k: v for k, v in b.items() if k not in ("frame_ts", "latency_ms", "err", "ms", "judged", "message")}, sort_keys=True, ensure_ascii=False)
        dense = name in ("world/live", "map", "arm/status")
        row = {"t": round(time.time(), 3), "topic": name, "ts": m.get("ts"), "retain": bool(msg.retain), **b}
        if dense and last.get(name) == key and not a.dense:
            return
        last[name] = key
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
        f.flush()
        if name not in ("world/live", "map"):
            print(time.strftime("%H:%M:%S"), name, json.dumps(b, ensure_ascii=False)[:200], "(retained)" if msg.retain else "", flush=True)

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"retarget-{uuid.uuid4().hex[:6]}")
    c.on_connect, c.on_message = on_connect, on_message
    c.connect(host, int(port or 1883), 30)
    c.loop_start()
    time.sleep(1.5)
    if a.scan:
        if state["state"] in ("proposed", "editing") and state["task"]:
            c.publish(base + "cmd/reject", json.dumps({"v": 1, "ts": int(time.time() * 1000), "cmd_id": str(uuid.uuid4()), "operator": a.operator,
                                                        "task_id": state["task"], "reason": "둘러보기 전에 거둔다"}), qos=1)
            time.sleep(1.0)
        c.publish(base + "cmd/scan", json.dumps({"v": 1, "ts": int(time.time() * 1000), "cmd_id": str(uuid.uuid4()), "operator": a.operator}), qos=1)
        print(time.strftime("%H:%M:%S"), "cmd/scan 보냄", flush=True)
    while time.time() - state["t0"] < a.seconds and not (a.until_ready and state["ready"] >= a.until_ready):
        time.sleep(0.2)
    time.sleep(1.0)
    c.loop_stop()
    f.close()
    print(json.dumps(summary(out), ensure_ascii=False, indent=1))


def summary(path: Path) -> dict:
    """시각표 → 대상을 잃은 사건마다 단계별 시간(초). 시각은 받은 시각(t), 영상 시각은 ts(ms)"""
    rows = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
    rows = [r for r in rows if not r.get("retain")]
    out = []
    for i, r in enumerate(rows):
        if not (r["topic"] == "arm/scan" and r.get("reason") == "target_lost"):
            continue
        ev: dict = {"scan_id": r["scan_id"]}
        before = rows[:i]
        lost = next((x for x in reversed(before) if x["topic"] == "world/target" and x.get("status") == "lost"), None)
        if lost:
            ev["lost_frame_ts"] = lost["lost_ts"]
            ev["confirm_s"] = round((lost["ts"] - lost["lost_ts"]) / 1000, 2)          # 빈 것이 처음 보인 영상 → 확정한 영상
            ev["publish_s"] = round(lost["t"] - lost["ts"] / 1000, 2)                   # 확정한 영상 → world/target 도착(깊이·장면 계산·전송)
            ev["server_s"] = round(r["t"] - lost["t"], 2)                               # → 서버가 arm/scan
            ev["depth_source"] = lost.get("depth_source")
            t_lost = lost["lost_ts"] / 1000
        else:
            t_lost = r["t"]
        after = rows[i + 1:]
        nxt = next((k for k, x in enumerate(after) if x["topic"] == "arm/scan"), len(after))
        after = after[:nxt]

        def first(pred):
            return next((x for x in after if pred(x)), None)

        scan0 = first(lambda x: x["topic"] == "arm/status" and x.get("phase") == "scanning" and x.get("step") != "look")
        scan1 = world = None
        if scan0:
            scan1 = next((x for x in after if x["topic"] == "arm/status" and x["t"] > scan0["t"] and x.get("phase") != "scanning"), None)
        if scan1:  # 둘러보는 동안 나오는 반쯤 된 지도는 건너뛴다
            world = first(lambda x: x["topic"] == "world" and x.get("map_id") == r["scan_id"] and x["t"] >= scan1["t"])
        look = first(lambda x: x["topic"] == "world/look" and x.get("map_id") == r["scan_id"])
        armlook = first(lambda x: x["topic"] == "arm/look" and x.get("scan_id") == r["scan_id"])
        arrived = None
        if armlook:
            mv = next((x for x in after if x["topic"] == "arm/status" and x["t"] >= armlook["t"] and x.get("phase") == "scanning"), None)
            if mv:
                arrived = next((x for x in after if x["topic"] == "arm/status" and x["t"] > mv["t"] and x.get("phase") == "searching"), None)
        weld = first(lambda x: x["topic"] == "world/weld" and x.get("map_id") == r["scan_id"] and x.get("status") is not None)
        prop = None
        if weld:
            prop = next((x for x in after if x["topic"] == "task/proposal" and x["t"] >= weld["t"]), None)
        found = first(lambda x: x["topic"] == "world/target" and x.get("map_id") == r["scan_id"] and x.get("status") == "present")

        def dt(a_, b_):
            return round(b_["t"] - a_["t"], 2) if a_ and b_ else None

        ev.update(scan_start_s=dt(r, scan0), scan_s=dt(scan0, scan1), map_s=dt(scan1, world), look_calc_s=dt(world, look), look_send_s=dt(look, armlook),
                  look_move_s=dt(armlook, arrived), weld_s=dt(arrived, weld), propose_s=dt(weld, prop),
                  look_status=(look or {}).get("status"), weld_status=(weld or {}).get("status"), objects=(world or {}).get("objects"), target=(world or {}).get("target"),
                  total_to_look_s=round(arrived["t"] - t_lost, 2) if arrived else None,
                  total_to_proposal_s=round(prop["t"] - t_lost, 2) if prop else None,
                  total_to_present_s=round(found["t"] - t_lost, 2) if found else None)
        out.append(ev)
    lat = [x["latency_ms"] for x in rows if x["topic"] == "map" and x.get("latency_ms")]
    return {"events": out, "rows": len(rows), "live_latency_ms_median": sorted(lat)[len(lat) // 2] if lat else None}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--broker", default="localhost:1883")
    ap.add_argument("--site", default="ship-block")
    ap.add_argument("--cell", default="spider-1")
    ap.add_argument("--seconds", type=float, default=300.0)
    ap.add_argument("--until-ready", type=int, default=0, metavar="N", help="대상을 잃고 다시 제안까지 N번 보면 끝낸다")
    ap.add_argument("--scan", action="store_true", help="시작할 때 cmd/scan을 보낸다(승인 대기 중이면 먼저 거부). 팔이 움직인다")
    ap.add_argument("--operator", default="lab")
    ap.add_argument("--dense", action="store_true", help="world/live·map·arm/status를 바뀌지 않아도 모두 남긴다")
    ap.add_argument("--out", default="data/retarget/run.jsonl")
    ap.add_argument("--summary", help="남긴 시각표로 요약만 낸다")
    a = ap.parse_args()
    if a.summary:
        print(json.dumps(summary(Path(a.summary)), ensure_ascii=False, indent=1))
        sys.exit(0)
    record(a)
