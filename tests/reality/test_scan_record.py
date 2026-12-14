"""둘러보기 연속 녹화(scan_record): 영상 모두·관절 기록 모두가 받은 시각과 함께 남는가. 실물 카메라·서보 없이"""
import json
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "arm-bridge"))
import scan_record as SR  # noqa: E402


class _Cam:
    """30장/초로 번호가 오르는 가짜 카메라"""

    def __init__(self):
        self.seq, self.t0 = 0, time.time()
        self.cv = threading.Condition()

    def read(self, newer_than=None, timeout=1.0):
        end = time.time() + timeout
        while True:
            seq = int((time.time() - self.t0) * 30)
            if newer_than is None or seq > newer_than:
                return seq, b"img%d" % seq
            if time.time() > end:
                raise TimeoutError
            time.sleep(0.005)


class _Bus:
    def __init__(self):
        self.ticks = [2161, 1667, 2376, 1919, 88]

    def positions(self):
        time.sleep(0.002)
        self.ticks[0] += 10
        return list(self.ticks)

    def goal(self, ticks):
        self.goalled = ticks


def test_records_every_new_frame_and_every_joint_read(tmp_path):
    cam, bus = _Cam(), _Bus()
    rec = SR.Recorder(str(tmp_path / "s1"), cam.read, lambda t: [v * 360 / 4096 for v in t], encode=lambda f, q: f, log=lambda *a: None)
    rec.start({"scan_id": "s1"})
    tap = SR.JointTap(bus, rec)
    for _ in range(20):
        tap.positions()
        time.sleep(0.02)
    tap.goal([1, 2, 3, 4, 5])  # 다른 호출은 그대로 넘어간다
    assert bus.goalled == [1, 2, 3, 4, 5]
    meta = rec.stop(True, None)
    d = tmp_path / "s1"
    frames = [json.loads(x) for x in (d / "frames.jsonl").read_text().splitlines()]
    joints = [json.loads(x) for x in (d / "joints.jsonl").read_text().splitlines()]
    assert len(joints) == 20 == meta["joint_reads"]
    assert len(frames) == meta["frames"] >= 8  # 약 0.5초 × 30장
    seqs = [f["cam_seq"] for f in frames]
    assert seqs == sorted(set(seqs)), "같은 영상을 두 번 적지 않는다"
    assert all((d / "frames" / ("%06d.jpg" % f["i"])).exists() for f in frames)
    ts = [j["t_ms"] for j in joints]
    assert ts == sorted(ts) and joints[1]["ticks"][0] - joints[0]["ticks"][0] == 10
    assert meta["completed"] is True and json.loads((d / "meta.json").read_text())["scan_id"] == "s1"


def test_joint_read_after_stop_is_ignored(tmp_path):
    rec = SR.Recorder(str(tmp_path / "s2"), _Cam().read, lambda t: t, encode=lambda f, q: f, log=lambda *a: None)
    rec.start({"scan_id": "s2"})
    rec.stop()
    SR.JointTap(_Bus(), rec).positions()  # 닫힌 파일에 쓰다 죽지 않는다
    assert rec.n_joints == 0


def test_bridge_scan_with_record_writes_video_and_joints(tmp_path, monkeypatch):
    """브리지 둘러보기(녹화 영상 + 가짜 버스, 팔 없이)에 record: true를 주면 영상·관절·meta가 남는다"""
    import types

    import pytest

    cv2 = pytest.importorskip("cv2")
    import numpy as np

    import arm_bridge as AB

    clip = str(tmp_path / "clip.avi")
    w = cv2.VideoWriter(clip, cv2.VideoWriter_fourcc(*"MJPG"), 30, (160, 100))
    for i in range(20):
        w.write(np.full((100, 160, 3), i * 10, np.uint8))
    w.release()
    monkeypatch.setattr(AB, "log", lambda *a: None)
    monkeypatch.setattr(AB.SC.Scanner, "_guard", lambda self, look, frame=None: None)
    br = AB.Bridge.__new__(AB.Bridge)
    br.a = types.SimpleNamespace(video=clip, fake_follow5=False, camera_only=False, record_dir=str(tmp_path / "rec"))
    br._bus, br.phase, br.plan, br.cand, br.posed = None, "searching", None, None, False
    sent = []
    br.m = types.SimpleNamespace(base="t/cell/", send=lambda n, b, qos=0: sent.append(n), frame=lambda j: None)
    br.laser = types.SimpleNamespace(set=lambda on: "always_on", state="always_on")
    br.set_phase = lambda *a, **k: None
    br.status = lambda *a, **k: None
    br.inbox = lambda: []
    read, close = br.open_camera()
    try:
        br.scan({"scan_id": "rec-1", "preset": "quick", "record": True}, read)
    finally:
        close()
    d = tmp_path / "rec" / "rec-1"
    meta = json.loads((d / "meta.json").read_text())
    assert meta["completed"] is True and meta["frames"] > 0 and meta["joint_reads"] > 0
    assert len(list((d / "frames").glob("*.jpg"))) == meta["frames"]
    assert sent.count("view") > 0
