"""실물 인식(reality/, ADR 0018) 검사. 모델·브로커 없이 돈다: npm run test:reality"""

import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "reality"))

from depth import Flat, K_from_fov  # noqa: E402
from perceive import (SitePlace, find_laser, fit_plane, ground_frame, laser_depth, objects_from_points,  # noqa: E402
                      overlay_mask, overlay_path, pick_target, strip_mask)
from pipeline import Config, LiveScene  # noqa: E402

FRAME = ROOT / "tests" / "reality" / "data" / "arm-frame.jpg"  # MIC 팔 카메라에서 받은 실물 영상(브리지가 그린 글자·선 포함)


def _spot(img, u, v, core=3, halo=9, color=(255, 30, 30)):
    vv, uu = np.mgrid[0:img.shape[0], 0:img.shape[1]]
    r = np.hypot(uu - u, vv - v)
    img[r < halo] = color
    img[r < core] = (255, 250, 250)


def test_laser_has_white_core_red_paint_does_not():
    img = np.full((200, 300, 3), 120, np.uint8)
    _spot(img, 220, 60)
    img[120:160, 30:90] = (230, 20, 20)  # 빨간 칠: 하얀 심이 없다
    u, v = find_laser(img)
    assert abs(u - 220) < 1.5 and abs(v - 60) < 1.5


def test_laser_found_in_real_frame():
    rgb = np.array(Image.open(FRAME).convert("RGB"))
    u, v = find_laser(rgb)
    assert abs(u - 618) < 6 and abs(v - 364) < 6  # 영상에서 눈으로 본 자리(브리지가 노란 원을 그린 곳)


def test_laser_triangulation():
    K = np.array([[500.0, 0, 480], [0, 500, 300], [0, 0, 1]])
    assert laser_depth((480 + 140, 300), K, 28.0) == pytest.approx(100.0)
    assert laser_depth((485, 302), K, 28.0) is None  # 가운데에 너무 가까우면 믿지 않는다


def test_overlay_path_reads_bridge_yellow_line_and_skips_laser_ring():
    rgb = np.array(Image.open(FRAME).convert("RGB"))
    p = overlay_path(rgb, find_laser(rgb))
    assert p is not None and len(p) >= 2
    assert p[:, 0].min() < 100 and p[:, 0].max() > 150 and np.all(p[:, 1] > 350)  # 왼쪽 노란 선(72,373)→(178,408)
    m = overlay_mask(rgb)
    assert m[:40].all() and m[int(p[0, 1]), int(p[0, 0])]


def _plane_points(n_pts=4000, pitch_deg=70.0, h=100.0, seed=0):
    rng = np.random.default_rng(seed)
    a = math.radians(pitch_deg)
    down = np.array([0.0, math.cos(a), math.sin(a)])  # 카메라 좌표(x 오른쪽, y 아래, z 앞)에서 아래 방향
    K = K_from_fov(960, 600, 63)
    u, v = rng.uniform(0, 960, n_pts), rng.uniform(0, 600, n_pts)
    rays = np.stack([(u - K[0, 2]) / K[0, 0], (v - K[1, 2]) / K[1, 1], np.ones(n_pts)], 1)
    t = h / (rays @ down)
    return rays * t[:, None], down


def test_plane_and_ground_frame_keep_left_right():
    P, down = _plane_points()
    n, d, inl = fit_plane(P, tol=1.0)
    assert inl.mean() > 0.99 and d == pytest.approx(100.0, abs=0.5)
    g = ground_frame(n, d)
    assert np.linalg.det(g.R) == pytest.approx(1.0)
    assert g.camera_position()[2] == pytest.approx(100.0, abs=0.5)
    right = g.from_cam(np.array([30.0, 0, 0]) + 100.0 / down[2] * np.array([0, 0, 1.0]))[0]
    assert right[1] < 0  # 영상 오른쪽 = 작업판 좌표 -y(오른손 좌표: x 앞, y 왼쪽, z 위)


def test_looking_almost_straight_down_uses_image_top_as_forward():
    """광축이 거의 수직이면 영상 위쪽이 앞이다(뒤따라 보는 화면의 좌우가 원본 영상과 같게). 실물 손목 카메라가 그렇다"""
    P, down = _plane_points(pitch_deg=84.0)
    n, d, _ = fit_plane(P, tol=1.0)
    g = ground_frame(n, d)
    top = g.from_cam(np.array([0.0, -40.0, 0]) + 100.0 / down[2] * np.array([0, 0, 1.0]))[0]
    assert top[0] > 0


