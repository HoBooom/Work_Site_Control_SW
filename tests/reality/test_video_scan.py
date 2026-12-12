"""둘러보기 녹화 → 다시 돌리기 형식(reality/video_scan.py), 끝단 가림판·끝 픽셀(recon.tool_keep·tip_residual), 위 줄 짝짓기(ADR 0035)"""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "reality"))
import recon as RC  # noqa: E402
import video_scan as VS  # noqa: E402


def test_top_ring_pairs_with_far_and_itself():
    assert RC.ring_gap("top", "top") == 0
    assert RC.ring_gap("far", "top") == 1
    assert RC.ring_gap("near", "top") == 2
    fr = [{"ring": r, "joints_deg": {"shoulder_pan": p}} for r, p in (("far", 0.0), ("top", 3.0), ("top", 9.0), ("near", 2.0))]
    pairs = RC.pair_list(fr)
    assert (0, 1) in pairs and (1, 2) in pairs and (1, 3) not in pairs


def test_tool_keep_drops_pixels_on_the_rod():
    m = np.zeros((600, 960), bool)
    m[350:450, 560:960] = True
    px = np.array([[600.0, 400.0], [100.0, 100.0], [959.6, 449.4]])
    assert RC.tool_keep(px, m).tolist() == [False, True, False]
    assert RC.tool_keep(px, None).all()


def test_tip_residual_zero_where_the_rig_projects_the_tip():
    rig = RC.Rig(roll_deg=180.0)
    P = RC.tip_in_chain_camera([25.0, 0.0, -207.05])
    assert P[2] > 50  # 막대 끝은 카메라 앞에 있다
    Rd = rig.roll() @ RC.rodrigues(rig.p[2:5])
    px = rig.project((Rd.T @ (P - rig.p[5:8]))[None])[0]
    assert np.allclose(RC.tip_residual(rig, rig.p, {"px": px, "P": P}), 0.0, atol=1e-6)
    p2 = rig.p.copy()
    p2[3] += 2.0  # 장착이 2° 돌면 끝 픽셀이 옮겨 간다
    assert np.linalg.norm(RC.tip_residual(rig, p2, {"px": px, "P": P})) > 10


def _fake_recording(tmp: Path) -> Path:
    rec = tmp / "scan-x-rec"
    (rec / "frames").mkdir(parents=True)
    l, e = VS.S.STANCE
    rows, frames = [], []
    t = 0.0
    seg = [((-12.0, -111.0, 21.0, 110.0), 5)]  # 쉬는 자세
    seg += [((p, l, e, VS.S.WRIST["near"]), 1) for p in np.arange(-90, 91, 1.5)]  # 가까운 줄을 지나며
    seg += [((-12.0, -111.0, 21.0, 110.0), 5)]
    k = 0
    for q, n in seg:
        for _ in range(n):
            rows.append({"t_ms": t, "dt_read_ms": 5, "ticks": [0] * 5, "deg": [*q, 2873.0]})
            frames.append({"i": k, "cam_seq": k, "t_ms": t + 3})
            (rec / "frames" / ("%06d.jpg" % k)).write_bytes(b"\xff\xd8fake")
            k += 1
            t += 100.0
    (rec / "joints.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    (rec / "frames.jsonl").write_text("\n".join(json.dumps(f) for f in frames) + "\n")
    (rec / "meta.json").write_text(json.dumps({"scan_id": "scan-x-rec"}))
    return rec


def test_convert_picks_ring_views_every_few_degrees(tmp_path):
    out = VS.convert(_fake_recording(tmp_path), tmp_path / "scans", every_deg=3.0)
    views = [json.loads(x) for x in (out / "views.jsonl").read_text().splitlines()]
    rings = [v["ring"] for v in views]
    assert rings[0] == "home" and rings[-1] == "home" and set(rings[1:-1]) == {"near"}
    pans = [v["joints_deg"]["shoulder_pan"] for v in views if v["ring"] == "near"]
    assert 59 <= len(pans) <= 61 and min(np.diff(pans)) >= 3.0 - 1e-6
    v = views[5]
    assert v["joint_rate_deg_s"]["shoulder_pan"] == pytest.approx(15.0, abs=0.5)  # 100ms마다 1.5°
    assert abs(v["joints_deg"]["wrist_roll"]) < 10  # 2873°(이음매 너머 읽기)는 모델 각으로
    assert views[-1]["last"] and (out / "000.jpg").exists()
