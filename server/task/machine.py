"""작업 상태 머신(로봇 하나 = 작업 단위 하나). 상태 전이는 여기서만 일어난다. server/docs/state-machine.md.

순수 모듈: MQTT·카메라·로봇을 모른다. 입력(명령, 비전 제안, 수렴 결과, 로봇 진행률)을 받아 상태를 바꾸고
보낼 메시지 [{suffix, payload}]를 돌려준다(payload에 v·ts는 붙이지 않는다. bus가 붙인다).
부수 효과(로봇 실행·정지, 프레임 멈추기, 저장)는 결과의 effects로 알리고 task/service.py가 처리한다.
Mock 서버(tools/mock/machine.mjs)와 같은 표를 따른다.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from snap.geometry import Pt, remaining, to_mm

Msg = dict[str, Any]

STATES = ("idle", "proposed", "editing", "running", "completed", "estopped", "paused")
NEED_TASK = ("edit_start", "edit_cancel", "drag", "approve", "reject", "confirm")
EDITED_CONFIDENCE_CAP = 0.97  # 사람이 고친 경로의 신뢰도 상한(수렴 점수가 1이어도 100%로 보이지 않게)
FAIL_STOP = 3  # 불합격이 이만큼 이어지면 그 로봇을 멈춘다(0이면 멈추지 않는다, ADR 0013)


@dataclass
class Proposal:
    path_px: list[Pt]
    path: list[Pt]
    confidence: float
    edited: bool = False
    corners: list[dict] | None = None  # 고를 수 있는 프레임 코너(task/proposal.corners, ADR 0044)
    joint: dict | None = None  # 프레임 연결부 작업(ADR 0043): {id, candidates, reason}


@dataclass
class Unit:
    cell: str
    surface: str | None
    frame_size: list[int]
    H: list[float]  # 픽셀 → 면 mm
    state: str = "idle"
    task_id: str | None = None
    task_seq: int = 0
    frame_seq: int = 0
    frame_id: str | None = None
    proposal: Proposal | None = None
    progress: float = 0.0  # 이 작업 전체 경로 기준 0~1
    done: float = 0.0  # 앞서 용접을 끝낸 몫(정지 뒤 재개하면 남은 경로만 다시 제안한다)
    resume_to: str | None = None
    alarm_seq: int = 0
    edit_from: Proposal | None = None
    pause_code: str | None = None  # 일시정지 까닭(재개할 때 그 알람을 푼다)
    live_overlay: bool = True  # False: 카메라가 팔에 달려 함께 움직인다(실행 중 영상 위에 경로를 그리지 않는다)
    fail_stop: int = FAIL_STOP
    fail_streak: int = 0  # 이어진 불합격 수(합격하거나 멈춘 뒤 재개하면 0)
    checks_pending: int = 0  # 관리자의 현장 확인을 기다리는 불합격 작업 수
    corner: str | None = None  # 승인 때 고른 코너(ADR 0044). 여러 개를 이어서 할 때는 지금 하는 코너
    corners: list[str] | None = None  # 승인 때 고른 코너 전부, 용접 순서(ADR 0046)
    corners_done: int = 0  # 그 가운데 끝낸 수(팔 어댑터가 하나 끝날 때마다 올린다)
    corner_sent: tuple | None = None  # task/state로 마지막에 알린 지금 코너(바뀌면 다시 알린다)


@dataclass
class Result:
    accepted: bool
    out: list[Msg] = field(default_factory=list)
    effects: list[tuple] = field(default_factory=list)  # ('execute', path_mm) ('stop',) ('freeze', frame_id) ('record', kind, detail)


def state_msg(u: Unit) -> Msg:
    body = {"state": u.state, "task_id": u.task_id}
    if u.corner and u.task_id and u.state in ("running", "paused", "estopped", "completed"):
        body["corner"] = u.corner  # 고른 코너(ADR 0045): 웹이 트윈에서 같은 연결부를 칠한다
        if u.corners:
            body["corners"], body["corners_done"] = list(u.corners), u.corners_done  # 이어서 할 코너 전부(ADR 0046)
    return {"suffix": "task/state", "payload": body}


def proposal_msg(u: Unit) -> Msg:
    p = u.proposal
    body = {"task_id": u.task_id, "path": p.path, "confidence": p.confidence, "frame_id": u.frame_id, "frame_size": u.frame_size, "path_px": p.path_px}
    if u.surface:
        body["surface"] = u.surface
    if p.joint:
        body["joint"] = p.joint
    if not u.live_overlay:
        body["live_overlay"] = False
    if p.corners:
        body["corners"] = p.corners
    return {"suffix": "task/proposal", "payload": body}


def progress_msg(u: Unit) -> Msg:
    return {"suffix": "task/progress", "payload": {"task_id": u.task_id, "progress": round(u.progress, 4)}}


def alarm(u: Unit, severity: str, code: str, message: str, active: bool = True, alarm_id: str | None = None, cmd_id: str | None = None) -> Msg:
    if alarm_id is None:
        u.alarm_seq += 1
        alarm_id = f"{u.cell}-{code.lower()}-{u.alarm_seq}"
    body = {"alarm_id": alarm_id, "severity": severity, "code": code, "message": message, "active": active}
    if cmd_id:
        body["cmd_id"] = cmd_id
    return {"suffix": "alarm", "payload": body}


# 늘 같은 id로 띄우고 푸는 알람
def estop_id(u: Unit) -> str:
    return f"{u.cell}-estop"


def heartbeat_id(u: Unit) -> str:
    return f"{u.cell}-heartbeat"


def snap_id(u: Unit) -> str:
    return f"{u.cell}-snap"


def scene_id(u: Unit) -> str:
    return f"{u.cell}-scene"


def check_id(u: Unit) -> str:
    return f"{u.cell}-check"


def check_msg(u: Unit) -> Msg:
    """불합격 작업의 현장 확인 대기(늘 같은 id: 건수가 바뀌면 글만 바뀌고, 0이 되면 푼다)"""
    if u.checks_pending > 0:
        return alarm(u, "warning", "WELD_FAILED", f"불합격 {u.checks_pending}건: 관리자 현장 확인 대기", True, check_id(u))
    return alarm(u, "info", "WELD_FAILED", "현장 확인 끝", False, check_id(u))


def pause_id(u: Unit, code: str) -> str:
    """일시정지 알람 id: heartbeat·장면은 예전 id 그대로, 그 밖(ROBOT_FAULT 등)은 코드마다 하나"""
    if code == "HEARTBEAT_LOST":
        return heartbeat_id(u)
    if code == "SCENE_CHANGED":
        return scene_id(u)
    return f"{u.cell}-{code.lower().replace('_', '-')}"


def snap_cleared(u: Unit) -> Msg:
    return alarm(u, "info", "SNAP_FAILED", "수정 끝", False, snap_id(u))


def _new_frame(u: Unit) -> str:
    u.frame_seq += 1
    u.frame_id = f"f-{u.cell}-{u.frame_seq:05d}"
    return u.frame_id


def propose(u: Unit, path_px: list[Pt], confidence: float, joint: dict | None = None, corners: list[dict] | None = None) -> Result:
    """비전 제안: 대기 중인 로봇에 새 작업을 연다"""
    if u.state != "idle":
        return Result(False)
    u.task_seq += 1
    u.task_id = f"t-{u.cell}-{u.task_seq:04d}"
    frame = _new_frame(u)
    u.proposal = Proposal([list(map(float, q)) for q in path_px], to_mm(u.H, path_px), round(float(confidence), 4), joint=joint, corners=corners or None)
    u.progress = u.done = 0.0
    u.corner, u.corners, u.corners_done = None, None, 0
    u.state = "proposed"
    return Result(True, [state_msg(u), proposal_msg(u)], [("record", "proposed", {"frame_id": frame})])


def supersede(u: Unit, reason: str, operator: str | None = None) -> Result:
    """사람이 주변 둘러보기를 눌렀다(ADR 0049): 어느 단계든 하던 작업을 까닭과 함께 닫고 처음(주위 인지)으로. 긴급정지는 사람이 먼저 푼다.
    용접 중이었으면 팔을 멈춘다(effects 'stop')"""
    if u.state == "estopped":
        return Result(False)
    was, task, code = u.state, u.task_id, u.pause_code
    u.state, u.task_id, u.proposal, u.edit_from, u.progress, u.done = "idle", None, None, None, 0.0, 0.0
    u.resume_to = u.pause_code = None
    u.corner, u.corners, u.corners_done = None, None, 0
    out = [state_msg(u)] + ([snap_cleared(u)] if was == "editing" else [])
    if was == "paused" and code:
        out.append(alarm(u, "warning", code, "둘러보기로 작업을 닫았다", False, pause_id(u, code)))
    effects: list[tuple] = [("stop",)] if was == "running" else []
    if task:
        if was in ("proposed", "editing"):
            effects.append(("reject", task))
        effects.append(("record", "rejected_plan", {"task_id": task, "reason": reason, "operator": operator}))
    return Result(True, out, effects + [("reset",)])


def _reject(u: Unit, name: str, payload: dict, why: str) -> Result:
    return Result(False, [alarm(u, "warning", "CMD_REJECTED", f"{name} 거부: {why}", cmd_id=payload.get("cmd_id"))], [("record", "rejected", {"cmd": name, "why": why})])


def command(u: Unit, name: str, payload: dict) -> Result:
    """명령 하나. drag는 수렴 결과가 필요하다: service가 snap을 돌려 apply_snap을 부른다(여기서는 검증만)"""
    if name in NEED_TASK and payload.get("task_id") != u.task_id:
        return _reject(u, name, payload, f"지금 작업({u.task_id or '없음'})이 아니다")
    if name == "edit_start":
        if u.state != "proposed":
            return _reject(u, name, payload, f"{u.state} 상태")
        u.state = "editing"
        u.edit_from = u.proposal
        frame = _new_frame(u)  # 지금 프레임을 멈춘다
        return Result(True, [state_msg(u), proposal_msg(u)], [("freeze", frame)])
    if name == "drag":
        if u.state != "editing":
            return _reject(u, name, payload, f"{u.state} 상태")
        if payload.get("frame_id") != u.frame_id:
            return _reject(u, name, payload, f"멈춘 프레임({u.frame_id})이 아니다")
        if u.proposal.corners:
            # 코너 제안(ADR 0045): 구역 사진 위에 고친 이음새다. 카메라 프레임 픽셀이 아니므로 맞춤도, 팔에 보낼 경로로 바꾸지도 않는다.
            # 사람이 고쳤다는 것만 남기고 구역 목록은 그대로 둔다: 승인하면 고른 코너의 가르친 경로로 간다
            u.proposal = replace(u.proposal, edited=True)
            u.state = "proposed"
            return Result(True, [state_msg(u), proposal_msg(u), snap_cleared(u)], [("seam_edit", u.frame_id, payload["path_px"])])
        return Result(True, [], [("snap", u.frame_id, payload["path_px"])])
    if name == "edit_cancel":
        if u.state != "editing":
            return _reject(u, name, payload, f"{u.state} 상태")
        u.state = "proposed"
        u.proposal = u.edit_from or u.proposal
        return Result(True, [state_msg(u), proposal_msg(u), snap_cleared(u)])
    if name == "approve":
        if u.state != "proposed":
            return _reject(u, name, payload, f"{u.state} 상태")
        if u.proposal.corners:  # 코너 제안: 고른 코너가 용접할 수 있는 것이어야 한다(ADR 0044)
            ready = [c["id"] for c in u.proposal.corners if c.get("ready")]
            picks = list(payload.get("corners") or ([payload["corner"]] if payload.get("corner") else []))
            if not picks:
                return _reject(u, name, payload, f"코너를 고르지 않았다({'·'.join(ready) or '고를 코너 없음'})")
            bad = [c for c in picks if c not in ready]
            if bad:
                return _reject(u, name, payload, f"코너 {'·'.join(bad)}는 용접할 수 없다(고를 수 있는 것: {'·'.join(ready) or '없음'})")
            if len(set(picks)) != len(picks):
                return _reject(u, name, payload, "같은 코너를 두 번 골랐다")
            # 이어서 하기(ADR 0046): 고른 순서대로. 재개 뒤 다시 승인하면 남은 것부터(승인 때 다시 고른다)
            u.corners, u.corners_done, u.corner = picks, 0, picks[0]
        u.state = "running"
        u.progress = u.done
        return Result(True, [state_msg(u), progress_msg(u)], [("execute", u.proposal.path), ("record", "approved", {"edited": u.proposal.edited, "operator": payload.get("operator"), **({"corner": u.corner} if u.corner else {}), **({"corners": u.corners} if u.corners and len(u.corners) > 1 else {})})])
    if name == "reject":
        if u.state not in ("proposed", "editing"):
            return _reject(u, name, payload, f"{u.state} 상태")
        task, editing = u.task_id, u.state == "editing"
        u.state, u.task_id, u.proposal, u.edit_from, u.progress, u.done = "idle", None, None, None, 0.0, 0.0
        out = [state_msg(u)] + ([snap_cleared(u)] if editing else [])
        return Result(True, out, [("record", "rejected_plan", {"task_id": task, "reason": payload.get("reason"), "operator": payload.get("operator")}), ("reject", task)])
    if name == "confirm":
        if u.state != "completed":
            return _reject(u, name, payload, f"{u.state} 상태")
        result = payload.get("result")
        task = u.task_id
        u.state, u.task_id, u.proposal, u.progress, u.done = "idle", None, None, 0.0, 0.0
        effects = [("record", "confirmed", {"task_id": task, "result": result, "operator": payload.get("operator")}), ("reset",)]
        if result != "fail":
            u.fail_streak = 0
            return Result(True, [state_msg(u)], effects)
        # 불합격: 같은 자리를 다시 제안하지 않는다. 관리자의 현장 확인 대기로 쌓고 다음 작업으로 간다
        u.fail_streak += 1
        u.checks_pending += 1
        if u.fail_stop and u.fail_streak >= u.fail_stop:  # 이어서 불합격이면 그 로봇을 멈춘다(재개로 푼다)
            u.state, u.pause_code, u.resume_to = "paused", "FAIL_STREAK", "idle"
            stop = alarm(u, "warning", "FAIL_STREAK", f"불합격 연속 {u.fail_streak}건: 로봇을 멈췄다. 관리자 확인 뒤 재개한다", True, pause_id(u, "FAIL_STREAK"))
            return Result(True, [state_msg(u), check_msg(u), stop], effects + [("record", "paused", {"task_id": task, "code": "FAIL_STREAK", "streak": u.fail_streak})])
        return Result(True, [state_msg(u), check_msg(u)], effects)
    if name == "estop":
        if u.state == "estopped":
            return Result(True)
        _hold(u)
        u.state = "estopped"
        reason = payload.get("reason")
        return Result(
            True,
            [state_msg(u), alarm(u, "critical", "ESTOP", f"긴급정지: {reason}" if reason else "긴급정지", True, estop_id(u))],
            [("stop",), ("record", "estop", {"reason": reason})],
        )
    if name == "resume":
        if u.state not in ("estopped", "paused"):
            return _reject(u, name, payload, f"{u.state} 상태")
        was_estop = u.state == "estopped"
        u.state = u.resume_to or "idle"
        if u.state == "idle":
            u.task_id = None
        u.resume_to = None
        out = [state_msg(u)]
        if u.state == "proposed":
            out.append(proposal_msg(u))
        if was_estop:
            out.append(alarm(u, "critical", "ESTOP", "긴급정지 해제", False, estop_id(u)))
        code = u.pause_code or (None if was_estop else "HEARTBEAT_LOST")  # 일시정지 중에 긴급정지했다가 풀어도 그 알람을 같이 푼다
        if code:
            out.append(alarm(u, "warning", code, "일시정지 해제", False, pause_id(u, code)))
            if code == "FAIL_STREAK":
                u.fail_streak = 0
        u.pause_code = None
        return Result(True, out, [("record", "resume", {})])
    return _reject(u, name, payload, "모르는 명령")


def _hold(u: Unit) -> None:
    """멈출 때: 하던 작업이 있으면 재개 뒤 승인 대기로. 용접하던 중이면 남은 경로만 다시 제안한다"""
    if u.state == "running" and u.proposal and u.progress > u.done:
        frac = (u.progress - u.done) / (1 - u.done) if u.done < 1 else 1.0
        rest = remaining(u.proposal.path_px, frac)
        u.proposal = replace(u.proposal, path_px=rest, path=to_mm(u.H, rest))  # 구역 목록(corners)·연결부(joint)도 남는다: 재개한 뒤 다시 승인할 수 있게
        u.done = u.progress
    if u.state == "editing":
        u.proposal = u.edit_from or u.proposal
    u.resume_to = "proposed" if u.task_id else "idle"


def apply_snap(u: Unit, frame_id: str, ok: bool, path_px: list[Pt], score: float) -> Result:
    """수렴 결과. 성공이면 그 경로로 다시 승인 대기, 실패면 수정 중 그대로 + 알람"""
    if u.state != "editing" or frame_id != u.frame_id:
        return Result(False)  # 수렴하는 사이에 상태가 바뀌었다(정지 등)
    snap = {"suffix": "task/snap", "payload": {"task_id": u.task_id, "ok": ok, "path": to_mm(u.H, path_px), "frame_id": frame_id, "frame_size": u.frame_size, "path_px": path_px}}
    if u.surface:
        snap["payload"]["surface"] = u.surface
    if not ok:
        return Result(True, [snap, alarm(u, "info", "SNAP_FAILED", "그린 선이 용접선에서 멀다. 다시 그린다", True, snap_id(u))], [("record", "snap_failed", {"score": score})])
    u.proposal = Proposal(path_px, snap["payload"]["path"], round(min(EDITED_CONFIDENCE_CAP, score), 4), edited=True)
    u.done = 0.0  # 새로 그린 경로는 처음부터
    u.state = "proposed"
    return Result(True, [snap, state_msg(u), proposal_msg(u), snap_cleared(u)], [("record", "snapped", {"score": score})])


def check_done(u: Unit) -> Result:
    """관리자가 불합격 작업 하나의 현장 확인을 적었다. 대기 건수를 줄이고 알람을 고친다(0이면 푼다)"""
    if u.checks_pending <= 0:
        return Result(False)
    u.checks_pending -= 1
    return Result(True, [check_msg(u)])


def pause(u: Unit, code: str, message: str) -> Result:
    """실행 중인 로봇을 일시정지(웹 heartbeat 끊김 HEARTBEAT_LOST, 장면 변화 SCENE_CHANGED, 로봇 실패 ROBOT_FAULT)"""
    if u.state != "running":
        return Result(False)
    _hold(u)
    u.state = "paused"
    u.pause_code = code
    aid = pause_id(u, code)
    return Result(True, [state_msg(u), alarm(u, "warning", code, message, True, aid)], [("stop",), ("record", "paused", {"code": code})])


def progress(u: Unit, sub: float, finished: bool) -> Result:
    """로봇 진행률(지금 실행한 경로 기준 0~1). 끝났으면 completed"""
    if u.state != "running":
        return Result(False)
    u.progress = min(1.0, u.done + (1 - u.done) * max(0.0, min(1.0, sub)))
    out = [progress_msg(u)]
    if u.corners and (u.corner, u.corners_done) != u.corner_sent and not finished:  # 다음 코너로 넘어갔다(ADR 0046): 웹·트윈이 지금 코너를 안다
        u.corner_sent = (u.corner, u.corners_done)
        out.append(state_msg(u))
    if finished:
        u.progress = 1.0
        out = [progress_msg(u)]
        u.state = "completed"
        out.append(state_msg(u))
        return Result(True, out, [("record", "completed", {})])
    return Result(True, out)


def snapshot(u: Unit) -> list[Msg]:
    """처음 붙었을 때(또는 브로커에 다시 붙었을 때) 보낼 retained 상태"""
    out = [state_msg(u)]
    if u.proposal:
        out.append(proposal_msg(u))
    return out
