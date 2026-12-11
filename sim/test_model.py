"""가상 팔 모델 검사.  uv run --project sim --with pytest pytest sim -q"""

import numpy as np
import pytest

from weldsim import JOINTS, Scene, best_aim


@pytest.fixture(scope="module")
def pin() -> Scene:
    return Scene.load("scene_pin")


def test_arm_has_five_joints_and_no_gripper(pin):
    names = [pin.model.joint(i).name for i in range(pin.model.njnt)]
    assert tuple(names) == JOINTS
    assert pin.model.nu == 5


def test_laser_is_parallel_to_roll_axis_and_25mm_off(pin):
    """손목 회전은 레이저 방향을 바꾸지 않고, 반지름 25mm 원 위에서 옮기기만 한다."""
    q = np.array([0.0, 0.2, 0.6, 0.9, 0.0])
    points, directions = [], []
    for roll in (0.0, np.pi / 2, np.pi):
        q[4] = roll
        pin.set_pose(q)
        origin, direction = pin.laser()
        points.append(origin)
        directions.append(direction)
    assert np.allclose(directions[0], directions[1], atol=1e-6)
    assert np.linalg.norm(points[0] - points[2]) == pytest.approx(0.050, abs=1e-4)


def test_aims_at_pin_seam_top(pin):
    pt = min(pin.seams["collar_left"], key=lambda p: abs(p["deg"] + 30))
    aim = best_aim(pin, pt["p"], pt["n"])
    assert aim.ok and aim.miss_mm < 0.1 and aim.incidence_deg < 10


def test_aims_along_pipe_butt_seam():
    pipe = Scene.load("scene_pipe")
    for pt in pipe.seams["butt_top"][::10]:
        aim = best_aim(pipe, pt["p"], pt["n"])
        assert aim.ok and aim.incidence_deg < 15


def test_wrist_camera_sees_the_laser_spot_on_the_camera_side_seam(pin):
    """카메라가 있는 쪽(밴드 오른쪽) 이음에서는 평소 손목 각 그대로 카메라가 레이저 점을 본다."""
    from weldsim import WORK_ROLL
    pt = min(pin.seams["collar_right"], key=lambda p: abs(p["deg"] + 30))
    aim = best_aim(pin, pt["p"], pt["n"])
    assert aim.ok and aim.spot_visible
    assert abs(aim.q[4] - WORK_ROLL) < np.radians(30)


def test_camera_sits_beside_the_laser_at_the_same_height(pin):
    """평소 손목 각에서 카메라는 레이저 옆(앞에서 볼 때 왼쪽), 같은 높이에 있고 화면 위쪽이 세계 위쪽이다."""
    from weldsim import WORK_ROLL
    pin.set_pose([0.0, 0.0, 0.0, 0.0, WORK_ROLL])  # 팔을 앞(+x)으로 뻗은 자세
    origin, direction = pin.laser()
    eye = pin.data.cam_xpos[pin.model.camera("wrist_cam").id]
    assert direction @ np.array([1.0, 0, 0]) > 0.99
    assert abs(eye[2] - origin[2]) < 0.005      # 같은 높이
    assert 0.02 < origin[1] - eye[1] < 0.05     # 앞에서 보면 카메라가 왼쪽(세계 -y)
    up = pin.data.cam_xmat[pin.model.camera("wrist_cam").id].reshape(3, 3)[:, 1]
    assert up @ np.array([0, 0, 1.0]) > 0.99
