"""둘러보기 지도(ADR 0019): 가상 팔이 실물과 같은 계획으로 둘러본 시점들(렌더러 깊이·진짜 자세)을 쌓으면
팔 둘레 물체가 덩어리로, 작업대가 z=0으로 나와야 한다. 계약 map(world)에도 맞아야 한다"""
import base64
import io
import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "reality"))
sys.path.insert(0, str(ROOT / "tools" / "arm-bridge"))
sys.path.insert(0, str(ROOT / "sim"))

mujoco = pytest.importorskip("mujoco")
import arm_scan as S  # noqa: E402
from PIL import Image  # noqa: E402
from world import BasePlace, WorldBuilder, encode_depth_mm, frozen_frame  # noqa: E402

from perceive import quat_xyzw  # noqa: E402

CLUTTER = [  # sim/bridge.py CLUTTER와 같다
    ("cyl", (0.02, 0.035, 0), (0.13, 0.22, 0.035)),
    ("box", (0.03, 0.04, 0.025), (0.10, -0.24, 0.025)),
    ("box", (0.02, 0.02, 0.06), (0.32, 0.24, 0.06)),
]


def sim_views(preset="around"):
    from demo_scene import DemoScene
    ds = DemoScene("scene_pin")
    kinds = {"cyl": mujoco.mjtGeom.mjGEOM_CYLINDER, "box": mujoco.mjtGeom.mjGEOM_BOX}
    ds.clutter = [(kinds[k], s, p, (0.5, 0.5, 0.5, 1)) for k, s, p in CLUTTER]
    place = BasePlace.load("weld-lab", "arm-1")
    q0 = [0.0, -42.5, 40.2, 92.0, 0.0]
    steps = S.plan(q0, preset)
    total = sum(1 for s in steps if s[2])
    out, seq = [], 0
    for k, (ring, q, view) in enumerate(steps):
        if not view:
            continue
        ds.set_pose(np.radians(q))
        rgb, depth = ds.render(), ds.render_depth()
        eye, R = ds.cam_pose()
        b = io.BytesIO()
        Image.fromarray(rgb).save(b, "JPEG", quality=90)
        out.append({"scan_id": "scan-t", "seq": seq, "total": total, "last": k == len(steps) - 1, "ring": ring,
                    "joints_deg": S.joints_dict(q), "frame_size": [rgb.shape[1], rgb.shape[0]],
                    "jpeg": base64.b64encode(b.getvalue()).decode(), "depth_png": encode_depth_mm(depth * 1000.0),
                    "camera": {"position_mm": place.to_site(eye * 1000.0)[0].tolist(), "orientation_xyzw": quat_xyzw(place.R @ R), "fov_deg": 60.0}})
        seq += 1
    return out, place


def test_sim_lookaround_finds_objects_around_the_arm():
    views, place = sim_views()
    wb = WorldBuilder(place, depth_source="sim-render")
    for v in views:
        wb.add(v)
    assert wb.done
    body = wb.message("ready")
    s = wb.last_summary
    assert abs(s["plate_dz_mm"]) < 3
    objs = body.get("objects") or []
    cents = [np.mean(place.to_base(np.array(o["footprint_mm"]))[:, :2], axis=0) for o in objs]  # 밑동 좌표로 되돌려 비교
    for _k, size, pos in CLUTTER:  # 둘레 물체마다 가까운 덩어리가 있고 높이가 맞다
        want = np.array(pos[:2]) * 1000.0
        d = [np.linalg.norm(c - want) for c in cents]
        i = int(np.argmin(d))
        assert d[i] < 25, (pos, d[i])
        assert abs(objs[i]["height_mm"] - size[2 if _k == "box" else 1] * 2000.0) < 12, (pos, objs[i]["height_mm"])
    assert body["view_poses"] and len(body["view_poses"]) == len(views)
    drift = wb.home_drift()
    assert drift[0] < 0.01 and drift[1] < 0.1  # 같은 자세(진짜 자세라 0)


def test_world_message_matches_contract():
    jsonschema = pytest.importorskip("jsonschema")
    views, place = sim_views("quick")
    wb = WorldBuilder(place, depth_source="sim-render")
    for v in views:
        wb.add(v)
    schema = json.loads((ROOT / "contracts" / "schemas" / "map.schema.json").read_text())
    jsonschema.validate(dict(v=1, ts=1, **wb.message("ready")), schema)
    view_schema = json.loads((ROOT / "contracts" / "schemas" / "arm-view.schema.json").read_text())
    jsonschema.validate(dict(v=1, ts=1, **views[0]), view_schema)


