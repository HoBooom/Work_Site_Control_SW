"""화각 칸 다시 보기(ADR 0028): 지도와 같은 장면이면 바뀜이 없고, 물체를 치우면 없어짐, 놓으면 새로 생김. 본문은 계약대로."""
from __future__ import annotations

import base64
import io
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "reality"))

import live_world as LW  # noqa: E402
from world import BasePlace  # noqa: E402

PLACE = BasePlace(np.eye(3), np.array([1000.0, 2000.0, 300.0]))
DOWN = np.array([[1.0, 0, 0], [0, -1.0, 0], [0, 0, -1.0]])  # 카메라 축(OpenCV) → 밑동: 바로 아래를 본다


def box(oid: str, x: float, y: float, size: float, h: float, shape: bool = True) -> dict:
    """밑동 좌표 (x, y)를 가운데로 한 네모난 물체(world 메시지 꼴, 사이트 좌표)"""
    x0, y0 = x - size / 2, y - size / 2
    o = {"id": oid, "kind": "object", "height_mm": h,
         "footprint_mm": [list(PLACE.to_site(np.array([a, b, 0.0]))[0][:2]) for a, b in
                          ((x0, y0), (x0 + size, y0), (x0 + size, y0 + size), (x0, y0 + size))]}
    if shape:
        n = int(size / 4)
        q = np.full((n, n), int(h / 0.5), np.uint8)
        o["shape"] = {"origin_mm": list(PLACE.to_site(np.array([x0, y0, 0.0]))[0]), "u_mm": [4, 0, 0], "v_mm": [0, 4, 0],
                      "cols": n, "rows": n, "step_mm": 0.5, "heights": base64.b64encode(q.tobytes()).decode()}
    return o


def world(objs) -> dict:
    return {"map_id": "scan-test", "objects": objs}


def render(objs, cam, T) -> tuple[np.ndarray, np.ndarray]:
    """정답 장면의 깊이(모델 단위 = mm × 0.5)와 높이로 칠한 영상"""
    g = LW.world_grid(world(objs), PLACE)
    w, h = cam.size
    uu, vv = np.meshgrid(np.arange(w) + 0.5, np.arange(h) + 0.5)
    D = cam.rays(np.c_[uu.ravel(), vv.ravel()]) @ T[:3, :3].T
    z = LW.march(g, T[:3, 3], D)
    P = T[:3, 3] + z[:, None] * D
    hh = np.clip(P[:, 2] * 4, 0, 255)
    rgb = np.stack([hh, 120 + 0 * hh, 255 - hh], -1).reshape(h, w, 3).astype(np.uint8)
    return (z * 0.5).reshape(h, w), rgb


CAM = LW.Pinhole(480, 300, 50.0)  # 실물(960×600, 세로 50°)의 절반: 320mm에서 깊이 점 4mm 간격


def pose(x=300.0, y=0.0, z=320.0) -> np.ndarray:
    T = np.eye(4)
    T[:3, :3], T[:3, 3] = DOWN, [x, y, z]
    return T


def run(lw, objs, n=4, T=None):
    T = pose() if T is None else T
    d, rgb = render(objs, CAM, T)
    out = None
    for k in range(n):
        out = lw.step(rgb, d, CAM, T, 1_000_000 + k * 400)
    return out


def test_world_grid_from_shape_and_footprint():
    g = LW.world_grid(world([box("a", 300, 0, 40, 40), box("b", 200, 100, 40, 25, shape=False)]), PLACE)
    assert g.height_at(np.array([300.0]), np.array([0.0]))[0] == pytest.approx(40, abs=0.6)
    assert g.height_at(np.array([200.0]), np.array([100.0]))[0] == pytest.approx(25)
    assert g.height_at(np.array([100.0]), np.array([-200.0]))[0] == 0
    assert g.ids == ["a", "b"]


def test_march_hits_box_top_and_table():
    g = LW.world_grid(world([box("a", 300, 0, 40, 40)]), PLACE)
    o = np.array([300.0, 0.0, 320.0])
    z = LW.march(g, o, np.array([[0, 0, -1.0], [0.5, 0, -1.0]]))
    assert z[0] == pytest.approx(280, abs=2.5)   # 물체 윗면(40mm)
    assert z[1] == pytest.approx(320, abs=1)     # 작업대


