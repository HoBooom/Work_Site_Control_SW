"""작업 기록 묶음(에피소드, ADR 0013): 제안 → 수정 → 승인 → 실행 → 확인을 돌리고 남은 파일을 본다. 불합격의 현장 확인, 환경 값, 번호 이어 가기."""
import asyncio
import json

import pytest

from adapters.arm_mqtt import ArmCamera, ArmRobot, ArmVision
from bus.contracts import Contracts
from mock.camera import MockCamera
from mock.robot import MockRobot
from mock.vision import MockVision
from storage.db import Storage
from task.service import Runtime

from conftest import OP

CELLS = ["spider-1", "spider-2"]
CELL = "spider-1"
C = Contracts()
ENV = {"v": 1, "ts": 1000, "values": {"temp_c": 4.5, "wind_mps": 3.2, "condition": "cloudy"}}


class Rig:
    def __init__(self, tmp_path, arm=False, **kw):
        self.robot = MockRobot("ship-block", CELLS, run_ms=1)
        camera, vision = MockCamera("ship-block", CELLS), MockVision(fixed_metrics=True)
        if arm:
            self.robot = ArmRobot(CELLS, fallback=self.robot)
            camera, vision = ArmCamera(camera, self.robot.link), ArmVision(vision, self.robot.link)
        self.rt = Runtime("ship-block", camera, vision, self.robot, Storage(tmp_path), **kw)
        self.sent: list[tuple[str, dict]] = []
        self.rt.publish = lambda cell, msg: self.sent.append((cell, msg))
        self.loop = asyncio.new_event_loop()
        self.root = tmp_path

    def run(self, coro):
        return self.loop.run_until_complete(coro)

    def cmd(self, name, **payload):
        self.run(self.rt.command(CELL, name, {**OP, **payload}))

    @property
    def unit(self):
        return self.rt.units[CELL]

    def alarms(self, code):
        return [m["payload"] for c, m in self.sent if c == CELL and m["suffix"] == "alarm" and m["payload"]["code"] == code]

    def weld(self, result):
        """제안 → 승인 → 끝 → 확인. 끝난 작업 id를 돌려준다"""
        self.run(self.rt.propose(CELL))
        task = self.unit.task_id
        self.cmd("approve", task_id=task)
        self.finish()
        self.cmd("confirm", task_id=task, result=result)
        return task

    def finish(self):
        for _ in range(200):
            self.run(self.rt.tick())
            if self.unit.state == "completed":
                return
            self.run(asyncio.sleep(0.005))
        raise AssertionError("실행이 끝나지 않았다")

    def episode(self, task):
        dirs = list((self.root / "episodes").glob(f"*/{task}_*"))
        assert len(dirs) == 1, dirs
        return dirs[0], json.loads((dirs[0] / "episode.json").read_text("utf-8"))

    def close(self):
        self.rt.storage.close()
        self.loop.close()


@pytest.fixture
def rig(tmp_path):
    x = Rig(tmp_path, episode_frame_ms=0)
    yield x
    x.close()


def lines(path):
    return [json.loads(x) for x in path.read_text("utf-8").splitlines()]


