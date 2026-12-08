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


def test_silent_arm_while_running(h, monkeypatch):
    h.arm("arm/status", status("waiting"))
    h.arm("arm/plan", plan())
    h.run(h.rt.propose("spider-1"))
    h.cmd("approve", task_id=h.unit.task_id)
    monkeypatch.setattr(arm_mqtt, "ALIVE_MS", 0)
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
    """작업 전 둘러보기(cmd/scan, ADR 0019): 쉬는 팔에만 arm/scan. 승인 대기 중·꺼진 팔·Mock 로봇은 거부 알람"""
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
    assert len(h.out("arm/scan")) == n and "작업 중" in h.out("alarm")[-1]["message"], "승인 대기 중에는 둘러보지 않는다"
    h.run(h.rt.command("spider-2", "scan", {**OP}))
    assert "둘러보기를 하지 않는다" in [m["payload"] for c, m in h.sent if c == "spider-2" and m["suffix"] == "alarm"][-1]["message"]


def test_scan_contract_routes():
    assert C.parse("ship-block", "innoworks/ship-block/spider-1/cmd/scan")["name"] == "scan"
    assert C.parse("ship-block", "innoworks/ship-block/spider-1/arm/view") is None, "둘러보기 시점은 지도 쪽이 받는다(서버는 무시)"
