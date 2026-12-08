"""실물 카메라 → 실시간 세계(ADR 0018). 브로커에서 팔 카메라 영상(arm/frame)을 받아 깊이 모델·레이저로 장면을 세우고
map(phase live)으로 다시 낸다. 관제 화면 /live가 그것을 받아 테슬라 화면처럼 그린다.

어디서 도나: Spark(모델이 Spark에만 있다, ADR 0017). 브로커는 MIC의 것(팔 브리지가 영상을 거기 낸다).
MIC의 팔 브리지(weld-arm-bridge)는 건드리지 않는다. 영상과 경로(arm/plan)를 구독만 한다.

  ~/env_depth/bin/python reality/live.py --broker <MIC 주소> --depth mapanything        # Spark, 실물
  uv run --project sim python reality/live.py --broker localhost --depth flat          # 맥, Mock(모델 없이)
  uv run --project sim python reality/live.py --broker localhost --depth flat --feed tests/reality/data/arm-frame.jpg
                                                                                      # 맥, Mock 카메라까지(영상 한 장을 arm/frame으로 되풀이해 낸다)
  uv run --project sim python reality/live.py --image 장면.jpg --depth flat            # 브로커 없이 한 장

토픽(contracts/docs/README.md): 받는 것 innoworks/{site}/{cell}/arm/frame(JPEG), arm/plan(JSON)
                               내는 것 innoworks/{site}/{cell}/map(JSON, retain). ts는 영상을 받은 시각이다(화면이 지연을 잰다)
"""

from __future__ import annotations

import argparse
import io
import json
import math
import sys
import threading
import time
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

from pipeline import Config, LiveScene  # noqa: E402
from perceive import SitePlace  # noqa: E402


def log(*a) -> None:
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def cell_place(site: str, cell: str) -> SitePlace:
    """작업판 좌표 원점을 셀 자리(site-config의 cell pose)에 둔다. 실물 팔의 자세를 모르니 카메라 바로 아래가 셀 자리다"""
    cfg = json.loads((ROOT / "digital-twin" / "site-config" / f"{site}.json").read_text("utf-8"))
    c = {x["id"]: x for x in cfg["cells"]}[cell]
    return SitePlace(np.array(c["pose"]["position_m"], float) * 1000.0, float(c["pose"].get("yaw_deg", 0.0)))


class KSmooth:
    """모델이 장마다 내는 K는 조금씩 흔들린다. 카메라는 그대로니 지수 평균으로 고르게"""

    def __init__(self, alpha: float = 0.1):
        self.alpha, self.K = alpha, None

    def __call__(self, K: np.ndarray) -> np.ndarray:
        self.K = K.copy() if self.K is None or self.K.shape != K.shape else (1 - self.alpha) * self.K + self.alpha * K
        return self.K


def plan_px(plan: dict | None, wh: tuple[int, int], now: float, hold_s: float) -> np.ndarray | None:
    """arm/plan의 경로 픽셀(그 영상 크기 기준)을 지금 영상 크기로. hold_s보다 오래된 것은 버린다(브리지가 2초마다 다시 낸다)"""
    if not plan or now - plan["_t"] > hold_s or len(plan.get("path_px") or []) < 2:
        return None
    p = np.array(plan["path_px"], float)
    fw, fh = plan.get("frame_size") or wh
    return p * np.array([wh[0] / fw, wh[1] / fh])