def test_same_scene_has_no_changes_and_fits_scale():
    objs = [box("a", 300, 0, 40, 40)]
    lw = LW.LiveWorld(PLACE)
    lw.set_world(world(objs))
    out = run(lw, objs, n=5)
    assert out["status"] == "ok"
    assert out["changes"] == []
    assert out["stats"]["align_scale"] == pytest.approx(2.0, rel=0.02)
    assert out["stats"]["align_err_mm"] < 3
    v = out["view"]
    hp = np.array(Image.open(io.BytesIO(base64.b64decode(v["height_png"]))))
    assert hp.shape == (v["height"], v["width"]) and (hp > 0).mean() > 0.5
    assert (hp.max() - 1) * v["h_step_mm"] == pytest.approx(40, abs=2)


def test_removed_object_is_found_after_three_frames():
    objs = [box("a", 300, 0, 40, 40), box("b", 330, 50, 24, 30)]
    lw = LW.LiveWorld(PLACE)
    lw.set_world(world(objs))
    out = run(lw, [objs[1]], n=2)
    assert out["changes"] == []          # 두 장으로는 아직
    out = run(lw, [objs[1]], n=1)
    ch = out["changes"]
    assert len(ch) == 1 and ch[0]["kind"] == "removed" and ch[0]["object_id"] == "a"
    assert ch[0]["height_mm"] == pytest.approx(40, abs=1)
    assert 900 < ch[0]["area_mm2"] < 2400
    cx = np.mean([p[0] for p in ch[0]["polygon_mm"]]) - 1000
    assert cx == pytest.approx(300, abs=6)
    assert ch[0]["in_view"]


def test_added_object_and_id_stays_while_camera_leaves():
    objs = [box("a", 300, 0, 40, 40)]
    lw = LW.LiveWorld(PLACE)
    lw.set_world(world(objs))
    new = objs + [box("n", 250, -40, 32, 30)]
    out = run(lw, new, n=4)
    added = [c for c in out["changes"] if c["kind"] == "added"]
    assert len(added) == 1 and added[0]["height_mm"] == pytest.approx(30, abs=3)
    cid = added[0]["id"]
    # 카메라가 멀리 가도(그 칸을 못 봄) 바뀜은 남고, 화각 밖이라 in_view가 거짓
    out = run(lw, new, n=1, T=pose(x=0.0, y=400.0))
    left = [c for c in out["changes"] if c["id"] == cid]
    assert left and not left[0]["in_view"]
    # 돌아와 다시 지도대로 보이면(물체를 치움) 되돌린다
    out = run(lw, objs, n=3)
    assert out["changes"] == []


def test_bad_depth_reports_no_depth():
    objs = [box("a", 300, 0, 40, 40)]
    lw = LW.LiveWorld(PLACE)
    lw.set_world(world(objs))
    d, rgb = render(objs, CAM, pose())
    rng = np.random.default_rng(0)
    out = lw.step(rgb, rng.uniform(1, 100, d.shape), CAM, pose(), 1)
    assert out["status"] == "no_depth" and "view" in out and out["changes"] == []


def test_body_matches_contract():
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads((ROOT / "contracts/schemas/world-live.schema.json").read_text())
    objs = [box("a", 300, 0, 40, 40)]
    lw = LW.LiveWorld(PLACE)
    jsonschema.validate(lw.base_body(1, "no_world", "x"), schema)
    lw.set_world(world(objs))
    jsonschema.validate(run(lw, [], n=3), schema)
    jsonschema.validate(json.loads(json.dumps(run(lw, objs + [box("n", 250, -40, 32, 30)], n=4))), schema)


def test_pose_score_same_vs_other_image():
    rng = np.random.default_rng(1)
    a = (rng.uniform(0, 255, (60, 96, 3))).astype(np.uint8)
    a = np.array(Image.fromarray(a).resize((960, 600), Image.BILINEAR))
    s, sh = LW.pose_score(a, a)
    assert s > 0.99 and sh == 0
    b = np.roll(a, 120, axis=1)
    s2, sh2 = LW.pose_score(b, a)
    assert s2 < 0.5 and sh2 > 10


def test_partly_lower_object_is_not_called_removed():
    """깊이 모델이 가는 핀을 납작하게 내듯 물체 일부만 낮게 보이면 '없어짐'으로 내지 않는다(물체 단위 판단)"""
    full = box("a", 300, 0, 48, 40)
    lw = LW.LiveWorld(PLACE)
    lw.set_world(world([full]))
    part = box("a", 300, 8, 48, 40)            # 실제로는 8mm 옆으로 어긋나 한쪽 띠만 비었다
    part["shape"] = None
    part["footprint_mm"] = [list(PLACE.to_site(np.array([a, b, 0.0]))[0][:2]) for a, b in
                            ((276, -12), (324, -12), (324, 24), (276, 24))]
    out = run(lw, [part], n=4)
    assert all(c["kind"] != "removed" for c in out["changes"])
    out = run(lw, [], n=4)                     # 통째로 치우면 낸다
    assert [c["kind"] for c in out["changes"]] == ["removed"]


