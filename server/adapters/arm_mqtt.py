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
  WELD_SCAN_LOOK        둘러보기 뒤 대상(연결핀)을 바라보는 자세로 보낼까(기본 1, 0이면 시작 자세에 둔다. ADR 0029)
  WELD_MAP_SEAM         지도로 낸 이음선 경로(world/weld)를 제안으로 낼까(기본 1, 0이면 내지 않는다. ADR 0030)
  WELD_CORNER_PATHS     프레임 코너마다 가르친 경로 파일(tools/scan-upper-view의 ABC_final.json 꼴). 있으면 world/corners를 제안으로 낸다(ADR 0044)
  WELD_CORNER_PREMAP    1이면 미리 만든 지도(이 서버가 시키지 않은 둘러보기)의 코너도 제안으로 낸다. 작업이 끝나 쉬면 같은 지도로 다시 제안한다(ADR 0046: 시연은 오전에 둘러본 지도로 '용접 구역 확인'부터)
  WELD_REST_Q           쉬는 자세 5관절 파일(JSON 배열, 기본 ~/data/robot/rest_q.json). 코너 용접이 끝나면 여기로 돌아간다
  WELD_PATROL           1이면 구역 순찰(ADR 0050): 미리 만든 지도의 구역을 바로 제안하지 않고, 팔이 가르친 바라보기 자세를 좌우로 돌아본 뒤
                        한 구역을 골라 그 구역을 바라보며 제안한다. WELD_CORNER_PATHS·WELD_CORNER_PREMAP과 함께 쓴다
  WELD_PATROL_AUTO      0이면 스스로 순찰하지 않는다(사람이 '주변 둘러보기'를 누를 때만). 기본 1: 운영자 화면이 붙어 있고 팔이 쉬면 스스로 돈다
  WELD_PATROL_SWEEP     0이면 다른 구역을 들르지 않고 제안할 구역으로 바로 간다(실물 팔은 자세 하나에 십여 초가 걸린다). 기본 1: 모든 구역을 좌우로 돌아본다

