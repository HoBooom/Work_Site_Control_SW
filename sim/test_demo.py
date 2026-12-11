"""시연용 가상 팔 검사(ADR 0015): 카메라 기하, 경로 뽑기, 실시간 지도, 픽셀 경로 → 3D, map 계약.

    uv run --project sim --with pytest --with jsonschema pytest sim -q     # 또는 npm run test:sim

브로커 없이 돈다. 인식은 정답 마스크(oracle)로 해서 학습 모델이 없어도 같은 결과가 나온다.
"""

import json
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from bridge import SimArm
from demo_scene import DemoScene
from live_map import VoxelMap
from perception import path_from_prob

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module", params=["scene_pipe", "scene_pin"])
def looked(request):
    """작업물 이음선을 가까이(140mm) 내려다본 장면"""
    ds = DemoScene(request.param)
    P, _ = ds.seam_gt()
    top = P[np.argmax(P[:, 2])] if ds.wp["arc_deg"] else P.mean(0)
    target = np.array([P[:, 0].mean(), P[:, 1].mean(), top[2] + 0.002])
    aim = ds.look_at(target, 0.14)
    assert aim.miss_mm < 3 and not aim.collision
    ds.set_pose(aim.q)
    return ds


def nearest_mm(points: np.ndarray, gt: np.ndarray) -> np.ndarray:
    """점마다 정답 꺾은선(촘촘히 편 것)까지 가장 가까운 거리, mm"""
    from demo_scene import densify

    D = densify(gt, 0.0002)
    return np.linalg.norm(points[:, None, :] - D[None], axis=-1).min(1) * 1000


def test_project_unproject_roundtrip(looked):
    P, _ = looked.seam_gt()
    uv, z = looked.project(P)
    assert (z > 0).all()
    assert np.allclose(looked.unproject(uv, z), P, atol=1e-9)


def test_homography_maps_pixels_to_plane(looked):
    """h_px_to_mm의 바탕: 픽셀 → 정해진 높이 평면의 세계 xy가 투영의 역이다"""
    zp = 0.03
    eye, _ = looked.cam_pose()
    pts = np.array([[eye[0] + dx, eye[1] + dy, zp] for dx in (-0.02, 0.0, 0.02) for dy in (-0.015, 0.015)])
    uv, _ = looked.project(pts)
    H = looked.homography_plane(zp)
    xyw = (H @ np.c_[uv, np.ones(len(uv))].T).T
    assert np.allclose(xyw[:, :2] / xyw[:, 2:], pts[:, :2], atol=1e-9)


def test_path_from_prob_follows_line_and_prior():
    """선 두 개가 보이면 그냥은 아무거나, 지도의 사전 경로를 주면 그 근처 선을 고른다"""
    prob = np.zeros((240, 320), np.float32)
    prob[78:83, 40:280] = 0.95   # 위 선 y≈80
    prob[158:163, 40:280] = 0.95  # 아래 선 y≈160
    path, conf = path_from_prob(prob, prior_uv=np.array([[30.0, 165.0], [290.0, 155.0]]))
    ys = np.array(path)[:, 1]
    assert len(path) >= 10 and conf > 0.5
    assert np.abs(ys - 160).max() < 2
    one = np.zeros_like(prob)
    one[118:123, 20:300] = 0.9
    path, _ = path_from_prob(one)
    assert np.abs(np.array(path)[:, 1] - 120).max() < 2
    assert path_from_prob(np.zeros_like(prob)) == ([], 0.0)


def test_close_look_path_lifts_to_3d_within_2mm(looked):
    """가까이 본 영상의 경로(정답 마스크) → 깊이로 올린 3D 경로가 정답 이음선에서 2mm 안. 브리지의 path_3d 그대로"""
    depth = looked.render_depth()
    prob = looked.seam_mask(depth)
    prior, _ = looked.project(looked.seam_gt()[0])
    path, conf = path_from_prob(prob, prior_uv=prior)
    assert len(path) >= 2 and conf > 0.3
    arm = SimpleNamespace(ds=looked, observe=(looked.q, depth, None))
    P, N = SimArm.path_3d(arm, path)
    assert len(P) > 10
    err = nearest_mm(P, looked.seam_gt(arc_only=False)[0])
    assert err.mean() < 1.0 and err.max() < 2.0, (err.mean(), err.max())
    assert np.allclose(np.linalg.norm(N, axis=1), 1.0)
    eye, _ = looked.cam_pose()
    assert (np.einsum("ij,ij->i", N, eye - P) > 0).all()  # 법선은 카메라 쪽