class Live:
    def __init__(self, a):
        import depth as D
        self.a = a
        self.model = D.make(a.depth, a.fov)
        self.ks = KSmooth()
        self.scene = LiveScene(cell_place(a.site, a.cell), Config(baseline_mm=a.baseline_mm),
                               depth_source="mono-depth" if a.depth != "flat" else "mock")
        self.base = f"innoworks/{a.site}/{a.cell}/"
        self.lock = threading.Lock()
        self.frame: tuple[bytes, float] | None = None
        self.plan: dict | None = None
        self.n_in = 0

    # ── MQTT ──
    def connect(self):
        import paho.mqtt.client as mqtt
        host, _, port = self.a.broker.partition(":")
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"reality-{self.a.cell}-{int(time.time()) % 10000}")

        def on_connect(c, _u, _f, rc, _p=None):
            log("브로커 연결" if rc == 0 else f"브로커 연결 실패 {rc}", self.a.broker)
            c.subscribe(self.base + "arm/frame", qos=0)
            c.subscribe(self.base + "arm/plan", qos=0)

        def on_message(_c, _u, m):
            name = m.topic[len(self.base):]
            with self.lock:
                if name == "arm/frame":
                    self.frame = (m.payload, time.time())
                    self.n_in += 1
                elif name == "arm/plan":
                    try:
                        self.plan = dict(json.loads(m.payload), _t=time.time())
                    except ValueError:
                        pass

        c.on_connect, c.on_message = on_connect, on_message
        c.reconnect_delay_set(1, 5)
        c.connect_async(host, int(port or 1883), keepalive=15)
        c.loop_start()
        self.c = c

    def publish(self, body: dict, t_frame: float) -> None:
        payload = dict(v=1, ts=int(t_frame * 1000), **body)
        self.c.publish(self.base + "map", json.dumps(payload, ensure_ascii=False), qos=0, retain=True)

    # ── 한 장 ──
    def process(self, jpg: bytes, t_frame: float, plan: dict | None):
        rgb = np.array(Image.open(io.BytesIO(jpg)).convert("RGB"))
        t0 = time.time()
        d, K = self.model(rgb)
        t1 = time.time()
        K = self.ks(K)
        path = plan_px(plan, (rgb.shape[1], rgb.shape[0]), time.time(), self.a.plan_hold_s)
        r = self.scene.step(rgb, d, K, path, now=t_frame, model_version=self.model.version)
        t2 = time.time()
        if r is not None:
            r.info.update(depth_ms=round(1000 * (t1 - t0)), scene_ms=round(1000 * (t2 - t1)))
        return r

    def feed(self, path: str, hz: float = 4.0):
        """Mock 카메라: 영상 한 장을 arm/frame으로 되풀이해 낸다(실물 브리지 자리. 실물 브로커에는 쓰지 않는다)"""
        jpg = Path(path).read_bytes()

        def loop():
            while True:
                self.c.publish(self.base + "arm/frame", jpg, qos=0)
                time.sleep(1.0 / hz)
        threading.Thread(target=loop, daemon=True).start()
        log("Mock 카메라:", path, f"→ {self.base}arm/frame {hz}장/초")

    def run(self):
        self.connect()
        if self.a.feed:
            self.feed(self.a.feed)
        period = 1.0 / self.a.rate
        last_t, last_log, done = 0.0, 0.0, 0
        while True:
            with self.lock:
                fr, plan = self.frame, self.plan
            if fr is None or fr[1] <= last_t:
                time.sleep(0.02)
                if time.time() - last_log > 10 and fr is None:
                    log("영상을 기다린다:", self.base + "arm/frame")
                    last_log = time.time()
                continue
            t_start = time.time()
            last_t = fr[1]
            try:
                r = self.process(fr[0], fr[1], plan)
            except Exception as e:  # 한 장이 깨져도 서비스는 이어 간다
                log("장면 실패:", repr(e))
                time.sleep(0.5)
                continue
            if r is not None:
                self.publish(r.body, fr[1])
                done += 1
                if time.time() - last_log > 5:
                    i = r.info
                    log(f"장면 {done}(받은 영상 {self.n_in}) 깊이 {i['depth_ms']}ms 장면 {i['scene_ms']}ms 지연 {round(1000 * (time.time() - fr[1]))}ms "
                        f"카메라 높이 {i['camera_height_mm']}mm 물체 {i['objects']} 도구 {i['ego']} 대상 {i['target']} "
                        f"레이저 {i['laser_px']} 배율 {i['scale_source']}/{i['scale_how']} 경로 {i['path_from']} 점 {i['points']}")
                    last_log = time.time()
            time.sleep(max(0.0, period - (time.time() - t_start)))


def main() -> None:
    ap = argparse.ArgumentParser(description="실물 카메라 → 실시간 세계(map phase live)")
    ap.add_argument("--broker", default="localhost:1883", help="host[:port]. 실물은 MIC 브로커")
    ap.add_argument("--site", default="ship-block")
    ap.add_argument("--cell", default="spider-1")
    ap.add_argument("--depth", default="mapanything", choices=["mapanything", "da3-mono", "flat"])
    ap.add_argument("--fov", type=float, default=63.0, help="세로 화각(도). K를 내지 않는 모델(da3-mono, flat)에만")
    ap.add_argument("--baseline-mm", type=float, default=28.0, help="레이저-카메라 간격(mm). 실물 보정 뒤 바꾼다")
    ap.add_argument("--rate", type=float, default=3.0, help="초당 장면 수(모델이 느리면 그만큼만)")
    ap.add_argument("--plan-hold-s", type=float, default=4.0)
    ap.add_argument("--image", help="브로커 없이 영상 한 장만 처리한다(요약을 찍는다)")
    ap.add_argument("--feed", help="Mock 카메라: 이 영상을 arm/frame으로 되풀이해 낸다(맥 개발용. 실물 브로커에 쓰지 않는다)")
    ap.add_argument("--out", help="--image와 함께: map 몸통 JSON을 여기에 쓴다")
    a = ap.parse_args()
    if a.feed and not a.broker.startswith(("localhost", "127.")):
        sys.exit("--feed는 맥의 Mock 브로커에서만 쓴다(실물 브로커에 가짜 영상을 내지 않게)")
    live = Live(a)
    if a.image:
        r = live.process(Path(a.image).read_bytes(), time.time(), None)
        if r is None:
            sys.exit("장면을 세우지 못했다(점이 너무 적다)")
        if a.out:
            Path(a.out).write_text(json.dumps(dict(v=1, ts=int(time.time() * 1000), **r.body)))
        print(json.dumps(r.info, ensure_ascii=False))
        return
    live.run()


if __name__ == "__main__":
    main()
