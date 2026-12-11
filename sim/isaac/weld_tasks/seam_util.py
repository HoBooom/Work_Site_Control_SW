"""학생 학습 공통: 레이저 점 표시, 계획 자세 보간, 이음선 기준 오차와 눈(PerceptNet)의 정답."""

from __future__ import annotations

import torch

from . import mdp
from .workpiece import SIDE

N_PTS = 51  # 역기구학 계획: 이음선 50mm를 1mm 간격으로


def spot_cfg():
    """레이저 점 표시: 지름 3.2mm 빨간 공. 충돌·중력 없음. 절반은 윗면 아래에 묻혀 원판처럼 보인다(어림값)."""
    import isaaclab.sim as sim_utils
    from isaaclab.assets import RigidObjectCfg

    return RigidObjectCfg(
        prim_path="{ENV_REGEX_NS}/Spot",
        spawn=sim_utils.SphereCfg(
            radius=0.0016,  # 실물 점(넓이 400~1100px)에 맞춰 2026-12-03 1.2 → 1.6mm
            visual_material=sim_utils.PreviewSurfaceCfg(diffuse_color=(1.0, 0.08, 0.05), emissive_color=(1.0, 0.1, 0.05)),
            rigid_props=sim_utils.RigidBodyPropertiesCfg(kinematic_enabled=True, disable_gravity=True),
            collision_props=sim_utils.CollisionPropertiesCfg(collision_enabled=False),
            mass_props=sim_utils.MassPropertiesCfg(mass=0.001),
        ),
        init_state=RigidObjectCfg.InitialStateCfg(pos=(0.0, 0.0, -1.0)),
    )


def plan_at_s(plan, s):
    """이음선 위치 s(0~1, 환경마다)의 계획 자세(계획의 점 사이를 선형 보간). plan: (E, 점, 5)."""
    n = plan.shape[1]
    x = s * (n - 1)
    i0 = x.floor().long().clamp(0, n - 2)
    f = (x - i0).unsqueeze(-1)
    ar = torch.arange(plan.shape[0], device=plan.device)
    return plan[ar, i0] * (1 - f) + plan[ar, i0 + 1] * f


def seam_state(env):
    """레이저 점의 이음선 위 위치 s(0~1), 이음선에서 옆으로 벗어난 거리, 60mm에서 벗어난 거리(m), 유효 여부."""
    wp, wR = mdp.work_pose(env)
    tan = wR[:, :, 0]
    start = wp + (wR @ torch.tensor([-SIDE / 2, 0.0, SIDE], device=wp.device)).squeeze(-1)
    sp, valid, t = mdp.spot(env)
    d = sp - start
    up = torch.zeros_like(tan)
    up[:, 2] = 1.0
    side = torch.linalg.cross(up, tan)
    s = ((d * tan).sum(-1) / SIDE).clamp(-0.2, 1.2)
    bad = torch.full_like(t, 0.2)
    return (torch.where(valid, s.clamp(0, 1), torch.zeros_like(s)), torch.where(valid, (d * side).sum(-1).abs(), bad),
            torch.where(valid, (t - mdp.STANDOFF).abs(), bad), valid)


def spot_on_top(env):
    """레이저 점이 토막 윗면 위에 있나(밖이면 실제로는 옆면·바닥에 맺히므로 윗면 표시를 숨긴다)."""
    from .workpiece import PIECE

    wp, wR = mdp.work_pose(env)
    sp, valid, _ = mdp.spot(env)
    local = (wR.transpose(1, 2) @ (sp - wp).unsqueeze(-1)).squeeze(-1)
    return valid & (local[:, 0].abs() <= SIDE / 2) & (local[:, 1].abs() <= PIECE)


def mark_spot(env):
    """레이저 점 자리에 빨간 공을 옮긴다. 윗면 밖이면 숨긴다. 손목 카메라 영상을 읽기 전에 부른다."""
    sp, _, _ = mdp.spot(env)
    on = spot_on_top(env)
    pose = torch.zeros(env.num_envs, 7, device=env.device)
    pose[:, :3] = torch.where(on.unsqueeze(-1), sp, torch.full_like(sp, -1.0)) + env.scene.env_origins
    pose[:, 6] = 1.0
    env.scene["spot"].write_root_pose_to_sim(pose)


def cam_rot(env):
    """손목 카메라의 세계 회전(열 = 카메라 x 오른쪽, y 위, z 뒤). 관절 각에서 계산되는 값이라 실물에서도 안다."""
    p, R = mdp.head_pose(env)
    _, _, _, cR = mdp._local(env.device)
    return R @ cR


EDGE_CLIP = (-10.0, 20.0)


def percept_labels(env):
    """눈(PerceptNet)의 정답 9개. 카메라 좌표, mm(모델 출력과 같은 순서, 학습할 때 /10)."""
    wp, wR = mdp.work_pose(env)
    tan = wR[:, :, 0]
    start = wp + (wR @ torch.tensor([-SIDE / 2, 0.0, SIDE], device=wp.device)).squeeze(-1)
    sp, valid, t = mdp.spot(env)
    along = ((sp - start) * tan).sum(-1, keepdim=True)
    nearest = start + along * tan
    Rc = cam_rot(env)
    side_c = (Rc.transpose(1, 2) @ (nearest - sp).unsqueeze(-1)).squeeze(-1) * 1000
    tan_c = (Rc.transpose(1, 2) @ tan.unsqueeze(-1)).squeeze(-1)
    so = (t - mdp.STANDOFF).unsqueeze(-1) * 1000
    d0 = (along * 1000).clamp(*EDGE_CLIP)
    d1 = ((SIDE - along) * 1000).clamp(*EDGE_CLIP)
    return torch.cat([side_c, so, tan_c, d0, d1], -1), valid
