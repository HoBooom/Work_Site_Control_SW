"""젯슨 팔 MQTT 연동(adapters/arm_mqtt.py, ADR 0011): 팔이 보낼 메시지를 직접 넣고, 서버가 보내는 arm/*를 본다."""
import asyncio
import time

import pytest

from adapters import arm_mqtt
from adapters.arm_mqtt import ArmCamera, ArmRobot, ArmVision
from bus.contracts import Contracts
from mock.camera import MockCamera
from mock.robot import MockRobot
from mock.vision import MockVision
from storage.db import Storage
from task.service import Runtime

from conftest import OP

CELLS = ["spider-1", "spider-2"]
PATH = [[288.0, 328.0], [384.0, 160.0], [640.0, 420.0]]
C = Contracts()


def plan(pid="p-1", path=PATH):
    return {"v": 1, "ts": 1, "plan_id": pid, "path_px": path, "frame_size": [960, 600], "confidence": 1.0}


def status(phase, **kw):
    return {"v": 1, "ts": 1, "phase": phase, **kw}


class Harness:
    def __init__(self):
        robot = ArmRobot(CELLS, fallback=MockRobot("ship-block", CELLS))
        self.rt = Runtime("ship-block", ArmCamera(MockCamera("ship-block", CELLS), robot.link), ArmVision(MockVision(fixed_metrics=True), robot.link), robot, Storage(None))
        self.sent: list[tuple[str, dict]] = []
        self.rt.publish = lambda cell, msg: self.sent.append((cell, msg))
        robot.publish = self.send_arm
        self.robot = robot
        self.loop = asyncio.new_event_loop()

    def send_arm(self, cell, msg):
        spec = C.arm[msg["suffix"]]
        errs = C.errors(spec.schema, {"v": 1, "ts": 1, **msg["payload"]})
        assert not errs, f"서버가 계약을 어겼다: {msg['suffix']} {errs}"
        assert spec.direction == "server->arm"
        self.sent.append((cell, msg))

    def arm(self, name, payload):
        self.rt.arm_message("spider-1", name, payload)

    def run(self, coro):
        return self.loop.run_until_complete(coro)

    def cmd(self, name, **payload):
        self.run(self.rt.command("spider-1", name, {**OP, **payload}))

    def out(self, suffix):
        return [m["payload"] for c, m in self.sent if c == "spider-1" and m["suffix"] == suffix]

    @property
    def unit(self):
        return self.rt.units["spider-1"]


@pytest.fixture
def h():
    x = Harness()
    yield x
    for t in asyncio.all_tasks(x.loop):  # 명령 줄 일꾼(submit)이 남아 있으면 닫기 전에 거둔다
        t.cancel()
    x.loop.run_until_complete(asyncio.sleep(0))
    x.loop.close()


def test_plan_approve_run_confirm(h):
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "idle", "팔이 경로를 보내기 전에는 제안하지 않는다"
    h.arm("arm/frame", b"\xff\xd8jpeg\xff\xd9")
    h.arm("arm/status", status("waiting", plan_id="p-1"))
    h.arm("arm/plan", plan())
    h.run(h.rt.propose("spider-1"))
    prop = h.out("task/proposal")[-1]
    assert prop["path_px"] == PATH and prop["frame_size"] == [960, 600] and prop["live_overlay"] is False
    assert h.rt.camera.stream_frame("spider-1") == (b"\xff\xd8jpeg\xff\xd9", "image/jpeg"), "관제 영상 = 팔이 보낸 JPEG"

    h.cmd("approve", task_id=h.unit.task_id)
    dec = h.out("arm/decision")[-1]
    assert dec["approve"] is True and dec["plan_id"] == "p-1" and dec["path_px"] == PATH and dec["task_id"] == h.unit.task_id
    task = h.unit.task_id

    h.arm("arm/status", status("running", plan_id="p-1", task_id=task, progress=0.4, joints_deg={"so101_1": 12.5}))
    h.run(h.rt.tick())
    assert h.out("task/progress")[-1]["progress"] == pytest.approx(0.4)
    assert h.robot.get_state("spider-1")["joints"]["so101_1"] == 12.5, "팔 관절을 robot/state로"
    h.arm("arm/status", status("done", plan_id="p-1", task_id=task))
    h.run(h.rt.tick())
    assert h.unit.state == "completed"

    h.cmd("confirm", task_id=task, result="ok")
    res = h.out("arm/result")[-1]
    assert res == {"task_id": task, "result": "ok", "plan_id": "p-1"}

    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "idle", "실행한 경로(p-1)는 다시 제안하지 않는다"


def test_reject_then_new_plan(h):
    h.arm("arm/status", status("waiting"))
    h.arm("arm/plan", plan("p-1"))
    h.run(h.rt.propose("spider-1"))
    first = h.unit.task_id
    h.cmd("reject", task_id=first)
    assert h.unit.state == "idle"
    assert h.out("arm/decision")[-1] == {"plan_id": "p-1", "task_id": first, "approve": False}
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "idle", "거부한 경로는 다시 제안하지 않는다"
    h.arm("arm/plan", plan("p-2", [[10.0, 10.0], [500.0, 300.0]]))
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "proposed" and h.unit.task_id != first
    assert h.out("task/proposal")[-1]["path_px"] == [[10.0, 10.0], [500.0, 300.0]]


def test_edited_path_goes_to_arm(h):
    h.arm("arm/status", status("waiting"))
    h.arm("arm/plan", plan())
    h.run(h.rt.propose("spider-1"))
    h.cmd("edit_start", task_id=h.unit.task_id)
    drawn = [[300.0, 330.0], [390.0, 170.0], [630.0, 410.0]]
    h.cmd("drag", task_id=h.unit.task_id, frame_id=h.unit.frame_id, path_px=drawn)
    assert h.unit.state == "proposed" and h.unit.proposal.edited
    h.cmd("approve", task_id=h.unit.task_id)
    dec = h.out("arm/decision")[-1]
    assert dec["edited"] is True and dec["path_px"] == h.unit.proposal.path_px, "사람이 고친 경로를 팔에 넘긴다"


def test_failure_pauses_and_stops_arm(h):
    h.arm("arm/status", status("waiting"))
    h.arm("arm/plan", plan())
    h.run(h.rt.propose("spider-1"))
    h.cmd("approve", task_id=h.unit.task_id)
    task = h.unit.task_id
    h.arm("arm/status", status("failed", plan_id="p-1", task_id=task, message="STOP: lost the line"))
    h.run(h.rt.tick())
    assert h.unit.state == "paused"
    alarm = h.out("alarm")[-1]
    assert alarm["code"] == "ROBOT_FAULT" and "lost the line" in alarm["message"]
    assert h.out("arm/stop")[-1] == {"reason": "pause", "task_id": task}


def test_estop_reaches_arm(h):
    h.arm("arm/status", status("waiting"))
    h.arm("arm/plan", plan())
    h.run(h.rt.propose("spider-1"))
    h.cmd("approve", task_id=h.unit.task_id)
    h.cmd("estop", reason="test")
    assert h.out("arm/stop")[-1]["reason"] == "estop"


def test_short_silence_while_running_is_not_a_fault(h, monkeypatch):
    """닿을 때까지 내려가는 동안(몇 초) 상태가 끊겨도 실행을 멈추지 않는다(2026-12-15 실물)"""
    h.arm("arm/status", status("waiting"))
    h.arm("arm/plan", plan())
    h.run(h.rt.propose("spider-1"))
    h.cmd("approve", task_id=h.unit.task_id)
    h.arm("arm/status", status("running", task_id=h.unit.task_id))
    monkeypatch.setattr(arm_mqtt, "ALIVE_MS", 0)
    h.robot.run_ms -= 10
    time.sleep(0.01)
    h.run(h.rt.tick())
    assert h.unit.state == "running"


