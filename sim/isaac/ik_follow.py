"""역기구학 선생: 이음선 자세를 MuJoCo에서 미리 풀고, Isaac Lab(Newton 물리, 실제 서보 모델)에서 따라가게 해 오차를 잰다.

    source ~/env_isaaclab/bin/activate
    LD_PRELOAD=/lib/aarch64-linux-gnu/libgomp.so.1 python sim/isaac/ik_follow.py --num_envs 32 --viz none

- 토막은 데모 범위(sim/place_pipe.py 결과) 안에 무작위로 놓는다: x 220~300mm, y ±60mm, 돌린 각 ±30°.
- 환경마다 토막 자리에서 weldsim.seam_ik로 이음선 1mm 간격 자세를 풀고(관절 한계에서 15° 안쪽),
  진행 정도에 맞춰 관절 목표로 보낸다. 학습은 없다. 정답을 아는 계산 선생이다.
- 오차는 세 갈래로 잰다: 가로(이음선에서 옆으로 벗어남, 용접에 가장 중요), 따라(늦음/앞섬), 거리(60mm에서 벗어남).
- --show 를 주면 손목·옆 카메라 화면에 레이저 점(빨강)과 목표(초록)를 그려 창에 띄운다(환경 1개, --speed).
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path

from isaaclab.app import add_launcher_args, launch_simulation

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
parser.add_argument("--num_envs", type=int, default=32)
parser.add_argument("--episodes", type=int, default=1)
parser.add_argument("--margin", type=float, default=15.0, help="관절 한계에서 이만큼(도) 안쪽만 쓴다")
parser.add_argument("--show", action="store_true", help="환경 1개를 창에 띄운다")
parser.add_argument("--speed", type=float, default=0.5)
add_launcher_args(parser)
args = parser.parse_args()

import numpy as np  # noqa: E402
import torch  # noqa: E402

import weldsim  # noqa: E402
from place_pipe import load_scene  # noqa: E402
from weld_tasks import mdp  # noqa: E402
from weld_tasks.pipe_env_cfg import WORK_X, WeldPipeEnvCfg  # noqa: E402

DEMO = {"x": (0.22 - WORK_X, 0.30 - WORK_X), "y": (-0.06, 0.06), "yaw": (-math.radians(30), math.radians(30))}
N_PTS = 51  # 이음선 50mm를 1mm 간격으로


def solve_env(x, y, yaw_deg):
    scene, seams = load_scene(x, y, yaw_deg)
    aims, jump = weldsim.seam_ik(scene, seams["butt_top"], mdp.STANDOFF)
    if not aims:
        return None, None
    ok = all(a.ok for a in aims)
    return np.array([a.q for a in aims]), {"ok": ok, "jump": jump,
                                           "inc": max(a.incidence_deg for a in aims),
                                           "margin": min(a.limit_margin_deg for a in aims),
                                           "visible": all(a.spot_visible for a in aims)}


def split_errors(env):
    tgt, tan = mdp.seam_target(env)
    sp, valid, t = mdp.spot(env)
    d = sp - tgt
    up = torch.zeros_like(tan)
    up[:, 2] = 1.0
    side = torch.linalg.cross(up, tan)
    return (d * side).sum(-1).abs(), (d * tan).sum(-1).abs(), (t - mdp.STANDOFF).abs(), valid


def main() -> int:
    weldsim.LIMIT_MARGIN = math.radians(args.margin)
    cfg = WeldPipeEnvCfg()
    cfg.scene.num_envs = 1 if args.show else args.num_envs
    cfg.events.reset_work.params["pose_range"] = DEMO
    cfg.terminations.too_close = None
    cfg.rewards.too_close = None
    if args.show:
        from weld_tasks.view import add_cameras
        add_cameras(cfg)
    with launch_simulation(cfg.sim, args):
        from isaaclab.envs import ManagerBasedRLEnv

        env = ManagerBasedRLEnv(cfg=cfg)
        robot = env.scene["robot"]
        order = [robot.joint_names.index(j) for j in weldsim.JOINTS]
        default = robot.data.default_joint_pos.torch[:, order]
        view = None
        if args.show:
            from weld_tasks.view import Viewer
            view = Viewer(env, f"IK 선생 (속도 x{args.speed}) - 창을 닫으면 끝")
        rows = []
        for ep in range(10**9 if args.show else args.episodes):   # 창은 닫을 때까지 토막 자리를 바꿔 반복
            if view is not None and view.closed:
                break
            env.reset()
            wp, wR = mdp.work_pose(env)
            plans, infos = [], []
            t0 = time.time()
            for i in range(env.num_envs):
                x, y = wp[i, 0].item(), wp[i, 1].item()
                yaw = math.degrees(math.atan2(wR[i, 1, 0].item(), wR[i, 0, 0].item()))
                q, info = solve_env(x, y, yaw)
                if q is None:
                    q, info = np.tile(np.radians(list(mdp_start_deg().values())), (N_PTS, 1)), {"ok": False}
                info.update(x=x, y=y, yaw=yaw)
                plans.append(q)
                infos.append(info)
            print(f"에피소드 {ep + 1}: 자세 풀기 {time.time() - t0:.1f}초, "
                  f"모든 점 닿음 {sum(i['ok'] for i in infos)}/{env.num_envs}")
            plan = torch.tensor(np.stack(plans), dtype=torch.float32, device=env.device)  # (E, 51, 5)
            # 데모처럼 팔이 시작점을 겨눈 자세에서 출발한다(시작점까지 가는 길은 이 시험에서 재지 않는다)
            q0 = robot.data.joint_pos.torch.clone()
            q0[:, order] = plan[:, 0]
            robot.write_joint_position_to_sim(q0)
            robot.write_joint_velocity_to_sim(torch.zeros_like(q0))
            robot.set_joint_position_target(q0)
            act = torch.zeros(env.num_envs, env.action_manager.total_action_dim, device=env.device)
            err = {"hold": [], "travel": []}
            for k in range(int(env.max_episode_length) - 1):
                t_next = (k + 1) * env.step_dt
                s = min(max((t_next - mdp.T_HOLD) / mdp.T_TRAVEL, 0.0), 1.0) * (N_PTS - 1)
                i0 = min(int(s), N_PTS - 2)
                f = s - i0
                q_cmd = plan[:, i0] * (1 - f) + plan[:, i0 + 1] * f
                act[:, order] = (q_cmd - default) / 0.5
                env.step(act)
                cross, along, so, valid = split_errors(env)
                t = (k + 1) * env.step_dt
                if 0.2 <= t < mdp.T_HOLD:
                    err["hold"].append(torch.stack([cross, along, so], -1))
                elif mdp.T_HOLD <= t <= mdp.T_HOLD + mdp.T_TRAVEL:
                    err["travel"].append(torch.stack([cross, along, so], -1))
                if view is not None and not view.frame(t, cross[0].item() * 1000, args.speed):
                    break
            for key, v in err.items():
                if v:
                    rows.append((key, torch.stack(v, 1)))  # (E, T, 3)
            for i in infos[:5]:
                print(f"  토막 x {i['x'] * 1000:5.1f}mm y {i['y'] * 1000:+5.1f}mm 돌림 {i['yaw']:+5.1f}° → "
                      f"닿음 {i['ok']}, 입사각 최대 {i.get('inc', float('nan')):.1f}°, "
                      f"관절 여유 {i.get('margin', float('nan')):.1f}°, 이웃 점 관절 변화 {i.get('jump', float('nan')):.2f}°")
        print("\n오차(mm)       가로 평균 / 95% / 최대     따라 평균 / 95%     거리 평균 / 최대")
        for key in ("hold", "travel"):
            v = [r for k, r in rows if k == key]
            if not v:
                continue
            x = torch.cat(v).reshape(-1, 3) * 1000
            print(f"  {'정지(시작점)' if key == 'hold' else '이동(이음선)':10s}  {x[:, 0].mean():5.2f} / "
                  f"{x[:, 0].quantile(.95):5.2f} / {x[:, 0].max():5.2f}      {x[:, 1].mean():5.2f} / "
                  f"{x[:, 1].quantile(.95):5.2f}       {x[:, 2].mean():5.2f} / {x[:, 2].max():5.2f}")
        if view is not None:
            view.close()
        env.close()
    return 0


def mdp_start_deg():
    from weld_tasks.pipe_env_cfg import START_POSE_DEG
    return START_POSE_DEG


if __name__ == "__main__":
    raise SystemExit(main())
