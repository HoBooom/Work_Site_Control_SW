"""가상 팔 브리지(ADR 0015): MuJoCo 속 우리 팔이 젯슨 팔과 같은 MQTT arm/*로 관제 서버와 이야기한다.

서버·웹은 실제 팔과 가상 팔을 구별하지 않는다(ADR 0011 약속 그대로). 시연용이자, 실물이 안 될 때의 대비다.

  1 훑기(searching, step scan k/n)   작업대 위를 여러 시점으로 보며 깊이·이음선 확률을 지도에 쌓는다 → map(retained)
  2 제안(waiting)                    지도에서 찾은 이음선 위로 가서 가까이 본 영상으로 경로(픽셀)를 낸다 → arm/plan 2초마다
  3 실행(running)                    승인받은 경로(사람이 고친 것 포함)를 깊이로 3D로 올려 레이저로 따라간다 → 진행률·관절
  4 끝(done)                         정답 이음선과의 추종 오차를 알린다. 합격·불합격(arm/result)을 받으면 작업물을 옮겨 1부터

  uv run --project sim python sim/bridge.py                                  # 기본: weld-lab 사이트의 첫 셀, 사각 파이프
  uv run --project sim python sim/bridge.py --scene pin --smoke 0.3          # 연결핀, 연기
  uv run --project sim python sim/bridge.py --oracle                         # 학습 모델 대신 정답 마스크(대비용)

토픽·형식: contracts/topics.json(arm_topics, cell_topics map), contracts/schemas/arm-*.schema.json, map.schema.json.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import queue
import signal
import sys
import time
import uuid
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

from demo_scene import DemoScene, densify, disturb  # noqa: E402
from live_map import SeamVote, VoxelMap, quat_xyzw  # noqa: E402
from perception import Perceiver, path_from_prob  # noqa: E402

sys.path.insert(0, str(ROOT / "tools" / "arm-bridge"))
import arm_scan  # noqa: E402  실물 팔과 같은 둘러보기 계획(ADR 0019)

# 팔 둘레 물체(작업 영역 밖, 둘러보기 지도에서 회색 덩어리로 보여야 한다). 반 크기·가운데는 받침 기준 m
CLUTTER = [
    ("cyl", (0.02, 0.035, 0), (0.13, 0.22, 0.035), (0.72, 0.52, 0.32, 1)),  # 원기둥(실물에서 옆에 세워 둔 것 흉내)
    ("box", (0.03, 0.04, 0.025), (0.10, -0.24, 0.025), (0.45, 0.47, 0.52, 1)),  # 상자
    ("box", (0.02, 0.02, 0.06), (0.32, 0.24, 0.06), (0.30, 0.32, 0.36, 1)),  # 기둥
]

# 둘러보기 뒤 둘레 물체를 바꾼다(--change-after-scan, ADR 0028): 원기둥을 작업 자리 옆으로 옮긴다. 지도에는 옛 자리에 있다
CLUTTER_CHANGED = [
    ("cyl", (0.02, 0.035, 0), (0.20, 0.10, 0.035), (0.72, 0.52, 0.32, 1)),
    CLUTTER[1],
    CLUTTER[2],
]

FPS = 10
FRAME_EVERY = 0.2
STATUS_EVERY = 0.5
PLAN_EVERY = 2.0
SCENES = {"pipe": "scene_pipe", "pin": "scene_pin"}
JOINTS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll")
REST = np.radians([0.0, -95.0, 85.0, 60.0, 0.0])
PRIOR_SIGMA_PX = 10.0  # 지도 사전 경로 둘레로 볼 폭(±2.5σ)
UP_MIN = math.cos(math.radians(63))  # 용접할 면: 법선이 위쪽에서 63° 안(핀 둘레 ±55°는 들어오고 파이프 옆면은 빠진다)
KEY_EVERY = 5  # 작업 중 지도에 합칠 시점: 이 프레임마다 한 장(Reality View, ADR 0017)
MAP_EVERY = 10  # 작업 중 지도를 보내는 간격(프레임)
TRACK_FORGET = 0.6  # 작업 중 다시 본 복셀의 옛 값에 곱할 값(지금 모습이 빨리 드러나게)
VOTE_HALF_M = 0.10  # 이음선 투표 상자: 작업 영역 가운데에서 ±이만큼(작업물 놓는 흔들림 15mm + 작업물 길이 반)
VOTE_TOP_M = 0.10  # 투표 상자 높이(작업판 위 2mm부터)
STOP = False


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def now_ms() -> int:
    return int(time.time() * 1000)


def handeye_error(deg: float, mm: float, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """핸드-아이 보정 오차 흉내: 무작위 축으로 deg만큼 돌리고 무작위 방향으로 mm만큼 옮긴 (회전, 이동 m)"""
    ax = rng.normal(size=3)
    ax /= np.linalg.norm(ax)
    th = math.radians(deg)
    K = np.array([[0, -ax[2], ax[1]], [ax[2], 0, -ax[0]], [-ax[1], ax[0], 0]])
    R = np.eye(3) + math.sin(th) * K + (1 - math.cos(th)) * K @ K
    t = rng.normal(size=3)
    t *= (mm / 1000) / np.linalg.norm(t)
    return R, t


# ── 사이트 좌표 ──

def _yaw_tf(pose: dict):
    yaw = math.radians(pose["yaw_deg"])
    c, s = math.cos(yaw), math.sin(yaw)
    R = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])
    return R, np.array(pose["position_m"], float)


class SiteFrame:
    """MuJoCo 세계(팔 받침 = 원점, m) ↔ 사이트(m·mm), 작업판(mm)"""

    def __init__(self, site: str, cell: str | None):
        cfg = json.loads((ROOT / "digital-twin" / "site-config" / f"{site}.json").read_text("utf-8"))
        cells = {c["id"]: c for c in cfg["cells"]}
        self.cell = cell or cfg["cells"][0]["id"]
        c = cells[self.cell]
        Rc, tc = _yaw_tf(c["pose"])
        Rr, tr = _yaw_tf(c["robot"]["pose"])
        self.R, self.t = Rc @ Rr, Rc @ tr + tc  # 받침 → 사이트
        self.plate = c.get("plate")
        if self.plate:
            Rp, tp = _yaw_tf(self.plate["pose"])  # 작업판 → 셀
            # 받침 → 셀 → 작업판
            self.Rbp = Rp.T @ Rr
            self.tbp = Rp.T @ (tr - tp)

    def to_site_mm(self, P: np.ndarray) -> np.ndarray:
        return (np.atleast_2d(P) @ self.R.T + self.t) * 1000.0

    def plate_z(self) -> float:
        """작업판 윗면의 받침 기준 높이(m)"""
        # 작업판 좌표 z=0 평면 → 받침 좌표: p_b = Rbp^T (p_p - tbp)
        return float((self.Rbp.T @ (np.zeros(3) - self.tbp))[2])

    def plate_mm(self, xy_world: np.ndarray, z: float) -> np.ndarray:
        P = np.column_stack([xy_world, np.full(len(xy_world), z)])
        return ((P @ self.Rbp.T) + self.tbp)[:, :2] * 1000.0


# ── MQTT ──

class Mqtt:
    def __init__(self, host: str, port: int, site: str, cell: str):
        import paho.mqtt.client as mqtt

        self.base = f"innoworks/{site}/{cell}/"
        self.inbox: queue.Queue = queue.Queue()
        self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"sim-arm-{cell}-{uuid.uuid4().hex[:4]}")
        self.c.on_connect = self._on_connect
        self.c.on_message = lambda _c, _u, m: self.inbox.put((m.topic[len(self.base):], m.payload))
        self.c.reconnect_delay_set(1, 5)
        self.c.connect_async(host, port, keepalive=10)
        self.c.loop_start()

    def _on_connect(self, c, _u, _f, rc, _p=None):
        log("MQTT 연결" if rc == 0 else f"MQTT 연결 실패 {rc}")
        for t in ("decision", "stop", "result", "scan", "look"):
            c.subscribe(self.base + "arm/" + t, qos=1)

    def send(self, name: str, body: dict, qos: int = 0, retain: bool = False) -> None:
        payload = dict(v=1, ts=now_ms(), **body)
        self.c.publish(self.base + name, json.dumps(payload, ensure_ascii=False), qos=qos, retain=retain)

    def frame(self, rgb: np.ndarray) -> None:
        buf = io.BytesIO()
        Image.fromarray(rgb).save(buf, format="JPEG", quality=78)
        self.c.publish(self.base + "arm/frame", buf.getvalue(), qos=0)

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


# ── 브리지 ──

class SimArm:
    def __init__(self, a):
        self.a = a
        self.rng = np.random.default_rng(a.seed)
        # 자세 오차(실물 팔 흉내, 기본 없음). 서보 오차: 관절마다 정규분포, 자세마다 새로 뽑는다(사진 찍을 때, 따라가기 한 번마다).
        # 핸드-아이 오차: 우리가 믿는 카메라 자세가 진짜와 늘 같은 만큼 다르다. 영상은 진짜 자세로, 기하는 믿는 자세로 계산한다
        self.nrng = np.random.default_rng(None if a.seed is None else a.seed + 1000)
        self.jsig = math.radians(a.joint_noise_deg)
        self.cam_err = handeye_error(a.handeye_err[0], a.handeye_err[1], self.nrng) if any(a.handeye_err) else None
        self.exec_off = np.zeros(5)
        self.err_vec: list[np.ndarray] = []
        self.frame_tf = SiteFrame(a.site, a.cell)
        self.cell = self.frame_tf.cell
        self.m = Mqtt(a.broker, a.port, a.site, self.cell)
        self.perc = Perceiver(None if a.oracle else (a.model or "auto"))
        log("인식:", self.perc.version, "(학습 모델)" if self.perc.learned else "(정답 마스크: 모델 없음 또는 --oracle)")
        self.scene_key = a.scene if a.scene != "alternate" else "pipe"
        self.ds: DemoScene | None = None
        self.map = VoxelMap(voxel_mm=a.voxel_mm)  # 점 구름(화면용, 깊이로 쌓는다)
        # 이음선 자리: 깊이 없이 여러 시점 투표(ADR 0017 결정 1). 작업 영역 가운데 둘레 상자만 칸으로 나눈다
        cx, cy = a.area_center_mm[0] / 1000, a.area_center_mm[1] / 1000
        self.vote = SeamVote([[cx - VOTE_HALF_M, cy - VOTE_HALF_M, 0.002], [cx + VOTE_HALF_M, cy + VOTE_HALF_M, VOTE_TOP_M]],
                             voxel_mm=a.voxel_mm) if a.seam_source == "vote" else None
        self.phase, self.msg, self.step = "searching", None, None
        self.progress: float | None = None
        self.plan: dict | None = None
        self.task: str | None = None
        self.observe = None  # 제안을 낸 자세의 (q, depth, rgb)
        self.t_status = self.t_frame = self.t_plan = 0.0
        self.stop_req = None
        self.pending = None
        self.overlay = None  # 영상 위에 옅게 칠할 확률 지도
        self.errors: list[float] = []
        self.task_count = 0
        self.scan_req: dict | None = None
        self.look_req: dict | None = None  # 둘러보기 뒤 대상 바라보기 자세(arm/look, ADR 0029)
        self.trace_req: dict | None = None  # 지도로 낸 이음선 경로 승인(arm/decision.trace, ADR 0030)
        self.clutter = list(CLUTTER)
        self.change_at: float | None = None
        self.move_at: float | None = None  # 바라보기 자세에 선 뒤 작업물(대상)을 옮길 시각(--move-target-after-look, ADR 0031)
        self.moves = 0
        self.new_workpiece()

    # ── 장면 ──
    def new_workpiece(self) -> None:
        if self.a.scene == "alternate" and self.ds is not None:
            self.scene_key = "pin" if self.scene_key == "pipe" else "pipe"
        name = SCENES[self.scene_key]
        if self.ds is None or self.ds.name != name:
            self.ds = DemoScene(name)
            if self.a.clutter:
                import mujoco
                kinds = {"cyl": mujoco.mjtGeom.mjGEOM_CYLINDER, "box": mujoco.mjtGeom.mjGEOM_BOX}
                self.ds.clutter = [(kinds[k], size, pos, rgba) for k, size, pos, rgba in self.clutter]
            self.ds.set_pose(REST)
        self.ds.cam_err = self.cam_err
        q = self.ds.q
        j = self.a.jitter_mm / 1000
        self.ds.place(self.rng.uniform(-j, j), self.rng.uniform(-j, j), self.rng.uniform(-self.a.jitter_deg, self.a.jitter_deg))
        self.ds.set_pose(q)
        self.reset_map()
        self._gt_dense = None
        self.plan, self.observe, self.overlay = None, None, None
        log("작업물:", name, "옮김(mm)", (self.ds.offset[:2] * 1000).round(1).tolist(), "돌림(도)", round(math.degrees(self.ds.yaw), 1))

    # ── 보내기 ──
    def joints_deg(self) -> dict:
        return {n: round(float(math.degrees(v)), 2) for n, v in zip(JOINTS, self.ds.q)}

    def status(self, force: bool = False) -> None:
        t = time.time()
        if not force and t - self.t_status < STATUS_EVERY:
            return
        self.t_status = t
        body = {"phase": self.phase, "joints_deg": self.joints_deg(), "laser": "on" if self.ds.beam else "off"}
        if self.plan:
            body["plan_id"] = self.plan["plan_id"]
        if self.task:
            body["task_id"] = self.task
        if self.progress is not None:
            body["progress"] = round(min(1.0, max(0.0, self.progress)), 3)
        if self.step:
            body["step"] = self.step[:64]
        if self.msg:
            body["message"] = self.msg[:500]
        self.m.send("arm/status", body, qos=1 if force else 0)

    def set_phase(self, phase: str, msg: str | None = None, step: str | None = None) -> None:
        if phase != self.phase:
            log("단계:", self.phase, "→", phase, msg or "")
        self.phase, self.msg, self.step = phase, msg, step
        self.status(force=True)

    def view(self) -> np.ndarray:
        rgb = self.ds.render()
        if self.a.smoke or self.a.glare:
            rgb = disturb(rgb, self.rng, smoke=self.a.smoke, glare=self.a.glare if self.ds.beam else 0.0, noise=0.01)
        return rgb

    def send_frame(self, rgb: np.ndarray | None = None, force: bool = False) -> None:
        t = time.time()
        if not force and t - self.t_frame < FRAME_EVERY:
            return
        self.t_frame = t
        img = rgb if rgb is not None else self.view()
        if self.overlay is not None and self.phase in ("searching", "waiting"):
            tint = np.zeros_like(img)
            tint[..., 1] = 255
            a = (np.clip(self.overlay, 0, 1) * 0.45)[..., None]
            img = (img * (1 - a) + tint * a).astype(np.uint8)
        self.m.frame(self.label(img))
        if self.a.arm_depth:  # 실물 인식 Mock(ADR 0028): 같은 장면의 렌더러 깊이 + 믿는 카메라 자세
            import base64
            dpng = io.BytesIO()
            Image.fromarray(np.clip(np.round(self.ds.render_depth() * 1000.0), 0, 65535).astype(np.uint16)).save(dpng, "PNG")
            self.m.send("arm/depth", {"frame_size": [int(img.shape[1]), int(img.shape[0])],
                                      "depth_png": base64.b64encode(dpng.getvalue()).decode(), "camera": self.camera_site()})

    def move_target(self) -> None:
        """사람이 용접 대상을 옮긴 것처럼 작업물을 옮긴다(ADR 0031). 지도에는 옛 자리에 있다. 번갈아 저쪽 ↔ 제자리"""
        dx, dy = (float(v) / 1000 for v in self.a.move_target_mm.split(","))
        sign = 1 if self.moves % 2 == 0 else -1
        self.moves += 1
        q, off = self.ds.q, self.ds.offset
        self.ds.place(off[0] + sign * dx, off[1] + sign * dy, math.degrees(self.ds.yaw))
        self.ds.set_pose(q)
        self._gt_dense = None
        self.t_moved = time.time()
        log(f"대상을 옮겼다: ({sign * dx * 1000:+.0f}, {sign * dy * 1000:+.0f})mm → 옮김(mm) {(self.ds.offset[:2] * 1000).round(1).tolist()} t={self.t_moved:.3f}")

    def change_clutter(self) -> None:
        """둘러보기 뒤 둘레 물체를 바꾼다(현장이 변한 것처럼). 지도는 옛 모습 그대로다. 둘러보기마다 옛 자리 ↔ 새 자리를 번갈아"""
        import mujoco
        moved = self.clutter[0] == CLUTTER[0]
        self.clutter = list(CLUTTER_CHANGED if moved else CLUTTER)
        kinds = {"cyl": mujoco.mjtGeom.mjGEOM_CYLINDER, "box": mujoco.mjtGeom.mjGEOM_BOX}
        if self.a.clutter:
            self.ds.clutter = [(kinds[k], size, pos, rgba) for k, size, pos, rgba in self.clutter]
        log("둘레 물체를 바꿨다: 원기둥", "(130, 220) → (200, 100)mm" if moved else "(200, 100) → (130, 220)mm")

    def label(self, img: np.ndarray) -> np.ndarray:
        """영상 왼쪽 위에 가상 팔·인식 모델·단계를 적는다(시연 때 무엇을 보고 있는지 알 수 있게)"""
        im = Image.fromarray(img)
        d = ImageDraw.Draw(im)
        txt = f"SIM  {self.perc.version}  {self.phase}{'  ' + self.step if self.step else ''}"
        if self.perc.learned and self.perc.last_ms:
            txt += f"  {self.perc.last_ms:.0f} ms"
        d.rectangle([0, 0, 8 + 7 * len(txt), 20], fill=(0, 0, 0))
        d.text((5, 4), txt, fill=(255, 255, 255))
        return np.array(im)

    def camera_site(self) -> dict:
        """믿는 손목 카메라 자세를 사이트 좌표로(map.camera)"""
        eye, R = self.ds.cam_pose()
        pos = self.frame_tf.to_site_mm(eye)[0]
        fov = math.degrees(2 * math.atan((self.ds.h / 2) / self.ds.f))
        return {"position_mm": [round(float(v), 1) for v in pos], "orientation_xyzw": quat_xyzw(self.frame_tf.R @ R),
                "fov_deg": round(fov, 2)}

    def reset_map(self) -> None:
        self.map.reset()
        if self.vote is not None:
            self.vote.reset()

    def add_view(self, rgb, depth, prob, forget: float = 1.0) -> None:
        """한 시점을 점 구름(화면용)과 이음선 투표에 함께 넣는다"""
        self.map.integrate(self.ds, rgb, depth, prob, forget=forget)
        if self.vote is not None:
            self.vote.add(self.ds, prob, forget=forget)

    def map_seams(self) -> list:
        return self.vote.seams() if self.vote is not None else self.map.seams()

    def map_seam(self) -> tuple[np.ndarray, float]:
        found = self.map_seams()
        return found[0] if found else (np.zeros((0, 3)), 0.0)

    def publish_map(self, phase: str, total: int | None) -> None:
        body = self.map.message(self.frame_tf.to_site_mm, phase, total, self.perc.version,
                                camera=self.camera_site(), ages=True, seams=self.map_seams())
        self.m.send("map", body, qos=0, retain=True)

    def keyframe(self, k: int) -> None:
        """작업 중(가까이 보기·따라가기)에도 지도를 계속 쌓는다. k프레임마다 한 장, 그보다 드물게 보낸다"""
        if not self.a.live_map:
            return
        if k % KEY_EVERY == 0:
            rgb, depth, prob = self.perceive()
            self.add_view(rgb, depth, prob, forget=TRACK_FORGET)
        if k % MAP_EVERY == 0:
            self.publish_map("tracking", None)

    # ── 움직임(제너레이터: 한 번 next마다 한 프레임) ──
    def move_to(self, q_goal, seconds: float):
        q0 = self.ds.q
        n = max(1, int(seconds * FPS))
        for k in range(1, n + 1):
            s = k / n
            s = s * s * (3 - 2 * s)  # 부드럽게 출발·도착
            self.ds.set_pose(q0 + (np.asarray(q_goal) - q0) * s)
            yield

    def perceive(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """지금 자세에서 찍는다. 서보 오차가 있으면 팔은 명령(믿는 자세)과 조금 다른 자세에서 찍고, 기하는 믿는 자세로 계산된다"""
        q_bel = self.ds.q
        if self.jsig:
            self.ds.set_pose(q_bel + self.nrng.normal(0, self.jsig, 5))
        with self.ds.truth():
            rgb = self.view()
            depth = self.ds.render_depth()
            oracle = None if self.perc.learned else self.ds.seam_mask(depth)
        if self.jsig:
            self.ds.set_pose(q_bel)
        prob = self.perc.prob(rgb, oracle)
        return rgb, depth, prob

    def scan_poses(self) -> list[np.ndarray]:
        """작업대 위 훑기 시점: 작업 영역 가운데를 둘러싼 점들을 비스듬히 내려다본다"""
        cx, cy = self.a.area_center_mm[0] / 1000, self.a.area_center_mm[1] / 1000
        out = []
        for ang in np.linspace(-150, 150, self.a.views):
            r = math.radians(ang)
            target = np.array([cx + 0.035 * math.cos(r), cy + 0.05 * math.sin(r), 0.055])
            tilt = np.array([-0.3 * math.cos(r), -0.3 * math.sin(r), 1.0])
            aim = self.ds.aim(target, tilt / np.linalg.norm(tilt), self.a.scan_mm / 1000)
            if aim.miss_mm < 3 and not aim.collision:
                out.append(aim.q)
        return out

    def scan(self):
        self.reset_map()
        self.publish_map("scanning", self.a.views)
        poses = self.scan_poses()
        log(f"훑기: 시점 {len(poses)}개")
        for k, q in enumerate(poses, 1):
            self.step = f"scan {k}/{len(poses)}"
            yield from self.move_to(q, 0.9)
            rgb, depth, prob = self.perceive()
            self.overlay = prob
            self.add_view(rgb, depth, prob)
            self.publish_map("scanning", len(poses))
            self.send_frame(rgb, force=True)
            yield
        self.publish_map("ready", len(poses))

    def propose(self):
        """지도에서 찾은 이음선 위로 가서 가까이 보고 경로를 낸다. 못 찾으면 None"""
        seam, conf = self.map_seam()
        if len(seam) < 2:
            return None
        top = seam[np.argmax(seam[:, 2])] if self.ds.wp["arc_deg"] else seam.mean(0)
        target = np.array([seam[:, 0].mean(), seam[:, 1].mean(), top[2] + 0.002])
        aim = self.ds.look_at(target, self.a.observe_mm / 1000)
        self.step = "observe"
        yield from self.move_to(aim.q, 1.0)
        rgb, depth, prob = self.perceive()
        self.overlay = prob
        if self.a.live_map:
            self.add_view(rgb, depth, prob, forget=TRACK_FORGET)
            self.publish_map("tracking", None)
        prior, z = self.ds.project(seam)
        prior = prior[(z > 0)] if (z > 0).sum() >= 2 else None
        # 지도 이음선은 정답에서 1~2mm(이 거리에서 몇 픽셀)라 좁게 본다. 핀 밴드 양쪽 이음은 화면에서 60px쯤 떨어져 있다
        path, pconf = path_from_prob(prob, prior_uv=prior, sigma_px=PRIOR_SIGMA_PX)
        if len(path) < 2:
            return None
        h, w = depth.shape
        path = [[min(max(x, 0.0), w - 1.0), min(max(y, 0.0), h - 1.0)] for x, y in path]
        self.observe = (self.ds.q, depth, rgb)
        plan = {"plan_id": "p-" + uuid.uuid4().hex[:8], "path_px": path, "frame_size": [w, h],
                "confidence": round(float(pconf * 0.5 + conf * 0.5), 3), "model_version": self.perc.version,
                "start_px": path[0], "end_px": path[-1]}
        if self.perc.learned and self.perc.last_ms:
            plan["latency_ms"] = round(self.perc.last_ms, 1)
        if self.frame_tf.plate:
            # 픽셀 → 이음선 높이 평면 위 받침 xy(m). 작업판(작업대 윗면)에는 그 바로 아래(수직 투영)로 그려진다
            H = self.ds.homography_plane(float(target[2] - 0.002))
            # 받침 xy → 작업판 mm(2D 강체 + 배율. 회전은 z축뿐이라 높이와 상관없다)
            A = np.eye(3)
            A[:2, :2] = self.frame_tf.Rbp[:2, :2] * 1000
            A[:2, 2] = self.frame_tf.tbp[:2] * 1000
            Hp = A @ H
            plan["h_px_to_mm"] = [round(float(v), 8) for v in (Hp / Hp[2, 2]).ravel()]
        return plan

    def path_3d(self, path_px: list) -> tuple[np.ndarray, np.ndarray]:
        """승인받은 픽셀 경로 → 세계 점·법선(제안을 낸 자세의 깊이로 올린다)"""
        q, depth, _ = self.observe
        cur = self.ds.q
        self.ds.set_pose(q)  # 투영은 그 자세의 카메라로
        h, w = depth.shape
        uv = densify(np.array(path_px, float), 4.0)
        # 양 끝 4%는 뺀다: 작업물 가장자리에서는 깊이가 바닥으로 떨어진다
        cut = max(1, int(len(uv) * 0.04))
        uv = uv[cut:len(uv) - cut] if len(uv) > 2 * cut + 2 else uv
        uv[:, 0] = np.clip(uv[:, 0], 5, w - 6)
        uv[:, 1] = np.clip(uv[:, 1], 5, h - 6)
        iu, iv = uv[:, 0].round().astype(int), uv[:, 1].round().astype(int)
        # 깊이는 둘레 5×5의 중앙값(경계 픽셀 하나에 끌려가지 않게), 경로를 따라 크게 튀는 점은 버린다
        d = np.array([np.median(depth[v - 2:v + 3, u - 2:u + 3]) for u, v in zip(iu, iv)])
        run = np.array([np.median(d[max(0, i - 4):i + 5]) for i in range(len(d))])
        keep = np.abs(d - run) < 0.005
        uv, iu, iv, d = uv[keep], iu[keep], iv[keep], d[keep]
        P = self.ds.unproject(uv, d)
        # 법선: 깊이 이웃 두 방향의 외적(카메라 쪽을 보게)
        Px = self.ds.unproject(np.stack([iu + 2, iv], 1), depth[iv, iu + 2])
        Py = self.ds.unproject(np.stack([iu, iv + 2], 1), depth[iv + 2, iu])
        N = np.cross(Px - P, Py - P)
        eye, _ = self.ds.cam_pose()
        N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-12
        N[np.einsum("ij,ij->i", N, eye - P) < 0] *= -1
        self.ds.set_pose(cur)
        # 3D에서 일정 간격(1.5mm)으로 다시 고른다
        P2 = densify(P, 0.0015)
        idx = np.clip(np.searchsorted(np.cumsum(np.r_[0, np.linalg.norm(np.diff(P, axis=0), axis=1)]),
                                      np.cumsum(np.r_[0, np.linalg.norm(np.diff(P2, axis=0), axis=1)])), 0, len(N) - 1)
        Nk = N[idx]
        # 법선은 이웃끼리 평균해 흔들림을 줄인다
        k = 5
        Ns = np.array([Nk[max(0, i - k):i + k + 1].mean(0) for i in range(len(Nk))])
        Ns /= np.linalg.norm(Ns, axis=1, keepdims=True)
        # 용접할 구간: 토치가 위에서 들어가므로 면이 위를 보는(법선과 위쪽 사이 63° 이내) 가장 긴 연속 구간만.
        # 인식은 겉보기가 같은 이음선을 다 찾는다(파이프 틈이 옆면으로 내려가는 부분 등). 그것을 따라 내려가면 안 된다
        up = Ns[:, 2] >= UP_MIN
        if up.sum() >= 10:
            best, start = (0, 0), None
            for i, u in enumerate(np.r_[up, False]):
                if u and start is None:
                    start = i
                elif not u and start is not None:
                    if i - start > best[1] - best[0]:
                        best = (start, i)
                    start = None
            P2, Ns = P2[best[0]:best[1]], Ns[best[0]:best[1]]
        return P2, Ns

    def gt_error_mm(self, hit) -> float:
        """레이저 점에서 가장 가까운 이음선 정답까지(mm). 겉보기가 같은 이음선(핀 밴드 양쪽)은 어느 것을 해도 맞다"""
        if self._gt_dense is None:
            self._gt_dense = np.vstack([densify(C, 0.0002) for C in self.ds.label_curves()])
        return float(np.min(np.linalg.norm(self._gt_dense - hit, axis=1)) * 1000)

    def gt_delta(self, hit) -> np.ndarray:
        """레이저 점 − 가장 가까운 이음선 정답 점(m, 세계). 축별 오차를 나눠 보려고"""
        self.gt_error_mm(hit)
        return hit - self._gt_dense[np.argmin(np.linalg.norm(self._gt_dense - hit, axis=1))]

    def run(self, path_px: list):
        self.progress, self.errors, self.err_vec = 0.0, [], []
        # 따라가기 동안의 서보 오차: 한 번 뽑아 그 동안 그대로(유격·처짐처럼 한쪽으로 쏠린다)
        self.exec_off = self.nrng.normal(0, self.jsig, 5) if self.jsig else np.zeros(5)
        self.set_phase("running", None, "plan-path")
        yield
        P, N = self.path_3d(path_px)
        traj, warm = [], self.ds.q
        aim = self.ds.aim(P[0], N[0], self.a.standoff_mm / 1000, warm=warm)
        warm = aim.q
        for i, (p, n) in enumerate(zip(P, N)):
            a = self.ds.aim_fast(p, n, self.a.standoff_mm / 1000, warm) if i else aim
            traj.append(a.q)
            warm = a.q
            if i % 8 == 0:
                self.status()
                yield
        self.step = "approach"
        yield from self.move_to(traj[0], 1.2)
        self.ds.beam = True
        self.step = "weld"
        length_mm = float(np.sum(np.linalg.norm(np.diff(P, axis=0), axis=1)) * 1000)
        n = max(len(traj), int(length_mm / self.a.speed_mm_s * FPS))
        for k in range(n + 1):
            if self.stop_req:
                break
            f = k / n * (len(traj) - 1)
            i = int(f)
            q = traj[i] if i >= len(traj) - 1 else traj[i] + (traj[i + 1] - traj[i]) * (f - i)
            self.ds.set_pose(q + self.exec_off)
            hit, _, _ = self.ds.s.laser_hit()
            if hit is not None:
                self.ds.trail.append(hit)
                self.errors.append(self.gt_error_mm(hit))
                self.err_vec.append(self.gt_delta(hit))
            self.progress = k / n
            self.keyframe(k)
            yield
        self.ds.beam = False
        self.ds.set_pose(self.ds.q)
        if self.stop_req:
            return
        self.step = "retract"
        yield from self.move_to(self.observe[0], 1.0)

    # ── 메시지 ──
    def on_messages(self) -> None:
        for name, msg in self.m.messages():
            if name == "decision" and msg.get("trace"):
                if msg.get("approve") and self.phase in ("searching", "waiting"):
                    self.trace_req = msg
                elif msg.get("approve"):
                    self.m.send("arm/status", {"phase": "failed", "task_id": msg.get("task_id"), "message": f"이음선 경로를 받을 수 없다({self.phase})"}, qos=1)
                continue
            if name == "decision":
                pid = msg.get("plan_id")
                if not self.plan or pid != self.plan["plan_id"]:
                    if msg.get("approve"):
                        self.m.send("arm/status", {"phase": "failed", "task_id": msg.get("task_id"), "message": f"모르는 경로(plan_id {pid})"}, qos=1)
                    continue
                if self.phase not in ("waiting", "stopped"):
                    continue
                if msg.get("approve"):
                    self.task = msg.get("task_id")
                    self.pending = ("approve", msg.get("path_px") or self.plan["path_px"], bool(msg.get("edited")))
                else:
                    self.pending = ("reject", None, False)
            elif name == "stop":
                if self.phase == "running":
                    self.stop_req = msg.get("reason", "estop")
            elif name == "scan":
                if self.phase in ("searching", "waiting"):
                    self.scan_req = msg
                else:
                    log("둘러보기 거절(%s)" % self.phase)
            elif name == "look":
                if self.phase in ("searching", "waiting") and all(n in (msg.get("joints_deg") or {}) for n in JOINTS):
                    self.look_req = msg
                else:
                    log("바라보기 자세 거절(%s)" % self.phase)
            elif name == "result":
                log("확인 결과:", msg.get("task_id"), msg.get("result"))
                if self.phase in ("done", "failed"):
                    self.pending = ("result", msg.get("result"), False)

    # ── 작업 전 둘러보기(ADR 0019): 실물 팔과 같은 계획(arm_scan.plan), 시점마다 arm/view(렌더러 깊이·진짜 자세를 함께) ──
    def lookaround(self, msg: dict):
        scan_id, preset = msg.get("scan_id") or f"scan-{now_ms()}", msg.get("preset") or "around"
        self.plan = None
        q0 = np.degrees(self.ds.q)
        steps = arm_scan.plan(q0.tolist(), preset, msg.get("outer_pan_deg"))
        total = sum(1 for s in steps if s[2])
        self.progress = 0.0
        self.set_phase("scanning", None, "start")
        log(f"둘러보기 {scan_id}: 시점 {total}")
        motion = msg.get("motion") or "stop"
        deg_s = float(msg.get("sweep_deg_s") or arm_scan.SWEEP_DEG_S)
        rn = arm_scan.runs(steps) if motion == "sweep" else {}   # 서지 않고 지나는 줄(ADR 0032)
        pace = self.a.real_pace                                    # 실물에서 잰 빠르기를 흉내 낸다(연동 시간을 실물처럼 보려고)
        t_scan = time.time()
        if rn:
            log(f"지나며 찍기 {deg_s:.0f}°/s × {len(rn)}줄, 관절 각을 영상보다 {self.a.scan_lag_ms:.0f}ms 늦게 읽는다")
        import base64
        seq, cur = [0], q0

        def shoot(ring, last, q_rep=None, rate=None):
            """지금 자세에서 한 시점. q_rep·rate가 있으면 움직이는 중에 찍은 시점(관절 각은 조금 늦게 읽은 값)"""
            with self.ds.truth():
                rgb = self.ds.render()
                depth = self.ds.render_depth()
                cam = self.camera_site()
                laser_px = self.laser_px()  # 둘러보기는 레이저를 끄고 찍는다(laser off: 지도 보정은 쓰지 않는다). 점 자리는 레이저 줄기 맞추기에 준다(ADR 0030)
            buf = io.BytesIO()
            Image.fromarray(rgb).save(buf, format="JPEG", quality=88)
            dpng = io.BytesIO()
            Image.fromarray(np.clip(np.round(depth * 1000.0), 0, 65535).astype(np.uint16)).save(dpng, "PNG")
            self.m.send("arm/view", {
                "scan_id": scan_id, "seq": seq[0], "total": total, "last": last, "ring": ring,
                "joints_deg": self.joints_deg() if q_rep is None else arm_scan.joints_dict(q_rep),
                **({} if rate is None else {"motion": "sweep", "joint_rate_deg_s": arm_scan.joints_dict(rate)}),
                "laser_px": laser_px, "laser": "off", "frame_size": [int(rgb.shape[1]), int(rgb.shape[0])],
                "jpeg": base64.b64encode(buf.getvalue()).decode(), "depth_png": base64.b64encode(dpng.getvalue()).decode(), "camera": cam,
            }, qos=1)
            seq[0] += 1
            self.progress = seq[0] / total
            self.step = f"{ring} {seq[0]}/{total}"
            self.send_frame(rgb, force=True)
            self.status(force=True)

        def go(q):
            d = float(np.max(np.abs(q - cur)))
            sec = d / arm_scan.MOVE_DEG_S + 0.13 * math.ceil(d / arm_scan.CHUNK_DEG) if pace else max(0.3, d / 60.0)
            yield from self.move_to(np.radians(q), max(0.1, sec))

        def stand():  # 서서 찍는 곳의 고정 시간(실물: 흔들림 기다림 + 카메라 버퍼 + 서보 읽기)
            t0 = time.time()
            while pace and time.time() - t0 < arm_scan.STOP_S - 1.0 / FPS:
                yield

        k = 0
        while k < len(steps):
            ring, q, view = steps[k]
            q = np.asarray(q, float)
            if float(np.max(np.abs(q - cur))) > 0.01:
                yield from go(q)
            cur = q
            if k in rn:
                j = rn[k]
                qs = [np.asarray(s_[1], float) for s_ in steps[k:j + 1]]
                d = 1.0 if qs[-1][0] > qs[0][0] else -1.0
                T, at = arm_scan.sweep_profile(qs[-1][0] - qs[0][0], deg_s)
                pan = lambda t: qs[0][0] + d * at(t)[0]  # noqa: E731
                yield from stand()
                shoot(ring, False)
                yield
                frame_s, lag = 1.0 / 30.0, self.a.scan_lag_ms / 1000.0
                marks = []   # (영상이 찍힌 때, 그 시점의 자세): 그 각을 지난 뒤의 첫 영상(카메라 30장/초)
                for qk in qs[1:-1]:
                    tc = arm_scan.crossing_time(at, T, abs(qk[0] - qs[0][0]) - arm_scan.SWEEP_EARLY_DEG)
                    marks.append((math.ceil(tc / frame_s) * frame_s, qk))
                t0, t = time.time(), 0.0
                while t < T:
                    t = min(T, time.time() - t0)
                    while marks and marks[0][0] <= t:
                        t_img, qk = marks.pop(0)
                        self.ds.set_pose(np.radians(np.r_[pan(t_img), qk[1:]]))
                        shoot(ring, False, q_rep=[pan(t_img + lag)] + list(qk[1:]), rate=[d * at(t_img + lag)[1], 0.0, 0.0, 0.0, 0.0])
                    self.ds.set_pose(np.radians(np.r_[pan(t), qs[0][1:]]))
                    yield
                self.ds.set_pose(np.radians(qs[-1]))
                cur = qs[-1]
                yield from stand()
                shoot(ring, j == len(steps) - 1)
                yield
                k = j + 1
                continue
            if view:
                yield from stand()
                shoot(ring, k == len(steps) - 1)
                yield
            k += 1
        log(f"둘러보기 {scan_id} 끝: {time.time() - t_scan:.1f}초({motion}{', 실물 빠르기' if pace else ''})")
        self.progress = None
        self.set_phase("searching", "둘러보기 끝", None)
        if self.a.change_after_scan is not None:
            self.change_at = time.time() + self.a.change_after_scan
        t_end = time.time()  # 지도가 대상 바라보기 자세를 낼 때까지 그 자리에서 기다린다(오면 loop가 look_pose로 바꾼다)
        while time.time() - t_end < self.a.look_wait_s:
            yield

    def look_pose(self, msg: dict):
        """대상 바라보기 자세(ADR 0029): 실물과 같은 길(arm_scan.look_route)로 가서 그 자리에 선다(look_hold_s 뒤 시연 흐름으로)"""
        goal = [float(msg["joints_deg"][n]) for n in JOINTS]
        label = msg.get("label") or "대상"
        self.plan = None
        self.progress = 0.0
        self.set_phase("scanning", f"{label} 바라보는 자세로", "look")
        cur = np.degrees(self.ds.q)
        route = arm_scan.look_route(cur.tolist(), goal)
        for k, q in enumerate(route):
            q = np.asarray(q, float)
            yield from self.move_to(np.radians(q), max(0.3, float(np.max(np.abs(q - cur))) / 60.0))
            cur = q
            self.progress = (k + 1) / len(route)
        self.progress = None
        log(f"바라보기 자세: {msg.get('scan_id')} {label} {self.joints_deg()}")
        self.set_phase("searching", f"{label} 바라보는 중", None)
        if msg.get("scan_id"):  # 닿은 자리에서 한 장(ring look): 지도가 이것으로 이음선 경로를 낸다(ADR 0030)
            import base64
            with self.ds.truth():
                rgb = self.ds.render()
                laser_px = self.laser_px()
            buf = io.BytesIO()
            Image.fromarray(rgb).save(buf, format="JPEG", quality=92)
            self.m.send("arm/view", {"scan_id": msg["scan_id"], "seq": 0, "total": 1, "last": True, "ring": "look", "joints_deg": self.joints_deg(),
                                     "laser_px": laser_px, "laser": "off", "frame_size": [int(rgb.shape[1]), int(rgb.shape[0])],
                                     "jpeg": base64.b64encode(buf.getvalue()).decode()}, qos=1)
        if self.a.move_target_after_look is not None and self.moves < self.a.move_target_times:
            self.move_at = time.time() + self.a.move_target_after_look
        t0 = time.time()
        while time.time() - t0 < self.a.look_hold_s:
            yield

    def laser_px(self):
        """레이저 줄기가 닿는 점의 영상 자리(빛줄기를 켜지 않아도 기하로 안다). 안 보이면 None"""
        hit, _, _ = self.ds.s.laser_hit()
        if hit is None:
            return None
        uv, z = self.ds.project(np.asarray(hit, float)[None])
        u, v = float(uv[0][0]), float(uv[0][1])
        if z[0] <= 0 or not (0 <= u < self.ds.w and 0 <= v < self.ds.h):
            return None
        return [round(u, 1), round(v, 1)]

    def weld_trace(self, msg: dict):
        """지도로 낸 이음선 경로(ADR 0030): 관절 경로를 따라가며 레이저 점이 이음선 정답에서 얼마나 떨어졌나를 잰다"""
        tr = msg["trace"]
        path = [np.asarray(q, float) for q in tr["joints_path"]]
        back = np.asarray(tr["return_deg"], float)
        self.task, self.plan, self.progress, self.errors = msg.get("task_id"), None, 0.0, []
        self.set_phase("running", f"{tr.get('label') or '대상'} 이음선 따라가기", "approach")
        cur = np.degrees(self.ds.q)
        yield from self.move_to(np.radians(path[0]), max(0.3, float(np.max(np.abs(path[0] - cur))) / 60.0))
        self.ds.beam, self.step = True, "weld"
        n = len(path)
        for k, q in enumerate(path):
            if self.stop_req:
                break
            self.ds.set_pose(np.radians(q))
            with self.ds.truth():
                hit, _, _ = self.ds.s.laser_hit()
            if hit is not None:
                self.ds.trail.append(hit)
                self.errors.append(self.gt_error_mm(hit))
            self.progress = 0.02 + 0.93 * k / max(1, n - 1)
            for _ in range(max(1, int(int(tr.get("step_ms", 330)) / 1000.0 * FPS))):
                yield
        self.ds.beam = False
        e = np.array(self.errors) if self.errors else np.zeros(1)
        log(f"이음선 따라가기 끝: 점 {n}, 레이저 점 ↔ 이음선 정답 평균 {e.mean():.2f}mm · 최대 {e.max():.2f}mm")
        self.step = "retract"
        yield from self.move_to(np.radians(back), 0.8)
        stopped = self.stop_req
        self.stop_req = None
        self.progress = 1.0
        self.set_phase("stopped" if stopped else "done", None if not stopped else "정지 명령",
                       None)
        t0 = time.time()
        while time.time() - t0 < 1.0:
            yield
        self.task, self.progress = None, None
        self.set_phase("searching", f"이음선 따라가기 끝 · 레이저 ↔ 정답 평균 {e.mean():.1f}mm", None)
        t0 = time.time()
        while time.time() - t0 < self.a.look_hold_s:
            yield

    # ── 큰 흐름 ──
    def cycle(self):
        """작업물 하나: 훑기 → 제안 → (승인) 실행 → 끝 → 판정 기다림"""
        self.set_phase("searching", "작업대를 훑어 지도를 만든다", "scan")
        yield from self.move_to(REST, 0.8)
        yield from self.scan()
        for tries in range(3):
            plan = yield from self.propose()
            if plan:
                break
            if tries == 2:  # 세 번 못 찾으면 작업물을 다시 놓고 처음부터
                self.set_phase("searching", "이음선을 찾지 못했다. 작업물을 다시 놓는다", None)
                self.new_workpiece()
                return
            self.set_phase("searching", "이음선을 찾지 못했다. 다시 훑는다", "scan")
            yield from self.scan()
        self.plan = plan
        self.t_plan = 0.0
        self.set_phase("waiting", f"경로 {len(plan['path_px'])}점, 승인을 기다린다", None)
        while True:
            self.pending = None
            while self.pending is None:
                yield
            kind, path, edited = self.pending
            if kind == "reject":
                self.set_phase("searching", "거부됨. 다시 훑는다", None)
                self.plan = None
                for _ in range(int(2 * FPS)):
                    yield
                return
            if kind == "approve":
                log("승인:", self.plan["plan_id"], self.task, "(사람이 고친 경로)" if edited else "")
                self.stop_req = None
                yield from self.run(path)
                if self.stop_req:
                    self.set_phase("stopped", f"정지 명령({self.stop_req})", None)
                    self.task = None
                    continue  # 같은 plan_id로 다시 승인하면 처음부터
                err = np.array(self.errors) if self.errors else np.array([np.nan])
                self.task_count += 1
                msg = f"추종 오차 평균 {np.nanmean(err):.2f} mm, 최대 {np.nanmax(err):.2f} mm"
                self.progress = 1.0
                self.set_phase("done", msg, None)
                log("끝:", msg)
                break
        # 판정(arm/result)을 기다린다. 오래 안 오면 그냥 다음으로
        self.pending, t0 = None, time.time()
        while self.pending is None and time.time() - t0 < self.a.result_wait_s:
            yield
        self.task, self.plan, self.progress = None, None, None
        self.new_workpiece()

    def loop(self) -> None:
        log("가상 팔 시작:", self.m.base, "장면", self.scene_key)
        gen = self.cycle()
        period = 1.0 / FPS
        while not STOP:
            t = time.time()
            self.on_messages()
            if self.scan_req is not None:
                gen, self.scan_req = self.lookaround(self.scan_req), None
            elif self.look_req is not None:
                gen, self.look_req = self.look_pose(self.look_req), None
            elif self.trace_req is not None:
                gen, self.trace_req = self.weld_trace(self.trace_req), None
            try:
                next(gen)
            except StopIteration:
                gen = self.cycle()
            if self.plan and self.phase == "waiting" and t - self.t_plan >= PLAN_EVERY:
                self.t_plan = t
                self.m.send("arm/plan", self.plan, qos=1)
            if self.move_at is not None and t >= self.move_at:
                self.move_at = None
                self.move_target()
            if self.change_at is not None and t >= self.change_at:
                self.change_at = None
                self.change_clutter()
            self.send_frame()
            self.status()
            time.sleep(max(0.0, period - (time.time() - t)))
        self.set_phase("searching", "가상 팔 종료")
        time.sleep(0.2)
        self.m.close()


def make_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="가상 팔 ↔ 관제 서버 MQTT 브리지(ADR 0015)")
    ap.add_argument("--broker", default="localhost")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--site", default="weld-lab")
    ap.add_argument("--cell", default=None, help="기본: 사이트의 첫 셀")
    ap.add_argument("--scene", choices=["pipe", "pin", "alternate"], default="alternate")
    ap.add_argument("--no-clutter", dest="clutter", action="store_false", help="팔 둘레 물체(원기둥·상자·기둥, ADR 0019)를 두지 않는다")
    ap.add_argument("--model", default=None, help="이음선 인식 ONNX(기본 sim/model/seam_unet.onnx, 없으면 정답 마스크)")
    ap.add_argument("--oracle", action="store_true", help="학습 모델 대신 정답 마스크")
    ap.add_argument("--views", type=int, default=7, help="훑기 시점 수")
    ap.add_argument("--voxel-mm", type=float, default=2.5)
    ap.add_argument("--area-center-mm", type=float, nargs=2, default=[240.0, 0.0], help="훑을 작업 영역 가운데(받침 기준 x y mm)")
    ap.add_argument("--scan-mm", type=float, default=130.0, help="훑을 때 카메라 거리(레이저 거리). 팔이 작아 멀면 닿지 않는다")
    ap.add_argument("--observe-mm", type=float, default=140.0, help="제안을 낼 때 카메라 높이(레이저 거리)")
    ap.add_argument("--standoff-mm", type=float, default=60.0)
    ap.add_argument("--speed-mm-s", type=float, default=6.0, help="용접(따라가기) 속도")
    ap.add_argument("--jitter-mm", type=float, default=15.0, help="작업물을 놓을 때 흔드는 범위")
    ap.add_argument("--jitter-deg", type=float, default=8.0)
    ap.add_argument("--smoke", type=float, default=0.0, help="연기 외란 0~1")
    ap.add_argument("--glare", type=float, default=0.0, help="용접 중 아크 빛 외란 0~1")
    ap.add_argument("--result-wait-s", type=float, default=120.0, help="끝난 뒤 판정을 기다리는 시간")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--joint-noise-deg", type=float, default=0.0, help="서보 오차(관절마다 표준편차, 도). 실물 팔 흉내")
    ap.add_argument("--handeye-err", type=float, nargs=2, default=[0.0, 0.0], metavar=("DEG", "MM"),
                    help="핸드-아이 보정 오차(회전 도, 이동 mm). 믿는 카메라 자세가 늘 이만큼 틀린다")
    ap.add_argument("--seam-source", choices=["vote", "depth"], default="vote",
                    help="지도 위 이음선을 찾는 방법: vote(깊이 없이 여러 시점 투표, 기본, ADR 0017) 또는 depth(깊이로 쌓은 점 구름의 점수)")
    ap.add_argument("--no-live-map", dest="live_map", action="store_false",
                    help="가까이 보기·따라가기 중에는 지도를 쌓지 않는다(기본: 계속 쌓는다, ADR 0017)")
    ap.add_argument("--no-arm-depth", dest="arm_depth", action="store_false",
                    help="영상마다 렌더러 깊이·자세(arm/depth)를 내지 않는다(실물 인식 Mock이 쓴다, ADR 0028)")
    ap.add_argument("--real-pace", action="store_true",
                    help="둘러보기를 실물에서 잰 빠르기로(서는 곳마다 1.55초, 옮겨 가기 26°/s). 기본은 빠르게(연동 시간을 실물처럼 보려면 켠다, ADR 0032)")
    ap.add_argument("--scan-lag-ms", type=float, default=60.0,
                    help="지나며 찍을 때(arm/scan motion sweep) 관절 각을 영상보다 이만큼 늦게 읽는다. 지도가 스스로 풀어야 한다(ADR 0032)")
    ap.add_argument("--look-wait-s", type=float, default=30.0, help="둘러보기 뒤 대상 바라보기 자세(arm/look)를 기다리는 시간(ADR 0029)")
    ap.add_argument("--look-hold-s", type=float, default=60.0, help="바라보기 자세에 서 있는 시간. 그 뒤 시연 흐름(훑기·제안)으로 돌아간다")
    ap.add_argument("--move-target-after-look", type=float, default=None, metavar="S",
                    help="바라보기 자세에 선 지 S초 뒤 작업물(대상)을 옮긴다: 대상이 화각에서 사라지면 스스로 다시 둘러보는 흐름을 본다(ADR 0031)")
    ap.add_argument("--move-target-mm", default="-55,-70", metavar="DX,DY", help="옮길 거리(mm, 팔 밑동 좌표). 번갈아 저쪽 ↔ 제자리")
    ap.add_argument("--move-target-times", type=int, default=1, help="몇 번 옮길지(바라보기 자세에 설 때마다 한 번)")
    ap.add_argument("--change-after-scan", type=float, default=None, metavar="S",
                    help="둘러보기가 끝나고 S초 뒤 둘레 원기둥을 작업 자리 옆으로 옮긴다(지도 바뀜 시연, ADR 0028)")
    return ap


def main() -> None:
    a = make_parser().parse_args()

    def bye(*_):
        global STOP
        STOP = True

    signal.signal(signal.SIGTERM, bye)
    signal.signal(signal.SIGINT, bye)
    SimArm(a).loop()


if __name__ == "__main__":
    main()