def test_silent_arm_while_running(h, monkeypatch):
    h.arm("arm/status", status("waiting"))
    h.arm("arm/plan", plan())
    h.run(h.rt.propose("spider-1"))
    h.cmd("approve", task_id=h.unit.task_id)
    monkeypatch.setattr(arm_mqtt, "ALIVE_MS", 0)
    monkeypatch.setattr(arm_mqtt, "RUN_SILENT_MS", 0)
    h.robot.run_ms -= 10
    time.sleep(0.01)
    h.run(h.rt.tick())
    assert h.unit.state == "paused" and "응답 없음" in h.out("alarm")[-1]["message"]


def test_progress_estimated_without_arm_progress(h, monkeypatch):
    monkeypatch.setenv("WELD_ARM_TRAVEL_S", "1")
    h.robot.travel_ms = 1000
    h.arm("arm/status", status("waiting"))
    h.arm("arm/plan", plan())
    h.run(h.rt.propose("spider-1"))
    h.cmd("approve", task_id=h.unit.task_id)
    h.robot.run_ms -= 500
    assert h.robot.progress("spider-1")[0] == 0.0, "팔이 실행을 알리기 전에는 진행률을 만들지 않는다"
    h.arm("arm/status", status("running", task_id=h.unit.task_id))
    p, done = h.robot.progress("spider-1")
    assert 0.4 < p < 0.6 and not done


def test_camera_problem_and_other_cells(h, monkeypatch):
    monkeypatch.setattr(arm_mqtt, "PROBLEM_AFTER_S", 0.0)
    assert "응답 없음" in h.rt.camera.problem("spider-1")
    data, mime = h.rt.camera.stream_frame("spider-1")
    assert mime == "image/png", "팔 영상이 없으면 빈 화면"
    h.arm("arm/status", status("searching"))
    assert "영상 없음" in h.rt.camera.problem("spider-1")
    h.arm("arm/frame", b"\xff\xd8x\xff\xd9")
    assert h.rt.camera.problem("spider-1") is None
    h.run(h.rt.propose("spider-2"))
    assert h.rt.units["spider-2"].state == "proposed", "다른 로봇은 Mock 그대로"
    assert h.rt.camera.problem("spider-2") is None


def test_contract_routes_arm_topics():
    assert C.parse("ship-block", "innoworks/ship-block/spider-1/arm/plan")["kind"] == "arm"
    assert C.parse("ship-block", "innoworks/ship-block/spider-1/arm/frame")["spec"].schema == ""
    assert C.parse("ship-block", "innoworks/ship-block/spider-1/arm/decision") is None, "서버가 보낸 것은 되돌아와도 무시"
    assert "innoworks/ship-block/+/arm/#" in C.subscriptions("ship-block")


def test_arm_never_starts(h, monkeypatch):
    h.arm("arm/status", status("waiting"))
    h.arm("arm/plan", plan())
    h.run(h.rt.propose("spider-1"))
    h.cmd("approve", task_id=h.unit.task_id)
    monkeypatch.setattr(arm_mqtt, "ACK_MS", 0)
    h.arm("arm/status", status("waiting", plan_id="p-1"))  # 팔은 살아 있지만 승인을 받지 못했다
    time.sleep(0.01)
    h.run(h.rt.tick())
    assert h.unit.state == "paused" and "시작하지 않았다" in h.out("alarm")[-1]["message"]


def test_stale_proposal_closes(h, monkeypatch):
    h.arm("arm/status", status("waiting"))
    h.arm("arm/plan", plan("p-1"))
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "proposed"
    h.run(h.rt.propose("spider-2"))
    assert h.rt.units["spider-2"].state == "proposed", "다른 로봇도 승인 대기(실제 현장과 같게)"
    h.run(h.rt.tick())
    assert h.unit.state == "proposed", "팔이 같은 경로를 보내는 동안은 그대로"
    monkeypatch.setattr(arm_mqtt, "PLAN_GONE_MS", 30)
    h.arm("arm/status", status("waiting", plan_id="p-2"))
    h.arm("arm/plan", plan("p-2", [[10.0, 10.0], [500.0, 300.0]]))  # 브리지를 다시 띄웠거나 팔이 움직여 다른 경로가 됐다
    h.run(h.rt.tick())
    assert h.unit.state == "proposed", "잠깐은 기다린다"
    time.sleep(0.05)
    h.run(h.rt.tick())
    assert h.unit.state == "idle", "낡은 제안은 닫는다(다른 로봇을 살피는 사이에 타이머가 풀리지 않는다)"
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "proposed" and h.out("task/proposal")[-1]["path_px"] == [[10.0, 10.0], [500.0, 300.0]], "새 경로로 다시 제안"


def test_arm_homography_becomes_calibration(h):
    """가상 팔은 arm/plan에 픽셀 → 작업판 mm 호모그래피를 함께 보낸다(ADR 0015). 서버는 그것을 보정값으로 쓴다"""
    before = h.rt.camera.calibration("spider-1")["H"]
    H = [0.3, 0.0, 10.0, 0.0, 0.3, 20.0, 0.0, 0.0, 1.0]
    p = {**plan(), "h_px_to_mm": H}
    assert not C.errors("arm-plan", p)
    h.arm("arm/plan", p)
    assert h.rt.camera.calibration("spider-1")["H"] == H
    assert h.rt.camera.calibration("spider-2")["H"] != H  # 다른 로봇은 그대로
    assert before != H


def test_arm_latency_becomes_metric(h):
    """팔이 arm/plan에 인식 시간을 실으면 vision/metrics의 추론 지연이 된다(가상 팔은 학습 모델 한 번의 시간)"""
    h.arm("arm/status", status("waiting"))
    p = {**plan(), "latency_ms": 6.2}
    assert not C.errors("arm-plan", p)
    h.arm("arm/plan", p)
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "proposed"
    assert h.rt.metrics.latency["spider-1"] == pytest.approx(6.2)


def test_scan_goes_to_idle_arm_only(h):
    """작업 전 둘러보기(cmd/scan, ADR 0019): 쉬는 팔에 바로 arm/scan. 둘러보는 중·꺼진 팔·Mock 로봇은 거부 알람(승인 대기·용접 중은 아래 ADR 0049 검사)"""
    h.cmd("scan")
    assert not h.out("arm/scan") and h.out("alarm")[-1]["code"] == "CMD_REJECTED", "팔이 꺼져 있으면(상태가 안 오면) 거부"
    h.arm("arm/status", status("searching"))
    h.cmd("scan")
    sc = h.out("arm/scan")[-1]
    assert sc["scan_id"].startswith("scan-spider-1-") and sc["preset"] == "around"
    assert h.unit.state == "idle", "둘러보기는 작업 상태를 바꾸지 않는다"
    h.arm("arm/status", status("scanning", progress=0.5, step="near 4/19"))
    h.arm("arm/plan", plan())
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "proposed"
    n = len(h.out("arm/scan"))
    h.cmd("scan")
    assert len(h.out("arm/scan")) == n and "이미 둘러보는 중" in h.out("alarm")[-1]["message"] and h.unit.state == "proposed"
    h.run(h.rt.command("spider-2", "scan", {**OP}))
    assert "둘러보기를 하지 않는다" in [m["payload"] for c, m in h.sent if c == "spider-2" and m["suffix"] == "alarm"][-1]["message"]


def test_scan_contract_routes():
    assert C.parse("ship-block", "innoworks/ship-block/spider-1/cmd/scan")["name"] == "scan"
    assert C.parse("ship-block", "innoworks/ship-block/spider-1/arm/view") is None, "둘러보기 시점은 지도 쪽이 받는다(서버는 무시)"


LOOK_Q = {"shoulder_pan": -18.6, "shoulder_lift": -72.3, "elbow_flex": 41.0, "wrist_flex": 92.0, "wrist_roll": 2.5}