def test_episode_of_edited_fail(rig):
    rig.rt.env_message("weather", ENV)
    rig.run(rig.rt.propose(CELL))
    task, ai = rig.unit.task_id, rig.unit.proposal.path_px
    # 사람이 고친다: 먼 선(수렴 실패) → 용접선 가까이(성공)
    rig.cmd("edit_start", task_id=task)
    far = [[100.0, 20.0], [900.0, 20.0]]
    rig.cmd("drag", task_id=task, frame_id=rig.unit.frame_id, path_px=far)
    assert rig.unit.state == "editing"
    near = [[p[0], p[1] + 6] for p in ai]
    rig.cmd("drag", task_id=task, frame_id=rig.unit.frame_id, path_px=near)
    assert rig.unit.state == "proposed" and rig.unit.proposal.edited
    final = rig.unit.proposal.path_px
    rig.cmd("approve", task_id=task)
    rig.rt.env_message("weather", {**ENV, "ts": 2000, "values": {**ENV["values"], "wind_mps": 6.0}})
    rig.finish()
    rig.cmd("confirm", task_id=task, result="fail")

    d, ep = rig.episode(task)
    assert not C.errors("episode", ep), C.errors("episode", ep)
    assert ep["outcome"] == "fail" and ep["check"] == {"state": "pending"} and ep["model_version"] == "mock-vision-1"
    assert ep["proposal"]["path_px"] == ai, "AI의 원래 제안이 그대로 남는다"
    assert [e["ok"] for e in ep["edits"]] == [False, True] and ep["edits"][0]["drawn_px"] == far and ep["edits"][1]["drawn_px"] == near
    assert ep["final"]["path_px"] == final and ep["final"]["edited"] and ep["final"]["operator"] == "op-test"
    assert ep["confirm"]["result"] == "fail" and ep["confirm"]["operator"] == "op-test"
    assert ep["env"]["start"]["weather"]["values"]["wind_mps"] == 3.2 and ep["env"]["end"]["weather"]["values"]["wind_mps"] == 6.0
    assert (d / ep["proposal"]["frame"]).exists() and (d / ep["edits"][1]["frame"]).exists()
    kinds = [e["kind"] for e in lines(d / "events.jsonl")]
    assert kinds == ["proposed", "snap_failed", "snapped", "approved", "completed", "confirmed"]
    trace = lines(d / "trace.jsonl")
    assert trace and "progress" in trace[0] and trace[0]["robot"]["joints"], "실행 중 진행률·관절"
    assert "frame" not in trace[0], "바뀌지 않는 영상(Mock)은 실행 프레임을 남기지 않는다"
    assert lines(d / "env.jsonl")[0]["values"]["wind_mps"] == 6.0, "작업 중에 받은 환경 값"

    row = rig.rt.storage.tasks(task_id=task)[0]
    assert row["result"] == "fail" and row["check_state"] == "pending" and row["model"] == "mock-vision-1"
    assert rig.rt.episode_id(row) == ep["episode_id"], "대시보드가 보낸 기록 id와 견줄 값"
    assert (rig.root / row["episode"] / "episode.json").exists()


def test_check_clears_alarm_and_marks_episode(rig):
    a, b = rig.weld("fail"), rig.weld("fail")
    assert [x["message"] for x in rig.alarms("WELD_FAILED")] == ["불합격 1건: 관리자 현장 확인 대기", "불합격 2건: 관리자 현장 확인 대기"]
    assert len(rig.rt.storage.tasks(check="pending")) == 2
    row = rig.rt.check_done(a, "mgr-kim", cause="vision", note="이음선 왼쪽으로 3mm")
    assert row["check_state"] == "done" and row["check_detail"]["by"] == "mgr-kim"
    assert rig.alarms("WELD_FAILED")[-1]["active"] is True and "1건" in rig.alarms("WELD_FAILED")[-1]["message"]
    _, ep = rig.episode(a)
    assert not C.errors("episode", ep)
    assert ep["check"]["state"] == "done" and ep["check"]["cause"] == "vision"
    n = len(rig.alarms("WELD_FAILED"))
    assert rig.rt.check_done(a, "mgr-kim")["check_state"] == "done" and len(rig.alarms("WELD_FAILED")) == n, "두 번 적어도 한 번만 센다"
    rig.rt.check_done(b, "mgr-kim")
    assert rig.alarms("WELD_FAILED")[-1]["active"] is False and rig.unit.checks_pending == 0
    assert rig.rt.check_done("t-none", "mgr-kim") is None
    ok = rig.weld("ok")
    assert rig.rt.check_done(ok, "mgr-kim")["check_state"] is None, "합격한 작업은 확인 대상이 아니다"


def test_streak_stops_and_reject_closes(rig):
    for _ in range(3):
        rig.weld("fail")
    assert rig.unit.state == "paused" and rig.alarms("FAIL_STREAK")[-1]["active"]
    rig.run(rig.rt.propose(CELL))
    assert rig.unit.state == "paused"
    rig.cmd("resume")
    rig.run(rig.rt.propose(CELL))
    task = rig.unit.task_id
    rig.cmd("reject", task_id=task, reason="선이 다르다")
    _, ep = rig.episode(task)
    assert not C.errors("episode", ep)
    assert ep["outcome"] == "rejected" and ep["reject"]["reason"] == "선이 다르다" and "final" not in ep