def test_joint_pose_equals_given_pose_in_sim():
    """관절로 계산한 자세(실물 길)와 가상 팔의 진짜 자세(Mock 길)가 같다: 둘째 길이 첫째 길을 그대로 검사한다"""
    views, place = sim_views("quick")
    wb = WorldBuilder(place)
    for v in views:
        T_given = wb.pose(v)
        T_joint = wb.pose({k: x for k, x in v.items() if k != "camera"})
        assert np.allclose(T_given, T_joint, atol=1e-6), v["seq"]


def test_model_depth_path_with_wrong_scale_and_noise():
    """실물 길(관절 자세 + 깊이 모델): 시점마다 배율이 틀리고(×2~6, MapAnything이 가까운 거리를 멀게 낸다) 매끈하게 ±4% 일그러지고 2% 흔들리는 깊이를
    작업대 배율로 고치고, 시점 수·빛줄기로 깎아도 작업물과 둘레 물체가 제자리에 남는다"""
    from world import decode_depth_mm
    from depth import K_from_fov
    views, place = sim_views()
    rng = np.random.default_rng(0)
    truth = [decode_depth_mm(v.pop("depth_png")) / 1000.0 for v in views]
    for v in views:
        v.pop("camera")

    class Noisy:
        k = 0

        def __call__(self, rgb):
            t = truth[self.k]
            h, w = t.shape
            yy, xx = np.mgrid[0:h, 0:w] / max(h, w)
            ph = rng.uniform(0, 2 * np.pi, 2)
            smooth = 1 + 0.04 * np.sin(2 * np.pi * xx + ph[0]) * np.cos(2 * np.pi * yy + ph[1])  # 깊이 모델다운 매끈한 일그러짐
            d = t * rng.uniform(2.0, 6.0) * smooth * (1 + rng.normal(0, 0.02, t.shape))
            self.k += 1
            return d.astype(np.float32), K_from_fov(w, h, 60.0)

    wb = WorldBuilder(place, depth=Noisy(), voxel_mm=6.0)
    for v in views:
        wb.add(v)
    body = wb.message("ready")
    assert {v["how"] for v in wb.views} <= {"plane", "floor", "median", "laser"}
    objs = body.get("objects") or []
    cents = [np.mean(place.to_base(np.array(o["footprint_mm"]))[:, :2], axis=0) for o in objs]
    for _k, size, pos in CLUTTER:
        d = [np.linalg.norm(c - np.array(pos[:2]) * 1000.0) for c in cents]
        i = int(np.argmin(d))
        assert d[i] < 35, (pos, d[i], cents[i].round(), objs[i]["height_mm"], len(objs))
        assert abs(objs[i]["height_mm"] - size[2 if _k == "box" else 1] * 2000.0) < 20, (pos, objs[i]["height_mm"])
    assert len(objs) <= 8  # 흔들린 깊이가 만든 가짜 덩어리를 깎았다


def test_frozen_frame_is_flagged_only_when_the_arm_moved():
    """카메라가 멈춰 옛 영상을 되풀이 보내는 것을 알아챈다: 팔은 움직였는데 영상이 바이트까지 같을 때만"""
    q0 = {"shoulder_pan": 0.0, "wrist_flex": 90.0}
    q1 = {"shoulder_pan": 10.0, "wrist_flex": 90.0}
    a = {"scan_id": "s", "jpeg": "AAAA", "joints_deg": q0}
    assert frozen_frame(a, {"scan_id": "s", "jpeg": "AAAA", "joints_deg": q1})
    assert not frozen_frame(a, {"scan_id": "s", "jpeg": "BBBB", "joints_deg": q1})      # 영상이 다르다
    assert not frozen_frame(a, {"scan_id": "s", "jpeg": "AAAA", "joints_deg": q0})      # 팔이 안 움직였다(가짜 영상·멈춘 시연)
    assert not frozen_frame(a, {"scan_id": "t", "jpeg": "AAAA", "joints_deg": q1})      # 다른 둘러보기
    assert not frozen_frame(None, {"scan_id": "s", "jpeg": "AAAA", "joints_deg": q1})
