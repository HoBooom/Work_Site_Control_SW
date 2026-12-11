"""과제를 만들어 몇 초 돌려 보고 숫자를 찍는다(학습 전 확인용).

    source ~/env_isaaclab/bin/activate
    LD_PRELOAD=/lib/aarch64-linux-gnu/libgomp.so.1 python sim/isaac/check_task.py --num_envs 64

- 행동 0(시작 자세를 그대로 유지)과 무작위 행동으로 각각 한 에피소드를 돌린다.
- 첫 단계에서 레이저 점이 이음선 시작점에서 얼마나 떨어져 있는지(작업물 무작위 위치 때문에 생기는 차이),
  시간에 따른 평균 오차, 보상 항목별 합, 일찍 끝난 환경 수를 찍는다.
- --policy 로 학습한 정책(rsl_rl의 model_*.pt)을 주면 그것으로도 돌린다.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from isaaclab.app import add_launcher_args, launch_simulation

sys.path.insert(0, str(Path(__file__).resolve().parent))

parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
parser.add_argument("--num_envs", type=int, default=64)
parser.add_argument("--policy", type=Path, help="rsl_rl 체크포인트(model_*.pt). 주면 정책으로도 돌린다")
add_launcher_args(parser)
args = parser.parse_args()

import torch  # noqa: E402

from weld_tasks import mdp  # noqa: E402
from weld_tasks.pipe_env_cfg import WeldPipeEnvCfg  # noqa: E402


def run(env, act, label: str) -> None:
    obs, _ = env.reset()
    steps = int(env.max_episode_length)
    sums = {name: 0.0 for name in env.reward_manager.active_terms}
    alive = torch.ones(env.num_envs, dtype=torch.bool, device=env.device)
    early = torch.zeros(env.num_envs, dtype=torch.bool, device=env.device)
    marks = {}
    for i in range(steps - 1):
        err = mdp.spot_error(env)
        if i == 0:
            marks["start"] = err.clone()
        if i in (int(1.0 / env.step_dt) - 1, int(3.5 / env.step_dt), steps - 2):
            marks[f"{i * env.step_dt:.1f}s"] = err[alive].clone()
        obs, rew, terminated, truncated, _ = env.step(act(obs))
        if alive.any():
            for j, name in enumerate(env.reward_manager.active_terms):
                sums[name] += (env.reward_manager._step_reward[:, j][alive]).mean().item()
        early |= terminated & alive
        alive &= ~(terminated | truncated)
    print(f"\n== {label} ({env.num_envs}개 환경, {steps}단계 = {steps * env.step_dt:.1f}초)")
    for k, v in marks.items():
        if v.numel():
            print(f"  레이저 점 오차 {k:>6}: 평균 {v.mean().item() * 1000:6.1f} mm, 최대 {v.max().item() * 1000:6.1f} mm")
    print(f"  일찍 끝남(너무 가까움): {int(early.sum())}개")
    print("  보상 항목 합(한 에피소드, 그때 살아 있는 환경 평균, 가중치를 곱한 값): "
          + ", ".join(f"{k} {v:+.2f}" for k, v in sums.items()))


def main() -> int:
    cfg = WeldPipeEnvCfg()
    cfg.scene.num_envs = args.num_envs
    with launch_simulation(cfg.sim, args):
        from isaaclab.envs import ManagerBasedRLEnv

        env = ManagerBasedRLEnv(cfg=cfg)
        n_act = env.action_manager.total_action_dim
        print(f"관찰 크기 {env.observation_manager.group_obs_dim['policy']}, 행동 크기 {n_act}")
        zero = torch.zeros(env.num_envs, n_act, device=env.device)
        run(env, lambda obs: zero, "행동 0: 시작 자세 유지")
        run(env, lambda obs: torch.randn(env.num_envs, n_act, device=env.device), "무작위 행동")
        if args.policy:
            from isaaclab_rl.rsl_rl import RslRlVecEnvWrapper
            from isaaclab_rl.rsl_rl.utils import check_rsl_rl_version, create_rsl_rl_runner, handle_deprecated_rsl_rl_cfg
            from weld_tasks.agents import WeldPipePPORunnerCfg

            agent_cfg = handle_deprecated_rsl_rl_cfg(WeldPipePPORunnerCfg(), check_rsl_rl_version())
            wrapped = RslRlVecEnvWrapper(env, clip_actions=agent_cfg.clip_actions)
            runner = create_rsl_rl_runner(wrapped, agent_cfg)
            runner.load(str(args.policy))
            policy = runner.get_inference_policy(device=env.device)
            def act(obs):
                with torch.inference_mode():
                    return policy(wrapped.get_observations()).detach().clone()

            run(env, act, f"학습한 정책 {args.policy.name}")
        env.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