def look(map_id, status="ok", **kw):
    body = {"v": 1, "ts": 1, "map_id": map_id, "status": status, **kw}
    if status == "ok":
        body.setdefault("joints_deg", LOOK_Q)
        body.setdefault("target_mm", [0.0, 0.0, 20.0])
    assert not C.errors("world-look", body)
    return body


def test_look_after_own_scan_only(h):
    """둘러보기 뒤 바라보기 자세(world/look → arm/look, ADR 0029): 이 서버가 시킨 둘러보기의 것을, 팔이 쉴 때 한 번만"""
    h.arm("arm/status", status("searching"))
    h.rt.look_message("spider-1", look("scan-old"))
    assert not h.out("arm/look"), "서버가 시킨 적 없는 둘러보기(지난 지도·다시 계산)로는 움직이지 않는다"
    h.cmd("scan")
    sid = h.out("arm/scan")[-1]["scan_id"]
    h.arm("arm/status", status("scanning", progress=0.4))
    h.rt.look_message("spider-1", look(sid))
    assert not h.out("arm/look"), "둘러보는 중에는 보내지 않는다"
    h.arm("arm/status", status("searching"))
    h.rt.look_message("spider-1", look(sid, "unreachable", message="닿지 않는다"))
    assert not h.out("arm/look")
    h.rt.look_message("spider-1", look(sid, label="연결핀", distance_mm=151.4))
    lk = h.out("arm/look")
    assert len(lk) == 1 and lk[0]["scan_id"] == sid and lk[0]["joints_deg"] == LOOK_Q and lk[0]["label"] == "연결핀"
    assert h.unit.state == "idle", "바라보기 자세는 작업 상태를 바꾸지 않는다"
    h.rt.look_message("spider-1", look(sid))
    assert len(h.out("arm/look")) == 1, "retained라 다시 와도 한 번만"


def test_look_not_while_proposed_or_disabled(h, monkeypatch):
    h.arm("arm/status", status("searching"))
    h.cmd("scan")
    sid = h.out("arm/scan")[-1]["scan_id"]
    h.arm("arm/status", status("waiting", plan_id="p-1"))
    h.arm("arm/plan", plan())
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "proposed"
    h.rt.look_message("spider-1", look(sid))
    assert not h.out("arm/look"), "승인 대기 중(제안 경로가 있을 때)에는 팔을 옮기지 않는다"
    h.robot.look_on = False
    assert h.robot.look("spider-1", look(sid), "idle") == "WELD_SCAN_LOOK=0"


def test_look_contract_routes():
    assert "innoworks/ship-block/+/world/look" in C.subscriptions("ship-block")
    w = C.parse("ship-block", "innoworks/ship-block/spider-1/world/look")
    assert w["kind"] == "look" and w["cell"] == "spider-1" and w["spec"].schema == "world-look"
    assert C.parse("ship-block", "innoworks/ship-block/spider-1/world") is None, "지도 자체는 서버가 받지 않는다"
    assert C.arm["arm/look"].direction == "server->arm"


TRACE_Q = [[-13.4, -87.7, 62.1, 79.5, 2.55], [-13.0, -87.2, 62.6, 80.0, 2.55], [-12.6, -86.8, 63.1, 80.4, 2.55]]
BACK_Q = [-18.6, -72.3, 41.0, 92.0, 2.5]  # 바라보기 자세(LOOK_Q)를 관절 순서대로


def weld(map_id, status_="ok", pid=None, **kw):
    body = {"v": 1, "ts": 1, "map_id": map_id, "status": status_, "label": "연결핀"}
    if status_ == "ok":
        body.update(plan_id=pid or f"w-{map_id[-12:]}-minus", seam="minus", path_px=[[400.0, 240.0], [398.0, 280.0], [392.0, 320.0]],
                    frame_size=[960, 600], joints_path=TRACE_Q, return_deg=BACK_Q, length_mm=22.0, confidence=0.77, step_ms=333, dwell_ms=1200)
    body.update(kw)
    return body


def scanned_and_looked(h):
    h.arm("arm/status", status("searching"))
    h.cmd("scan")
    sid = h.out("arm/scan")[-1]["scan_id"]
    h.arm("arm/status", status("searching"))
    h.rt.look_message("spider-1", look(sid))
    assert h.out("arm/look")
    return sid


def test_weld_path_becomes_proposal_and_trace(h):
    """지도로 낸 이음선 경로(world/weld, ADR 0030): 이 서버가 시킨 둘러보기 + 보낸 바라보기 자세의 것만 제안이 되고, 승인하면 관절 경로가 팔로 간다"""
    h.arm("arm/status", status("searching"))
    h.rt.weld_message("spider-1", weld("scan-old"))
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "idle", "서버가 시킨 적 없는 둘러보기의 경로는 제안하지 않는다"
    sid = scanned_and_looked(h)
    h.rt.weld_message("spider-1", weld(sid, "no_seam", message="칼라 끝을 찾지 못했다"))
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "idle"
    h.rt.weld_message("spider-1", weld(sid))
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "proposed" and h.unit.proposal.path_px[0] == [400.0, 240.0]
    h.cmd("approve", task_id=h.unit.task_id)
    d = h.out("arm/decision")[-1]
    assert d["approve"] and d["plan_id"] == f"w-{sid[-12:]}-minus"
    assert d["trace"]["joints_path"] == TRACE_Q and d["trace"]["return_deg"] == BACK_Q and d["trace"]["step_ms"] == 333
    assert h.unit.state == "running"


def test_weld_path_refused_while_busy_or_disabled(h):
    sid = scanned_and_looked(h)
    h.arm("arm/status", status("scanning", step="look"))
    assert "쉬지 않는다" in h.robot.weld_plan("spider-1", weld(sid), "idle")
    h.arm("arm/status", status("searching"))
    assert "작업 중" in h.robot.weld_plan("spider-1", weld(sid), "running")
    h.robot.map_seam_on = False
    assert h.robot.weld_plan("spider-1", weld(sid), "idle") == "WELD_MAP_SEAM=0"
    h.robot.map_seam_on = True
    assert h.robot.weld_plan("spider-1", weld(sid), "idle") is None
    assert h.robot.weld_plan("spider-1", weld(sid), "idle") == "이미 받은 경로다", "retained라 다시 와도 한 번만"


def test_weld_contract_routes():
    assert "innoworks/ship-block/+/world/weld" in C.subscriptions("ship-block")
    w = C.parse("ship-block", "innoworks/ship-block/spider-1/world/weld")
    assert w["kind"] == "weld" and w["cell"] == "spider-1" and w["spec"].schema == "world-weld"
    assert not C.errors("world-weld", weld("scan-x"))
    assert C.errors("world-weld", {k: v for k, v in weld("scan-x").items() if k != "joints_path"}), "ok면 관절 경로가 있어야 한다"


def target(map_id, status_="lost", **kw):
    body = {"v": 1, "ts": arm_mqtt.now_ms(), "map_id": map_id, "status": status_, "object_id": "obj-3", "label": "연결핀", **kw}
    if status_ == "lost":
        body.setdefault("lost_ts", body["ts"] - 800)
    assert not C.errors("world-target", body)
    return body


def feed_target(h, body):
    """target_message는 명령 줄(submit)에 넣는다: 줄이 돌 틈을 준다"""
    async def go():
        h.rt.target_message("spider-1", body)
        await asyncio.sleep(0.05)
    asyncio.set_event_loop(h.loop)
    h.run(go())