def test_objects_get_footprint_and_height_and_target_is_near_path():
    rng = np.random.default_rng(1)
    plate = np.c_[rng.uniform(-100, 100, (6000, 2)), rng.normal(0, 0.3, 6000)]
    box = np.c_[rng.uniform(20, 50, (1500, 1)), rng.uniform(-10, 10, (1500, 1)), rng.uniform(0, 30, (1500, 1))]
    box[::3, 2] = 30.0  # 윗면
    can = np.c_[rng.uniform(-60, -45, (600, 2)), rng.uniform(0, 12, 600)]
    blobs = objects_from_points(np.vstack([plate, box, can]), cell_mm=3, min_h=4)
    assert len(blobs) == 2
    b = blobs[0]
    assert b.height == pytest.approx(30.0, abs=1.5)
    assert b.footprint[:, 0].min() == pytest.approx(20, abs=4) and b.footprint[:, 0].max() == pytest.approx(50, abs=4)
    path = np.array([[35.0, -15, 0], [35.0, 15, 0]])
    assert pick_target(blobs, path, None) == 0
    assert pick_target(blobs, None, np.array([-52.0, -52, 0])) == 1
    m = strip_mask(np.array([[35.0, 0, 0], [35.0, 0, 0], [90.0, 0, 0]]), path, 12.0)
    assert m.tolist() == [True, True, False]


def _scene_with_box(cfg=None):
    """Mock 깊이(Flat)에 상자 하나를 올리고, 레이저 점을 삼각측량이 맞는 픽셀에 그린 영상"""
    flat = Flat(fov_v_deg=63.0, pitch_deg=80.0, height_mm=90.0)
    rgb = np.full((600, 960, 3), 170, np.uint8)
    d, K = flat(rgb)
    true_scale = 1 / 3.0  # Flat은 일부러 3배로 낸다
    # 레이저: 광축과 나란히 28mm 옆 → r = f·b/z. 영상 아래쪽에 둔다
    v0 = int(K[1, 2] + 0)
    for v in range(int(K[1, 2]) + 20, 600):
        z = d[v, 480] * 1000 * true_scale
        if abs(K[1, 1] * 28.0 / z - (v - K[1, 2])) < 0.6:
            v0 = v
            break
    _spot(rgb, 480, v0)
    # 상자: 영상 위쪽 가운데 영역의 깊이를 줄여 솟게(카메라 높이 90mm에서 25mm 높이)
    sub = (slice(150, 230), slice(380, 560))
    d[sub] *= (90.0 - 25.0) / 90.0
    rgb[sub] = (90, 120, 150)  # 브리지 표시 색(파랑·노랑·초록·자홍)은 피한다
    return LiveScene(SitePlace(np.array([-900.0, 1200.0, 320.0])), cfg), rgb, d, K


def test_live_scene_end_to_end_with_mock_depth():
    sc, rgb, d, K = _scene_with_box()
    r = sc.step(rgb, d, K, path_px=np.array([[400.0, 260], [540, 260]]), now=1000.0, model_version="flat-1")
    i, b = r.info, r.body
    assert i["scale_source"] == "laser" and i["scale_how"] == "laser-plane"
    assert i["camera_height_mm"] == pytest.approx(90.0, rel=0.05)  # 레이저 배율이 Flat의 3배를 고쳤다
    assert i["objects"] == 1 and i["target"] == 0
    assert b["phase"] == "live" and b["objects"][0]["kind"] == "target"
    assert b["objects"][0]["height_mm"] == pytest.approx(25.0, rel=0.2)
    assert b["laser_spot_mm"][2] == pytest.approx(320.0, abs=1.0)  # 작업판(셀 높이) 위
    assert b["seams"][0]["points_mm"][0][2] == pytest.approx(320.0, abs=3.0)


def test_live_message_matches_contract():
    jsonschema = pytest.importorskip("jsonschema")
    schemas = {p.name: json.loads(p.read_text()) for p in (ROOT / "contracts" / "schemas").glob("*.json")}
    sc, rgb, d, K = _scene_with_box()
    r = sc.step(rgb, d, K, now=1000.0)
    payload = dict(v=1, ts=1, **r.body)
    jsonschema.validate(payload, schemas["map.schema.json"])


def test_real_frame_with_mock_depth_reads_path_and_laser():
    """실물 영상(아래 가운데 원기둥은 옆에 세워 둔 물체)에서 노란 선 경로와 레이저 배율을 읽는다.
    Flat 깊이엔 솟은 데가 없으니 물체는 0. 실물 깊이로 원기둥을 잡는지는 Spark에서 본다(reality/docs/README.md 숫자)"""
    rgb = np.array(Image.open(FRAME).convert("RGB"))
    d, K = Flat()(rgb)
    r = LiveScene(SitePlace(np.zeros(3)), Config()).step(rgb, d, K, now=0.0)
    assert r.info["objects"] == 0 and r.info["path_from"] == "overlay" and r.info["scale_source"] == "laser"


def test_tall_blob_is_kept_unless_tool_filter_is_on():
    """카메라 가까이까지 솟은 덩어리도 기본은 물체다(도구 거르기 ego_rel은 켰을 때만)"""
    sc, rgb, d, K = _scene_with_box()
    base = sc.step(rgb, d, K, now=1000.0).info["objects"]
    assert base >= 1
    sc2, rgb, d, K = _scene_with_box(Config(ego_rel=0.0))  # 켜면(아무리 낮아도 도구) 다 빠진다
    r = sc2.step(rgb, d, K, now=1000.0)
    assert r.info["objects"] == 0 and r.info["ego"] == base
