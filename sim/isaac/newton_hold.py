"""Newton 물리에서 우리 팔을 세우고, 겨눈 자세로 관절 목표를 준 뒤 실제로 어디에 멈추는지 잰다.

wrist_shot.py는 관절 각을 바로 써 넣었다(물리 없음). 여기서는 중력·구동기·관절 마찰이 있는 상태에서
팔이 목표에 얼마나 가까이 가는지(서보 처짐)를 처음 잰다. 기준은 render.py가 쓴 *-pose.json(MuJoCo).

    source ~/env_isaaclab/bin/activate
    python sim/isaac/newton_hold.py sim/out/scene_pipe-butt_top-0.5-pose.json

구동기 값은 공식 SO-101 MuJoCo 모델과 같다(위치 비례 이득 998.22, 힘 한계 2.94 N·m, 관절 감쇠 0.6).
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from isaaclab.app import add_launcher_args, launch_simulation

SIM = Path(__file__).resolve().parents[1]
JOINTS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll")

parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
parser.add_argument("pose", type=Path)
parser.add_argument("--usd", type=Path, default=SIM / "out" / "usd_weld_arm" / "weld_arm.usda")
parser.add_argument("--seconds", type=float, default=2.0)
add_launcher_args(parser)
args = parser.parse_args()

import torch  # noqa: E402
from isaaclab_newton.physics import MJWarpSolverCfg, NewtonCfg  # noqa: E402

import isaaclab.sim as sim_utils  # noqa: E402
from isaaclab.actuators import ImplicitActuatorCfg  # noqa: E402
from isaaclab.assets import AssetBaseCfg  # noqa: E402
from isaaclab.assets.articulation import ArticulationCfg  # noqa: E402
from isaaclab.scene import InteractiveSceneCfg  # noqa: E402
from isaaclab.utils import configclass, instantiate  # noqa: E402

WELD_ARM_CFG = ArticulationCfg(
    spawn=sim_utils.UsdFileCfg(usd_path=str(args.usd)),
    init_state=ArticulationCfg.InitialStateCfg(joint_pos={j: 0.0 for j in JOINTS}),
    actuators={
        "servo": ImplicitActuatorCfg(
            joint_names_expr=[".*"], stiffness=998.22, damping=0.6, effort_limit_sim=2.94
        )
    },
)


@configclass
class HoldSceneCfg(InteractiveSceneCfg):
    ground = AssetBaseCfg(prim_path="/World/ground", spawn=sim_utils.GroundPlaneCfg())
    robot: ArticulationCfg = WELD_ARM_CFG.replace(prim_path="{ENV_REGEX_NS}/Robot")


def quat_xyzw_to_mat(q: torch.Tensor) -> torch.Tensor:
    x, y, z, w = q.unbind(-1)
    return torch.stack([
        torch.stack([1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], -1),
        torch.stack([2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)], -1),
        torch.stack([2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)], -1),
    ], -2)


def head_pose(robot, origin):
    """끝단(tool_head)의 세계 위치(m)와 회전 행렬(열 = 축)."""
    idx = robot.find_bodies("tool_head")[0][0]
    pose = robot.data.body_link_pose_w.torch[0, idx]
    return pose[:3] - origin, quat_xyzw_to_mat(pose[3:7])


def main() -> int:
    pose = json.loads(args.pose.read_text(encoding="utf-8"))
    frames = json.loads((SIM / "model" / "weld_arm.frames.json").read_text(encoding="utf-8"))
    physics = NewtonCfg(solver_cfg=MJWarpSolverCfg(solver="newton", integrator="implicitfast"), num_substeps=2)
    sim_cfg = sim_utils.SimulationCfg(device=args.device, dt=0.005, physics=physics)
    with launch_simulation(sim_cfg, args):
        sim = sim_utils.SimulationContext(sim_cfg)
        scene = instantiate(HoldSceneCfg(num_envs=1, env_spacing=1.0))
        sim.reset()
        robot = scene["robot"]
        dev = sim.device
        origin = scene.env_origins[0]
        names = list(robot.joint_names)
        print(f"관절 {names}, 몸체 {list(robot.body_names)}")

        # 1) 관절 0: 끝단 자세가 MuJoCo 기준과 같은가(좌표·쿼터니언 순서 확인)
        p, R = head_pose(robot, origin)
        want_p = torch.tensor(frames["tool_head"]["pos"], device=dev)
        want_R = torch.tensor(frames["tool_head"]["axes"], device=dev).T
        ang = math.degrees(math.acos(max(-1.0, min(1.0, (torch.trace(R.T @ want_R).item() - 1) / 2))))
        print(f"관절 0 끝단: 위치 차이 {torch.dist(p, want_p).item() * 1000:.3f} mm, 방향 차이 {ang:.3f}°")

        # 레이저 위치를 끝단 기준으로(관절 0의 MuJoCo 값에서)
        laser_local = want_R.T @ (torch.tensor(frames["laser"]["pos"], device=dev) - want_p)
        laser_dir_local = want_R.T @ torch.tensor(frames["laser"]["axes"][2], device=dev)

        # 2) 겨눈 자세를 목표로 주고 기다린다
        target = torch.tensor([[math.radians(pose["joints"][n]) for n in names]], device=dev)
        steps = int(args.seconds / sim.get_physics_dt())
        for i in range(steps):
            robot.set_joint_position_target_index(target=target)
            scene.write_data_to_sim()
            sim.step()
            scene.update(sim.get_physics_dt())
        q = robot.data.joint_pos.torch[0]
        err = [(n, math.degrees((q[i] - target[0, i]).item())) for i, n in enumerate(names)]
        print(f"{args.seconds:.1f}초 뒤 관절 차이(실제 - 목표, 도): "
              + ", ".join(f"{n} {e:+.2f}" for n, e in err))
        p, R = head_pose(robot, origin)
        laser_p = p + R @ laser_local
        laser_d = R @ laser_dir_local
        want_lp = torch.tensor(pose["laser"]["pos"], device=dev)
        want_ld = torch.tensor(pose["laser"]["dir"], device=dev)
        miss = torch.dist(laser_p, want_lp).item() * 1000
        tilt = math.degrees(math.acos(max(-1.0, min(1.0, torch.dot(laser_d, want_ld).item()))))
        # 레이저가 표면(맞은 점의 높이)에 닿는 곳이 목표에서 얼마나 벗어났나
        hit = pose["hit"]
        if hit is not None:
            t = (hit[2] - laser_p[2]) / laser_d[2]
            spot = laser_p + t * laser_d
            spot_miss = torch.dist(spot, torch.tensor(hit, device=dev)).item() * 1000
        else:
            spot_miss = float("nan")
        print(f"레이저 나가는 점: MuJoCo와 {miss:.2f} mm, 방향 {tilt:.2f}°")
        print(f"레이저 점(표면): 목표에서 {spot_miss:.2f} mm 벗어남")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