지도로 낸 이음선 경로(ADR 0030): Spark가 바라보기 자세의 영상으로 연결핀 칼라 끝의 관절 경로를 내면(world/weld), 이 서버가 시킨
둘러보기이고 팔이 바라보기 자세에 쉬고 있을 때 팔이 낸 경로(arm/plan)처럼 들고 있는다 → 비전 단계가 제안으로 낸다.
승인하면 arm/decision에 trace(관절 경로)를 실어 보내고, 팔은 선 찾기(follow5) 대신 그 경로를 우리 서보 드라이버로 따라간다.
"""
from __future__ import annotations

import json
import logging
import os
import time

import numpy as np

from adapters.base import Frame, VisionResult

log = logging.getLogger("robot.arm")

ALIVE_MS = 5000  # arm/status가 이보다 오래 없으면 팔(젯슨 프로그램)이 꺼진 것으로 본다
PLAN_GONE_MS = 4000  # 승인 대기 중인 제안의 경로를 팔이 이만큼 더 보내지 않으면(거뒀거나 다른 경로로 바꿨다) 제안을 닫는다
LOOK_WITHIN_MS = 15 * 60 * 1000  # 둘러보기를 시킨 뒤 이 안에 온 바라보기 자세만 팔에 보낸다(지난 지도의 자세로 움직이지 않게)
RESCAN_WINDOW_MS = 30 * 60 * 1000  # 이 안의 '스스로 둘러보기'만 센다
TARGET_FRESH_MS = 20_000  # world/target은 retained다: 이보다 오래된 lost는 서버가 켜지기 전의 것일 수 있어 따르지 않는다
RUN_SILENT_MS = 20000  # 실행 중 arm/status가 이보다 오래 없으면 응답 없음. 닿을 때까지 내려가기(_descend)는 6초쯤 상태를 보내지 않는다(2026-12-15 실물: 5초로는 A 용접 중 거짓 ROBOT_FAULT)
ACK_MS = 8000  # 승인을 보낸 뒤 이 안에 팔이 그 작업으로 running을 알리지 않으면 실패로 본다
PLAN_FRESH_MS = 5000  # 팔은 기다리는 동안 2초마다 같은 경로를 다시 보낸다
MAP_PLAN_MS = 10 * 60 * 1000  # 지도로 낸 경로(한 번 온다)는 팔이 그 자리에 쉬는 동안 이만큼 유효하다
FRAME_FRESH_MS = 5000
SETTLE_MS = 2500  # 사람이 누른 둘러보기(ADR 0049): 멈춘 팔이 이만큼 이어서 쉬고 있어야 다음을 보낸다(막 보낸 명령과 엇갈리지 않게)
RETURN_MS = 90_000  # 멈추고 쉬는 자세로 돌아올 때까지 기다리는 한도
SCAN_ACK_MS = 6000  # 둘러보기를 보낸 뒤 팔이 시작을 알릴 때까지
SCAN_HOLD_MS = 5 * 60 * 1000  # 둘러본 뒤 새 지도의 구역을 기다리는 한도. 지나면 옛 지도로 되돌아간다(Spark가 꺼졌을 때 갇히지 않게)
REST_TOL_DEG = 4.0
PATROL_ACK_MS = 6000  # 순찰(ADR 0050): 바라보기 자세를 보낸 뒤 팔이 움직이기 시작할 때까지
PATROL_ARRIVE_MS = 60_000  # 그 자세에 닿을 때까지
PATROL_DWELL_MS = 700  # 닿은 자리에서 잠깐 본다(영상이 한 장은 나가게)
PATROL_WAIT_MS = 1200  # 작업이 닫힌 뒤 순찰을 시작하기 전 쉬는 시간(막 보낸 명령과 엇갈리지 않게)
JOINTS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll")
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
        self.map_traces: dict[str, dict] = {}  # 지도로 낸 경로 plan_id → 관절 경로(world/weld, ADR 0030)
        self.map_only = False  # 코너 용접(ADR 0044): 팔이 선 찾기로 낸 경로(arm/plan)는 제안하지 않는다
        self.premap = False  # 미리 만든 지도의 코너(ADR 0046): 시간이 지나도 낡지 않는다
        self.hold = False  # 사람이 둘러보기를 눌렀다(ADR 0049): 새 지도의 구역이 올 때까지 옛 경로로 제안하지 않는다
        self.rearm = None  # 제안이 닫히면 같은 지도로 다시 제안하는 함수(어댑터가 넣는다)

    def on_message(self, name: str, payload) -> None:
        t = now_ms()
        if name == "arm/frame":
            self.frame, self.frame_ms = payload, t
        elif name == "arm/plan":
            if self.map_only:  # 코너 용접: 선 찾기 경로가 들고 있는 코너 제안을 덮지 않게 버린다(ADR 0044)
                return
            self.plan, self.plan_ms = payload, t
            if payload.get("h_px_to_mm"):
                self.h = [float(v) for v in payload["h_px_to_mm"]]
        elif name == "arm/status":
            prev = (self.status or {}).get("phase")
            self.status, self.status_ms = payload, t
            if payload.get("phase") != prev:
                log.info("팔 %s: %s %s", self.cell, payload.get("phase"), payload.get("message") or payload.get("step") or "")

    def fresh_plan(self) -> dict | None:
        if self.hold:
            return None
        p = self.plan
        if (not p or p["plan_id"] in self.closed_plans) and self.rearm:
            self.rearm()  # 미리 만든 지도(ADR 0046): 작업이 끝났으면 같은 지도로 새 제안
            p = self.plan
        if not p or p["plan_id"] in self.closed_plans:
            return None
        if self.map_only and p["plan_id"] not in self.map_traces:
            return None
        if p["plan_id"] in self.map_traces:  # 지도로 낸 경로: 팔이 그 자리에 쉬는 동안만(움직이면 영상의 경로가 맞지 않다)
            ok = (self.status or {}).get("phase") in ("searching", "waiting") and (self.premap or now_ms() - self.plan_ms <= MAP_PLAN_MS)
            return p if ok else None
        return p if now_ms() - self.plan_ms <= PLAN_FRESH_MS else None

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
        self.look_on = os.environ.get("WELD_SCAN_LOOK", "1") != "0"
        self.last_scan: tuple[str, int] | None = None  # 이 서버가 마지막으로 시킨 둘러보기(scan_id, 시각)
        self.req: dict | None = None  # 사람이 누른 둘러보기의 진행: stage settle → rest → sent → scan → map
        self.looked: set[str] = set()  # 바라보기 자세를 이미 보낸 둘러보기
        self.map_seam_on = os.environ.get("WELD_MAP_SEAM", "1") != "0"
        self.rescan_on = os.environ.get("WELD_AUTO_RESCAN", "1") != "0"  # 대상이 사라지면 스스로 다시 둘러본다(ADR 0031)
        # 스스로 다시 둘러볼 때는 짧게(가까운·가운데 줄 20곳, 실물 약 70초. 59곳은 139초): 대상 자리·이음선은 0.6mm 안으로 같다(ADR 0031)
        self.rescan_preset = os.environ.get("WELD_RESCAN_PRESET") or "refind"
        # 둘러보기를 서서 찍나(stop, 기본), 서지 않고 지나며 찍나(sweep, ADR 0032). 스스로 다시 둘러볼 때는 따로 정할 수 있다
        self.scan_motion = os.environ.get("WELD_SCAN_MOTION") or "stop"
        self.rescan_motion = os.environ.get("WELD_RESCAN_MOTION") or self.scan_motion
        sd = os.environ.get("WELD_SCAN_SWEEP_DEG_S") or ""
        self.sweep_deg_s = float(sd) if sd else None
        self.rescan_max = int(os.environ.get("WELD_RESCAN_MAX", "2"))    # 사람 손 없이 연달아 스스로 둘러보는 횟수(잘못 본 '사라짐'으로 팔이 끝없이 돌지 않게)
        self.rescan_times: list[int] = []
        self.plan_map: dict[str, str] = {}  # 지도로 낸 경로 plan_id → 그 지도
        self.lost_maps: set[str] = set()  # 대상이 사라졌다고 본 지도: 그 지도로 낸 바라보기 자세·이음선 경로는 쓰지 않는다
        self.rescanned: dict[str, str] = {}  # 대상을 잃어 다시 둘러보기를 시킨 지도 → 못 한 까닭을 한 번만 적으려고(지도 id → 마지막 까닭 또는 "sent")
        self.corner_paths = os.environ.get("WELD_CORNER_PATHS") or ""  # 코너마다 가르친 경로(ADR 0044)
        self.rest_q_file = os.path.expanduser(os.environ.get("WELD_REST_Q") or "~/data/robot/rest_q.json")
        self.link.map_only = bool(self.corner_paths)
        # 미리 만든 지도(ADR 0046): 가르친 경로는 관절 경로라 지도를 만든 때와 상관없다. 코너가 있는지만 그 지도로 본다
        self.premap = os.environ.get("WELD_CORNER_PREMAP") == "1"
        self.link.premap = self.premap
        self.premap_body: dict | None = None
        self.premap_n = 0
        # 구역 순찰(ADR 0050): 제안은 순찰이 끝날 때만 낸다(같은 지도로 곧바로 다시 제안하지 않는다)
        self.patrol_on = os.environ.get("WELD_PATROL") == "1" and self.premap and bool(self.corner_paths)
        self.patrol_auto = os.environ.get("WELD_PATROL_AUTO", "1") != "0"
        self.patrol_sweep = os.environ.get("WELD_PATROL_SWEEP", "1") != "0"
        self.pt: dict | None = None  # 순찰 진행: way[(이름, 관절 각)] · i · stage(send → ack → move → dwell) · pick · reason
        self.need_patrol = self.patrol_on  # 처음, 작업이 닫힌 뒤(확인·거부), 새 지도가 온 뒤
        self.patrol_forced = False  # 사람이 눌렀다: 운영자 화면이 없어도 돈다
        self.patrol_idle_ms = 0  # 작업이 닫힌 시각
        self.patrol_seq = 0
        self.pick_last: str | None = None  # 마지막으로 제안한 구역(다음 순찰은 그다음 순서를 고른다)
        self.pick_why: str | None = None  # 그 구역이 어떻게 끝났나: welded(결과를 남김) · rejected(거부) · started(용접하다 멈춤)
        self.proposed_pick: str | None = None  # 지금 제안에서 서버가 고른 구역
        self.patrol_note: tuple[str, str] | None = None  # 서비스가 한 번 가져가 알람으로 낼 글 (severity, message)
        self.link.hold = self.patrol_on
        self.link.rearm = self._rearm if self.premap and not self.patrol_on else None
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
            if name == "arm/status" and self.req:
                self._scan_status(payload)
            if name == "arm/status" and self.pt:
                self._patrol_status(payload)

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
        p = self.link.fresh_plan()
        if want and p and p["plan_id"] == want:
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
        self.seq = None
        body = {"plan_id": plan_id, "task_id": u.task_id, "approve": True, "path_px": u.proposal.path_px, "edited": bool(u.proposal.edited)}
        trace = self.link.map_traces.get(plan_id)
        if trace and "corners" in trace:  # 프레임 코너(ADR 0044): 사람이 고른 코너의 가르친 경로
            todo = list(u.corners or ([u.corner] if u.corner else []))
            traces = trace["corners"]
            missing = [c for c in todo if not traces.get(c)]
            if not todo or missing:
                log.warning("%s 고른 코너(%s)의 경로가 없다: 보내지 않는다", cell, "·".join(missing) or "없음")
                return
            # 여러 코너를 이어서(ADR 0046): 하나씩 보내고, 팔이 끝(done)을 알리면 쉬는 자세로 돌아온 뒤 다음 것을 보낸다
            self.seq = {"plan_id": plan_id, "todo": todo, "i": 0, "next_at": None, "body": body}
            trace = traces[todo[0]]
            self.pick_last, self.pick_why = todo[-1], "started"  # 결과를 남기면 welded: 다음 순찰은 그다음 순서부터(ADR 0050)
        if trace:  # 지도로 낸 경로: 팔은 관절 경로를 따라간다. 사람이 고친 픽셀 경로는 관절 경로에 들어가지 않는다
            body["trace"] = trace
            if u.proposal.edited:
                log.warning("%s 지도로 낸 경로는 고친 점을 따르지 않는다(관절 경로 그대로): %s", cell, plan_id)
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
        if self.patrol_on:  # 거부: 다시 돌아보고 다음 순서의 구역을 제안한다(ADR 0050)
            if self.proposed_pick:
                self.pick_last, self.pick_why = self.proposed_pick, "rejected"
            self._patrol_again()

    # 사람이 누른 둘러보기(ADR 0049)
    def request_scan(self, cell, dry: bool = False, moving: bool = False) -> str | None:
        """둘러보기를 예약한다. dry면 할 수 있는지만(안 되면 까닭). moving = 용접 중이거나 도중에 멈췄다: 쉬는 자세까지 돌아온 것을 확인하고 시작한다"""
        if cell != self.cell:
            return "이 로봇은 둘러보기를 하지 않는다(실물·가상 팔만)"
        st = self.link.status or {}
        if dry:
            if not self.link.alive:
                return "팔이 응답하지 않는다"
            if (self.req and self.req["stage"] != "map") or self.pt or st.get("phase") == "scanning":
                return "이미 둘러보는 중이다"
            return None
        now = now_ms()
        self.link.hold = self.premap  # 미리 만든 지도를 쓸 때만: 옛 지도로 곧바로 다시 제안하는 길을 막는다
        self.need_patrol = False  # 지도를 다시 만든다: 순찰은 새 지도의 구역이 온 뒤에(ADR 0050)
        ready = not moving and st.get("phase") in ("searching", "waiting")
        self.req = {"stage": "settle", "since": now, "rest_ms": None, "rest": not ready}
        if ready:
            self._scan_go()
        return None

    def _scan_go(self) -> None:
        self.req = {"stage": "sent", "since": now_ms(), "id": self.scan(self.cell)}

    def _scan_end(self) -> None:
        self.req, self.link.hold = None, self.patrol_on  # 순찰 모드에서는 순찰이 끝나야 제안한다
        if self.patrol_on:
            self._patrol_again()

    # 구역 순찰(ADR 0050): 가르친 바라보기 자세를 좌우로 돌아보고, 한 구역을 골라 그 구역을 바라보며 제안한다
    def _patrol_again(self, forced: bool = False) -> None:
        self.need_patrol, self.patrol_idle_ms = True, now_ms()
        self.patrol_forced = self.patrol_forced or forced
        self.link.hold = True

    def request_patrol(self, cell, dry: bool = False) -> str | None:
        """사람이 누른 순찰. dry면 할 수 있는지만(안 되면 까닭)"""
        if cell != self.cell or not self.patrol_on:
            return "이 로봇은 순찰하지 않는다"
        if dry:
            if not self.link.alive:
                return "팔이 응답하지 않는다"
            if self.pt or (self.req and self.req["stage"] != "map") or (self.link.status or {}).get("phase") == "scanning":
                return "이미 둘러보는 중이다"
            if not self._ready(self._taught()):
                return "용접 구역을 모른다(주위 인지 · 사전 준비에서 지도를 먼저 만든다)"
            return None
        self._patrol_again(forced=True)
        return None

    def _taught(self) -> dict:
        try:
            return json.load(open(self.corner_paths, encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _ready(self, tr: dict) -> list[str]:
        """지금 지도에서 찾았고 가르친 경로가 있는 구역(작업 순서 = 이름 순서)"""
        body = self.premap_body or {}
        return sorted(c["id"] for c in body.get("corners", []) if c.get("found") and self._corner_trace(tr, c["id"], None))

    def _next_pick(self, ready: list[str]) -> tuple[str, str]:
        """제안할 구역 하나와 그 까닭. 규칙은 작업 순서(이름 순서)뿐이다: 처음은 첫 구역, 그 뒤는 앞 구역의 다음. 인식 점수로 고르지 않는다"""
        last = self.pick_last
        if last is None or len(ready) == 1:
            return ready[0], "작업 순서의 첫 구역"
        if self.pick_why == "started" and last in ready:  # 용접하다 멈췄다(둘러보기를 눌렀거나 정지): 끝나지 않은 그 구역을 다시
            return last, f"구역 {last} 용접이 끝나지 않아 다시"
        nxt = next((c for c in ready if c > last), ready[0])
        if self.pick_why == "rejected":
            return nxt, f"구역 {last}를 거부해 다음 순서로"
        return nxt, f"구역 {last}를 마쳐 다음 순서로"

    def patrol_tick(self, cell, state: str | None, operator: bool) -> None:
        """순찰을 시작하거나 한 걸음 나아가게 한다(서비스가 100ms마다 부른다). 알릴 글은 patrol_note에 둔다"""
        if cell != self.cell or not self.patrol_on:
            return
        now, st = now_ms(), self.link.status or {}
        resting = st.get("phase") in ("searching", "waiting") and not st.get("task_id")
        r = self.pt
        if r is None:
            if not self.need_patrol or self.req or state != "idle" or not self.link.alive or not resting:
                return
            if not (self.patrol_forced or (self.patrol_auto and operator)):
                return
            if now - self.patrol_idle_ms < PATROL_WAIT_MS:
                return
            tr = self._taught()
            ready = self._ready(tr)
            if not ready:
                return  # 지도의 구역이 아직 없다(오면 시작한다)
            pick, why = self._next_pick(ready)
            look = {c: [float(v) for v in tr[c]["look_deg"]] for c in ready}
            # 고른 구역에서 먼 쪽부터 훑어 고른 구역에서 끝낸다(한 방향으로 돌아본다)
            others = sorted((c for c in ready if c != pick), key=lambda c: -abs(look[c][0] - look[pick][0])) if self.patrol_sweep else []
            way = [(f"구역 {c}", look[c]) for c in others]
            way.append((f"구역 {pick}", look[pick]))
            q, rest = st.get("joints_deg") or {}, self._rest()
            near_any = any(self._near(g, q) for _, g in way) or (rest is not None and self._near(rest, q))
            if rest is not None and not near_any:  # 멈춘 자리(용접선 근처)일 수 있다: 먼저 쉬는 자세로
                way.insert(0, ("쉬는 자리", rest))
            self.patrol_seq += 1
            self.pt = {"way": way, "i": 0, "stage": "send", "since": now, "pick": pick, "reason": why, "ready": ready}
            self.need_patrol, self.patrol_forced = False, False
            log.info("%s 순찰 시작: %s → 제안할 구역 %s(%s)", cell, " → ".join(n for n, _ in way), pick, why)
            r = self.pt
        name, goal = r["way"][r["i"]]
        why = None
        if not self.link.alive:
            why = "팔이 응답하지 않는다"
        elif r["stage"] == "send":
            if resting:
                self._send("arm/look", {"scan_id": f"patrol-{self.cell}-{self.patrol_seq}-{r['i']}"[:64], "joints_deg": dict(zip(JOINTS, goal)), "label": name})
                r.update(stage="ack", since=now, moved=False, back=False)
            elif now - r["since"] > PATROL_ARRIVE_MS:
                why = "팔이 쉬지 않는다"
        elif r["stage"] in ("ack", "move"):
            if r.get("back"):
                if self._near(goal, st.get("joints_deg") or {}):
                    r.update(stage="dwell", since=now)
                else:
                    why = f"{name}을 바라보는 자세에 닿지 못했다({st.get('message') or '관절 각이 다르다'})"
            elif r["stage"] == "ack" and now - r["since"] > PATROL_ACK_MS:
                if self._near(goal, st.get("joints_deg") or {}):
                    r.update(stage="dwell", since=now)  # 이미 그 자세였다
                else:
                    why = "팔이 순찰을 시작하지 않았다"
            elif now - r["since"] > PATROL_ARRIVE_MS:
                why = f"{name}까지 가지 못했다(시간 초과)"
        elif r["stage"] == "dwell" and now - r["since"] >= PATROL_DWELL_MS:
            if r["i"] + 1 < len(r["way"]):
                r.update(i=r["i"] + 1, stage="send", since=now)
                return self.patrol_tick(cell, state, operator)  # 다음 자세를 바로 보낸다
            else:
                self._patrol_done(state)
        if why:
            log.warning("%s 순찰 그만둠: %s", cell, why)
            self.pt = None
            self.patrol_note = ("warning", f"순찰을 끝내지 못했다: {why}. '주변 둘러보기'를 다시 누른다")

    def _patrol_status(self, s: dict) -> None:
        r, phase = self.pt, s.get("phase")
        if r["stage"] in ("ack", "move"):
            if phase == "scanning":
                r.update(stage="move", moved=True)
            elif phase in ("searching", "waiting") and r.get("moved"):
                r["back"] = True

    def _patrol_done(self, state: str | None) -> None:
        """순찰 끝: 고른 구역을 바라보는 자세에 서 있다 → 그 구역을 고른 제안을 든다(비전 단계가 제안으로 낸다)"""
        r, self.pt = self.pt, None
        self.link.hold = False
        self.proposed_pick = r["pick"]
        why = self.corners_plan(self.cell, self.premap_body, state, pick={"id": r["pick"], "candidates": r["ready"], "reason": r["reason"], "at": "bottom"})
        if why:
            self.link.hold = True
            self.patrol_note = ("warning", f"순찰은 끝났지만 제안하지 못했다: {why}")
        else:
            log.info("%s 순찰 끝 → 구역 %s 제안(%s)", self.cell, r["pick"], r["reason"])

    def _rest(self) -> list[float] | None:
        try:
            q = [float(v) for v in json.load(open(self.rest_q_file))]
        except (OSError, ValueError, TypeError):
            return None
        return q if len(q) == len(JOINTS) else None

    def _scan_status(self, s: dict) -> None:
        r, phase = self.req, s.get("phase")
        if r["stage"] == "settle":
            if phase in ("searching", "waiting") and not s.get("task_id"):
                r["rest_ms"] = r["rest_ms"] or now_ms()
            else:
                r["rest_ms"] = None
        elif r["stage"] == "rest":
            if phase == "scanning":
                r["moved"] = True
            elif phase == "searching" and r.get("moved"):
                r["back"] = True
        elif r["stage"] == "sent" and phase == "scanning":
            r.update(stage="scan", since=now_ms())
        elif r["stage"] == "scan" and phase != "scanning":
            if s.get("message"):  # 끝까지 못 돌았다: 팔이 까닭을 알린다
                r["failed"] = s["message"]
            elif not self.link.hold:
                self.req = None
            else:
                r.update(stage="map", since=now_ms())  # id는 그대로: 이 지도의 구역을 기다린다

    def scan_tick(self, cell) -> str | None:
        """예약한 둘러보기를 한 걸음 나아가게 한다. 못 하게 되면 까닭을 한 번 준다(옛 지도로 되돌린다)"""
        r = self.req
        if cell != self.cell or not r:
            return None
        now, st = now_ms(), self.link.status or {}
        why = None
        if not self.link.alive and r["stage"] != "map":
            why = "팔이 응답하지 않는다"
        elif r["stage"] == "settle":
            if r["rest_ms"] and now - r["rest_ms"] >= SETTLE_MS:
                rest, q = self._rest(), st.get("joints_deg") or {}
                if rest is None:
                    why = "쉬는 자세를 몰라 돌아갈 수 없다"
                elif all(j in q for j in JOINTS) and self._near(rest, q):
                    self._scan_go()
                else:  # 멈춘 자리(용접선 근처)에서 바로 돌지 않는다: 둘러보기와 같은 길로 쉬는 자세까지 먼저 간다
                    self._send("arm/look", {"scan_id": f"rest-{self.cell}-{now}", "joints_deg": dict(zip(JOINTS, rest)), "label": "쉬는 자리"})
                    self.req = {"stage": "rest", "since": now}
            elif now - r["since"] > RETURN_MS:
                why = "팔이 멈춘 뒤 쉬지 않는다"
        elif r["stage"] == "rest":
            if r.get("back"):
                if self._near(self._rest() or [], st.get("joints_deg") or {}):
                    self._scan_go()
                else:
                    why = f"쉬는 자세로 돌아오지 못했다({st.get('message') or '관절 각이 다르다'})"
            elif now - r["since"] > RETURN_MS:
                why = "쉬는 자세로 돌아오지 못했다(시간 초과)"
        elif r["stage"] == "sent" and now - r["since"] > SCAN_ACK_MS:
            why = "팔이 둘러보기를 시작하지 않았다"
        elif r["stage"] == "scan" and r.get("failed"):
            why = f"도중에 그만뒀다({r['failed']})"
        elif r["stage"] == "map" and now - r["since"] > SCAN_HOLD_MS:
            why = "둘러보기는 끝났지만 새 지도의 용접 구역이 오지 않는다(Spark 확인)"
        if why:
            log.warning("%s 둘러보기 그만둠: %s", cell, why)
            self._scan_end()
        return why

    @staticmethod
    def _near(rest: list[float], q: dict) -> bool:
        """쉬는 자세 근처인가. 손목 돌림은 351°로 읽힐 수 있어 보지 않는다"""
        return len(rest) == len(JOINTS) and all(j in q and abs(float(q[j]) - r) <= REST_TOL_DEG for j, r in zip(JOINTS[:4], rest))

    def scan(self, cell, dry: bool = False, reason: str | None = None):
        """작업 전 둘러보기를 팔에 시킨다(arm/scan, ADR 0019). dry면 할 수 있는지만(이 팔이고 살아 있다). scan_id를 돌려준다"""
        if cell != self.cell:
            return None if not dry else False
        if dry:
            return self.link.alive
        self._scan_seq = getattr(self, "_scan_seq", 0) + 1
        scan_id = f"scan-{cell}-{time.strftime('%Y%m%d-%H%M%S')}-{self._scan_seq}"
        motion = self.rescan_motion if reason == "target_lost" else self.scan_motion
        self._send("arm/scan", {"scan_id": scan_id, "preset": self.rescan_preset if reason == "target_lost" else self.scan_preset,
                                **({"outer_pan_deg": self.scan_outer_pan} if self.scan_outer_pan else {}),
                                **({"motion": "sweep", **({"sweep_deg_s": self.sweep_deg_s} if self.sweep_deg_s else {})} if motion == "sweep" else {}),
                                **({"reason": reason} if reason else {})})
        self.last_scan = (scan_id, now_ms())
        if reason != "target_lost":
            self.rescan_times.clear()  # 사람이 시킨 둘러보기: 스스로 둘러본 횟수를 다시 센다
        return scan_id

    def lost_plan(self, cell) -> bool:
        """지금 들고 있는 경로가, 대상이 사라졌다고 본 지도로 낸 것인가(그러면 서비스가 승인 대기 중인 제안을 거둔다)"""
        pid = (self.link.plan or {}).get("plan_id")
        return cell == self.cell and self.plan_map.get(pid) in self.lost_maps

    def target_lost(self, cell, body: dict, state: str | None) -> str | None:
        """대상이 보던 자리에서 사라졌다(world/target lost, ADR 0031) → 다시 둘러봐도 되나. 되면 None(서비스가 arm/scan을 시킨다), 아니면 까닭.
        방금 낸 판단이고(20초 안), 팔이 쉬고(searching·waiting), 작업이 없거나 승인만 기다릴 때. 한 지도에 한 번, 사람 손 없이 연달아 rescan_max번까지"""
        if cell != self.cell:
            return "이 팔이 아니다"
        mid = body.get("map_id")
        why = None
        if not self.rescan_on:
            why = "WELD_AUTO_RESCAN=0"
        elif self.rescanned.get(mid) == "sent":
            return "이미 시켰다"
        elif now_ms() - int(body.get("ts") or 0) > TARGET_FRESH_MS:
            why = "오래된 판단이다"
        else:
            self.lost_maps.add(mid)  # 방금 낸 판단이다: 그 지도의 경로는 이제 쓰지 않는다(다시 둘러보지 못해도)
        if why:
            pass
        elif len([t for t in self.rescan_times if now_ms() - t < RESCAN_WINDOW_MS]) >= self.rescan_max:
            why = f"스스로 둘러보기를 {self.rescan_max}번 했다(사람이 둘러보기를 누르면 다시 센다)"
        elif not self.link.alive:
            why = "팔이 응답하지 않는다"
        elif (self.link.status or {}).get("phase") not in ("searching", "waiting"):
            why = f"팔이 쉬지 않는다({(self.link.status or {}).get('phase')})"
        elif state not in (None, "idle", "completed", "proposed"):
            why = f"작업 중({state})"
        if why:
            if self.rescanned.get(mid) != why:  # 5초마다 오는 판단이라 같은 까닭은 한 번만 적는다
                self.rescanned[mid] = why
                log.info("%s 대상 사라짐 → 다시 둘러보지 않음: %s", cell, why)
            return why
        self.rescanned[mid] = "sent"
        self.rescan_times.append(now_ms())
        log.info("%s 대상 사라짐(%s, 확정까지 %sms) → 다시 둘러본다", cell, body.get("label") or body.get("object_id"),
                 int(body.get("ts") or 0) - int(body.get("lost_ts") or 0))
        return None

    def look(self, cell, body: dict, state: str | None) -> str | None:
        """둘러보기 지도가 낸 대상 바라보기 자세(world/look, ADR 0029) → 팔에 arm/look. 보냈으면 None, 아니면 까닭.
        이 서버가 방금 시킨 둘러보기의 것이고, 팔이 쉬고(searching·waiting) 작업이 없을(idle·completed) 때만. 한 둘러보기에 한 번"""
        if cell != self.cell:
            return "이 팔이 아니다"
        mid = body.get("map_id")
        why = None
        if not self.look_on:
            why = "WELD_SCAN_LOOK=0"
        elif body.get("status") != "ok":
            why = f"자세 없음({body.get('status')}: {body.get('message') or ''})"
        elif not self.last_scan or mid != self.last_scan[0]:
            why = f"이 서버가 시킨 둘러보기가 아니다({mid})"
        elif now_ms() - self.last_scan[1] > LOOK_WITHIN_MS:
            why = "둘러보기가 오래전이다"
        elif mid in self.looked:
            why = "이미 보냈다"
        elif not self.link.alive:
            why = "팔이 응답하지 않는다"
        elif (self.link.status or {}).get("phase") not in ("searching", "waiting"):
            why = f"팔이 쉬지 않는다({(self.link.status or {}).get('phase')})"
        elif state not in (None, "idle", "completed"):
            why = f"작업 중({state})"
        if why:
            log.info("%s 바라보기 자세 → 보내지 않음: %s", cell, why)
            return why
        self.looked.add(mid)
        self._send("arm/look", {"scan_id": mid, "joints_deg": body["joints_deg"], **({"label": body["label"]} if body.get("label") else {})})
        log.info("%s 바라보기 자세 → 팔에 보냄(%s, %s, 거리 %smm)", cell, mid, body.get("label"), body.get("distance_mm"))
        return None

    def weld_plan(self, cell, body: dict, state: str | None) -> str | None:
        """지도로 낸 이음선 경로(world/weld, ADR 0030) → 팔이 낸 경로처럼 들고 있는다(비전 단계가 제안으로 낸다). 들었으면 None, 아니면 까닭.
        이 서버가 시킨 둘러보기이고, 그 바라보기 자세를 이 서버가 보냈고, 팔이 쉬고 작업이 없을 때만"""
        if cell != self.cell:
            return "이 팔이 아니다"
        mid, pid = body.get("map_id"), body.get("plan_id")
        why = None
        if not self.map_seam_on:
            why = "WELD_MAP_SEAM=0"
        elif body.get("status") != "ok":
            why = f"경로 없음({body.get('status')}: {body.get('message') or ''})"
        elif not self.last_scan or mid != self.last_scan[0]:
            why = f"이 서버가 시킨 둘러보기가 아니다({mid})"
        elif mid not in self.looked:
            why = "바라보기 자세를 보내지 않은 둘러보기다"
        elif mid in self.lost_maps:
            why = "대상이 사라진 지도다"
        elif now_ms() - self.last_scan[1] > 2 * LOOK_WITHIN_MS:
            why = "둘러보기가 오래전이다"
        elif pid in self.link.closed_plans or pid in self.link.map_traces:
            why = "이미 받은 경로다"
        elif not self.link.alive:
            why = "팔이 응답하지 않는다"
        elif (self.link.status or {}).get("phase") not in ("searching", "waiting"):
            why = f"팔이 쉬지 않는다({(self.link.status or {}).get('phase')})"
        elif state not in (None, "idle", "completed"):
            why = f"작업 중({state})"
        if why:
            log.info("%s 이음선 경로 → 들지 않음: %s", cell, why)
            return why
        path = [[float(x), float(y)] for x, y in body["path_px"]]
        self.link.plan = {"plan_id": pid, "path_px": path, "frame_size": body["frame_size"], "confidence": float(body.get("confidence", 0.6)),
                          "model_version": "map-seam/1", "start_px": path[0], "end_px": path[-1]}
        self.link.plan_ms = now_ms()
        self.plan_map[pid] = mid
        self.link.map_traces[pid] = {"joints_path": body["joints_path"], "return_deg": body["return_deg"],
                                     **{k: body[k] for k in ("step_ms", "dwell_ms", "label") if k in body}}
        log.info("%s 이음선 경로 → 제안으로(%s, %s, %s점, %smm)", cell, pid, body.get("seam"), len(body["joints_path"]), body.get("length_mm"))
        return None

    def _corner_trace(self, tr: dict, corner: str, rest: list[float] | None) -> dict | None:
        """가르친 경로 파일의 한 코너 → arm/decision.trace(run_traces.py와 같은 몸통 + 먼저 바라보기 자세, 끝나면 쉬는 자세)"""
        c = tr.get(corner) or {}
        cp = c.get("path") or {}
        look = c.get("look_deg")
        if not cp.get("ok") or not cp.get("joints_path") or not look:
            return None
        body = {"label": f"{corner} 모서리", "corner": corner, "joints_path": [[round(float(x), 2) for x in q] for q in cp["joints_path"]],
                "return_deg": [float(v) for v in (cp.get("return_deg") or look)], "look_deg": [float(v) for v in look],
                "step_ms": 400, "dwell_ms": 1200, "max_laser_miss": 0, "smooth": False, "waypoint": True}
        for k in ("laser_px", "vis", "dwell_s", "descend", "glide", "arc", "glide_lead", "live_interp"):
            if cp.get(k) is not None:
                body[k] = cp[k]
        if c.get("beam_px") is not None:
            body["beam_px"] = c["beam_px"]
        if rest:
            body["rest_deg"] = [float(v) for v in rest]
        return body

    def corners_plan(self, cell, body: dict, state: str | None, pick: dict | None = None) -> str | None:
        """둘러보기로 찾은 프레임 코너(world/corners, ADR 0044) → 가르친 경로가 있는 코너를 고를 수 있는 제안으로 들고 있는다.
        이 서버가 시킨 둘러보기이고, 팔이 쉬고 작업이 없을 때만. 들었으면 None, 아니면 까닭"""
        if cell != self.cell:
            return "이 팔이 아니다"
        mid = body.get("map_id")
        if self.link.hold and (self.req or not self.patrol_on):  # 사람이 누른 둘러보기의 새 지도만 받는다(ADR 0049). 순찰 모드는 아래에서 들고만 있는다
            if not self.req or self.req["stage"] != "map" or mid != self.req.get("id"):
                return "새로 둘러보는 중이다(옛 지도의 구역은 쓰지 않는다)"
            self._scan_end()
            self.premap_body = None  # 새 지도에서 못 찾으면 옛 지도로 다시 제안하지 않는다(구조물이 옮겨졌을 수 있다)
        pid = f"corners-{mid}"[:64]
        if self.patrol_on and pick is None:  # 순찰 모드(ADR 0050): 지도의 구역은 들고만 있는다. 제안은 순찰이 끝날 때 낸다
            if body.get("status") == "ok":
                fresh = not self.premap_body or self.premap_body.get("map_id") != mid
                self.premap_body = body
                if fresh and not self.pt:
                    self._patrol_again()
                return "순찰 뒤에 제안한다"
            return f"코너 없음({body.get('status')}: {body.get('message') or ''})"
        if self.premap and body.get("status") == "ok":
            self.premap_body = body  # 이 지도로 작업이 끝날 때마다 다시 제안한다
            cur = self.link.plan
            if cur and cur["plan_id"] not in self.link.closed_plans and self.plan_map.get(cur["plan_id"]) == mid:
                log.info("%s 프레임 코너 → 이미 들고 있다(%s)", cell, cur["plan_id"])
                return "이미 들고 있다"
            self.premap_n += 1
            pid = f"corners-{mid}"[:58] + f"-{self.premap_n}"
        why, tr = None, {}
        if not self.corner_paths:
            why = "WELD_CORNER_PATHS 없음"
        elif body.get("status") != "ok":
            why = f"코너 없음({body.get('status')}: {body.get('message') or ''})"
        elif not self.premap and (not self.last_scan or mid != self.last_scan[0]):
            why = f"이 서버가 시킨 둘러보기가 아니다({mid})"
        elif pid in self.link.closed_plans or pid in self.link.map_traces:
            why = "이미 받은 코너다"
        elif not self.link.alive:
            why = "팔이 응답하지 않는다"
        elif (self.link.status or {}).get("phase") not in ("searching", "waiting"):
            why = f"팔이 쉬지 않는다({(self.link.status or {}).get('phase')})"
        elif state not in (None, "idle", "completed"):
            why = f"작업 중({state})"
        else:
            try:
                tr = json.load(open(self.corner_paths, encoding="utf-8"))
            except (OSError, ValueError) as e:
                why = f"가르친 경로 파일을 못 읽는다({e})"
        if why:
            log.info("%s 프레임 코너 → 들지 않음: %s", cell, why)
            return why
        try:
            rest = json.load(open(self.rest_q_file))
        except (OSError, ValueError):
            rest = None
        traces, corners = {}, []
        for c in body["corners"]:
            t = self._corner_trace(tr, c["id"], rest) if c.get("found") else None
            if t:
                traces[c["id"]] = t
            corners.append({"id": c["id"], "found": bool(c.get("found")), "ready": t is not None,
                            **{k: c[k] for k in ("score", "moved_mm", "node_mm", "path_px") if k in c}})
        if not traces:
            log.info("%s 프레임 코너 → 들지 않음: 찾은 코너 가운데 가르친 경로가 있는 것이 없다", cell)
            return "용접할 코너 없음"
        first = next((c for c in corners if c["ready"] and pick and c["id"] == pick["id"]), None) or next(c for c in corners if c["ready"])
        size = body.get("frame_size") or list(self.link.size())
        path = first.get("path_px") or [[size[0] * 0.45, size[1] * 0.5], [size[0] * 0.55, size[1] * 0.5]]
        score = sum(float(c.get("score") or 0) for c in corners if c["ready"]) / max(1, len(traces))
        self.link.plan = {"plan_id": pid, "path_px": [[max(0.0, float(x)), max(0.0, float(y))] for x, y in path], "frame_size": size,
                          "confidence": round(min(1.0, score / 2.0), 3), "model_version": "frame-corners/1", "corners": corners,
                          **({"joint": pick} if pick and pick["id"] in traces else {})}
        self.link.plan_ms = now_ms()
        self.plan_map[pid] = mid
        self.link.map_traces[pid] = {"corners": traces}
        log.info("%s 프레임 코너 → 제안으로(%s, 고를 수 있는 코너 %s)", cell, pid, "·".join(traces))
        return None

    def _rearm(self) -> None:
        """미리 만든 지도(ADR 0046): 들고 있던 제안이 닫혔고(용접이 끝났거나 거부) 작업이 없으면 같은 지도의 코너로 다시 제안한다"""
        if not self.premap_body or not self.rt:
            return
        u = self.rt.units.get(self.cell)
        if u is None or u.state not in ("idle", "completed") or (u.state == "completed" and u.task_id):
            return
        if (self.link.status or {}).get("phase") not in ("searching", "waiting"):
            return
        self.corners_plan(self.cell, self.premap_body, u.state)

    def stop(self, cell):
        if cell != self.cell:
            return self.fallback.stop(cell)
        u = self.rt.units[cell] if self.rt else None
        if self.req and u is not None and u.state == "estopped":  # 예약한 둘러보기도 거둔다
            self._scan_end()
        if self.pt:  # 순찰 중이었다: 거두고, 재개해 쉬면 다시 돈다
            self.pt = None
            self._patrol_again()
        reason = "estop" if u is not None and u.state == "estopped" else "pause"
        self.seq = None  # 멈추면 다음 코너를 보내지 않는다(재개 뒤 다시 승인한다)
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
        if self.patrol_on:  # 결과를 남겼다: 다시 돌아보고 다음 구역을 제안한다(ADR 0050)
            if self.pick_why == "started":
                self.pick_why = "welded"
            self._patrol_again()

    # 팔 → 서버
    def _mine(self) -> dict | None:
        s = self.link.status
        return s if s and self.task and s.get("task_id") == self.task else None

    def progress(self, cell):
        if cell != self.cell:
            return self.fallback.progress(cell)
        q = getattr(self, "seq", None)
        if q:
            return self._seq_progress(cell, q)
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

    def _seq_progress(self, cell, q) -> tuple[float, bool]:
        """여러 코너 이어서 하기(ADR 0046). 전체 진행 = (끝낸 수 + 지금 코너 진행) / 고른 수. 마지막 코너가 끝나야 끝"""
        n = len(q["todo"])
        s = self._mine()
        if q["next_at"] is None and s and s["phase"] == "done":
            q["i"] += 1
            u = self.rt.units[cell]
            u.corners_done = q["i"]
            if q["i"] >= n:
                self.p = 1.0
                return 1.0, True
            q["next_at"] = now_ms()  # 팔이 쉬는 자세로 돌아와 searching이 되면 다음 코너를 보낸다
            self.p = 0.0
        if q["next_at"] is not None:
            st = self.link.status or {}
            if st.get("phase") in ("searching", "waiting") and not st.get("task_id"):
                nxt = q["todo"][q["i"]]
                trace = self.link.map_traces.get(q["plan_id"], {}).get("corners", {}).get(nxt)
                u = self.rt.units[cell]
                u.corner = nxt
                self.run_ms, self.reported, q["next_at"] = now_ms(), None, None
                self._send("arm/decision", {**q["body"], "trace": trace})
                log.info("%s 다음 코너 → 팔(%s, %d/%d)", cell, nxt, q["i"] + 1, n)
            return min(0.99, q["i"] / n), False
        if s and s["phase"] == "running" and "progress" in s:
            self.p = max(self.p, min(0.99, float(s["progress"])))
        return min(0.99, (q["i"] + self.p) / n), False

    def trace(self, cell) -> dict | None:
        """실행 기록(에피소드)에 남길 팔 쪽 상태: 팔이 알린 단계. 관절은 get_state에 있다"""
        s = self._mine() if cell == self.cell else None
        return {k: s[k] for k in ("phase", "step", "progress", "message") if k in s} if s else None

    def fault(self, cell) -> str | None:
        """실행이 실패했으면 한 번만 까닭을 준다(서버가 일시정지 + ROBOT_FAULT)"""
        if cell != self.cell or not self.task:
            return None
        q = getattr(self, "seq", None)
        if q and q["next_at"] is not None:  # 코너 사이: 팔이 쉬는 자세로 돌아오는 중(작업 번호 없이 searching)
            if now_ms() - q["next_at"] > RUN_SILENT_MS:
                key = ("between", self.task, q["i"])
                if self.reported != key:
                    self.reported = key
                    return f"다음 코너({q['todo'][q['i']]})로 넘어가지 못했다: 팔이 {RUN_SILENT_MS // 1000}초 안에 쉬는 자세로 돌아오지 않았다"
            return None
        s = self._mine()
        why, key = None, None
        if s and s["phase"] == "failed":
            why, key = s.get("message") or "팔이 실패를 알렸다", ("failed", self.task)
        elif now_ms() - self.run_ms > RUN_SILENT_MS and (self.link.status is None or now_ms() - self.link.status_ms > RUN_SILENT_MS):
            why, key = f"팔(젯슨) 응답 없음({RUN_SILENT_MS // 1000}초)", ("silent", self.task)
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
                            float(plan.get("latency_ms", 0.0)), plan.get("model_version"), plan.get("joint"))

    def corners(self, cell: str, frame: Frame) -> list[dict] | None:
        """이 제안이 프레임 코너면 고를 수 있는 코너들(ADR 0044)"""
        plan = frame.meta.get("plan") if cell == self.cell else None
        return plan.get("corners") if plan else None

    def proposed(self, cell: str, task_id: str, frame: Frame) -> None:
        plan = frame.meta.get("plan") if cell == self.cell else None
        if plan:
            self.link.task_plan[task_id] = plan["plan_id"]

    def metrics(self, cell: str, now: int) -> dict | None:
        if cell != self.cell:
            return self.fallback.metrics(cell, now)
        return None