@pytest.fixture(scope="module")
def scanned():
    """작업대를 훑어 쌓은 지도(파이프, 시연과 같은 시점 7개 중 닿는 것)"""
    ds = DemoScene("scene_pipe")
    a = SimpleNamespace(area_center_mm=[240.0, 0.0], views=7, scan_mm=130.0)
    poses = SimArm.scan_poses(SimpleNamespace(a=a, ds=ds))
    assert len(poses) >= 4, "훑기 시점이 닿지 않는다"
    vm = VoxelMap(voxel_mm=2.5)
    for q in poses:
        ds.set_pose(q)
        rgb, depth = ds.render(), ds.render_depth()
        vm.integrate(ds, rgb, depth, ds.seam_mask(depth))
    return ds, vm


def test_live_map_finds_seam(scanned):
    ds, vm = scanned
    P, C, S = vm.arrays()
    assert len(P) > 2000 and len(P) == len(C) == len(S)
    seam, conf = vm.seam()
    assert len(seam) >= 5 and conf > 0.3
    err = nearest_mm(seam, ds.seam_gt(arc_only=False)[0])
    assert np.median(err) < 3.0, np.median(err)


def test_map_message_matches_contract(scanned):
    jsonschema = pytest.importorskip("jsonschema")
    _, vm = scanned
    body = vm.message(lambda P: P * 1000, "ready", 7, "oracle-gt")
    msg = {"v": 1, "ts": 1_765_000_000_000, **body}
    schema = json.loads((ROOT / "contracts" / "schemas" / "map.schema.json").read_text())
    jsonschema.validate(msg, schema)
    import base64

    pts = np.frombuffer(base64.b64decode(msg["points"]), "<i2").reshape(-1, 3)
    assert len(pts) == msg["count"]
    assert len(base64.b64decode(msg["colors"])) == 3 * msg["count"]
    assert len(base64.b64decode(msg["seam_score"])) == msg["count"]
    assert msg["seams"] and all(len(p) == 3 for p in msg["seams"][0]["points_mm"])
    assert math.isfinite(msg["voxel_mm"])


def test_tracking_map_message_matches_contract(scanned):
    """작업 중 지도(ADR 0017): 점마다 지난 초(age_s)와 카메라 자세가 계약대로 나간다"""
    jsonschema = pytest.importorskip("jsonschema")
    from live_map import quat_xyzw

    ds, vm = scanned
    eye, R = ds.cam_pose()
    cam = {"position_mm": [float(v) for v in eye * 1000], "orientation_xyzw": quat_xyzw(R), "fov_deg": 60.0}
    body = vm.message(lambda P: P * 1000, "tracking", None, "oracle-gt", camera=cam, ages=True, now=vm.last.max() + 3)
    msg = {"v": 1, "ts": 1_765_000_000_000, **body}
    schema = json.loads((ROOT / "contracts" / "schemas" / "map.schema.json").read_text())
    jsonschema.validate(msg, schema)
    import base64

    ages = np.frombuffer(base64.b64decode(msg["age_s"]), np.uint8)
    assert len(ages) == msg["count"] and ages.min() >= 3


