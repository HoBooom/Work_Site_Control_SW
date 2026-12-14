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

화각 칸 다시 보기(ADR 0028, reality/live_world.py): 둘러보기 지도(world, retained)를 받아 두고, 장마다 카메라 자세를 정해
그 화각 안 칸만 새 영상으로 다시 본 결과를 world/live(retain)로 함께 낸다. 자세는 차례로
  관절 각(arm/status.joints_deg가 모델 관절 이름일 때) → 둘러보기 시작 자세(data/scans/<map_id>/views.jsonl 첫 시점 + 그때 영상과 견줌)
  → 가상 팔 진짜 자세(arm/depth, --depth sim: 렌더러 깊이도 이것을 쓴다)
  uv run --project sim python reality/live.py --broker localhost --site weld-lab --cell so101-1 --depth sim   # 맥, 가상 팔(./init.sh sim)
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
import live_world as LW  # noqa: E402

MODEL_JOINTS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll")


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


class Rewatch:
    """화각 칸 다시 보기(ADR 0028)의 바깥쪽: 지도·자세·깊이를 모아 LiveWorld에 넘긴다"""

    def __init__(self, a, log=print):
        from world import BasePlace  # noqa: PLC0415
        self.a, self.log = a, log
        self.place = BasePlace.load(a.site, a.cell)
        self.lw = LW.LiveWorld(self.place)
        self.lock = threading.Lock()
        self.world: dict | None = None
        self.status: dict | None = None      # 마지막 arm/status(+ _t 받은 시각)
        self.sim: list[tuple[float, dict]] = []  # 가상 팔 arm/depth(받은 시각, 메시지) 최근 몇 개
        self.home: dict | None = None        # {joints, rgb, rig}
        self.target: dict | None = None      # 지도의 용접 대상(world.objects의 kind target). world/target을 낼 때 쓴다(ADR 0031)
        self.last_note = ""

    def on_world(self, msg: dict) -> None:
        with self.lock:
            if not self.lw.set_world(msg):
                return
            self.home = self._load_home(str(msg.get("map_id") or ""))
            self.target = next((o for o in msg.get("objects") or [] if o.get("kind") == "target"), None)
        self.log("지도 받음(화각 다시 보기):", msg.get("map_id"), f"물체 {len(msg.get('objects') or [])}",
                 "시작 자세 있음" if self.home else "시작 자세 없음(관절 각·가상 팔 자세로만)")

    def _load_home(self, map_id: str) -> dict | None:
        d = ROOT / self.a.scans / map_id
        if not (d / "views.jsonl").exists():
            return None
        views = [json.loads(x) for x in (d / "views.jsonl").read_text().splitlines() if x.strip()]
        home = next((v for v in views if v.get("ring") == "home" and (d / f"{int(v.get('seq') or 0):03d}.jpg").exists()), None)
        if home is None or not home.get("joints_deg"):
            return None
        import recon as RC  # noqa: PLC0415
        rig = None
        mp = d / "map_v2.json"
        if mp.exists():
            try:
                rj = json.loads(mp.read_text()).get("rig")
                rig = RC.Rig.from_json(rj) if rj and "params" in rj else None
            except (ValueError, KeyError):
                rig = None
        rig = rig or RC.real_rig(d)
        rgb = np.array(Image.open(d / f"{int(home.get('seq') or 0):03d}.jpg").convert("RGB"))
        return {"joints": home["joints_deg"], "rgb": rgb, "rig": rig}

    def on_status(self, msg: dict) -> None:
        with self.lock:
            self.status = dict(msg, _t=time.time())

    def on_sim(self, msg: dict) -> None:
        with self.lock:
            self.sim = (self.sim + [(time.time(), msg)])[-6:]

    def sim_for(self, t_frame: float) -> dict | None:
        """영상 짝의 가상 팔 깊이·자세(받은 시각이 가장 가까운 것, 0.4초 안)"""
        with self.lock:
            best = min(self.sim, key=lambda x: abs(x[0] - t_frame), default=None)
        return best[1] if best and abs(best[0] - t_frame) < 0.4 else None

    def pose(self, rgb: np.ndarray, t_frame: float, sim: dict | None):
        """(T 카메라→밑동, 카메라, 자세 출처, 덧붙일 숫자) 또는 (None, 상태, 까닭)"""
        h, w = rgb.shape[:2]
        if sim is not None:
            from kinematics import GL_TO_CV, quat_to_R  # noqa: PLC0415
            c = sim["camera"]
            x, y, z, ww = c["orientation_xyzw"]
            T = np.eye(4)
            T[:3, :3] = self.place.R.T @ quat_to_R([ww, x, y, z]) @ GL_TO_CV
            T[:3, 3] = self.place.to_base(np.array(c["position_mm"], float))[0]
            return T, LW.Pinhole(w, h, float(c["fov_deg"])), "sim", {}
        with self.lock:
            st, home = self.status, self.home
        q = (st or {}).get("joints_deg") or {}
        if st and time.time() - st["_t"] < 1.5 and all(k in q for k in MODEL_JOINTS) and home is not None:
            rig = home["rig"]
            return rig.pose(q), LW.RigCam(rig, w, h), "joints", {}
        if home is None:
            return None, "no_pose", "관절 각이 없고 이 지도의 둘러보기 시작 자세도 모른다"
        if st and st.get("phase") in ("running", "scanning") and time.time() - st["_t"] < 3:
            return None, "no_pose", f"팔이 움직이는 중({st.get('phase')})인데 관절 각을 모델 각으로 받지 못했다"
        score, shift = LW.pose_score(rgb, home["rgb"])
        extra = {"pose_score": round(max(-1.0, min(1.0, score)), 3)}
        if score < self.a.pose_min or shift > 6:
            return None, "pose_mismatch", f"시작 자세 영상과 다르다(닮음 {score:.2f}, 어긋남 {shift:.0f}px): 팔이 움직였다고 보고 칸을 고치지 않는다"
        rig = home["rig"]
        return rig.pose(home["joints"]), LW.RigCam(rig, w, h), "home", extra

    def step(self, rgb: np.ndarray, depth: np.ndarray | None, t_frame: float, depth_source: str, sim: dict | None) -> dict:
        ts = int(t_frame * 1000)
        if self.lw.grid is None:
            return self.lw.base_body(ts, "no_world", "둘러보기 지도(world)를 아직 받지 못했다")
        got = self.pose(rgb, t_frame, sim)
        if got[0] is None:
            body = self.lw.base_body(ts, got[1], got[2])
            for c in body["changes"]:
                c["in_view"] = False
            return body
        T, cam, src, extra = got
        if sim is not None:
            depth = np.asarray(Image.open(io.BytesIO(__import__("base64").b64decode(sim["depth_png"]))), np.float32)
            depth[depth <= 0] = np.nan
            return self.lw.step(rgb, depth, cam, T, ts, scaled=True, pose_source=src, depth_source="sim-render", stats=extra)
        # 실물: 우리 끝단(막대)이 찍힌 픽셀은 깊이에서 뺀다(ADR 0035의 가림판). 그대로 두면 막대가 '새로 생김'이 된다(2026-12-13 실물: 150mm)
        if depth is not None:
            tm = self._tool_mask(depth.shape)
            if tm is not None:
                depth = depth.copy()
                depth[tm] = np.nan
        return self.lw.step(rgb, depth, cam, T, ts, pose_source=src, depth_source=depth_source, stats=extra)

    def _tool_mask(self, shape) -> np.ndarray | None:
        """끝단 가림판(reality/tool_view.json)을 깊이 영상 크기로. 없으면 None. 한 번만 읽는다"""
        if not hasattr(self, "_tm"):
            self._tm = {}
            try:
                import recon as RC  # noqa: PLC0415
                tv = RC.load_tool_view()
                self._tm["src"] = None if tv is None else tv["mask"]
            except Exception:  # noqa: BLE001  가림판을 못 읽으면 가리지 않는다
                self._tm["src"] = None
        src = self._tm.get("src")
        if src is None:
            return None
        key = tuple(shape[:2])
        if key not in self._tm:
            m = Image.fromarray(src.astype(np.uint8) * 255).resize((key[1], key[0]), Image.NEAREST)
            self._tm[key] = np.asarray(m) > 127
        return self._tm[key]