def test_target_status_present_lost_unknown():
    """지도의 용접 대상이 제자리에 있나(world/target, ADR 0031): 화각 안에 지도대로면 present, 그 자리가 비면 lost"""
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads((ROOT / "contracts/schemas/world-target.schema.json").read_text())
    tgt = dict(box("a", 300, 0, 40, 40), kind="target", label="연결핀")
    objs = [tgt, box("b", 330, 50, 24, 30)]
    lw = LW.LiveWorld(PLACE)
    lw.set_world(world(objs))
    assert LW.target_status(None, lw.base_body(1, "no_world", "x"))["status"] == "no_target"
    out = run(lw, objs, n=3)
    assert LW.target_status(tgt, out)["status"] == "present"
    far = run(lw, objs, n=1, T=pose(x=300.0, y=260.0))          # 카메라가 다른 곳을 본다: 대상이 화각 밖
    assert LW.target_status(tgt, far)["status"] == "unknown"
    assert LW.target_status(tgt, lw.base_body(1, "no_pose", "자세 모름"))["status"] == "unknown"
    d, rgb = render([objs[1]], CAM, pose())                      # 대상을 치웠다
    st = []
    for k in range(3):
        out = lw.step(rgb, d, CAM, pose(), 2_000_000 + k * 400)
        st.append(LW.target_status(tgt, out))
    assert [s["status"] for s in st] == ["present", "present", "lost"], "세 장 연달아 봐야 확정한다"
    assert st[-1]["object_id"] == "a" and st[-1]["label"] == "연결핀"
    assert st[-1]["lost_ts"] == 2_000_000, "처음 빈 것으로 보인 장의 시각(확정한 장이 아니라)"
    body = dict(v=1, ts=out["ts"], map_id=out["map_id"], since_ts=out["ts"], **st[-1])
    jsonschema.validate(body, schema)
    gone = run(lw, [objs[1]], n=1, T=pose(x=300.0, y=260.0))     # 카메라가 떠나도 사라짐은 남는다
    assert LW.target_status(tgt, gone)["status"] == "lost"
    # 실물 지도의 윤곽 점은 [x, y, z]다(2026-12-10: 이 꼴에서 깨져 실시간 인식이 world/live를 못 냈다). 몸통이 꺼진 몫도 함께 낸다
    tgt3 = dict(tgt, footprint_mm=[[p[0], p[1], 0.0] for p in tgt["footprint_mm"]])
    assert LW.target_status(tgt3, out, lw)["status"] == "lost"
    assert LW.target_status(tgt3, dict(out, changes=[]), lw)["gone_pct"] > 50, "물체 단위 없어짐이 없어도 몸통이 꺼진 몫을 따로 센다"


def test_frame_zone_masks_bars_and_everything_beyond_the_front_plate():
    """프레임 각재 둘레와 앞판 너머는 바뀜을 판단하지 않는다(ADR 0037)"""
    import live_world as LW_

    class Place:
        def to_base(self, p):
            return np.atleast_2d(np.asarray(p, float))

    world = {"base_mm": [0, 0, 0], "frame": {"profile_mm": 20, "bars": [
        {"id": "top", "kind": "top", "a_mm": [320, -250, 290], "b_mm": [320, 250, 290]},
        {"id": "leg-A", "kind": "leg", "a_mm": [310, -240, 10], "b_mm": [60, -240, 10]}]}}
    xs, ys = np.arange(0, 500, 10.0), np.arange(-400, 400, 10.0)
    z = LW_.frame_zone(world, Place(), xs, ys, 60.0)
    at = lambda x, y: bool(z[int(np.argmin(abs(ys - y))), int(np.argmin(abs(xs - x)))])  # noqa: E731
    assert at(320, 0) and at(280, 0)          # 위 가로대 둘레
    assert at(450, 100) and at(480, -300)     # 앞판 너머
    assert at(150, -240)                      # 다리 둘레
    assert not at(150, 0) and not at(200, 150)  # 팔 앞 책상은 그대로 판단한다
    assert LW_.frame_zone({"objects": []}, Place(), xs, ys, 60.0) is None