def test_target_lost_rescans_once(h):
    """대상이 보던 자리에서 사라지면 스스로 다시 둘러본다(world/target lost → arm/scan reason target_lost, ADR 0031)"""
    h.arm("arm/status", status("searching"))
    h.cmd("scan")
    sid = h.out("arm/scan")[-1]["scan_id"]
    feed_target(h, target(sid, "present"))
    assert len(h.out("arm/scan")) == 1, "제자리에 있으면 아무것도 하지 않는다"
    h.arm("arm/status", status("scanning", progress=0.5))
    feed_target(h, target(sid))
    assert len(h.out("arm/scan")) == 1, "팔이 움직이는 중에는 시키지 않는다"
    h.arm("arm/status", status("searching"))
    old = target(sid)
    old["ts"] -= 60_000
    feed_target(h, old)
    assert len(h.out("arm/scan")) == 1, "오래된 판단(retained)은 따르지 않는다"
    feed_target(h, target(sid))
    sc = h.out("arm/scan")
    assert len(sc) == 2 and sc[-1]["reason"] == "target_lost" and sc[-1]["scan_id"] != sid
    assert h.robot.last_scan[0] == sc[-1]["scan_id"], "새 둘러보기의 바라보기 자세·이음선 경로를 받도록 last_scan이 바뀐다"
    feed_target(h, target(sid))
    assert len(h.out("arm/scan")) == 2, "한 지도에 한 번"
    # 새 지도에서 다시 찾으면 그 둘러보기의 바라보기 자세를 보낸다(ADR 0029 그대로)
    h.rt.look_message("spider-1", look(sc[-1]["scan_id"], label="연결핀"))
    assert h.out("arm/look")[-1]["scan_id"] == sc[-1]["scan_id"]


def test_target_lost_withdraws_proposal_and_limits(h):
    h.arm("arm/status", status("searching"))
    h.cmd("scan")
    sid = h.out("arm/scan")[-1]["scan_id"]
    h.arm("arm/status", status("scanning"))
    h.arm("arm/status", status("waiting", plan_id="p-1"))
    h.arm("arm/plan", plan())
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "proposed"
    feed_target(h, target(sid))
    assert h.unit.state == "idle", "대상이 없으니 승인을 기다리던 제안을 거둔다"
    assert h.out("arm/decision")[-1]["approve"] is False
    assert h.out("arm/scan")[-1]["reason"] == "target_lost"
    # 사람 손 없이 연달아 두 번까지만(잘못 본 '사라짐'으로 팔이 끝없이 돌지 않게)
    h.arm("arm/status", status("searching"))
    s2 = h.out("arm/scan")[-1]["scan_id"]
    feed_target(h, target(s2))
    assert len(h.out("arm/scan")) == 3
    s3 = h.out("arm/scan")[-1]["scan_id"]
    feed_target(h, target(s3))
    assert len(h.out("arm/scan")) == 3, "세 번째는 사람이 눌러야 한다"
    al = [m_ for c, m_ in h.sent if isinstance(m_, dict) and m_.get("code") == "TARGET_LOST" or (isinstance(m_, dict) and (m_.get("payload") or {}).get("code") == "TARGET_LOST")]
    assert al, "사람 손이 필요하다고 알린다"
    # 대상이 사라진 지도로 낸 경로는 제안으로 올리지 않는다
    h.robot.looked.add(s3)
    assert h.robot.weld_plan("spider-1", weld(s3), "idle") == "대상이 사라진 지도다"
    h.cmd("scan")
    s4 = h.out("arm/scan")[-1]["scan_id"]
    assert "reason" not in h.out("arm/scan")[-1]
    feed_target(h, target(s4))
    assert h.out("arm/scan")[-1]["reason"] == "target_lost", "사람이 둘러보기를 시키면 다시 센다"


def test_target_lost_not_while_running_or_disabled(h):
    h.arm("arm/status", status("searching"))
    h.cmd("scan")
    sid = h.out("arm/scan")[-1]["scan_id"]
    assert h.robot.target_lost("spider-1", target(sid), "running") == "작업 중(running)"
    h.robot.rescan_on = False
    assert h.robot.target_lost("spider-1", target(sid), "idle") == "WELD_AUTO_RESCAN=0"
    w = C.parse("ship-block", "innoworks/ship-block/spider-1/world/target")
    assert w["kind"] == "target" and w["spec"].schema == "world-target"


def test_scan_motion_sweep_is_opt_in(h):
    """둘러보기를 서지 않고 지나며 찍게 하는 것은 켠 때만(ADR 0032). 스스로 다시 둘러볼 때만 켤 수도 있다"""
    h.arm("arm/status", status("searching"))
    h.cmd("scan")
    first = h.out("arm/scan")[-1]
    assert "motion" not in first and "sweep_deg_s" not in first, "기본은 서서 찍는다"
    h.robot.rescan_motion, h.robot.sweep_deg_s = "sweep", 15.0
    feed_target(h, target(first["scan_id"]))
    sc = h.out("arm/scan")[-1]
    assert sc["reason"] == "target_lost" and sc["motion"] == "sweep" and sc["sweep_deg_s"] == 15.0
    h.robot.scan_motion = "sweep"
    h.arm("arm/status", status("searching"))
    h.cmd("scan")
    assert h.out("arm/scan")[-1]["motion"] == "sweep"


# ── 프레임 코너 고르기(world/corners, ADR 0044) ──
CORNER_Q = [[-55.7, -32.8, 43.0, 30.1, -6.2], [-55.7, -24.9, 43.2, 30.0, -6.2]]


def corners_msg(map_id, found=("A", "B", "C")):
    body = {"v": 1, "ts": 1, "map_id": map_id, "status": "ok", "frame_size": [960, 600],
            "corners": [{"id": c, "found": c in found, "score": 1.0, "moved_mm": 3.0, "node_mm": [240.0, 280.0, 18.0],
                         "arms": [{"dir_deg": 90.0, "length_mm": 30.0}], "path_px": [[-20.0, 300.0], [420.0, 310.0]]} for c in "ABC"]}
    assert not C.errors("world-corners", body)
    return body


@pytest.fixture
def corner_files(tmp_path, h):
    paths = {c: {"look_deg": CORNER_Q[0], "path": {"ok": True, "joints_path": CORNER_Q, "return_deg": CORNER_Q[0]}} for c in "AB"}
    f = tmp_path / "ABC.json"
    f.write_text(__import__("json").dumps(paths))
    r = tmp_path / "rest.json"
    r.write_text("[-10.6, -112.8, 24.4, 111.1, -4.9]")
    h.robot.corner_paths, h.robot.rest_q_file, h.robot.link.map_only = str(f), str(r), True
    return h


def test_corners_pick_approve_trace(corner_files):
    h = corner_files
    h.arm("arm/status", status("searching"))
    assert "시킨 둘러보기가 아니다" in h.robot.corners_plan("spider-1", corners_msg("scan-old"), "idle")
    h.cmd("scan")
    sid = h.out("arm/scan")[-1]["scan_id"]
    h.arm("arm/status", status("searching"))
    h.arm("arm/plan", plan("p-line"))
    assert h.robot.link.plan is None, "코너 모드에서는 선 찾기 경로를 들지 않는다"
    assert h.robot.corners_plan("spider-1", corners_msg(sid), "idle") is None
    h.run(h.rt.propose("spider-1"))
    prop = h.out("task/proposal")[-1]
    ready = {c["id"]: c["ready"] for c in prop["corners"]}
    assert ready == {"A": True, "B": True, "C": False}, "C는 가르친 경로가 없다"
    assert min(min(p) for p in prop["path_px"]) >= 0
    tid = h.unit.task_id
    h.cmd("approve", task_id=tid, corner="C")
    assert h.unit.state == "proposed", "경로 없는 코너는 승인되지 않는다"
    h.cmd("approve", task_id=tid)
    assert h.unit.state == "proposed", "코너를 고르지 않으면 승인되지 않는다"
    h.cmd("approve", task_id=tid, corner="B")
    d = h.out("arm/decision")[-1]
    assert d["approve"] and d["trace"]["corner"] == "B" and d["trace"]["joints_path"] == CORNER_Q
    assert d["trace"]["look_deg"] == CORNER_Q[0] and d["trace"]["rest_deg"][0] == -10.6
    assert h.unit.state == "running"
    assert h.robot.corners_plan("spider-1", corners_msg(sid), "running")