def test_quat_roundtrip():
    from live_map import quat_xyzw

    rng = np.random.default_rng(0)
    for _ in range(20):
        Q, _ = np.linalg.qr(rng.normal(size=(3, 3)))
        Q *= np.sign(np.linalg.det(Q))
        x, y, z, w = quat_xyzw(Q)
        R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                      [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                      [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
        assert np.allclose(R, Q, atol=1e-5)


def test_forget_lets_new_look_win():
    """forget<1이면 다시 본 복셀의 색이 새 모습 쪽으로 빨리 간다(용접 비드가 지도에 드러난다)"""
    from types import SimpleNamespace

    cam = SimpleNamespace(unproject=lambda uv, d: np.column_stack([uv[:, 0] * 0.001 + 0.1, uv[:, 1] * 0.001, d * 0 + 0.05]))
    depth = np.full((8, 8), 0.2)
    gray, red = np.full((8, 8, 3), 100, np.uint8), np.zeros((8, 8, 3), np.uint8)
    red[..., 0] = 255
    avg, fresh = VoxelMap(), VoxelMap()
    for vm, f in ((avg, 1.0), (fresh, 0.6)):
        for _ in range(5):
            vm.integrate(cam, gray, depth, None, forget=f)
        vm.integrate(cam, red, depth, None, forget=f)
    assert fresh.arrays()[1][:, 0].mean() > avg.arrays()[1][:, 0].mean() + 20


def test_laser_plane_fit_recovers_scale_and_shift():
    """단안 깊이가 배율과 밀림 둘 다 틀려도 레이저 점 + 작업판 평면이면 되찾는다(실험 3, ADR 0017)"""
    import numpy as np
    from eval_map import fit_laser_plane, plane_depth
    K = [[415.7, 0, 320], [0, 415.7, 240], [0, 0, 1]]
    T = np.eye(4)
    T[:3, :3] = np.diag([1.0, -1.0, -1.0])  # 바로 아래를 본다(OpenCV 축)
    T[2, 3] = 0.2
    zp = plane_depth(K, T, (480, 640))
    assert abs(zp[240, 320] - 0.2) < 1e-9
    gt = zp.copy()
    gt[200:280, 100:540] = 0.17  # 작업판 위 30mm 높이의 작업물
    pred = (gt - 0.05) / 2.5  # 배율과 밀림이 틀린 모델 깊이
    a, b, frac = fit_laser_plane(pred, zp, 320, 240, z_laser=0.17)
    fixed = a * pred + b
    assert np.median(np.abs(fixed - gt)) < 0.0005
    assert frac > 0.5


def test_seam_vote_finds_line_without_depth():
    """여러 방향에서 본 사진의 이음선 확률만으로(깊이 없이) 3D 이음선 자리를 찾는다(SeamVote, ADR 0017)"""
    import numpy as np
    from eval_map import Cam
    from live_map import SeamVote
    K = np.array([[415.7, 0, 320], [0, 415.7, 240], [0, 0, 1]])
    line = np.stack([np.linspace(0.18, 0.26, 200), np.zeros(200), np.full(200, 0.03)], 1)  # 작업판 위 30mm의 x 방향 선

    def look_at(eye, target):
        z = target - eye
        z /= np.linalg.norm(z)
        x = np.cross(z, [0, 0, 1.0])
        x /= np.linalg.norm(x)
        T = np.eye(4)
        T[:3, :3] = np.stack([x, np.cross(z, x), z], 1)  # OpenCV 축: x 오른쪽, y 아래, z 앞
        T[:3, 3] = eye
        return T

    sv = SeamVote([[0.12, -0.08, 0.002], [0.32, 0.08, 0.1]], voxel_mm=2.5)
    for ang in np.linspace(-150, 150, 7):
        r = np.radians(ang)
        eye = np.array([0.22 + 0.06 * np.cos(r), 0.09 * np.sin(r), 0.16])
        cam = Cam(K, look_at(eye, np.array([0.22, 0.0, 0.03])))
        prob = np.zeros((480, 640), np.float32)
        uv, z = cam.project(line)
        ok = (z > 0) & (uv[:, 0] >= 0) & (uv[:, 0] < 640) & (uv[:, 1] >= 0) & (uv[:, 1] < 480)
        prob[uv[ok, 1].astype(int), uv[ok, 0].astype(int)] = 1.0
        sv.add(cam, prob)
    seam, conf = sv.seam()
    assert len(seam) >= 2 and conf > 0.3  # 1픽셀 선이라 칸 점수가 낮다(넓힌 띠의 평균)
    err = np.array([np.min(np.linalg.norm(line - p, axis=1)) for p in seam]) * 1000
    assert np.median(err) < 2.0
