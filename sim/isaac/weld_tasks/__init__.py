"""용접선 따라가기 Isaac Lab 과제. import하면 gym에 등록된다(설정 파일은 실제로 쓸 때 읽는다).

    Weld-Pipe-Teacher-v0   사각 파이프 맞대기 윗면 직선, 정답을 아는 선생, Newton MJWarp
"""

import gymnasium as gym

gym.register(
    id="Weld-Pipe-Teacher-v0",
    entry_point="isaaclab.envs:ManagerBasedRLEnv",
    disable_env_checker=True,
    kwargs={
        "env_cfg_entry_point": f"{__name__}.pipe_env_cfg:WeldPipeEnvCfg",
        "rsl_rl_cfg_entry_point": f"{__name__}.agents:WeldPipePPORunnerCfg",
    },
)