def test_numbers_continue_after_restart(tmp_path):
    a = Rig(tmp_path)
    first = a.weld("fail")
    a.close()
    b = Rig(tmp_path)
    assert b.unit.checks_pending == 1, "확인 대기 수를 저장소에서 되살린다"
    second = b.weld("ok")
    assert (first, second) == ("t-spider-1-0001", "t-spider-1-0002"), "다시 띄워도 번호를 이어 가 앞 기록을 덮지 않는다"
    assert b.rt.storage.tasks(task_id=first)[0]["result"] == "fail"
    assert len(list((tmp_path / "frames").glob("f-spider-1-*"))) == 2
    b.close()


def test_no_data_no_files(tmp_path):
    rt = Runtime("ship-block", MockCamera("ship-block", CELLS), MockVision(fixed_metrics=True), MockRobot("ship-block", CELLS, run_ms=1), Storage(None))
    assert rt.episodes.root is None
    asyncio.new_event_loop().run_until_complete(rt.propose(CELL))
    assert rt.units[CELL].state == "proposed" and rt.units[CELL].task_id == "t-spider-1-0001"


def test_arm_episode_keeps_run_frames_and_model(tmp_path):
    rig = Rig(tmp_path, arm=True, episode_frame_ms=0)
    arm = lambda name, payload: rig.rt.arm_message(CELL, name, payload)  # noqa: E731
    jpg = b"\xff\xd8jpeg\xff\xd9"
    arm("arm/frame", jpg)
    arm("arm/status", {"v": 1, "ts": 1, "phase": "waiting", "plan_id": "p-1"})
    plan = {"v": 1, "ts": 1, "plan_id": "p-1", "path_px": [[288.0, 328.0], [384.0, 160.0], [640.0, 420.0]], "frame_size": [960, 600], "confidence": 1.0, "model_version": "policy-0.3.1"}
    assert not C.errors("arm-plan", plan)
    arm("arm/plan", plan)
    rig.run(rig.rt.propose(CELL))
    task = rig.unit.task_id
    rig.cmd("approve", task_id=task)
    arm("arm/status", {"v": 1, "ts": 1, "phase": "running", "plan_id": "p-1", "task_id": task, "progress": 0.4, "step": "travel", "joints_deg": {"so101_1": 12.5}})
    rig.run(rig.rt.tick())
    arm("arm/status", {"v": 1, "ts": 1, "phase": "done", "plan_id": "p-1", "task_id": task})
    rig.run(rig.rt.tick())
    assert rig.unit.state == "completed"
    rig.cmd("confirm", task_id=task, result="ok")
    d, ep = rig.episode(task)
    assert not C.errors("episode", ep), C.errors("episode", ep)
    assert ep["model_version"] == "policy-0.3.1" and ep["outcome"] == "ok" and "check" not in ep
    assert ep["run"]["frames"] >= 1 and (d / "frames" / "run-00001.jpg").read_bytes() == jpg, "팔 카메라는 실행 중 프레임을 남긴다"
    assert (d / "frames" / "done.jpg").exists()
    row = lines(d / "trace.jsonl")[0]
    assert row["arm"]["step"] == "travel" and row["robot"]["joints"]["so101_1"] == 12.5 and row["frame"] == "frames/run-00001.jpg"
    assert rig.rt.storage.tasks(task_id=task)[0]["model"] == "policy-0.3.1"
    rig.close()


def test_env_topic_contract():
    assert C.parse("ship-block", "innoworks/ship-block/env/weather") == {"kind": "env", "source": "weather", "spec": C.site["env"]}
    assert C.parse("ship-block", "innoworks/other/env/weather") is None
    assert C.parse("ship-block", "innoworks/ship-block/env/weather/extra") is None
    assert "innoworks/ship-block/env/+" in C.subscriptions("ship-block")
    assert not C.errors("env", ENV)
    assert C.errors("env", {"v": 1, "ts": 1, "values": {"Bad-Name": 1}})
    assert C.errors("env", {"v": 1, "ts": 1, "values": {}})


def test_causes_come_from_contract():
    assert C.causes == ["vision", "tracking", "calibration", "disturbance", "workpiece", "other"]
    ep = {"check": {"state": "done", "cause": "bad-luck"}}
    assert any("cause" in e for e in C.errors("episode", ep))