def test_premap_corners_without_own_scan_and_again_after_done(corner_files, monkeypatch):
    """미리 만든 지도(ADR 0046): 이 서버가 시키지 않은 둘러보기의 코너도 제안으로 내고, 작업이 끝나 쉬면 같은 지도로 다시 제안한다"""
    h = corner_files
    h.robot.premap = h.robot.link.premap = True
    h.robot.link.rearm = h.robot._rearm
    h.arm("arm/status", status("searching"))
    assert h.robot.corners_plan("spider-1", corners_msg("scan-morning"), "idle") is None
    assert h.robot.corners_plan("spider-1", corners_msg("scan-morning"), "idle") == "이미 들고 있다"
    monkeypatch.setattr(arm_mqtt, "MAP_PLAN_MS", 0)  # 오래 지나도 낡지 않는다
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "proposed"
    tid = h.unit.task_id
    h.cmd("approve", task_id=tid, corners=["A"])
    h.arm("arm/status", status("done", task_id=tid))
    h.run(h.rt.tick())
    assert h.unit.state == "completed"
    h.cmd("confirm", task_id=tid, result="ok")
    assert h.unit.state == "idle"
    h.arm("arm/status", status("searching"))
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "proposed" and h.unit.task_id != tid, "같은 지도로 다시 용접 구역 확인부터"
    assert {c["id"] for c in h.unit.proposal.corners if c["ready"]} == {"A", "B"}


def test_corners_in_a_row(corner_files):
    """여러 코너를 골라 이어서 용접한다(ADR 0046): 하나 끝나면 쉬는 자세로 돌아온 뒤 다음 것을 보내고, 마지막이 끝나야 completed"""
    h = corner_files
    h.arm("arm/status", status("searching"))
    h.cmd("scan")
    sid = h.out("arm/scan")[-1]["scan_id"]
    h.arm("arm/status", status("searching"))
    h.robot.corners_plan("spider-1", corners_msg(sid), "idle")
    h.run(h.rt.propose("spider-1"))
    tid = h.unit.task_id
    h.cmd("approve", task_id=tid, corners=["B", "C"])
    assert h.unit.state == "proposed", "경로 없는 코너가 끼면 승인되지 않는다"
    h.cmd("approve", task_id=tid, corners=["B", "A"])
    assert h.unit.state == "running" and h.unit.corners == ["B", "A"] and h.unit.corner == "B"
    st = h.out("task/state")[-1]
    assert st["corner"] == "B" and st["corners"] == ["B", "A"] and st["corners_done"] == 0
    assert h.out("arm/decision")[-1]["trace"]["corner"] == "B"
    n_dec = len(h.out("arm/decision"))
    h.arm("arm/status", status("running", task_id=tid, progress=0.5))
    h.run(h.rt.tick())
    assert 0.2 < h.unit.progress < 0.3, "전체 진행 = (0 + 0.5) / 2"
    h.arm("arm/status", status("done", task_id=tid))
    h.run(h.rt.tick())
    assert h.unit.state == "running" and h.unit.corners_done == 1, "하나 끝나도 작업은 이어진다"
    assert len(h.out("arm/decision")) == n_dec, "팔이 쉬는 자세로 돌아오기 전에는 다음 것을 보내지 않는다"
    h.arm("arm/status", status("searching"))
    h.run(h.rt.tick())
    d = h.out("arm/decision")[-1]
    assert d["trace"]["corner"] == "A" and d["task_id"] == tid
    h.arm("arm/status", status("running", task_id=tid, progress=0.2))
    h.run(h.rt.tick())
    assert h.out("task/state")[-1]["corner"] == "A" and h.out("task/state")[-1]["corners_done"] == 1
    h.arm("arm/status", status("done", task_id=tid))
    h.run(h.rt.tick())
    assert h.unit.state == "completed"


def test_corner_seam_edit_keeps_corners_and_taught_path(corner_files):
    """구역 사진 위에 고친 이음새(ADR 0045)는 기록으로만 남는다: 구역 목록이 그대로고, 승인하면 고른 코너의 가르친 경로로 간다"""
    h = corner_files
    h.arm("arm/status", status("searching"))
    h.cmd("scan")
    sid = h.out("arm/scan")[-1]["scan_id"]
    h.arm("arm/status", status("searching"))
    h.robot.corners_plan("spider-1", corners_msg(sid), "idle")
    h.run(h.rt.propose("spider-1"))
    before = h.unit.proposal
    tid = h.unit.task_id
    h.cmd("edit_start", task_id=tid)
    h.cmd("drag", task_id=tid, frame_id=h.unit.frame_id, path_px=[[250, 240], [300, 200], [355, 245]])
    assert h.unit.state == "proposed" and h.unit.proposal.edited
    assert h.unit.proposal.corners == before.corners and h.unit.proposal.path_px == before.path_px
    h.cmd("approve", task_id=tid, corner="B")
    d = h.out("arm/decision")[-1]
    assert d["edited"] and d["trace"]["corner"] == "B" and d["trace"]["joints_path"] == CORNER_Q
    assert d["path_px"] == before.path_px, "사진 픽셀을 팔에 보내지 않는다"


def test_corners_contract_routes():
    assert "innoworks/ship-block/+/world/corners" in C.subscriptions("ship-block")
    w = C.parse("ship-block", "innoworks/ship-block/spider-1/world/corners")
    assert w["kind"] == "corners" and w["spec"].schema == "world-corners"


# ── 언제든 둘러보기(ADR 0049) ──
REST = [-12.0, -114.0, 21.5, 111.0, -5.0]  # corner_files의 쉬는 자세와 같게 아래에서 써 둔다


def _at(q):
    return dict(zip(arm_mqtt.JOINTS, q))


def _waiting(h):
    """미리 만든 지도로 코너 제안이 승인을 기다린다"""
    import json
    from pathlib import Path

    Path(h.robot.rest_q_file).write_text(json.dumps(REST))
    h.robot.premap = h.robot.link.premap = True
    h.robot.link.rearm = h.robot._rearm
    h.arm("arm/status", status("searching", joints_deg=_at(REST)))
    h.rt.corners_message("spider-1", corners_msg("scan-morning"))
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "proposed"
    return h.unit.task_id


def _finish_scan(h):
    """보낸 둘러보기를 끝까지 돌리고 새 지도의 구역을 받는다"""
    sid = h.out("arm/scan")[-1]["scan_id"]
    h.arm("arm/status", status("scanning", progress=0.5))
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "idle", "둘러보는 동안 옛 지도로 제안하지 않는다"
    h.arm("arm/status", status("searching", joints_deg=_at(REST)))
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "idle", "새 지도의 구역이 올 때까지 기다린다"
    h.rt.corners_message("spider-1", corners_msg("scan-morning"))
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "idle", "다시 온 옛 지도의 구역은 받지 않는다"
    h.rt.corners_message("spider-1", corners_msg(sid))
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "proposed" and h.unit.proposal.corners


@pytest.mark.parametrize("stage", ["proposed", "editing", "completed"])
def test_scan_from_resting_stages_starts_at_once(corner_files, stage):
    h = corner_files
    tid = _waiting(h)
    if stage == "editing":
        h.cmd("edit_start", task_id=tid)
    elif stage == "completed":
        h.cmd("approve", task_id=tid, corners=["A"])
        h.arm("arm/status", status("running", task_id=tid, progress=0.5))
        h.arm("arm/status", status("done", task_id=tid, progress=1.0))
        h.run(h.rt.tick())
        h.arm("arm/status", status("searching", joints_deg=_at(REST)))
    assert h.unit.state == stage
    h.cmd("scan")
    assert len(h.out("arm/scan")) == 1 and not h.out("arm/look"), "팔이 쉬고 있으면 바로 시작한다"
    assert h.unit.state == "idle" and h.out("task/state")[-1]["task_id"] is None, "하던 작업은 닫힌다(1단계로)"
    h.cmd("scan")
    assert len(h.out("arm/scan")) == 1 and "이미 둘러보는 중" in h.out("alarm")[-1]["message"]
    _finish_scan(h)
    assert h.unit.task_id != tid


