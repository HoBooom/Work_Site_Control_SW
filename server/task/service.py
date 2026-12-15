"""작업 조율: 상태 머신(task/machine.py)과 카메라·비전·수렴·로봇·안전·저장·메트릭을 잇는다.

MQTT를 직접 알지 못한다. 보낼 메시지는 publish(cell, {suffix, payload})로 넘기고, 받은 명령은 bus가 command()로 넘긴다.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable

from adapters.base import Camera, RobotAdapter, VisionAdapter
from camera.frames import FrameStore
from metrics.collector import Metrics
from safety.heartbeat import HeartbeatWatch
from safety.scene import SceneWatch
from snap.geometry import snap_to_polyline
from snap.livewire import SnapParams, snap
from storage.db import Storage
from storage.episodes import Episodes

from . import machine as m

log = logging.getLogger("task")
PROGRESS_EVERY_MS = 500
EPISODE_FRAME_MS = 500  # 실행 중 기록(진행률·관절·프레임) 간격


def now_ms() -> int:
    return int(time.time() * 1000)


class Runtime:
    def __init__(
        self,
        site: str,
        camera: Camera,
        vision: VisionAdapter,
        robot: RobotAdapter,
        storage: Storage,
        *,
        propose_ms: int = 1500,
        heartbeat_timeout_ms: int = 3000,
        snap_params: SnapParams = SnapParams(),
        fail_stop: int = m.FAIL_STOP,
        episode_frame_ms: int = EPISODE_FRAME_MS,
    ):
        self.site = site
        self.camera, self.vision, self.robot, self.storage = camera, vision, robot, storage
        self.propose_ms = propose_ms
        self.snap_params = snap_params
        self.publish: Callable[[str, m.Msg], None] = lambda cell, msg: None
        self.units: dict[str, m.Unit] = {}
        for cell in camera.cells():
            cal = camera.calibration(cell)
            self.units[cell] = m.Unit(cell=cell, surface=cal.get("surface"), frame_size=camera.latest(cell).size, H=cal["H"])
            u = self.units[cell]
            u.live_overlay = not self._on_robot(cell)
            u.fail_stop = fail_stop
            # 저장소에서 이어 간다: 작업·프레임 번호(앞 기록을 덮지 않게), 현장 확인을 기다리는 불합격 수
            u.task_seq, u.frame_seq = storage.last_seqs(cell)
            u.checks_pending = storage.pending_checks(cell)
        self.episodes = Episodes(storage.root, site)  # 작업마다의 기록 묶음(ADR 0013)
        self.episode_frame_ms = episode_frame_ms
        self.model: dict[str, str | None] = {}  # 로봇 → 지금 작업의 제안을 낸 모델 버전
        self.env_latest: dict[str, dict] = {}  # source → 마지막으로 받은 환경 값
        self._last_trace = {c: 0 for c in self.units}
        self.frames = FrameStore()
        self.prob: dict[str, object] = {}  # frame_id → 확률 맵(수렴에 쓴다)
        self.heartbeat = HeartbeatWatch(heartbeat_timeout_ms)
        self.scene = SceneWatch()
        self.metrics = Metrics()
        self._idle_since = {c: now_ms() for c in self.units}
        self._last_progress = {c: 0 for c in self.units}
        self._busy: set[str] = set()  # 제안을 만드는 중인 로봇
        self._camera_problem: dict[str, str | None] = {c: None for c in self.units}  # 카메라 경고 알람(켜 둔 것)
        bind = getattr(robot, "bind", None)  # 젯슨 팔(adapters/arm_mqtt.py): 작업 상태·경로를 읽는다
        if bind:
            bind(self)
        self._queue: asyncio.Queue | None = None
        self._target_alarm: dict[str, tuple[str, str | None]] = {}  # 대상 사라짐 알람을 올린 (종류, 지도)(ADR 0031)

    # 카메라 성질(실제 팔 카메라만 다르다: adapters/arm_camera.py)
    def camera_static(self, cell: str) -> bool:
        f = getattr(self.camera, "is_static", None)
        return f(cell) if f else bool(getattr(self.camera, "static", False))

    def _on_robot(self, cell: str) -> bool:
        f = getattr(self.camera, "on_robot", None)
        return bool(f(cell)) if f else False

    # 밖으로
    def _send(self, cell: str, msgs: list[m.Msg]) -> None:
        for msg in msgs:
            self.publish(cell, msg)

    def snapshot(self, cell: str) -> list[m.Msg]:
        return m.snapshot(self.units[cell])

    async def _apply(self, cell: str, r: m.Result) -> None:
        u = self.units[cell]
        self._send(cell, r.out)
        for eff in r.effects:
            kind = eff[0]
            if kind == "execute":
                self.robot.execute(cell, eff[1], u.surface)
            elif kind == "stop":
                self.robot.stop(cell)
            elif kind == "reset":
                self.robot.reset(cell)
            elif kind == "freeze":
                await self._freeze(cell, eff[1])
            elif kind == "snap":
                await self._snap(cell, eff[1], eff[2])
            elif kind == "seam_edit":  # 구역 사진 위에 고친 이음새(ADR 0045): 맞춤 없이 사람이 고친 것으로 남긴다
                self._safe(self.episodes.edit, u.task_id, now_ms(), True, eff[2], eff[2], 1.0, self.frame(eff[1]))
            elif kind == "record":
                self._record(cell, eff[1], eff[2])
            elif kind == "reject":
                f = getattr(self.robot, "reject", None)
                if f:
                    f(cell, eff[1])

    def _record(self, cell: str, kind: str, detail: dict) -> None:
        u = self.units[cell]
        if kind == "confirmed":
            f = getattr(self.robot, "confirmed", None)  # 젯슨 팔에 확인 결과를 알린다
            if f:
                f(cell, detail.get("task_id"), detail.get("result"))
        task_id = detail.get("task_id", u.task_id)
        ts = now_ms()
        try:
            self.storage.event(ts, self.site, cell, task_id, kind, detail)
            if task_id:
                mine = u.task_id == task_id
                state = u.state if mine else "idle"
                result = detail.get("result") if kind == "confirmed" else None
                self.storage.upsert_task(ts, self.site, cell, task_id, state, u.surface, u.proposal if mine else None, result, self.model.get(cell) if mine else None, self.episodes.rel(task_id))
        except Exception:  # noqa: BLE001  저장이 실패해도 작업은 멈추지 않는다
            log.exception("저장 실패")
        if task_id:
            self._safe(self._episode, cell, task_id, ts, kind, detail)

    @staticmethod
    def _safe(f, *a, **kw) -> None:
        """기록 묶음 쓰기: 실패해도 작업은 멈추지 않는다"""
        try:
            f(*a, **kw)
        except Exception:  # noqa: BLE001
            log.exception("작업 기록(에피소드) 실패")

    def _episode(self, cell: str, task_id: str, ts: int, kind: str, detail: dict) -> None:
        ep, u = self.episodes, self.units[cell]
        ep.event(task_id, ts, kind, detail)
        if kind == "approved":
            ep.approved(task_id, ts, u.proposal, detail.get("operator"))
            self._last_trace[cell] = 0  # 실행 첫 순간부터 남긴다
        elif kind == "completed":
            ep.run_done(task_id, ts, self._live_frame(cell))
        elif kind == "confirmed":
            ep.close(task_id, ts, detail.get("result") or "ok", operator=detail.get("operator"), env=self._env_for(cell))
        elif kind == "rejected_plan":
            ep.close(task_id, ts, "rejected", operator=detail.get("operator"), reason=detail.get("reason"), env=self._env_for(cell))

    def _live_frame(self, cell: str) -> tuple[bytes, str] | None:
        """지금 영상 한 장(실행 기록용). 바뀌지 않는 영상(Mock)은 제안 프레임과 같으므로 남기지 않는다"""
        if self.camera_static(cell):
            return None
        f = getattr(self.camera, "stream_frame", None)
        if f:
            return f(cell)
        frame = self.camera.latest(cell)
        return frame.encoded, frame.mime

    def _env_for(self, cell: str) -> dict:
        return {src: {"ts": e["ts"], "values": e["values"]} for src, e in self.env_latest.items() if e.get("cell") in (None, cell)}

    def _trace(self, cell: str, u: m.Unit, now: int) -> None:
        row = {"progress": round(u.progress, 4), "robot": self.robot.get_state(cell)}
        extra = getattr(self.robot, "trace", None)  # 젯슨 팔: 팔이 알린 단계
        more = extra(cell) if extra else None
        if more:
            row["arm"] = more
        self.episodes.trace(u.task_id, now, row, self._live_frame(cell))

    async def _freeze(self, cell: str, frame_id: str) -> None:
        frame = self.camera.latest(cell)
        self.frames.put(frame_id, frame)
        self.storage.save_frame(frame_id, frame.encoded, frame.mime)
        # 멈춘 프레임의 확률 맵(수렴에 쓴다). 비전을 한 번 더 부른다
        vr = await asyncio.to_thread(self.vision.infer, frame)
        self.metrics.infer_done(cell, vr.latency_ms)
        self.prob[frame_id] = vr.prob

    async def _snap(self, cell: str, frame_id: str, drawn: list) -> None:
        u = self.units[cell]
        prob = self.prob.get(frame_id)
        if prob is not None:
            res = await asyncio.to_thread(snap, prob, tuple(u.frame_size), drawn, self.snap_params)
            ok, path, score = res.ok, res.path_px, res.score
        else:  # 확률 맵이 없는 모델: 제안 경로를 용접선으로 보고 붙인다
            ok, path, mean = snap_to_polyline((u.edit_from or u.proposal).path_px, drawn)
            score = max(0.0, 1 - mean / 40)
        log.info("%s 수렴 %s (점수 %.2f)", cell, "성공" if ok else "실패", score)
        task_id = u.task_id
        r = m.apply_snap(u, frame_id, ok, path, score)
        if r.accepted and task_id:  # 사람이 그린 선과 수렴 결과를 같이 남긴다(실패한 것도)
            self._safe(self.episodes.edit, task_id, now_ms(), ok, drawn, path, score, self.frame(frame_id))
        await self._apply(cell, r)

    # 비전 제안
    async def propose(self, cell: str) -> None:
        u = self.units[cell]
        if u.state != "idle" or cell in self._busy:
            return
        self._busy.add(cell)
        try:
            frame = self.camera.latest(cell)
            vr = await asyncio.to_thread(self.vision.infer, frame)
            self.metrics.infer_done(cell, vr.latency_ms)
            if len(vr.path_px) < 2:  # 용접선을 못 찾았다: 잠시 뒤 다시 본다
                self._idle_since[cell] = now_ms()
                return
            if frame.size != u.frame_size:  # 실제 카메라: 첫 프레임이 와야 크기를 안다
                u.frame_size = frame.size
                u.H = self.camera.calibration(cell)["H"]
            corners = getattr(self.vision, "corners", None)  # 프레임 코너 제안(ADR 0044): 사람이 코너를 골라 승인한다
            r = m.propose(u, vr.path_px, vr.confidence, getattr(vr, "joint", None), corners=corners(cell, frame) if corners else None)
            log.info("%s 제안 %s (신뢰도 %.2f)", cell, u.task_id, vr.confidence)
            if r.accepted:
                hook = getattr(self.vision, "proposed", None)  # 젯슨 팔: 이 작업이 어느 plan_id인지 적어 둔다
                if hook:
                    hook(cell, u.task_id, frame)
                self.frames.put(u.frame_id, frame)
                self.prob[u.frame_id] = vr.prob
                self.storage.save_frame(u.frame_id, frame.encoded, frame.mime)
                self.model[cell] = vr.model
                self._safe(
                    self.episodes.open, cell=cell, task_id=u.task_id, ts=now_ms(), surface=u.surface, model=vr.model, frame_size=u.frame_size,
                    proposal=u.proposal, frame=(frame.encoded, frame.mime), env=self._env_for(cell),
                )
                await self._apply(cell, r)
        finally:
            self._busy.discard(cell)

    # 받은 것
    def submit(self, cell: str | None, name: str, payload: dict) -> None:
        """명령을 받은 순서대로 처리한다(수정 시작 → 드래그처럼 앞 명령의 결과가 필요하다). 긴급정지는 줄을 서지 않는다"""
        if name == "estop":
            asyncio.ensure_future(self.command(cell, name, payload))
            return
        if self._queue is None:
            self._queue = asyncio.Queue()
            asyncio.ensure_future(self._worker())
        self._queue.put_nowait((cell, name, payload))

    async def _worker(self) -> None:
        while True:
            cell, name, payload = await self._queue.get()
            try:
                await self.command(cell, name, payload)
            except Exception:  # noqa: BLE001
                log.exception("명령 처리 실패: %s %s", cell, name)

    async def command(self, cell: str | None, name: str, payload: dict) -> None:
        if name == "scan":
            if payload.get("reason") != "target_lost":
                await self._scan_by_person(cell, payload)
                return
            self.scan(cell, payload)
            return
        targets = list(self.units) if cell is None else [cell]
        for c in targets:
            u = self.units.get(c)
            if not u:
                continue
            r = m.command(u, name, payload)
            log.info("%s %s → %s", c, name, u.state if r.accepted else "거부")
            await self._apply(c, r)

    async def _scan_by_person(self, cell: str | None, payload: dict) -> None:
        """사람이 누른 둘러보기(ADR 0049): 어느 단계든 하던 작업을 닫고 둘러본다. 용접 중이면 팔을 멈추고 쉬는 자세로 돌아온 뒤 시작한다.
        안 되는 때: 긴급정지, 불합격 연속으로 멈춤(관리자 확인), 팔이 꺼짐, 이미 둘러보는 중. 이때 작업은 그대로 둔다"""
        u = self.units.get(cell) if cell else None
        ask = getattr(self.robot, "request_scan", None)
        if not u or not ask:
            self.scan(cell, payload)
            return
        # 순찰(mode patrol, ADR 0050): 지도는 그대로 두고 구역을 좌우로 돌아본 뒤 한 구역을 제안한다. mode가 없거나 map이면 지도를 다시 만든다
        patrol = getattr(self.robot, "request_patrol", None)
        quick = bool(patrol) and getattr(self.robot, "patrol_on", False) and payload.get("mode") == "patrol"
        if quick:
            ask = patrol
        why = None
        if u.state == "estopped":
            why = "긴급정지 상태다. 안전을 확인하고 재개한 뒤에 한다"
        elif u.state == "paused" and u.pause_code == "FAIL_STREAK":
            why = "불합격이 이어져 멈췄다. 관리자가 확인하고 재개한 뒤에 한다"
        else:
            why = ask(cell, dry=True)
        if why:
            log.info("%s scan → 거부: %s", cell, why)
            self._send(cell, [m.alarm(u, "warning", "CMD_REJECTED", f"scan 거부: {why}", cmd_id=payload.get("cmd_id"))])
            return
        was = u.state
        # 먼저 예약한다: 작업을 닫는 순간 옛 지도로 새 제안이 나오지 않게
        if quick:
            ask(cell)
        else:
            ask(cell, moving=was in ("running", "paused"))
        await self._apply(cell, m.supersede(u, "주변 둘러보기로 중단", payload.get("operator")))
        log.info("%s scan → %s 시작(%s에서)", cell, "순찰" if quick else "둘러보기", was)

    def scan(self, cell: str | None, payload: dict) -> None:
        """작업 전 둘러보기(cmd/scan, ADR 0019). 작업 상태 머신은 바꾸지 않는다: 둘러보기는 작업이 아니라 센서 동작이다.
        제안 전(idle)이나 끝난 뒤(completed)만 팔에 보낸다. 승인 대기·수정·실행 중이면 거부한다(팔이 움직이면 제안 경로가 쓸모없어진다)"""
        u = self.units.get(cell) if cell else None
        if not u:
            return
        cmd_id = payload.get("cmd_id")
        auto = payload.get("reason") == "target_lost"  # 서버가 스스로(ADR 0031). 사람 명령이 아니니 거부를 알람으로 내지 않는다
        f = getattr(self.robot, "scan", None)
        why = None
        if f is None or not f(cell, dry=True):
            why = "이 로봇은 둘러보기를 하지 않는다(실물·가상 팔만)"
        elif u.state not in ("idle", "completed"):
            why = f"작업 중({u.state})에는 둘러보지 않는다. 끝나거나 거부한 뒤에 한다"
        if why:
            log.info("%s scan → 거부: %s", cell, why)
            if not auto:
                self._send(cell, [m.alarm(u, "warning", "CMD_REJECTED", f"scan 거부: {why}", cmd_id=cmd_id)])
            return
        if auto:
            scan_id = f(cell, reason="target_lost")
            name = payload.get("label") or "용접 대상"
            self._send(cell, [m.alarm(u, "warning", "TARGET_LOST", f"{name} 사라짐: 보던 자리가 비었다 → 주변을 다시 둘러본다", alarm_id=f"target-lost-{cell}")])
            self._target_alarm[cell] = ("rescan", payload.get("map_id"))
        else:
            scan_id = f(cell)
        log.info("%s scan → 팔에 보냄(%s%s)", cell, scan_id, ", 대상이 사라져 스스로" if auto else "")

    def invalid_command(self, cell: str | None, name: str, payload: object) -> None:
        cmd_id = payload.get("cmd_id") if isinstance(payload, dict) and isinstance(payload.get("cmd_id"), str) else None
        for c in list(self.units) if cell is None else [cell]:
            if c in self.units:
                self._send(c, [m.alarm(self.units[c], "warning", "CMD_REJECTED", f"{name} 거부: 계약에 맞지 않는 명령", cmd_id=cmd_id)])

    def arm_message(self, cell: str, name: str, payload) -> None:
        """젯슨 팔이 보낸 것(arm/plan·status·frame). 계약 검사는 앞에서 했다"""
        f = getattr(self.robot, "arm_message", None)
        if f and cell in self.units:
            f(cell, name, payload)

    def look_message(self, cell: str, payload: dict) -> None:
        """둘러보기 지도가 낸 대상 바라보기 자세(world/look, ADR 0029). 팔 어댑터가 조건을 보고 팔에 보낸다. 작업 상태는 바꾸지 않는다"""
        f = getattr(self.robot, "look", None)
        u = self.units.get(cell)
        if f and u:
            f(cell, payload, u.state)

    def target_message(self, cell: str, payload: dict) -> None:
        """대상이 제자리에 있나(world/target, ADR 0031). lost면 팔 어댑터가 조건을 보고, 되면 다시 둘러보기를 줄에 넣는다.
        그 지도로 낸 제안이 승인을 기다리고 있으면(proposed) 먼저 거둔다: 대상이 없으니 그 경로는 쓸 수 없다"""
        u = self.units.get(cell)
        if not u:
            return
        lost_map = self._target_alarm.get(cell)
        if payload.get("status") == "present" and lost_map and payload.get("map_id") != lost_map[1]:  # 새 지도에서 다시 찾았다 → 알람을 내린다
            self._target_alarm.pop(cell, None)
            self._send(cell, [m.alarm(u, "warning", "TARGET_LOST", "대상을 다시 찾았다", active=False, alarm_id=f"target-lost-{cell}")])
            return
        f = getattr(self.robot, "target_lost", None)
        if payload.get("status") != "lost" or f is None:
            return
        why = f(cell, payload, u.state)
        gone = getattr(self.robot, "lost_plan", None)
        if u.state == "proposed" and (why is None or (gone and gone(cell))):  # 대상이 없으니 그 경로는 쓸 수 없다(다시 둘러보지 못해도 거둔다)
            self.submit(cell, "reject", {"task_id": u.task_id, "operator": "system", "reason": "대상이 사라졌다"})
        if why is None:
            self.submit(cell, "scan", {"reason": "target_lost", "map_id": payload.get("map_id"), "label": payload.get("label")})
        elif why.startswith("스스로 둘러보기를") and self._target_alarm.get(cell) != ("limit", payload.get("map_id")):
            self._target_alarm[cell] = ("limit", payload.get("map_id"))  # 사람 손이 필요하다: 한 번 알린다
            name = payload.get("label") or "용접 대상"
            self._send(cell, [m.alarm(u, "warning", "TARGET_LOST", f"{name} 사라짐: 보던 자리가 비었다 → '주변 둘러보기'를 눌러 다시 찾는다({why})", alarm_id=f"target-lost-{cell}")])

    def weld_message(self, cell: str, payload: dict) -> None:
        """지도로 낸 이음선 경로(world/weld, ADR 0030). 팔 어댑터가 조건을 보고 팔이 낸 경로처럼 들고 있으면, 비전 단계가 제안으로 낸다"""
        f = getattr(self.robot, "weld_plan", None)
        u = self.units.get(cell)
        if f and u:
            f(cell, payload, u.state)

    def corners_message(self, cell: str, payload: dict) -> None:
        """둘러보기로 찾은 프레임 코너(world/corners, ADR 0044). 팔 어댑터가 가르친 경로가 있는 코너를 들고 있으면, 비전 단계가 고를 수 있는 제안으로 낸다"""
        f = getattr(self.robot, "corners_plan", None)
        u = self.units.get(cell)
        if f and u:
            f(cell, payload, u.state)

    def env_message(self, source: str, payload: dict) -> None:
        """환경 값(env/{source}): 마지막 값을 들고, 열려 있는 작업 기록에 남긴다. 계약 검사는 앞에서 했다"""
        entry = {"ts": payload["ts"], "values": payload["values"]}
        if payload.get("cell"):
            entry["cell"] = payload["cell"]
        self.env_latest[source] = entry
        self._safe(self.episodes.env, now_ms(), source, payload)

    def episode_id(self, row: dict) -> str | None:
        """작업 행의 기록 묶음 id(episode.json의 episode_id와 같다). 기록을 남기지 않았으면 None"""
        rel = row.get("episode")
        return f"{self.site}_{rel.rsplit('/', 1)[-1]}" if rel else None

    def check_done(self, task_id: str, by: str, cause: str | None = None, note: str | None = None) -> dict | None:
        """관리자가 불합격 작업의 현장 확인을 적었다. 그 작업 행을 돌려준다(없으면 None). 이미 적었으면 바꾸지 않는다"""
        rows = self.storage.tasks(limit=1, task_id=task_id)
        if not rows:
            return None
        row = rows[0]
        if row["check_state"] != "pending":
            return row
        ts = now_ms()
        detail = {"state": "done", "ts": ts, "by": by, **({"cause": cause} if cause else {}), **({"note": note} if note else {})}
        if not self.storage.set_check(task_id, detail):
            return self.storage.tasks(limit=1, task_id=task_id)[0]
        self.storage.event(ts, self.site, row["cell"], task_id, "checked", detail)
        self._safe(self.episodes.checked, row["episode"], detail)
        u = self.units.get(row["cell"])
        if u:
            self._send(row["cell"], m.check_done(u).out)
        log.info("%s 현장 확인 끝: %s (%s)", row["cell"], task_id, by)
        return self.storage.tasks(limit=1, task_id=task_id)[0]

    def operator_heartbeat(self, client: str, payload: dict) -> None:
        if payload.get("site") == self.site:
            self.heartbeat.beat(client, now_ms())

    # 시간 진행(100ms마다)
    async def tick(self) -> None:
        now = now_ms()
        for cell, u in self.units.items():
            step = getattr(self.robot, "scan_tick", None)  # 예약한 둘러보기(ADR 0049): 팔이 쉬는 자세로 돌아오면 보낸다
            why = step(cell) if step else None
            if why:
                self._send(cell, [m.alarm(u, "warning", "CMD_REJECTED", f"scan 거부: {why}")])
            patrol = getattr(self.robot, "patrol_tick", None)  # 구역 순찰(ADR 0050): 운영자 화면이 붙어 있고 팔이 쉬면 스스로 돌아본다
            if patrol:
                silent = self.heartbeat.silent_ms(now)
                patrol(cell, u.state, silent is not None and silent <= self.heartbeat.timeout_ms)
                note = getattr(self.robot, "patrol_note", None)
                if note:
                    self.robot.patrol_note = None
                    self._send(cell, [m.alarm(u, note[0], "PATROL", note[1])])
            if u.state != "idle":
                self._idle_since[cell] = now
            elif now - self._idle_since[cell] >= self.propose_ms:
                asyncio.ensure_future(self.propose(cell))
            if u.state == "proposed":
                gone = getattr(self.robot, "plan_gone", None)  # 젯슨 팔: 팔이 그 경로를 거뒀으면 제안을 닫는다
                if gone and gone(cell, u.task_id):
                    log.info("%s 제안 %s 닫음: 팔이 그 경로를 더 보내지 않는다", cell, u.task_id)
                    await self._apply(cell, m.command(u, "reject", {"task_id": u.task_id, "reason": "팔이 경로를 거뒀다"}))
            if u.state == "running":
                fault = getattr(self.robot, "fault", None)  # 실제 로봇만: 실행이 실패로 끝났다
                why = fault(cell) if fault else None
                if why:
                    await self._apply(cell, m.pause(u, "ROBOT_FAULT", f"로봇이 멈췄다: {why}"))
                    continue
                sub, finished = self.robot.progress(cell)
                if now - self._last_trace[cell] >= self.episode_frame_ms:
                    self._last_trace[cell] = now
                    self._safe(self._trace, cell, u, now)
                switched = bool(u.corners) and (u.corner, u.corners_done) != u.corner_sent  # 다음 코너로 넘어갔다(ADR 0046): 바로 알린다
                if finished or switched or now - self._last_progress[cell] >= PROGRESS_EVERY_MS:
                    self._last_progress[cell] = now
                    await self._apply(cell, m.progress(u, sub, finished))
            if self.heartbeat.lost(now):
                silent = self.heartbeat.silent_ms(now) or 0
                await self._apply(cell, m.pause(u, "HEARTBEAT_LOST", f"운영자 화면 응답 없음({round(silent / 1000)}초)"))
            await self._camera_alarm(cell, u)
            if not self.camera_static(cell) and not self._on_robot(cell):  # 팔에 달린 카메라는 팔과 함께 움직인다: 장면 변화로 보지 않는다
                self.scene.update(cell, self.camera.latest(cell).image)
                if u.state == "running" and self.scene.changed(cell):
                    await self._apply(cell, m.pause(u, "SCENE_CHANGED", "카메라 장면이 크게 바뀌었다(사람·물체 진입?)"))
            state = self.robot.get_state(cell)
            if state:
                self.publish(cell, {"suffix": "robot/state", "payload": state})

    async def _camera_alarm(self, cell: str, u: m.Unit) -> None:
        f = getattr(self.camera, "problem", None)
        why = f(cell) if f else None
        if why == self._camera_problem[cell]:
            return
        aid = f"{cell}-camera"
        if why:
            self._send(cell, [m.alarm(u, "warning", "CAMERA_LOST", f"카메라 영상 없음: {why}", alarm_id=aid)])
        else:
            self._send(cell, [m.alarm(u, "info", "CAMERA_LOST", "카메라 영상 복구", active=False, alarm_id=aid)])
        self._camera_problem[cell] = why

    def metrics_tick(self) -> None:
        now = now_ms()
        for cell, u in self.units.items():
            conf = u.proposal.confidence if u.proposal else 0.0
            payload = self.metrics.payload(cell, conf, self.scene.level.get(cell, 0.0), self.vision.metrics(cell, now))
            self.publish(cell, {"suffix": "vision/metrics", "payload": payload})

    def frame(self, frame_id: str):
        f = self.frames.get(frame_id)
        if f is not None:
            return f.encoded, f.mime
        return self.storage.load_frame(frame_id)
