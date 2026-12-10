"""젯슨 팔과 MQTT로 잇는 어댑터(ADR 0011). 팔은 젯슨이 제어하고, 서버는 경로 승인·진행 확인·완료 확인만 한다.

    젯슨 팔                                  서버(이 파일)                          웹
    arm/plan    경로(픽셀) 2초마다 ─────→  제안(task/proposal) ──────────────→  승인·거부·수정
    arm/frame   카메라 JPEG ───────────→  /stream/{cell}
    arm/decision ←── 승인(경로)·거부 ────  cmd/approve·cmd/reject
    arm/status  단계·진행률·관절 ───────→  task/progress·state, robot/state
    arm/stop    ←── 긴급정지·일시정지 ───  cmd/estop, 안전 정지
    arm/result  ←── 합격·불합격 ─────────  cmd/confirm

팔 로봇 한 대(WELD_ROBOT_CELL, 기본 사이트의 첫 로봇)만 이 어댑터가 맡고, 나머지 로봇은 Mock(fallback)으로 돈다.
젯슨 쪽 예시 구현: tools/arm-bridge/arm_bridge.py(팀원 follow5.py를 감싸 위 메시지를 주고받는다).

환경변수:
  WELD_ROBOT_CELL       팔이 맡는 로봇 id(기본: 사이트의 첫 로봇)
  WELD_ARM_TRAVEL_S     팔이 진행률을 보내지 않을 때 시간으로 추정하는 예상 용접 시간(기본 10초)
"""
from __future__ import annotations

import logging
import os
import time

import numpy as np

from adapters.base import Frame, VisionResult

log = logging.getLogger("robot.arm")

ALIVE_MS = 5000  # arm/status가 이보다 오래 없으면 팔(젯슨 프로그램)이 꺼진 것으로 본다
PLAN_GONE_MS = 4000  # 승인 대기 중인 제안의 경로를 팔이 이만큼 더 보내지 않으면(거뒀거나 다른 경로로 바꿨다) 제안을 닫는다
ACK_MS = 8000  # 승인을 보낸 뒤 이 안에 팔이 그 작업으로 running을 알리지 않으면 실패로 본다
PLAN_FRESH_MS = 5000  # 팔은 기다리는 동안 2초마다 같은 경로를 다시 보낸다
FRAME_FRESH_MS = 5000
DEFAULT_SIZE = (960, 600)


def now_ms() -> int:
    return int(time.time() * 1000)


class ArmLink:
    """팔 한 대에서 받은 최신 상태"""

    def __init__(self, cell: str):
        self.cell = cell
        self.plan: dict | None = None
        self.plan_ms = 0
        self.frame: bytes | None = None
        self.frame_ms = 0
        self.status: dict | None = None
        self.status_ms = 0
        self.closed_plans: set[str] = set()  # 거부했거나 실행한 경로(다시 제안하지 않는다)
        self.task_plan: dict[str, str] = {}  # task_id → plan_id
        self.h: list[float] | None = None  # 팔이 보낸 픽셀 → 작업판 mm 호모그래피(arm/plan h_px_to_mm, ADR 0015)

    def on_message(self, name: str, payload) -> None:
        t = now_ms()
        if name == "arm/frame":
            self.frame, self.frame_ms = payload, t
        elif name == "arm/plan":
            self.plan, self.plan_ms = payload, t
            if payload.get("h_px_to_mm"):
                self.h = [float(v) for v in payload["h_px_to_mm"]]
        elif name == "arm/status":
            prev = (self.status or {}).get("phase")
            self.status, self.status_ms = payload, t
            if payload.get("phase") != prev:
                log.info("팔 %s: %s %s", self.cell, payload.get("phase"), payload.get("message") or payload.get("step") or "")

    def fresh_plan(self) -> dict | None:
        p = self.plan
        if not p or now_ms() - self.plan_ms > PLAN_FRESH_MS or p["plan_id"] in self.closed_plans:
            return None
        return p

    @property
    def alive(self) -> bool:
        return self.status is not None and now_ms() - self.status_ms <= ALIVE_MS

    def size(self) -> tuple[int, int]:
        p = self.plan
        return (int(p["frame_size"][0]), int(p["frame_size"][1])) if p else DEFAULT_SIZE