def test_scan_while_welding_stops_returns_then_scans(corner_files, monkeypatch):
    """용접 중: 멈춤 → 쉬는 자세 확인 → 둘러보기. 멈춘 자리에서 바로 돌지 않는다"""
    monkeypatch.setattr(arm_mqtt, "SETTLE_MS", 0)
    h = corner_files
    tid = _waiting(h)
    h.cmd("approve", task_id=tid, corners=["A", "B"])
    h.arm("arm/status", status("running", task_id=tid, progress=0.5))
    h.cmd("scan", preset="frame_top")
    assert h.out("arm/stop")[-1]["reason"] == "pause" and h.unit.state == "idle"
    h.run(h.rt.tick())
    assert not h.out("arm/scan") and not h.out("arm/look"), "아직 움직이는 중"
    off = [v + 20 for v in REST]
    h.arm("arm/status", status("stopped", task_id=tid))
    h.arm("arm/status", status("searching", joints_deg=_at(off)))
    h.run(h.rt.tick())
    look = h.out("arm/look")[-1]
    assert look["joints_deg"] == _at(REST) and not h.out("arm/scan"), "먼저 쉬는 자세로"
    h.run(h.rt.tick())
    h.arm("arm/status", status("scanning", step="look"))
    h.run(h.rt.tick())
    assert not h.out("arm/scan")
    h.arm("arm/status", status("searching", message="쉬는 자리 바라보는 중", joints_deg=_at(REST)))
    h.run(h.rt.tick())
    assert len(h.out("arm/scan")) == 1 and len(h.out("arm/decision")) == 1, "다음 코너는 보내지 않는다"
    assert h.out("arm/scan")[0]["preset"] == "frame_top", "쉬는 자세로 돌아가는 동안 고른 둘러보기를 잊지 않는다(ADR 0050)"
    _finish_scan(h)


def test_scan_not_sent_when_arm_does_not_reach_rest(corner_files, monkeypatch):
    monkeypatch.setattr(arm_mqtt, "SETTLE_MS", 0)
    h = corner_files
    tid = _waiting(h)
    h.cmd("approve", task_id=tid, corners=["A"])
    h.arm("arm/status", status("running", task_id=tid))
    h.cmd("scan")
    off = _at([v + 20 for v in REST])
    h.arm("arm/status", status("searching", joints_deg=off))
    h.run(h.rt.tick())
    h.arm("arm/status", status("scanning", step="look"))
    h.arm("arm/status", status("searching", message="부하가 크다", joints_deg=off))
    h.run(h.rt.tick())
    assert not h.out("arm/scan") and "쉬는 자세로 돌아오지 못했다" in h.out("alarm")[-1]["message"]
    assert h.robot.req is None and not h.robot.link.hold


def test_scan_refused_keeps_task(corner_files, monkeypatch):
    """긴급정지·팔 꺼짐·불합격 연속이면 거절하고 작업은 그대로"""
    h = corner_files
    tid = _waiting(h)
    with monkeypatch.context() as mp:
        mp.setattr(arm_mqtt, "ALIVE_MS", -1)
        h.cmd("scan")
        assert h.unit.state == "proposed" and "응답하지 않는다" in h.out("alarm")[-1]["message"]
    h.cmd("estop")
    h.cmd("scan")
    assert h.unit.state == "estopped" and "긴급정지" in h.out("alarm")[-1]["message"]
    h.unit.state, h.unit.pause_code = "paused", "FAIL_STREAK"
    h.cmd("scan")
    assert h.unit.state == "paused" and h.unit.task_id == tid and not h.out("arm/scan")


def test_scan_failure_or_no_answer_goes_back_to_old_map(corner_files, monkeypatch):
    h = corner_files
    _waiting(h)
    h.cmd("scan")
    h.arm("arm/status", status("scanning"))
    h.arm("arm/status", status("searching", message="정지 명령(pause)", joints_deg=_at(REST)))
    h.run(h.rt.tick())
    assert "도중에 그만뒀다" in h.out("alarm")[-1]["message"]
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "proposed", "옛 지도로 계속 일할 수 있다"
    h.cmd("scan")
    monkeypatch.setattr(arm_mqtt, "SCAN_ACK_MS", -1)
    h.run(h.rt.tick())
    assert "시작하지 않았다" in h.out("alarm")[-1]["message"] and not h.robot.link.hold


def test_estop_cancels_waiting_scan(corner_files, monkeypatch):
    monkeypatch.setattr(arm_mqtt, "SETTLE_MS", 0)
    h = corner_files
    tid = _waiting(h)
    h.cmd("approve", task_id=tid, corners=["A"])
    h.arm("arm/status", status("running", task_id=tid))
    h.cmd("scan")
    h.cmd("estop")
    h.arm("arm/status", status("searching", joints_deg=_at(REST)))
    h.run(h.rt.tick())
    assert not h.out("arm/scan") and h.unit.state == "estopped"


def test_scan_from_paused_clears_alarm(corner_files):
    h = corner_files
    tid = _waiting(h)
    h.cmd("approve", task_id=tid, corners=["A"])
    h.arm("arm/status", status("running", task_id=tid))
    h.arm("arm/status", status("failed", task_id=tid, message="부하"))
    h.run(h.rt.tick())
    assert h.unit.state == "paused"
    h.cmd("scan")
    a = h.out("alarm")[-1]
    assert h.unit.state == "idle" and a["code"] == "ROBOT_FAULT" and a["active"] is False and h.robot.req["stage"] == "settle"


# ── 화면마다 다른 둘러보기(ADR 0050) ──
@pytest.mark.parametrize("asked, sent", [("frame_top", "frame_top"), ("around", "around"), (None, "around")])
def test_scan_preset_comes_from_the_screen(corner_files, asked, sent):
    """사전 준비는 상단부까지(frame_top), 작업 화면은 하단부(around). 말이 없으면 서버 기본"""
    h = corner_files
    _waiting(h)
    payload = {"preset": asked} if asked else {}
    h.cmd("scan", **payload)
    body = h.out("arm/scan")[-1]
    assert body["preset"] == sent and not C.errors("arm-scan", {"v": 1, "ts": 1, **body})
    assert h.unit.state == "idle"


def test_cmd_scan_contract_knows_only_two_presets():
    ok = {"v": 1, "ts": 1, "cmd_id": "12345678", "operator": "op"}
    assert not C.errors("cmd-scan", ok) and not C.errors("cmd-scan", {**ok, "preset": "frame_top"})
    assert C.errors("cmd-scan", {**ok, "preset": "upper"}), "프레임보다 높이 드는 실험 줄은 화면에서 시킬 수 없다"


# ── 용접 구역 확인(ADR 0051): 3D 지도는 그대로, 찾아 둔 구역만 하나씩 바라본 뒤 제안한다 ──
def _prepared(h):
    """사전 준비로 만든 지도가 있다. 확인을 시키기 전에는 제안하지 않는다"""
    import json
    from pathlib import Path

    Path(h.robot.rest_q_file).write_text(json.dumps(REST))
    h.robot.premap = h.robot.link.premap = h.robot.zone_check = True
    h.robot.link.rearm = h.robot._rearm
    h.arm("arm/status", status("searching", joints_deg=_at(REST)))
    h.rt.corners_message("spider-1", corners_msg("scan-morning"))
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "idle", "지도만으로는 제안하지 않는다"


