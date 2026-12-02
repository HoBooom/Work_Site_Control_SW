"""과제 장면에 손목 카메라를 Isaac Lab 센서(CameraCfg)로 달고 한 장 찍는다. 렌더러 두 가지를 비교한다.

    source ~/env_isaaclab/bin/activate
    LD_PRELOAD=/lib/aarch64-linux-gnu/libgomp.so.1 python sim/isaac/camera_check.py --renderer newton
    LD_PRELOAD=/lib/aarch64-linux-gnu/libgomp.so.1 python sim/isaac/camera_check.py --renderer rtx

작업물 무작위를 끄고 시작 자세(이음선 시작점을 겨눔)로 둔다. 비교할 MuJoCo 그림:
sim/out/scene_pipe-butt_top-0-wrist_cam.png (render.py scene_pipe butt_top --at 0).
결과: sim/out/isaaclab-wrist_cam-<renderer>.png, 그리고 환경 수별 초당 장면 수.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

from isaaclab.app import add_launcher_args, launch_simulation

sys.path.insert(0, str(Path(__file__).resolve().parent))
SIM = Path(__file__).resolve().parents[1]

parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
parser.add_argument("--renderer", choices=["newton", "rtx"], default="newton")
parser.add_argument("--num_envs", type=int, default=4)
parser.add_argument("--steps", type=int, default=50, help="속도를 잴 제어 단계 수")
add_launcher_args(parser)
args = parser.parse_args()

import numpy as np  # noqa: E402
import torch  # noqa: E402
from PIL import Image  # noqa: E402

from weld_tasks.cameras import camera_cfg  # noqa: E402
from weld_tasks.pipe_env_cfg import WeldPipeEnvCfg  # noqa: E402

def main() -> int:
    cfg = WeldPipeEnvCfg()
    cfg.scene.num_envs = args.num_envs
    cfg.scene.wrist_cam = camera_cfg(args.renderer)
    cfg.events.reset_work = None   # 작업물을 MuJoCo 장면과 같은 자리에
    # 시작 자세 그대로. 초기화 이벤트를 None으로 끄면 관절이 USD 기본값(0°)에서 시작해서 안 된다
    cfg.events.reset_joints.params["position_range"] = (0.0, 0.0)
    with launch_simulation(cfg.sim, args):
        from isaaclab.envs import ManagerBasedRLEnv

        env = ManagerBasedRLEnv(cfg=cfg)
        cam = env.scene["wrist_cam"]
        zero = torch.zeros(env.num_envs, env.action_manager.total_action_dim, device=env.device)
        env.reset()
        for _ in range(5):
            env.step(zero)
        rgb = cam.data.output["rgb"][0].cpu().numpy()
        # 카메라 자세를 MuJoCo 값(같은 시작 자세)과 비교
        from weld_tasks import mdp
        want = json.loads((SIM / "out" / "scene_pipe-butt_top-0-pose.json").read_text(encoding="utf-8"))["wrist_cam"]
        p, R = mdp.head_pose(env)
        _, _, cp, cR = mdp._local(env.device)
        eye = (p + R @ cp)[0]
        print(f"카메라 위치(끝단에서 계산) {eye.tolist()}, MuJoCo {want['pos']}")
        print(f"센서가 보고한 위치 {(cam.data.pos_w[0] - env.scene.env_origins[0]).tolist()}, "
              f"쿼터니언(opengl) {cam.data.quat_w_opengl[0].tolist()}")
        q = env.scene["robot"].data.joint_pos.torch[0]
        print(f"관절(도) {[round(math.degrees(v), 1) for v in q.tolist()]}")
        out = SIM / "out" / f"isaaclab-wrist_cam-{args.renderer}.png"
        Image.fromarray(rgb[..., :3].astype(np.uint8)).save(out)
        print(f"손목 카메라({args.renderer}) → {out}  평균 밝기 {rgb[..., :3].mean():.0f}")
        torch.cuda.synchronize()
        t0 = time.time()
        for _ in range(args.steps):
            env.step(zero)
        _ = cam.data.output["rgb"].sum().item()
        dt = time.time() - t0
        print(f"환경 {env.num_envs}개: 제어 {args.steps}단계 {dt:.2f}초 → 초당 영상 {args.steps * env.num_envs / dt:.0f}장")
        env.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
