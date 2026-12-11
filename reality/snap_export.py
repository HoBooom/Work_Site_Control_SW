"""화면 한 벌을 그대로 떠 둔다(지도 비교 화면 /admin?view=compare 용, ADR 0031).

브로커에서 한 셀의 화면 토픽(world·world/photo·world/splat·world/live·world/look·world/target·map·arm/status·arm/frame)의
마지막 값을 받아 data/snaps/<이름>/에 둔다. 듣기만 한다. 현장 대시보드가 ?snap=<이름>으로 브로커 대신 이것을 읽어 같은 화면을 그린다.

  uv run --project sim python reality/snap_export.py --broker <MIC>:1883 --name live-b --title "실시간 Depth Pro 2 B" --seconds 8
  … --metrics '{"초당 장면": 4.0, "지연(ms)": 436}'      # 비교 표에 낼 숫자
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOPICS = ("world", "world/photo", "world/splat", "world/live", "world/look", "world/target", "world/weld", "map", "arm/status", "arm/frame")


def main() -> None:
    import paho.mqtt.client as mqtt  # noqa: PLC0415

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--broker", default="localhost:1883")
    ap.add_argument("--site", default="ship-block")
    ap.add_argument("--cell", default="spider-1")
    ap.add_argument("--name", required=True)
    ap.add_argument("--title", default="")
    ap.add_argument("--group", default="", help="비교 화면에서 묶을 이름(예: 지도, 실시간)")
    ap.add_argument("--note", default="")
    ap.add_argument("--metrics", default="{}", help="비교 표에 낼 숫자(JSON 객체)")
    ap.add_argument("--only", nargs="*", default=None, help="이 토픽만(기본: 모두)")
    ap.add_argument("--base", default=None, help="먼저 이 스냅샷의 파일을 깔고, 새로 받은 토픽만 덮는다(지도는 그대로 두고 실시간만 바꿀 때)")
    ap.add_argument("--seconds", type=float, default=6.0)
    ap.add_argument("--out", default="data/snaps")
    a = ap.parse_args()
    host, _, port = a.broker.partition(":")
    base = f"innoworks/{a.site}/{a.cell}/"
    got: dict[str, tuple[bytes, float]] = {}

    def on_connect(c, *_):
        for t in (a.only or TOPICS):
            c.subscribe(base + t, qos=0)

    def on_message(_c, _u, m):
        if m.payload:
            got[m.topic[len(base):]] = (bytes(m.payload), time.time())

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    c.on_connect, c.on_message = on_connect, on_message
    c.connect(host, int(port or 1883), 30)
    c.loop_start()
    time.sleep(a.seconds)
    c.loop_stop()
    d = ROOT / a.out / a.name
    d.mkdir(parents=True, exist_ok=True)
    topics: dict[str, dict] = {}
    if a.base:
        bd = ROOT / a.out / a.base
        for t, it in json.loads((bd / "index.json").read_text())["topics"].items():
            (d / it["file"]).write_bytes((bd / it["file"]).read_bytes())
            topics[t] = it
    for t, (raw, at) in got.items():
        fn = t.replace("/", "_") + (".jpg" if t == "arm/frame" else ".json")
        (d / fn).write_bytes(raw)
        topics[t] = {"file": fn, "at": int(at * 1000), "bytes": len(raw)}
    idx = {"name": a.name, "title": a.title or a.name, "group": a.group, "note": a.note, "site": a.site, "cell": a.cell,
           "captured_at": int(time.time() * 1000), "topics": topics, "metrics": json.loads(a.metrics)}
    w = got.get("world")
    if w:
        wm = json.loads(w[0])
        idx["map_id"] = wm.get("map_id")
    (d / "index.json").write_text(json.dumps(idx, ensure_ascii=False, indent=1))
    lst = ROOT / a.out / "index.json"
    items = [x for x in (json.loads(lst.read_text()) if lst.exists() else []) if x["name"] != a.name]
    items.append({k: idx[k] for k in ("name", "title", "group", "note", "captured_at", "metrics")} | {"map_id": idx.get("map_id")})
    lst.write_text(json.dumps(items, ensure_ascii=False, indent=1))
    print(a.name, {t: v["bytes"] for t, v in topics.items()})


if __name__ == "__main__":
    main()