def _walk(h):
    """팔이 보낸 자세마다 갔다가 서는 것을 흉내 낸다. 들른 이름을 돌려준다"""
    seen = []
    while h.robot.req and h.robot.req["stage"] == "tour":
        lk = h.out("arm/look")[-1]
        assert not C.errors("arm-look", {"v": 1, "ts": 1, **lk})
        seen.append(lk["label"])
        h.arm("arm/status", status("scanning", step="look", message=f"{lk['label']} 바라보는 자세로"))
        h.run(h.rt.propose("spider-1"))
        assert h.unit.state == "idle", "확인하는 동안 제안하지 않는다"
        h.arm("arm/status", status("searching", message=f"{lk['label']} 바라보는 중", joints_deg=lk["joints_deg"]))
        h.run(h.rt.tick())
        assert len(seen) < 9
    return seen


def test_zone_check_visits_zones_then_proposes(corner_files, monkeypatch):
    monkeypatch.setattr(arm_mqtt, "ZONE_LOOK_MS", 0)
    h = corner_files
    _prepared(h)
    h.cmd("scan", preset="zones")
    seen = _walk(h)
    ready = [c["id"] for c in corners_msg("x")["corners"] if c["found"] and c["id"] in "AB"]
    assert seen == [f"{i} 구역" for i in ready] + ["구역 확인 뒤 쉬는 자리"]
    assert not h.out("arm/scan"), "3D 지도를 다시 만들지 않는다"
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "proposed" and h.unit.proposal.corners
    h.cmd("reject", task_id=h.unit.task_id)
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "idle", "작업이 닫히면 다시 확인부터 한다"


def test_zone_check_needs_map(corner_files):
    h = corner_files
    h.robot.premap = h.robot.zone_check = True
    h.arm("arm/status", status("searching", joints_deg=_at(REST)))
    h.cmd("scan", preset="zones")
    assert not h.out("arm/look") and "사전 준비에서 먼저" in h.out("alarm")[-1]["message"]


def test_zone_check_stops_when_arm_does_not_arrive(corner_files, monkeypatch):
    monkeypatch.setattr(arm_mqtt, "ZONE_LOOK_MS", 0)
    h = corner_files
    _prepared(h)
    h.cmd("scan", preset="zones")
    h.arm("arm/status", status("scanning", step="look"))
    h.arm("arm/status", status("searching", message="부하가 커서 멈췄다", joints_deg=_at(REST)))
    h.run(h.rt.tick())
    assert "부하가 커서" in h.out("alarm")[-1]["message"] and len(h.out("arm/look")) == 1 and h.robot.req is None
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "idle", "끝까지 못 봤으면 제안하지 않는다"


def test_zone_check_while_welding_goes_through_rest(corner_files, monkeypatch):
    monkeypatch.setattr(arm_mqtt, "SETTLE_MS", 0)
    monkeypatch.setattr(arm_mqtt, "ZONE_LOOK_MS", 0)
    h = corner_files
    _prepared(h)
    h.cmd("scan", preset="zones")
    _walk(h)
    h.run(h.rt.propose("spider-1"))
    tid = h.unit.task_id
    h.cmd("approve", task_id=tid, corners=["A"])
    h.arm("arm/status", status("running", task_id=tid))
    n = len(h.out("arm/look"))
    h.cmd("scan", preset="zones")
    assert h.out("arm/stop") and h.unit.state == "idle" and len(h.out("arm/look")) == n
    h.arm("arm/status", status("searching", joints_deg=_at([v + 20 for v in REST])))
    h.run(h.rt.tick())
    assert h.out("arm/look")[-1]["label"] == "구역 확인 전 쉬는 자리"
    h.arm("arm/status", status("scanning", step="look"))
    h.arm("arm/status", status("searching", joints_deg=_at(REST)))
    h.run(h.rt.tick())
    assert _walk(h)[0] == "A 구역"


def test_estop_ends_zone_check(corner_files):
    h = corner_files
    _prepared(h)
    h.cmd("scan", preset="zones")
    h.cmd("estop")
    assert h.robot.req is None and not h.robot.zones_ok and h.out("arm/stop")


def test_missed_zone_is_offered_from_taught_path(corner_files, monkeypatch):
    """지도에서 B를 못 찾아도 가르친 경로가 있으면 보러 가고 고를 수 있다. 못 찾았다는 사실(found)은 그대로 알린다(ADR 0052)"""
    monkeypatch.setattr(arm_mqtt, "ZONE_LOOK_MS", 0)
    h = corner_files
    h.robot.taught_zones = True
    _prepared(h)
    h.rt.corners_message("spider-1", corners_msg("scan-noon", found=("A",)))
    h.cmd("scan", preset="zones")
    assert _walk(h)[:2] == ["A 구역", "B 구역"]
    h.run(h.rt.propose("spider-1"))
    cs = {c["id"]: (c["found"], c["ready"]) for c in h.out("task/proposal")[-1]["corners"]}
    assert cs == {"A": (True, True), "B": (False, True), "C": (False, False)}, "C는 가르친 경로가 없다"
    h.cmd("approve", task_id=h.unit.task_id, corners=["B"])
    assert h.out("arm/decision")[-1]["trace"]["corner"] == "B"


def test_no_zone_found_is_not_offered(corner_files):
    """하나도 못 찾은 지도: 프레임이 없을 수 있다. 가르친 자리로도 움직이지 않는다"""
    h = corner_files
    h.robot.premap = h.robot.link.premap = h.robot.zone_check = h.robot.taught_zones = True
    h.arm("arm/status", status("searching", joints_deg=_at(REST)))
    h.rt.corners_message("spider-1", {**corners_msg("scan-x", found=()), "status": "none"})
    h.cmd("scan", preset="zones")
    assert not h.out("arm/look") and "사전 준비" in h.out("alarm")[-1]["message"]


# ── 구역 순찰(ADR 0053): 구역 확인(ADR 0051)을 스스로 시작 → 한 구역을 골라 그 구역을 바라보며 제안 → 승인·거부·사람이 고른 구역 ──
LOOKS = {"A": [-55.7, -32.8, 43.0, 30.1, -6.2], "B": [-41.0, -51.6, 36.0, 58.5, -6.2], "C": [30.1, -28.0, 38.6, 23.6, -6.2]}


@pytest.fixture
def patrol(tmp_path, h, monkeypatch):
    import json

    paths = {c: {"look_deg": q, "path": {"ok": True, "joints_path": [q, [v + 1 for v in q]], "return_deg": q}} for c, q in LOOKS.items()}
    (tmp_path / "ABC.json").write_text(json.dumps(paths))
    (tmp_path / "rest.json").write_text(json.dumps(REST))
    r = h.robot
    r.corner_paths, r.rest_q_file, r.link.map_only = str(tmp_path / "ABC.json"), str(tmp_path / "rest.json"), True
    r.premap = r.link.premap = r.zone_check = r.taught_zones = True
    r.link.rearm = r._rearm
    r.patrol_on = r.need_patrol = True
    monkeypatch.setattr(arm_mqtt, "ZONE_LOOK_MS", 0)
    monkeypatch.setattr(arm_mqtt, "PATROL_WAIT_MS", 0)
    monkeypatch.setattr(arm_mqtt, "SETTLE_MS", 0)
    h.arm("arm/status", status("searching", joints_deg=_at(REST)))
    h.rt.corners_message("spider-1", corners_msg("scan-morning"))
    return h


def _operator(h):
    h.rt.operator_heartbeat("tablet-1", {"site": "ship-block"})


def _patrol(h):
    """스스로 시작한(또는 누른) 구역 확인을 끝까지. 들른 곳의 이름을 돌려준다"""
    h.run(h.rt.tick())
    assert h.robot.req and h.robot.req["stage"] == "tour", "구역 확인이 시작되지 않았다"
    return _walk(h)


