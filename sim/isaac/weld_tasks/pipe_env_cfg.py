"""사각 파이프 맞대기(윗면 직선) 따라가기 과제. 선생(정답을 아는 정책)용.

틀은 Isaac Lab의 reach 과제와 공식 SO-101 키보드 과제를 따랐다: 관리자 방식, Newton MJWarp, 25Hz,
관절 각 상대값 행동. 장면 치수·카메라 숫자는 가정값이다(sim/arm/tool.json, sim/docs/README.md).
"""

from __future__ import annotations

import math
from pathlib import Path

from isaaclab_newton.physics import MJWarpSolverCfg, NewtonCfg

import isaaclab.envs.mdp as base
import isaaclab.sim as sim_utils
from isaaclab.actuators import ImplicitActuatorCfg
from isaaclab.assets import ArticulationCfg, AssetBaseCfg, RigidObjectCfg
from isaaclab.envs import ManagerBasedRLEnvCfg
from isaaclab.managers import EventTermCfg as EventTerm
from isaaclab.managers import ObservationGroupCfg as ObsGroup
from isaaclab.managers import ObservationTermCfg as ObsTerm
from isaaclab.managers import RewardTermCfg as RewTerm
from isaaclab.managers import SceneEntityCfg
from isaaclab.managers import TerminationTermCfg as DoneTerm
from isaaclab.scene import InteractiveSceneCfg
from isaaclab.utils import configclass

from . import mdp
from .workpiece import ensure_pipe_usd

SIM = Path(__file__).resolve().parents[2]
ARM_USD = SIM / "out" / "usd_weld_arm" / "weld_arm.usda"
WORK_USD = ensure_pipe_usd(SIM / "out" / "usd_pipe_work" / "pipe_work.usda")
WORK_X = 0.24  # MuJoCo 장면과 같은 자리(팔에서 240mm)

# 이음선 시작점(s=0)을 겨눈 자세. MuJoCo로 푼 값(render.py scene_pipe butt_top --at 0), 도
START_POSE_DEG = {"shoulder_pan": -0.5, "shoulder_lift": -26.0, "elbow_flex": 20.8, "wrist_flex": 92.0, "wrist_roll": 0.0}

WELD_ARM_CFG = ArticulationCfg(
    prim_path="{ENV_REGEX_NS}/Robot",
    spawn=sim_utils.UsdFileCfg(usd_path=str(ARM_USD)),
    init_state=ArticulationCfg.InitialStateCfg(joint_pos={k: math.radians(v) for k, v in START_POSE_DEG.items()}),
    # 공식 SO-101 MuJoCo 모델과 같은 구동기(위치 비례 이득 998.22, 힘 한계 2.94 N·m, 관절 감쇠 0.6)
    actuators={"servo": ImplicitActuatorCfg(joint_names_expr=[".*"], stiffness=998.22, damping=0.6, effort_limit_sim=2.94)},
    soft_joint_pos_limit_factor=0.97,
)


@configclass
class PipeSceneCfg(InteractiveSceneCfg):
    ground = AssetBaseCfg(prim_path="/World/ground", spawn=sim_utils.GroundPlaneCfg(color=(0.7, 0.7, 0.68)))
    sky = AssetBaseCfg(prim_path="/World/sky", spawn=sim_utils.DomeLightCfg(intensity=800.0))
    robot: ArticulationCfg = WELD_ARM_CFG
    work = RigidObjectCfg(
        prim_path="{ENV_REGEX_NS}/Work",
        spawn=sim_utils.UsdFileCfg(usd_path=str(WORK_USD)),
        init_state=RigidObjectCfg.InitialStateCfg(pos=(WORK_X, 0.0, 0.0)),
    )


@configclass
class ActionsCfg:
    # 시작 자세 기준 절대 각(라디안 = 행동 × 0.5). 상대 각(현재 실제 각 + 행동)은 행동 0일 때 목표가
    # 실제 위치를 따라가서 팔이 중력에 조금씩 처졌다(2026-12-02 확인)
    joints = base.JointPositionActionCfg(asset_name="robot", joint_names=[".*"], scale=0.5, use_default_offset=True)


@configclass
class ObservationsCfg:
    @configclass
    class PolicyCfg(ObsGroup):
        joint_pos = ObsTerm(func=base.joint_pos_rel)
        joint_vel = ObsTerm(func=base.joint_vel_rel, scale=0.1)
        last_action = ObsTerm(func=base.last_action)
        spot_to_target = ObsTerm(func=mdp.obs_spot_to_target)
        standoff_error = ObsTerm(func=mdp.obs_standoff_error)
        laser = ObsTerm(func=mdp.obs_laser)
        seam = ObsTerm(func=mdp.obs_seam)

        def __post_init__(self):
            self.enable_corruption = False
            self.concatenate_terms = True

    policy: PolicyCfg = PolicyCfg()


@configclass
class EventCfg:
    reset_joints = EventTerm(
        func=base.reset_joints_by_offset, mode="reset",
        params={"position_range": (-0.05, 0.05), "velocity_range": (0.0, 0.0)},
    )
    # 작업물 위치·방향 무작위(가정: 놓는 위치가 ±15mm, ±20mm, ±10° 정도 흔들린다)
    reset_work = EventTerm(
        func=base.reset_root_state_uniform, mode="reset",
        params={"pose_range": {"x": (-0.015, 0.015), "y": (-0.02, 0.02), "yaw": (-0.17, 0.17)},
                "velocity_range": {}, "asset_cfg": SceneEntityCfg("work")},
    )


@configclass
class RewardsCfg:
    track_coarse = RewTerm(func=mdp.rew_track, weight=1.0, params={"scale": 0.02})
    track_fine = RewTerm(func=mdp.rew_track, weight=2.0, params={"scale": 0.002})
    standoff = RewTerm(func=mdp.rew_standoff, weight=-10.0)
    incidence = RewTerm(func=mdp.rew_incidence, weight=0.2)
    spot_in_view = RewTerm(func=mdp.rew_spot_in_view, weight=0.3)
    invalid = RewTerm(func=mdp.rew_invalid, weight=-1.0)
    action_rate = RewTerm(func=base.action_rate_l2, weight=-0.01)
    joint_vel = RewTerm(func=base.joint_vel_l2, weight=-1e-3)
    too_close = RewTerm(func=base.is_terminated_term, weight=-20.0, params={"term_keys": ["too_close"]})


@configclass
class TerminationsCfg:
    time_out = DoneTerm(func=base.time_out, time_out=True)
    too_close = DoneTerm(func=mdp.too_close)


@configclass
class WeldPipeEnvCfg(ManagerBasedRLEnvCfg):
    scene: PipeSceneCfg = PipeSceneCfg(num_envs=1024, env_spacing=1.0, replicate_physics=True)
    observations: ObservationsCfg = ObservationsCfg()
    actions: ActionsCfg = ActionsCfg()
    events: EventCfg = EventCfg()
    rewards: RewardsCfg = RewardsCfg()
    terminations: TerminationsCfg = TerminationsCfg()
    sim: sim_utils.SimulationCfg = sim_utils.SimulationCfg(
        dt=0.01,
        physics=NewtonCfg(solver_cfg=MJWarpSolverCfg(solver="newton", integrator="implicitfast"), num_substeps=2),
    )

    def __post_init__(self):
        self.decimation = 4  # 100Hz 물리 → 25Hz 제어
        self.episode_length_s = mdp.T_HOLD + mdp.T_TRAVEL + 0.5
        self.sim.render_interval = self.decimation
