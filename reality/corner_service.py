"""둘러보기가 끝나면 프레임 코너(A·B·C …)를 찾아 world/corners로 낸다(ADR 0044, Spark).

  world.py가 둘러보기 지도를 끝내면(world, phase ready) 그 둘러보기 폴더(<scans>/<map_id>/)의 가까운·가운데 고리 사진으로
  corner_fit3d.py를 돌린다(이음새 모델 확률 지도에 마디 + 수평 가지 두 개를 3D로 맞춤, 기준 자리 둘레 ±10mm·±5mm).
  찾음 = 마디 점수 ≥ --min-score 이고 가지가 둘 넘게. 각 코너의 가지1 끝 → 마디 → 가지2 끝을 쉬는 자세(둘러보기 seq 0) 영상에
  투영해 path_px로 싣는다(서버가 제안에, 화면이 카메라 위에 그린다). 용접 경로는 여기서 만들지 않는다: 서버가 가르친 경로를 쓴다.

  python reality/corner_service.py --broker <MIC>:1883 --site ship-block --cell spider-1 \
      --scans /home/hobong/welding-hitl/data/scans --weights data/seam-dataset/merged-1213/model/real_seam_unet.pt
  python reality/corner_service.py --replay data/scans/<id> ...   # 한 번 계산해 찍기(--publish면 내기)
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "sim")]

TOPIC = "innoworks/{site}/{cell}/"
# 가르친 A·B·C 마디 둘레(2026-12-13 둘러보기 190634에서 맞춘 자리, 사이트 mm). 프레임을 옮기면 고친다
DEFAULT_CORNERS = "A:242.5,288.5,18;B:259.5,186.5,20;C:367,-186,10"


def log(*x):
    print(time.strftime("%H:%M:%S"), *x, flush=True)


def rest_view(scan: Path) -> dict | None:
    """둘러보기 시작 자세(seq 0, ring home = 쉬는 자세)의 관절 각과 영상 크기"""
    for ln in (scan / "views.jsonl").read_text().splitlines():
        v = json.loads(ln)
        if int(v.get("seq", -1)) == 0:
            return v
    return None


def project_paths(scan: Path, res: dict) -> tuple[dict, list[int] | None]:
    """코너마다 가지1 끝 → 마디 → 가지2 끝을 쉬는 자세 영상(원본 픽셀, 팔 카메라 그대로)에 투영"""
    import recon
    from corner_paths import proj

    v0 = rest_view(scan)
    if v0 is None:
        return {}, None
    rig = recon.real_rig(scan)
    size = v0.get("frame_size") or [960, 600]
    out = {}
    for name, r in res.items():
        arms = r.get("arms") or []
        pts = []
        if arms:
            pts.append(arms[0]["end_mm"])
        pts.append(r["node_mm"])
        if len(arms) > 1:
            pts.append(arms[1]["end_mm"])
        px = [proj(rig, v0["joints_deg"], np.array(p, float)) for p in pts]
        if all(p is not None for p in px) and len(px) >= 2:
            out[name] = [[round(float(p[0]), 1), round(float(p[1]), 1)] for p in px]
    return out, [int(size[0]), int(size[1])]


def fit(scan: Path, a) -> dict:
    """corner_fit3d.py를 돌려 world/corners 몸통을 만든다"""
    t0 = time.time()
    with tempfile.TemporaryDirectory() as td:
        out = Path(a.out_dir) / scan.name if a.out_dir else Path(td)
        cmd = [sys.executable, "-u", str(HERE / "corner_fit3d.py"), str(scan), "--weights", a.weights, "--corners", a.corners,
               "--out", str(out), "--max-views", str(a.max_views)]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=a.timeout)
        if p.returncode != 0:
            raise RuntimeError((p.stderr or p.stdout).strip().splitlines()[-1][:400] if (p.stderr or p.stdout) else f"종료 {p.returncode}")
        res = json.load(open(out / "fit3d.json"))["corners"]
    px, size = project_paths(scan, res)
    corners = []
    for name, r in res.items():
        arms = [x for x in r.get("arms") or [] if x.get("length_mm", 0) >= a.min_arm_mm]
        found = r["node_score"] >= a.min_score and len(arms) >= 2
        c = {"id": name, "found": bool(found), "node_mm": r["node_mm"], "moved_mm": r["moved_mm"], "score": r["node_score"],
             "views": len(r.get("views") or []),
             "arms": [{"dir_deg": x["dir_deg"], "length_mm": x["length_mm"], "score": x["score"], "end_mm": x["end_mm"]} for x in arms]}
        if name in px:
            c["path_px"] = px[name]
        corners.append(c)
        log(f"  {name}: {'찾음' if found else '못 찾음'} 점수 {r['node_score']:.2f}, 옮김 {r['moved_mm']}mm, 가지 {len(arms)}, 시점 {c['views']}")
    body = {"status": "ok" if any(c["found"] for c in corners) else "none", "corners": corners, "weights": Path(a.weights).name,
            "elapsed_ms": int((time.time() - t0) * 1000)}
    if size:
        body["frame_size"] = size
    return body


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--broker", default="localhost:1883")
    ap.add_argument("--site", default="ship-block")
    ap.add_argument("--cell", default="spider-1")
    ap.add_argument("--scans", default="data/scans", help="world.py가 둘러보기를 남기는 폴더(<scans>/<map_id>/views.jsonl)")
    ap.add_argument("--weights", required=True)
    ap.add_argument("--corners", default=DEFAULT_CORNERS)
    ap.add_argument("--min-score", type=float, default=0.6)
    ap.add_argument("--min-arm-mm", type=float, default=12.0)
    ap.add_argument("--max-views", type=int, default=14)
    ap.add_argument("--timeout", type=float, default=300.0)
    ap.add_argument("--out-dir", default="", help="맞춘 그림을 남길 폴더(없으면 지운다)")
    ap.add_argument("--replay", default="", help="둘러보기 폴더 하나를 계산")
    ap.add_argument("--publish", action="store_true", help="--replay 결과도 낸다")
    a = ap.parse_args()

    import paho.mqtt.client as mqtt

    host, port = (a.broker.split(":") + ["1883"])[:2]
    base = TOPIC.format(site=a.site, cell=a.cell)

    def send(c, map_id, body):
        msg = dict(v=1, ts=int(time.time() * 1000), map_id=map_id[:64], **body)
        c.publish(base + "world/corners", json.dumps(msg, ensure_ascii=False), qos=1, retain=True)
        log("world/corners →", map_id, body["status"], [x["id"] for x in body["corners"] if x["found"]])

    if a.replay:
        scan = Path(a.replay)
        body = fit(scan, a)
        print(json.dumps(body, ensure_ascii=False, indent=1))
        if a.publish:
            c = mqtt.Client(client_id=f"corner-replay-{int(time.time()) % 10000}")
            c.connect(host, int(port), 30)
            c.loop_start()
            send(c, scan.name, body)
            time.sleep(1.0)
            c.loop_stop()
        return

    done: set[str] = set()
    busy = threading.Lock()

    def work(c, map_id):
        with busy:
            scan = Path(a.scans) / map_id
            for _ in range(60):  # world.py가 마지막 시점을 쓰기 전일 수 있다
                if (scan / "views.jsonl").exists():
                    break
                time.sleep(1.0)
            log("코너 찾기 시작:", scan)
            try:
                send(c, map_id, fit(scan, a))
            except Exception as e:  # noqa: BLE001
                log("코너 찾기 실패:", e)
                send(c, map_id, {"status": "error", "corners": [], "message": str(e)[:500]})

    def on_msg(c, _u, m):
        try:
            w = json.loads(m.payload)
        except ValueError:
            return
        mid = w.get("map_id")
        if w.get("phase") != "ready" or not mid or mid in done:
            return
        if time.time() * 1000 - int(w.get("ts") or 0) > 10 * 60 * 1000:  # retained로 온 지난 지도는 건너뛴다
            done.add(mid)
            return
        done.add(mid)
        threading.Thread(target=work, args=(c, mid), daemon=True).start()

    c = mqtt.Client(client_id=f"corner-service-{int(time.time()) % 10000}")
    c.on_message = on_msg
    c.on_connect = lambda c, *_: c.subscribe(base + "world", qos=1)
    c.connect(host, int(port), 30)
    log("코너 찾기 서비스:", base + "world", "→", base + "world/corners", "폴더", a.scans)
    c.loop_forever()


if __name__ == "__main__":
    main()