def test_patrol_waits_for_operator_then_proposes_one_zone(patrol):
    h = patrol
    h.run(h.rt.tick())
    h.run(h.rt.propose("spider-1"))
    assert not h.out("arm/look") and h.unit.state == "idle", "운영자 화면이 없으면 스스로 돌지 않고, 돌아보기 전에는 제안하지 않는다"
    _operator(h)
    assert _patrol(h) == ["C 구역", "B 구역", "A 구역"], "고른 구역(A)에서 먼 쪽부터 보고 A에서 끝낸다(쉬는 자세로 돌아가지 않는다)"
    assert not h.out("arm/scan"), "지도를 다시 만들지 않는다"
    h.run(h.rt.propose("spider-1"))
    prop = h.out("task/proposal")[-1]
    assert h.unit.state == "proposed"
    assert prop["joint"] == {"id": "A", "candidates": ["A", "B", "C"], "reason": "작업 순서의 첫 구역", "at": "bottom"}
    assert [c["id"] for c in prop["corners"] if c["ready"]] == ["A", "B", "C"], "사람은 다른 구역도 고를 수 있다"
    tid = h.unit.task_id
    h.cmd("approve", task_id=tid, corner="A")
    d = h.out("arm/decision")[-1]
    assert d["approve"] and d["trace"]["corner"] == "A" and d["trace"]["look_deg"] == LOOKS["A"]


def test_patrol_reject_looks_again_and_proposes_next(patrol):
    h = patrol
    _operator(h)
    _patrol(h)
    h.run(h.rt.propose("spider-1"))
    tid = h.unit.task_id
    h.cmd("reject", task_id=tid)
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "idle", "거부한 뒤 같은 지도로 곧바로 다시 제안하지 않는다(먼저 다시 돌아본다)"
    assert _patrol(h)[-1] == "B 구역"
    h.run(h.rt.propose("spider-1"))
    j = h.out("task/proposal")[-1]["joint"]
    assert h.unit.state == "proposed" and h.unit.task_id != tid
    assert j["id"] == "B" and j["reason"] == "구역 A를 거부해 다음 순서로"


def test_patrol_person_picks_other_zone_then_next_follows(patrol):
    h = patrol
    _operator(h)
    _patrol(h)
    h.run(h.rt.propose("spider-1"))
    tid = h.unit.task_id
    h.cmd("approve", task_id=tid, corner="C")  # 제안은 A였지만 관리자가 C를 골랐다
    assert h.out("arm/decision")[-1]["trace"]["corner"] == "C"
    h.arm("arm/status", status("running", task_id=tid, progress=0.5))
    h.arm("arm/status", status("done", task_id=tid, progress=1.0))
    h.run(h.rt.tick())
    assert h.unit.state == "completed" and h.out("task/state")[-1]["corner"] == "C"
    n = len(h.out("arm/look"))
    h.arm("arm/status", status("searching", joints_deg=_at(REST)))
    h.run(h.rt.tick())
    assert len(h.out("arm/look")) == n, "결과를 남기기 전에는 다시 돌지 않는다"
    h.cmd("confirm", task_id=tid, result="ok")
    assert _patrol(h)[-1] == "A 구역"
    h.run(h.rt.propose("spider-1"))
    assert h.out("task/proposal")[-1]["joint"]["reason"] == "구역 C를 마쳐 다음 순서로"


def test_patrol_button_while_proposed_and_new_map(patrol):
    h = patrol
    _operator(h)
    _patrol(h)
    h.run(h.rt.propose("spider-1"))
    tid = h.unit.task_id
    h.cmd("scan", preset="zones")  # 승인 대기 중 '용접 구역 확인': 작업을 닫고 다시 돌아본다(지도는 그대로)
    assert h.unit.state == "idle" and not h.out("arm/scan")
    assert _walk(h)[-1] == "B 구역", "닫은 제안(A)의 다음 순서"
    h.run(h.rt.tick())
    assert not h.robot.req, "한 번 돌고 끝낸다(곧바로 또 돌지 않는다)"
    h.run(h.rt.propose("spider-1"))
    assert h.unit.state == "proposed" and h.unit.task_id != tid
    h.cmd("scan", preset="frame_top")  # 사전 준비 화면: 지도를 다시 만든다
    sid = h.out("arm/scan")[-1]["scan_id"]
    assert h.unit.state == "idle"
    n = len(h.out("arm/look"))
    h.arm("arm/status", status("scanning", progress=0.5))
    h.run(h.rt.tick())
    h.arm("arm/status", status("searching", joints_deg=_at(REST)))
    h.run(h.rt.tick())
    assert len(h.out("arm/look")) == n, "새 지도의 구역이 올 때까지 돌아보지 않는다"
    h.rt.corners_message("spider-1", corners_msg(sid, found=("B", "C")))
    assert _patrol(h)[-1] == "C 구역", "새 지도가 오면 스스로 다시 돌아본다. 앞 제안(B)의 다음"
    h.run(h.rt.propose("spider-1"))
    got = {c["id"]: (c["found"], c["ready"]) for c in h.out("task/proposal")[-1]["corners"]}
    assert got == {"A": (False, True), "B": (True, True), "C": (True, True)}, "못 찾은 A는 가르친 자리로 고를 수 있다(ADR 0052)"


def test_patrol_interrupted_weld_is_proposed_again(patrol):
    """용접하다 '용접 구역 확인'을 누르면: 팔을 멈추고, 쉬는 자세부터 다시 돌아본 뒤 끝나지 않은 그 구역을 다시 제안한다"""
    h = patrol
    _operator(h)
    _patrol(h)
    h.run(h.rt.propose("spider-1"))
    tid = h.unit.task_id
    h.cmd("approve", task_id=tid, corner="B")
    mid = [v + 8 for v in LOOKS["B"]]  # 용접선 근처(바라보기 자세도 쉬는 자세도 아니다)
    h.arm("arm/status", status("running", task_id=tid, progress=0.4, joints_deg=_at(mid)))
    h.run(h.rt.tick())
    h.cmd("scan", preset="zones")
    assert h.unit.state == "idle" and h.out("arm/stop"), "작업을 닫고 팔을 멈춘다"
    h.arm("arm/status", status("stopped", task_id=tid, joints_deg=_at(mid)))
    h.run(h.rt.tick())
    h.arm("arm/status", status("searching", joints_deg=_at(mid)))
    h.run(h.rt.tick())
    assert h.out("arm/look")[-1]["label"] == "구역 확인 전 쉬는 자리", "멈춘 자리에서 바로 돌지 않고 쉬는 자세부터"
    h.arm("arm/status", status("scanning", step="look"))
    h.arm("arm/status", status("searching", joints_deg=_at(REST)))
    h.run(h.rt.tick())
    assert _walk(h)[-1] == "B 구역"
    h.run(h.rt.propose("spider-1"))
    assert h.out("task/proposal")[-1]["joint"]["reason"] == "구역 B 용접이 끝나지 않아 다시"


def test_patrol_failure_does_not_repeat_by_itself(patrol, monkeypatch):
    h = patrol
    _operator(h)
    h.run(h.rt.tick())
    assert len(h.out("arm/look")) == 1
    monkeypatch.setattr(arm_mqtt, "SCAN_ACK_MS", -1)
    h.arm("arm/status", status("searching", joints_deg=_at(REST)))
    h.run(h.rt.tick())
    assert "움직이지 않는다" in h.out("alarm")[-1]["message"]
    h.run(h.rt.tick())
    h.run(h.rt.tick())
    assert len(h.out("arm/look")) == 1, "실패한 뒤 스스로 되풀이하지 않는다(사람이 누른다)"
    monkeypatch.setattr(arm_mqtt, "SCAN_ACK_MS", 6000)
    h.cmd("scan", preset="zones")
    assert len(h.out("arm/look")) == 2
