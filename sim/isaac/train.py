"""우리 과제를 등록한 뒤 Isaac Lab의 학습·재생 명령을 그대로 부른다(~/IsaacLab, ~/env_isaaclab은 고치지 않는다).

    source ~/env_isaaclab/bin/activate
    export LD_PRELOAD=/lib/aarch64-linux-gnu/libgomp.so.1
    python sim/isaac/train.py train  --rl_library rsl_rl --task Weld-Pipe-Teacher-v0 --viz none
    python sim/isaac/train.py play   --rl_library rsl_rl --task Weld-Pipe-Teacher-v0 --viz none
    python sim/isaac/train.py random --task Weld-Pipe-Teacher-v0 --viz none     # 무작위 행동으로 돌려 보기

학습 기록은 저장소 루트의 logs/rsl_rl/weld_pipe_teacher/ 에 쌓인다(git 제외).
"""

import sys
from pathlib import Path

import warp as wp

wp.config.enable_backward = False  # Isaac Lab train.py와 같다

sys.path.insert(0, str(Path(__file__).resolve().parent))
import weld_tasks  # noqa: E402,F401  gym 등록

from isaaclab_rl.entrypoints import run_play_cli, run_random_agent_cli, run_train_cli, run_zero_agent_cli  # noqa: E402

COMMANDS = {"train": run_train_cli, "play": run_play_cli, "random": run_random_agent_cli, "zero": run_zero_agent_cli}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(COMMANDS[sys.argv[1]](sys.argv[2:]))