class ArmRobot:
    """RobotAdapter: 팔 로봇은 MQTT, 나머지는 fallback(Mock)"""

    def __init__(self, cells: list[str], fallback, cell: str | None = None):
        self.cells = cells
        self.cell = cell or os.environ.get("WELD_ROBOT_CELL") or cells[0]
        if self.cell not in cells:
            raise RuntimeError(f"WELD_ROBOT_CELL={self.cell}이 사이트 로봇 {cells}에 없다")
        self.fallback = fallback
        self.link = ArmLink(self.cell)
        self.travel_ms = float(os.environ.get("WELD_ARM_TRAVEL_S", "10")) * 1000
        self.scan_preset = os.environ.get("WELD_SCAN_PRESET", "around")  # chase면 높은 줄 10곳을 더 둘러본다(ADR 0024)
        op = os.environ.get("WELD_SCAN_OUTER_PAN", "")                   # "-90,30": 바깥·높은 줄은 이 밑동 범위만(한쪽에 의자 등이 가까울 때)
        self.scan_outer_pan = [float(v) for v in op.split(",")] if op.count(",") == 1 else None
        self.publish = lambda cell, msg: None  # app이 bus.publish로 바꾼다
        self.rt = None
        self.task: str | None = None  # 지금 실행을 보낸 작업
        self.run_ms = 0
        self.p = 0.0
        self.reported: tuple | None = None  # 한 번만 알린 실패
        self._gone_since: int | None = None
        log.info("젯슨 팔: %s ← MQTT arm/*", self.cell)

    def bind(self, rt) -> None:
        self.rt = rt

    def arm_message(self, cell: str, name: str, payload) -> None:
        if cell == self.cell:
            self.link.on_message(name, payload)

    def _send(self, suffix: str, payload: dict) -> None:
        try:
            self.publish(self.cell, {"suffix": suffix, "payload": payload})
        except Exception:  # noqa: BLE001  보내기 실패로 작업 흐름을 멈추지 않는다
            log.exception("팔에 보내지 못했다: %s", suffix)

    def plan_gone(self, cell: str, task_id: str | None) -> bool:
        """승인 대기 중인 제안이 낡았다: 팔은 살아 있는데 그 경로를 더 보내지 않는다(팔·종이가 움직였거나 브리지를 다시 띄웠다)"""
        if cell != self.cell:
            return False  # 다른 로봇을 물을 때 이 팔의 타이머를 건드리지 않는다
        if not task_id or not self.link.alive:
            self._gone_since = None
            return False
        want = self.link.task_plan.get(task_id)
        p = self.link.plan
        if want and p and p["plan_id"] == want and now_ms() - self.link.plan_ms <= PLAN_FRESH_MS:
            self._gone_since = None
            return False
        self._gone_since = self._gone_since or now_ms()
        return now_ms() - self._gone_since >= PLAN_GONE_MS

    # 서버 → 팔
    def execute(self, cell, path_mm, surface):
        if cell != self.cell:
            return self.fallback.execute(cell, path_mm, surface)
        u = self.rt.units[cell]
        plan_id = self.link.task_plan.get(u.task_id) or (self.link.plan or {}).get("plan_id") or "unknown"
        self.link.closed_plans.add(plan_id)
        self.task, self.run_ms, self.p, self.reported = u.task_id, now_ms(), 0.0, None
        body = {"plan_id": plan_id, "task_id": u.task_id, "approve": True, "path_px": u.proposal.path_px, "edited": bool(u.proposal.edited)}
        self._send("arm/decision", body)
        log.info("%s 승인 → 팔(plan %s, %d점%s)", cell, plan_id, len(u.proposal.path_px), ", 사람이 고친 경로" if u.proposal.edited else "")

    def reject(self, cell, task_id):
        if cell != self.cell:
            return
        plan_id = self.link.task_plan.get(task_id) or (self.link.plan or {}).get("plan_id")
        if not plan_id:
            return
        self.link.closed_plans.add(plan_id)
        self._send("arm/decision", {"plan_id": plan_id, "task_id": task_id, "approve": False})
        log.info("%s 거부 → 팔(plan %s)", cell, plan_id)

    def scan(self, cell, dry: bool = False):
        """작업 전 둘러보기를 팔에 시킨다(arm/scan, ADR 0019). dry면 할 수 있는지만(이 팔이고 살아 있다). scan_id를 돌려준다"""
        if cell != self.cell:
            return None if not dry else False
        if dry:
            return self.link.alive
        self._scan_seq = getattr(self, "_scan_seq", 0) + 1
        scan_id = f"scan-{cell}-{time.strftime('%Y%m%d-%H%M%S')}-{self._scan_seq}"
        self._send("arm/scan", {"scan_id": scan_id, "preset": self.scan_preset,
                                **({"outer_pan_deg": self.scan_outer_pan} if self.scan_outer_pan else {})})
        return scan_id

    def stop(self, cell):
        if cell != self.cell:
            return self.fallback.stop(cell)
        u = self.rt.units[cell] if self.rt else None
        reason = "estop" if u is not None and u.state == "estopped" else "pause"
        body = {"reason": reason}
        if u is not None and u.task_id:
            body["task_id"] = u.task_id
        self._send("arm/stop", body)
        self.task = None

    def reset(self, cell):
        if cell != self.cell:
            return self.fallback.reset(cell)
        self.task, self.p = None, 0.0

    def confirmed(self, cell, task_id, result):
        if cell != self.cell or not task_id:
            return
        body = {"task_id": task_id, "result": result}
        if task_id in self.link.task_plan:
            body["plan_id"] = self.link.task_plan[task_id]
        self._send("arm/result", body)

    # 팔 → 서버
    def _mine(self) -> dict | None:
        s = self.link.status
        return s if s and self.task and s.get("task_id") == self.task else None

    def progress(self, cell):
        if cell != self.cell:
            return self.fallback.progress(cell)
        s = self._mine()
        if s and s["phase"] == "done":
            self.p = 1.0
            return 1.0, True
        if s and s["phase"] == "running":
            if "progress" in s:
                self.p = max(self.p, min(0.99, float(s["progress"])))
            else:  # 팔이 진행률을 안 보내면 시간으로 추정(0.05 → 0.95). 팔이 실행을 알린 뒤에만
                self.p = max(self.p, 0.05 + 0.9 * min(1.0, (now_ms() - self.run_ms) / self.travel_ms))
        return self.p, False

    def trace(self, cell) -> dict | None:
        """실행 기록(에피소드)에 남길 팔 쪽 상태: 팔이 알린 단계. 관절은 get_state에 있다"""
        s = self._mine() if cell == self.cell else None
        return {k: s[k] for k in ("phase", "step", "progress", "message") if k in s} if s else None

    def fault(self, cell) -> str | None:
        """실행이 실패했으면 한 번만 까닭을 준다(서버가 일시정지 + ROBOT_FAULT)"""
        if cell != self.cell or not self.task:
            return None
        s = self._mine()
        why, key = None, None
        if s and s["phase"] == "failed":
            why, key = s.get("message") or "팔이 실패를 알렸다", ("failed", self.task)
        elif now_ms() - self.run_ms > ALIVE_MS and not self.link.alive:
            why, key = f"팔(젯슨) 응답 없음({ALIVE_MS // 1000}초)", ("silent", self.task)
        elif s is None and now_ms() - self.run_ms > ACK_MS:
            why, key = f"팔이 {ACK_MS // 1000}초 안에 실행을 시작하지 않았다(경로 불일치?)", ("noack", self.task)
        if why is None or self.reported == key:
            return None
        self.reported = key
        return why

    def get_state(self, cell):
        if cell != self.cell:
            return self.fallback.get_state(cell)
        # 트윈: 이 자리의 Mock 자세를 진행률에 맞춰 놓는다(SO-101 모델이 생기면 바꾼다)
        u = self.fallback.units[cell]
        if self.p >= 1.0:
            u.update(phase="done", sub=1.0)
        elif self.p > 0:
            u.update(phase="stopped", offset=self.p, sub=0.0)
        else:
            u.update(phase="idle", offset=0.0, sub=0.0)
        out = self.fallback.get_state(cell) or {"joints": {}}
        joints = (self.link.status or {}).get("joints_deg") if self.link.alive else None
        if joints:
            out["joints"] = {**out["joints"], **{k: float(v) for k, v in joints.items()}}
        return out if out["joints"] else None

    def close(self):
        self.fallback.close()