class Live:
    def __init__(self, a):
        import depth as D
        self.a = a
        self.model = None if a.depth == "sim" else D.make(a.depth, a.fov)
        self.rw = Rewatch(a, log) if a.rewatch else None
        self.last_depth = None
        self.ks = KSmooth()
        self.scene = LiveScene(cell_place(a.site, a.cell), Config(baseline_mm=a.baseline_mm),
                               depth_source={"flat": "mock", "sim": "sim-render"}.get(a.depth, "mono-depth"))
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
            if self.rw is not None:
                for t in ("world", "arm/status", "arm/depth"):
                    c.subscribe(self.base + t, qos=0)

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
            if self.rw is not None and name in ("world", "arm/status", "arm/depth"):
                try:
                    msg = json.loads(m.payload)
                except ValueError:
                    return
                if name == "world" and msg.get("phase") == "ready":
                    threading.Thread(target=self.rw.on_world, args=(msg,), daemon=True).start()  # 큰 지도는 받는 줄을 막지 않게
                elif name == "arm/status":
                    self.rw.on_status(msg)
                elif name == "arm/depth":
                    self.rw.on_sim(msg)

        c.on_connect, c.on_message = on_connect, on_message
        c.reconnect_delay_set(1, 5)
        c.connect_async(host, int(port or 1883), keepalive=15)
        c.loop_start()
        self.c = c

    def publish_live(self, body: dict) -> None:
        self.c.publish(self.base + "world/live", json.dumps(body, ensure_ascii=False), qos=0, retain=True)

    def publish_target(self, wl: dict) -> None:
        """대상이 제자리에 있나(world/target, ADR 0031): 상태가 바뀔 때와 5초마다. 서버가 lost를 받으면 다시 둘러보기를 시킨다"""
        if not wl.get("map_id") or wl["map_id"] == "none":
            return
        tg = LW.target_status(self.rw.target, wl, self.rw.lw)
        key, now = (wl["map_id"], tg["status"]), time.time()
        prev = getattr(self, "_tg", None)
        if prev is None or prev[0] != key:
            self._tg = prev = (key, int(wl["ts"]), 0.0)
            log(f"대상 {tg['status']}: {tg.get('label') or tg.get('object_id') or '-'}"
                + (f" 확정까지 {int(wl['ts']) - tg['lost_ts']}ms" if tg["status"] == "lost" else ""))
        if now - prev[2] < 5.0:
            return
        self._tg = (key, prev[1], now)
        body = dict(v=1, ts=int(wl["ts"]), map_id=wl["map_id"], since_ts=prev[1], **tg)
        if wl.get("depth_source"):
            body["depth_source"] = str(wl["depth_source"])[:80]
        self.c.publish(self.base + "world/target", json.dumps(body, ensure_ascii=False), qos=1, retain=True)

    def publish(self, body: dict, t_frame: float) -> None:
        payload = dict(v=1, ts=int(t_frame * 1000), **body)
        self.c.publish(self.base + "map", json.dumps(payload, ensure_ascii=False), qos=0, retain=True)

    # ── 한 장 ──
    def process(self, jpg: bytes, t_frame: float, plan: dict | None):
        rgb = np.array(Image.open(io.BytesIO(jpg)).convert("RGB"))
        self.last_rgb = rgb
        t0 = time.time()
        if self.model is None:  # 가상 팔: 렌더러 깊이(mm → m)
            sim = self.rw.sim_for(t_frame) if self.rw else None
            self.last_sim = sim
            if sim is None:
                return None
            d = np.asarray(Image.open(io.BytesIO(__import__("base64").b64decode(sim["depth_png"]))), np.float32) / 1000.0
            from depth import K_from_fov  # noqa: PLC0415
            K = K_from_fov(rgb.shape[1], rgb.shape[0], float(sim["camera"]["fov_deg"]))
        else:
            d, K = self.model(rgb)
            K = self.ks(K)
        self.last_depth = d
        t1 = time.time()
        path = plan_px(plan, (rgb.shape[1], rgb.shape[0]), time.time(), self.a.plan_hold_s)
        r = self.scene.step(rgb, d, K, path, now=t_frame, model_version=getattr(self.model, "version", "sim-render"))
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
            sim_missing = self.model is None and getattr(self, "last_sim", None) is None
            if self.rw is not None and getattr(self, "last_rgb", None) is not None and not sim_missing:
                try:
                    sim = getattr(self, "last_sim", None) if self.model is None else None
                    wl = self.rw.step(self.last_rgb, None if self.model is None else self.last_depth, fr[1],
                                      getattr(self.model, "version", "sim-render"), sim)
                    self.publish_live(wl)
                    self.publish_target(wl)
                    if time.time() - getattr(self, "_wl_log", 0) > 5:
                        self._wl_log = time.time()
                        stt = wl.get("stats") or {}
                        log(f"화각 다시 보기 {wl['status']} 자세 {wl.get('pose_source', '-')} 본 칸 {(wl.get('view') or {}).get('seen', 0)} "
                            f"바뀜 {[(c['kind'], round(c['area_mm2'])) for c in wl['changes']]} 배율 {stt.get('align_scale')} "
                            f"오차 {stt.get('align_err_mm')}mm 닮음 {stt.get('pose_score')} {stt.get('ms')}ms {wl.get('message', '')}")
                except Exception as e:  # 다시 보기가 깨져도 장면(map)은 이어 간다
                    log("화각 다시 보기 실패:", repr(e))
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
    ap.add_argument("--depth", default="mapanything", choices=["mapanything", "da3-mono", "flat", "sim", "depthpro2-s", "depthpro2-b"],
                    help="sim = 가상 팔이 arm/depth로 주는 렌더러 깊이(맥 Mock, ./init.sh sim). depthpro2-* = Apple Depth Pro 2"
                         "(Spark ~/env_dp2, 연구용. 초점거리는 --fov로 준다: 실물 50.8)")
    ap.add_argument("--no-rewatch", dest="rewatch", action="store_false", help="화각 칸 다시 보기(world/live, ADR 0028)를 끈다")
    ap.add_argument("--scans", default="data/scans", help="둘러보기 저장 폴더(저장소 기준). 시작 자세 관절·영상을 여기서 읽는다")
    ap.add_argument("--pose-min", type=float, default=0.25, help="시작 자세 영상과의 닮음이 이보다 낮으면 팔이 움직였다고 본다")
    ap.add_argument("--fov", type=float, default=63.0, help="세로 화각(도). K를 내지 않는 모델(da3-mono, flat, depthpro2-*)에만. 실물 보정 값은 50.8")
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
