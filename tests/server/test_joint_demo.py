"""프레임 연결부 시연(ADR 0043): 제안에 고른 연결부가 실리고, 시연 로봇은 제자리에서 팔만 움직이고, 다른 로봇은 제안하지 않는다."""
import json
import math
from pathlib import Path

import numpy as np

from adapters.base import Frame
from app.__main__ import load_demo
from mock.robot import MockRobot
from mock.vision import MockVision
from task import machine as m

from conftest import SEAM, assert_contract, new_unit

DEMO = json.loads((Path(__file__).resolve().parents[2] / "digital-twin/demo/frame-joints.json").read_text())


def test_proposal_carries_the_chosen_joint():
    u = new_unit()
    r = m.propose(u, SEAM, 0.9, joint=DEMO["pick"])
    assert_contract(r.out)
    body = next(x["payload"] for x in r.out if x["suffix"] == "task/proposal")
    assert body["joint"]["id"] == "A" and body["joint"]["at"] == "bottom" and body["joint"]["candidates"] == ["A", "B", "C"]
    plain = new_unit()
    r2 = m.propose(plain, SEAM, 0.9)
    assert "joint" not in next(x["payload"] for x in r2.out if x["suffix"] == "task/proposal"), "연결부 작업이 아니면 싣지 않는다"


def test_demo_vision_proposes_only_for_the_demo_cell():
    d = load_demo("frame-joints", "ship-block")
    v = MockVision(joints=d["joints"], only=set(d["joints"]))
    seam = [[100.0, 200.0], [600.0, 210.0]]
    frame = lambda cell: Frame(cell=cell, image=np.zeros((720, 1280, 3), np.uint8), ts=0, meta={"seam_px": seam})  # noqa: E731
    a = v.infer(frame("spider-1"))
    b = v.infer(frame("spider-2"))
    assert a.joint["id"] == "A" and len(a.path_px) == 2
    assert b.path_px == [] and b.joint is None, "시연에서 다른 로봇은 쉰다"


def test_demo_robot_stays_put_and_reaches_the_joint():
    d = load_demo("frame-joints", "ship-block")
    r = MockRobot("ship-block", ["spider-1", "spider-2"], run_ms=1000, tracks=d["tracks"])
    idle = r.get_state("spider-1")
    r.execute("spider-1", [[0, 0], [1, 1]], "bottom-shell")
    w0, w1 = DEMO["weld_windows"][0]
    r.units["spider-1"]["start"] -= 1000 * (w0 + w1) / 2  # 첫 용접선 가운데
    mid = r.get_state("spider-1")
    assert mid["base"] == idle["base"], "몸통은 제자리"
    assert any(abs(mid["joints"][f"arm_{k}"] - idle["joints"][f"arm_{k}"]) > 5 for k in range(1, 7)), "팔은 움직인다"
    legs = [k for k in idle["joints"] if not k.startswith("arm_")]
    assert all(mid["joints"][k] == idle["joints"][k] for k in legs), "다리는 그대로"


def test_ik_in_the_demo_file_matches_the_urdf():
    """궤적의 용접 구간 관절 각을 URDF로 다시 풀면 토치 끝이 고른 연결부의 용접선 위에 있다(만든 스크립트와 따로 계산)"""
    import xml.etree.ElementTree as ET

    root = Path(__file__).resolve().parents[2]
    U = ET.parse(root / "frontend/public/robots/spider-welder/robot.urdf").getroot()
    js = {j.get("name"): j for j in U.findall("joint")}

    def rot(ax, a):
        x, y, z = np.asarray(ax, float)
        c, s, C = math.cos(a), math.sin(a), 1 - math.cos(a)
        return np.array([[c + x * x * C, x * y * C - z * s, x * z * C + y * s], [y * x * C + z * s, c + y * y * C, y * z * C - x * s], [z * x * C - y * s, z * y * C + x * s, c + z * z * C]])

    def tip(base, q):
        R, p = np.eye(3), np.array(base, float)
        for n in ["arm_1", "arm_2", "arm_3", "arm_4", "arm_5", "arm_6", "tool_joint"]:
            j = js[n]
            p = p + R @ np.array([float(v) for v in j.find("origin").get("xyz").split()])
            if j.find("axis") is not None:
                R = R @ rot([float(v) for v in j.find("axis").get("xyz").split()], math.radians(q[n]))
        return p + R @ np.array([0.1795, 0.0, -0.1379])

    strokes = [np.array(st) for st in next(t["strokes"] for t in DEMO["targets"] if t["id"] == DEMO["pick"]["id"])]
    span = 8000 - 2000
    for (w0, w1), (a, b) in zip(DEMO["weld_windows"], strokes):
        weld = [p for t, p in DEMO["motion"]["track"] if 2000 + span * w0 - 1 <= t <= 2000 + span * w1 + 1]
        assert len(weld) >= 5, "용접선마다 여러 점"
        for p in weld:
            x = tip(p["base"]["position_m"], p["joints"])
            k = np.clip((x - a) @ (b - a) / ((b - a) @ (b - a)), 0, 1)
            assert np.linalg.norm(x - (a + k * (b - a))) < 0.003, "토치 끝이 용접선에서 3mm 안"