class ArmCamera:
    """Camera: 팔 로봇은 팔이 보낸 영상(arm/frame), 나머지는 fallback(Mock)"""

    def __init__(self, fallback, link: ArmLink):
        self.fallback, self.link, self.cell = fallback, link, link.cell
        self._blank: dict[tuple[int, int], np.ndarray] = {}
        self._ph: dict[tuple[int, int], bytes] = {}
        self._bad_since: float | None = None

    def cells(self) -> list[str]:
        return self.fallback.cells()

    def _image(self, w: int, h: int) -> np.ndarray:
        # 서버는 팔 영상의 화소를 쓰지 않는다(인식은 팔이 했다). 크기만 맞춘 빈 배열
        if (w, h) not in self._blank:
            self._blank[(w, h)] = np.broadcast_to(np.zeros(3, np.uint8), (h, w, 3))
        return self._blank[(w, h)]

    def _placeholder(self) -> bytes:
        size = self.link.size()
        if size not in self._ph:
            from mock.frames import encode_png

            img = np.full((size[1], size[0], 3), 34, np.uint8)
            img[::24, :] = 44  # 꺼진 화면임을 알 수 있게 옅은 줄
            self._ph[size] = encode_png(img)
        return self._ph[size]

    def latest(self, cell: str) -> Frame:
        if cell != self.cell:
            return self.fallback.latest(cell)
        w, h = self.link.size()
        meta = {"plan": self.link.fresh_plan()}
        if self.link.frame and now_ms() - self.link.frame_ms <= FRAME_FRESH_MS:
            return Frame(cell, self._image(w, h), self.link.frame_ms, self.link.frame, "image/jpeg", meta)
        return Frame(cell, self._image(w, h), now_ms(), self._placeholder(), "image/png", meta)

    def stream_frame(self, cell: str) -> tuple[bytes, str]:
        f = self.latest(cell)
        return f.encoded, f.mime

    def calibration(self, cell: str) -> dict:
        cal = self.fallback.calibration(cell)
        if cell != self.cell:
            return cal
        if self.link.h:  # 팔이 자기 자세·깊이로 계산해 보낸 것(가상 팔). 실물 팔은 아직 안 보낸다
            return {"surface": cal.get("surface"), "H": list(self.link.h)}
        # 종이 픽셀 → 사이트 면 mm는 재지 않았다. Mock 호모그래피를 팔 프레임 크기에 맞춰 늘린다: H' = H · S
        mw, mh = self.fallback.latest(cell).size
        w, h = self.link.size()
        H = np.array(cal["H"], float).reshape(3, 3) @ np.diag([mw / w, mh / h, 1.0])
        return {"surface": cal.get("surface"), "H": [float(v) for v in H.ravel()]}

    def is_static(self, cell: str) -> bool:
        return False if cell == self.cell else bool(getattr(self.fallback, "static", False))

    def on_robot(self, cell: str) -> bool:
        """카메라가 팔에 달려 함께 움직인다(장면 변화 감시를 끄고, 실행 중 영상 위에 경로를 그리지 않는다)"""
        return cell == self.cell

    def problem(self, cell: str) -> str | None:
        """팔 영상을 못 받는 까닭(서버가 CAMERA_LOST 경고로 낸다). 잠깐 끊기는 것은 넘긴다"""
        if cell != self.cell:
            return None
        why = None
        if not self.link.alive:
            why = "젯슨 팔 프로그램 응답 없음(arm/status)"
        elif not self.link.frame or now_ms() - self.link.frame_ms > FRAME_FRESH_MS:
            why = "팔 카메라 영상 없음(arm/frame)"
        if why is None:
            self._bad_since = None
            return None
        t = time.time()
        if self._bad_since is None:
            self._bad_since = t
        return why if t - self._bad_since >= PROBLEM_AFTER_S else None

    @property
    def static(self) -> bool:
        return False

    def close(self) -> None:
        self.fallback.close()


PROBLEM_AFTER_S = 8.0


class ArmVision:
    """VisionAdapter: 팔 로봇은 팔이 보낸 경로(arm/plan), 나머지는 fallback(Mock 비전)"""

    def __init__(self, fallback, link: ArmLink):
        self.fallback, self.link, self.cell = fallback, link, link.cell

    def infer(self, frame: Frame) -> VisionResult:
        if frame.cell != self.cell:
            return self.fallback.infer(frame)
        plan = frame.meta.get("plan")
        if not plan:
            return VisionResult([], 0.0, None, 0.0)  # 팔이 경로를 보내지 않았다: 제안하지 않는다
        return VisionResult([[float(x), float(y)] for x, y in plan["path_px"]], float(plan.get("confidence", 0.5)), None,
                            float(plan.get("latency_ms", 0.0)), plan.get("model_version"))

    def proposed(self, cell: str, task_id: str, frame: Frame) -> None:
        plan = frame.meta.get("plan") if cell == self.cell else None
        if plan:
            self.link.task_plan[task_id] = plan["plan_id"]

    def metrics(self, cell: str, now: int) -> dict | None:
        if cell != self.cell:
            return self.fallback.metrics(cell, now)
        return None
