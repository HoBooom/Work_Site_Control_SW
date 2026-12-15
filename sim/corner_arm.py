"""가상 코너 팔(ADR 0053): 실물 팔(MIC 브리지)과 Spark(지도 · 코너 찾기) 자리를 대신해, 관제 서버가 실물과 같은 길로 돈다.

서버·웹은 실물과 구별하지 않는다. 받는 것 · 보내는 것은 실물 브리지와 같은 토픽 · 계약이다.

  받는다   arm/look      바라보기 자세로(순찰의 한 걸음, 쉬는 자세로 돌아가기)
           arm/decision  승인한 구역의 가르친 관절 경로(trace: look_deg → joints_path → return_deg → rest_deg)
           arm/scan      지도 다시 만들기(녹화한 실물 둘러보기를 그대로 다시 돈다)
           arm/stop      멈춤
  보낸다   arm/status(단계 · 진행률 · 관절 각) · arm/joints(초당 10번) · arm/frame(손목 카메라 JPEG)
           world(둘러보기 지도) · world/corners(용접 구역 A·B·C)      ← 실물에서는 Spark가 낸다

움직임은 가르친 관절 각 그대로다(관절 공간에서 이어 간다). 영상 · 지도는 모두 실물 기록(sim/corner_assets, sim/make_corner_assets.py)이다:
둘러보기 녹화의 사진 가운데 지금 관절 각과 가장 가까운 한 장을 보낸다. 구역 C를 용접할 때는 실물 C 용접 영상을 진행에 맞춰 보낸다.
그 밖의 구역은 가까운 사진의 막대 끝에 아크광을 그려 넣는다(실물 브리지도 아크광은 그려 넣는다).
구역은 지도의 프레임 아래 마디를 가르친 이름(A·B·C)에 맞춘 것이다: 이 프로그램은 이음새를 인식하지 않는다(world/corners.weights = "sim-replay").

  sim/.venv/bin/python -u sim/corner_arm.py                       # 사이트 ship-block, 셀 spider-1
  sim/.venv/bin/python -u sim/corner_arm.py --scan-speed 1        # 지도 다시 만들기를 실물 빠르기로(69초)
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import math
import queue
import random
import signal
import time
import uuid
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
JOINTS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll")
TICK = 0.05
TIP_PX = (292, 189)  # 손목 카메라 원본(480×300으로 줄인 것)에서 막대 끝 자리. 막대가 카메라에 붙어 있어 늘 같다
STOP = False


def log(*a):
    print(time.strftime("%H:%M:%S"), "[가상 팔]", *a, flush=True)


def now_ms() -> int:
    return int(time.time() * 1000)


def wrap(q) -> list[float]:
    """손목 돌림은 2872° 같은 값으로 읽힌다: -180~180으로"""
    out = [float(v) for v in q]
    out[4] = (out[4] + 180.0) % 360.0 - 180.0
    return out


class Mqtt:
    def __init__(self, host: str, port: int, site: str, cell: str):
        import paho.mqtt.client as mqtt

        self.base = f"innoworks/{site}/{cell}/"
        self.inbox: queue.Queue = queue.Queue()
        self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"corner-arm-{cell}-{uuid.uuid4().hex[:4]}")
        self.c.on_connect = self._on_connect
        self.c.on_message = lambda _c, _u, m: self.inbox.put((m.topic[len(self.base):], m.payload))
        self.c.reconnect_delay_set(1, 5)
        self.c.connect_async(host, port, keepalive=10)
        self.c.loop_start()
        self.on_up = lambda: None

    def _on_connect(self, c, _u, _f, rc, _p=None):
        log("MQTT 연결" if rc == 0 else f"MQTT 연결 실패 {rc}")
        for t in ("decision", "stop", "result", "scan", "look"):
            c.subscribe(self.base + "arm/" + t, qos=1)
        self.on_up()

    def send(self, name: str, body: dict, qos: int = 0, retain: bool = False) -> None:
        self.c.publish(self.base + name, json.dumps(dict(v=1, ts=now_ms(), **body), ensure_ascii=False), qos=qos, retain=retain)

    def raw(self, name: str, buf: bytes) -> None:
        self.c.publish(self.base + name, buf, qos=0)

    def messages(self):
        out = []
        while True:
            try:
                name, raw = self.inbox.get_nowait()
            except queue.Empty:
                return out
            try:
                out.append((name.removeprefix("arm/"), json.loads(raw)))
            except ValueError:
                pass

    def close(self) -> None:
        self.c.loop_stop()
        self.c.disconnect()


class Assets:
    """실물 기록 묶음(sim/corner_assets)"""

    def __init__(self, root: Path, paths: Path, zones: Path):
        self.world = json.loads((root / "world.json").read_text())
        scan = json.loads((root / "scan.json").read_text())
        self.scan_s = float(scan["duration_s"])
        self.track = np.array([[r[0]] + wrap(r[1:6]) for r in scan["track"]], float)  # t, q0..q4
        self.rest = [round(v, 2) for v in self.track[0, 1:6]]
        # 사진: (관절 4개, JPEG). 둘러보기 사진은 찍은 때의 관절 각을 붙인다
        self.shots: list[tuple[float, bytes]] = []
        q, jpg = [], []
        for f in scan["frames"]:
            b = (root / f["file"]).read_bytes()
            self.shots.append((float(f["t_s"]), b))
            q.append(self.track_at(float(f["t_s"]))[:4])
            jpg.append(b)
        for f in json.loads((root / "jog.json").read_text())["frames"]:
            q.append(f["deg"][:4])
            jpg.append((root / f["file"]).read_bytes())
        self.q, self.jpg = np.array(q, float), jpg
        self.weld_c: list[bytes] = []
        self.weld_c_meta = {}
        if (root / "weld-C.json").exists():
            self.weld_c_meta = json.loads((root / "weld-C.json").read_text())
            self.weld_c = [p.read_bytes() for p in sorted((root / "weld-C").glob("*.jpg"))]
        self.taught = json.loads(paths.read_text())
        self.zones = (json.loads(zones.read_text()).get("zones") or {}) if zones.exists() else {}
        self.zone_dir = zones.parent

    def track_at(self, t: float) -> list[float]:
        tr = self.track
        return [float(np.interp(t, tr[:, 0], tr[:, k])) for k in range(1, 6)]

    def nearest(self, q) -> bytes:
        d = ((self.q - np.array(q[:4], float)) ** 2).sum(axis=1)
        return self.jpg[int(d.argmin())]

    def shot_at(self, t: float) -> bytes:
        k = min(range(len(self.shots)), key=lambda i: abs(self.shots[i][0] - t))
        return self.shots[k][1]

    def corners(self, map_id: str) -> dict:
        """지도의 프레임 아래 마디 → 가르친 구역 이름. 밑동에서 본 방위가 가르친 바라보기 자세의 밑동 각(부호 반대)과 가장 가까운 것"""
        w = self.world
        base, frame = w["base_mm"], w.get("frame") or {"bars": [], "joints": []}
        bars = {b["id"]: b for b in frame["bars"]}
        low = [j for j in frame["joints"] if j["id"].endswith("-bottom")]
        names, out = dict(self.taught), []
        for j in low:
            at = j["at_mm"]
            bearing = math.degrees(math.atan2(at[1] - base[1], at[0] - base[0]))
            if not names:
                break
            cid = min(names, key=lambda c: abs(-float(names[c]["look_deg"][0]) - bearing))
            names.pop(cid)
            z = self.zones.get(cid) or {}
            lens = z.get("arms_mm") or [30, 24]
            ends = []
            bot, leg = bars.get("bottom"), bars.get(f"leg-{j['id'][:-7]}")
            if bot:  # 아래 가로대를 따라 가운데 쪽으로
                mid = [(bot["a_mm"][i] + bot["b_mm"][i]) / 2 for i in range(3)]
                ends.append(mid)
            if leg:  # 다리를 따라
                ends.append(leg["b_mm"])
            arms = []
            for k, e in enumerate(ends):
                d = [e[0] - at[0], e[1] - at[1]]
                n = math.hypot(*d) or 1.0
                L = float(lens[k] if k < len(lens) else 25)
                arms.append({"dir_deg": round(math.degrees(math.atan2(d[1], d[0])), 1), "length_mm": L,
                             "end_mm": [round(at[0] + d[0] / n * L, 1), round(at[1] + d[1] / n * L, 1), round(at[2], 1)]})
            c = {"id": cid, "found": True, "node_mm": [round(float(v), 1) for v in at], "moved_mm": 0.0, "score": 1.6, "arms": arms}
            photo = self.zone_dir / f"{cid}.jpg"
            if photo.exists():
                c["thumb"] = {"seq": int(z.get("seq") or 0), "size": [600, 400], "jpg_b64": base64.b64encode(photo.read_bytes()).decode()}
            out.append(c)
        out.sort(key=lambda c: c["id"])
        return {"map_id": map_id, "status": "ok" if out else "none", "frame_size": [960, 600], "corners": out, "weights": "sim-replay", "elapsed_ms": 0}


def arc_frame(jpg: bytes, k: float) -> bytes:
    """사진의 막대 끝에 아크광을 그려 넣는다(k 0~1 세기, 깜박임)"""
    img = Image.open(io.BytesIO(jpg)).convert("RGB")
    glow = Image.new("RGB", img.size, (0, 0, 0))
    d = ImageDraw.Draw(glow)
    x, y = TIP_PX
    for r, c in ((46, (60, 80, 150)), (26, (150, 180, 255)), (11, (255, 255, 255))):
        r = r * (0.75 + 0.5 * k)
        d.ellipse([x - r, y - r, x + r, y + r], fill=c)
    for _ in range(7):  # 불티
        a, L = random.uniform(0, 2 * math.pi), random.uniform(20, 70) * (0.6 + k)
        d.line([x, y, x + L * math.cos(a), y + L * math.sin(a)], fill=(255, 220, 150), width=1)
    glow = glow.filter(ImageFilter.GaussianBlur(7))
    out = Image.fromarray(np.clip(np.asarray(img, np.int16) * 0.72 + np.asarray(glow, np.int16) * 1.6, 0, 255).astype(np.uint8))
    buf = io.BytesIO()
    out.save(buf, format="JPEG", quality=72)
    return buf.getvalue()


class CornerArm:
    def __init__(self, a):
        self.a = a
        self.as_ = Assets(Path(a.assets), Path(a.paths), Path(a.zones))
        self.m = Mqtt(a.broker, a.port, a.site, a.cell)
        self.q = list(self.as_.rest)
        self.phase, self.msg, self.step, self.progress = "searching", None, None, None
        self.task: str | None = None
        self.plan: str | None = None
        self.job = None  # 지금 하는 움직임(제너레이터)
        self.stop_req: str | None = None
        self.frame_src = None  # 지금 보낼 영상을 고르는 함수(없으면 관절 각에 가장 가까운 사진)
        self.timers: list[tuple[float, object]] = []
        self.map_id = self.as_.world["map_id"]
        self.t_status = self.t_joints = self.t_frame = 0.0
        self.m.on_up = self.announce

    # ── 보내기 ──
    def joints(self) -> dict:
        return {n: round(float(v), 2) for n, v in zip(JOINTS, self.q)}

    def status(self, force: bool = False) -> None:
        t = time.time()
        if not force and t - self.t_status < 0.4:
            return
        self.t_status = t
        body = {"phase": self.phase, "joints_deg": self.joints(), "laser": "none", "servo": "ready"}
        if self.task and self.phase in ("running", "done", "failed", "stopped"):
            body["task_id"] = self.task
            if self.plan:
                body["plan_id"] = self.plan
        for k, v in (("progress", self.progress), ("step", self.step), ("message", self.msg)):
            if v is not None:
                body[k] = round(v, 3) if k == "progress" else str(v)[:64 if k == "step" else 500]
        self.m.send("arm/status", body, qos=1 if force else 0)

    def set_phase(self, phase: str, msg: str | None = None, step: str | None = None, progress: float | None = None) -> None:
        if phase != self.phase:
            log(phase, msg or step or "")
        self.phase, self.msg, self.step, self.progress = phase, msg, step, progress
        self.status(force=True)

    def beat(self) -> None:
        """한 틱: 관절 각(초당 10번) · 상태 · 영상"""
        t = time.time()
        moving = self.job is not None
        if t - self.t_joints >= (0.1 if moving else 0.5):
            self.t_joints = t
            self.m.send("arm/joints", {"joints_deg": self.joints(), "source": "sim"})
        self.status()
        if t - self.t_frame >= (0.2 if moving else 0.6):
            self.t_frame = t
            self.m.raw("arm/frame", self.frame_src() if self.frame_src else self.as_.nearest(self.q))

    def announce(self) -> None:
        """붙자마자: 상태, 그리고 미리 만든 지도와 구역(오전에 둘러 둔 것처럼)"""
        self.status(force=True)
        if self.a.premap:
            self.publish_world(self.map_id, 1.0, ready=True)
            self.later(0.5, lambda: self.m.send("world/corners", self.as_.corners(self.map_id), qos=1, retain=True))

    def later(self, s: float, f) -> None:
        self.timers.append((time.time() + s, f))

    def publish_world(self, map_id: str, frac: float, ready: bool) -> None:
        w = dict(self.as_.world)
        w.pop("v", None)
        w.pop("ts", None)
        n = int(w["count"])
        k = n if ready else max(1, int(n * max(0.02, min(1.0, frac)) ** 1.3))
        if k < n:  # 둘러보는 동안: 지금까지 본 만큼만(점은 고정한 순서로 드러난다)
            if not hasattr(self, "_order"):
                rng = np.random.default_rng(7)
                self._order = rng.permutation(n)
                self._pts = np.frombuffer(base64.b64decode(w["points"]), "<i2").reshape(-1, 3)
                self._col = np.frombuffer(base64.b64decode(w["colors"]), np.uint8).reshape(-1, 3) if w.get("colors") else None
            idx = np.sort(self._order[:k])
            w["points"] = base64.b64encode(self._pts[idx].tobytes()).decode()
            if self._col is not None:
                w["colors"] = base64.b64encode(self._col[idx].tobytes()).decode()
            w["count"] = int(k)
            for key in ("frame", "objects", "camera"):
                w.pop(key, None)
            total = int(w.get("views_total") or w["views"])
            w["views"] = max(1, int(total * frac))
            w["view_poses"] = (w.get("view_poses") or [])[: w["views"]]
            if not w["view_poses"]:
                w.pop("view_poses", None)
        w["map_id"], w["phase"] = map_id[:64], "ready" if ready else "scanning"
        self.m.send("world", w, qos=1, retain=True)

    # ── 움직임(제너레이터: 한 번 돌 때마다 한 틱) ──
    def move_to(self, goal, speed: float | None = None, min_s: float = 0.25):
        q0, g = list(self.q), wrap(goal)
        span = max(abs(g[i] - q0[i]) for i in range(4))
        T = max(min_s, span / (speed or self.a.speed))
        t0 = time.time()
        while True:
            k = min(1.0, (time.time() - t0) / T)
            e = k * k * (3 - 2 * k)  # 천천히 떠나 천천히 닿는다
            self.q = [q0[i] + (g[i] - q0[i]) * e for i in range(5)]
            if k >= 1.0:
                return
            yield

    def hold(self, s: float):
        t0 = time.time()
        while time.time() - t0 < s:
            yield

    def look(self, msg: dict):
        q = msg.get("joints_deg") or {}
        label = (msg.get("label") or "대상")[:32]
        if not all(n in q for n in JOINTS):
            return
        self.set_phase("scanning", f"{label} 바라보는 자세로", "look", 0.0)
        yield from self.move_to([q[n] for n in JOINTS])
        self.set_phase("searching", f"{label} 바라보는 중")

    def scan(self, msg: dict):
        """지도 다시 만들기: 녹화한 실물 둘러보기의 관절 각 · 사진을 그대로(빠르기만 바꿔) 다시 돈다. 끝나면 지도와 구역이 나온다"""
        sid = msg["scan_id"]
        self.set_phase("scanning", None, "start", 0.0)
        yield from self.move_to(self.as_.rest)
        dur = self.as_.scan_s
        t0, shown = time.time(), -1
        self.frame_src = lambda: self.as_.shot_at(min(dur, (time.time() - t0) * self.a.scan_speed))
        while True:
            t = (time.time() - t0) * self.a.scan_speed
            if t >= dur:
                break
            self.q = self.as_.track_at(t)
            self.progress, self.step = round(t / dur, 3), f"둘러보기 {int(t / dur * 100)}%"
            k = int(t / dur * 8)
            if k != shown:  # 지도가 점점 쌓인다
                shown = k
                self.publish_world(sid, t / dur, ready=False)
            yield
        self.frame_src = None
        yield from self.move_to(self.as_.rest)
        self.set_phase("searching", None)
        log(f"둘러보기 끝({sid}) → 지도 계산 {self.a.map_s}초")
        self.later(self.a.map_s, lambda: self.publish_world(sid, 1.0, ready=True))
        self.later(self.a.map_s + self.a.corners_s, lambda: self.m.send("world/corners", self.as_.corners(sid), qos=1, retain=True))
        self.map_id = sid

    def weld(self, msg: dict):
        tr = msg["trace"]
        path = [wrap(q) for q in tr["joints_path"]]
        label, corner = (tr.get("label") or "구역")[:32], tr.get("corner")
        self.task, self.plan = msg.get("task_id"), msg.get("plan_id")
        glide, dwell = tr.get("glide") or [], tr.get("dwell_s") or []
        self.set_phase("running", f"{label} 이음선 따라가기", "look", 0.0)
        if tr.get("look_deg"):
            yield from self.move_to(tr["look_deg"])
        n = len(path)
        clip = self.as_.weld_c if corner == "C" else []
        prog = {"k": 0.0, "arc": False}
        if clip:  # 실물 C 용접 영상: 진행에 맞춰
            self.frame_src = lambda: clip[min(len(clip) - 1, int(prog["k"] * len(clip)))]
        else:  # 가까운 사진 + 그려 넣은 아크광
            self.frame_src = lambda: arc_frame(self.as_.nearest(self.q), random.random()) if prog["arc"] else self.as_.nearest(self.q)
        for i, q in enumerate(path):
            on = i < len(glide) and glide[i] is not None
            prog["arc"] = on
            self.step = "weld" if on or (i < len(dwell) and dwell[i]) else "approach"
            base_s = (float(glide[i]) if on else tr.get("step_ms", 400) / 1000.0) * self.a.weld_slow
            yield from self.move_to(q, speed=60.0, min_s=base_s)
            if i < len(dwell) and dwell[i]:
                yield from self.hold(float(dwell[i]))
            prog["k"] = (i + 1) / n
            self.progress = round(0.03 + 0.94 * prog["k"], 3)
            self.status()
        prog["arc"] = False
        self.step, self.progress = "rest", 0.99
        self.status(force=True)
        if tr.get("return_deg"):
            yield from self.move_to(tr["return_deg"])
        if not clip:
            self.frame_src = None
        if tr.get("rest_deg"):
            yield from self.move_to(tr["rest_deg"])
        self.frame_src = None
        self.set_phase("done", None, None, 1.0)
        yield from self.hold(1.0)
        self.task = self.plan = None
        self.set_phase("searching", f"{label} 이음선 따라가기 끝")

    # ── 받기 ──
    def on_messages(self) -> None:
        for name, msg in self.m.messages():
            resting = self.job is None and self.phase in ("searching", "waiting")
            if name == "stop":
                if self.job is not None:
                    self.stop_req = f"정지 명령({msg.get('reason')})"
            elif name == "look":
                if resting:
                    self.job = self.look(msg)
                else:
                    log("바라보기 자세 거절:", self.phase)
                    self.status(force=True)
            elif name == "scan":
                if resting:
                    self.job = self.scan(msg)
                else:
                    log("둘러보기 거절:", self.phase)
                    self.status(force=True)
            elif name == "decision" and msg.get("approve") and msg.get("trace"):
                if resting:
                    self.job = self.weld(msg)
                else:
                    self.m.send("arm/status", {"phase": "failed", "task_id": msg.get("task_id"), "message": f"이음선 경로를 받을 수 없다({self.phase})"}, qos=1)

    def loop(self) -> None:
        log(f"사이트 {self.a.site} · 셀 {self.a.cell} · 지도 {self.map_id} · 사진 {len(self.as_.jpg)}장 · C 용접 영상 {len(self.as_.weld_c)}장")
        while not STOP:
            t = time.time()
            self.on_messages()
            for when, f in [x for x in self.timers if x[0] <= t]:
                self.timers.remove((when, f))
                f()
            if self.job is not None:
                if self.stop_req:
                    why, self.stop_req = self.stop_req, None
                    self.job.close()
                    self.job, self.frame_src = None, None
                    if self.phase == "running":
                        self.set_phase("stopped", why)
                        self.job = self._after_stop()
                    else:
                        self.set_phase("searching", why)
                else:
                    try:
                        next(self.job)
                    except StopIteration:
                        self.job = None
            self.beat()
            time.sleep(max(0.0, TICK - (time.time() - t)))
        self.set_phase("searching", "가상 팔 종료")
        self.m.close()

    def _after_stop(self):
        yield from self.hold(1.0)
        self.task = self.plan = None
        self.set_phase("searching", "멈춘 자리")


def make_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="가상 코너 팔: 실물 팔 · Spark 자리에서 실물 기록을 재생한다(ADR 0053)")
    ap.add_argument("--broker", default="localhost")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--site", default="ship-block")
    ap.add_argument("--cell", default="spider-1")
    ap.add_argument("--assets", default=str(HERE / "corner_assets"))
    ap.add_argument("--paths", default=str(ROOT / "tools" / "scan-upper-view" / "jogdab-20261212" / "ABC_final.json"), help="구역마다 가르친 경로(서버의 WELD_CORNER_PATHS와 같은 파일)")
    ap.add_argument("--zones", default=str(ROOT / "frontend" / "public" / "corner" / "zones.json"), help="구역 카드 사진 · 이음새 길이")
    ap.add_argument("--speed", type=float, default=45.0, help="관절 빠르기(도/초)")
    ap.add_argument("--scan-speed", type=float, default=2.5, help="지도 다시 만들기: 녹화한 둘러보기(69초)를 몇 배로 돌릴지")
    ap.add_argument("--map-s", type=float, default=3.0, help="둘러본 뒤 지도가 나올 때까지(실물 Spark는 약 3분)")
    ap.add_argument("--corners-s", type=float, default=1.5, help="지도 뒤 구역이 나올 때까지(실물 약 5초)")
    ap.add_argument("--weld-slow", type=float, default=2.2, help="용접 경로 한 점에 머무는 시간 배율")
    ap.add_argument("--no-premap", dest="premap", action="store_false", help="시작할 때 미리 만든 지도 · 구역을 내지 않는다(둘러보기부터)")
    return ap


def main() -> None:
    global STOP
    a = make_parser().parse_args()

    def bye(*_):
        global STOP
        STOP = True

    signal.signal(signal.SIGINT, bye)
    signal.signal(signal.SIGTERM, bye)
    CornerArm(a).loop()


if __name__ == "__main__":
    main()
