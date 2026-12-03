"""학습한 정책이 이음선을 따라가는 모습을 영상(mp4)으로 남긴다. 화면이 없어도 된다.

왼쪽 = 손목 카메라, 오른쪽 = 옆에서 본 카메라. 두 영상 위에 레이저 점(빨강)과 지금 겨눠야 할 목표점(초록 십자)을
겹쳐 그리고, 시간과 오차(mm)를 적는다. 레이저 점은 장면에 물체로 있는 것이 아니라 계산한 위치를 그림에 찍은 것이다.

    source ~/env_isaaclab/bin/activate
    LD_PRELOAD=/lib/aarch64-linux-gnu/libgomp.so.1 python sim/isaac/record_policy.py \\
        --policy logs/rsl_rl/weld_pipe_teacher/<날짜>/model_1499.pt --episodes 3

--policy 를 빼면 행동 0(시작 자세 유지)으로 찍는다(비교용). 결과: sim/out/weld_pipe-<정책>.mp4

--show 를 주면 파일 대신 창에 바로 띄운다(원격 데스크톱 화면에서). --speed 0.25 = 실제의 1/4 속도.
창을 닫거나 Ctrl+C로 끝낸다.
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path

from isaaclab.app import add_launcher_args, launch_simulation

sys.path.insert(0, str(Path(__file__).resolve().parent))
SIM = Path(__file__).resolve().parents[1]

parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
parser.add_argument("--policy", type=Path)
parser.add_argument("--episodes", type=int, default=3)
parser.add_argument("--show", action="store_true", help="파일 대신 창에 바로 띄운다")
parser.add_argument("--speed", type=float, default=1.0, help="--show 재생 속도(1 = 실제 시간, 0.25 = 1/4)")
add_launcher_args(parser)
args = parser.parse_args()

import imageio.v2 as imageio  # noqa: E402
import numpy as np  # noqa: E402
import torch  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

import isaaclab.sim as sim_utils  # noqa: E402
from isaaclab.sensors import CameraCfg  # noqa: E402

from weld_tasks.cameras import camera_cfg  # noqa: E402
from weld_tasks import mdp  # noqa: E402
from weld_tasks.pipe_env_cfg import WORK_X, WeldPipeEnvCfg  # noqa: E402

W, H, VFOV = 640, 480, 60.0
SIDE_EYE = np.array([WORK_X + 0.22, -0.20, 0.20])   # 옆 카메라 자리(환경 원점 기준, m)
SIDE_AT = np.array([WORK_X - 0.02, 0.0, 0.07])      # 옆 카메라가 보는 곳


def look_at(eye, at):
    """USD(OpenGL) 카메라 축: 열 = x 오른쪽, y 위, z 뒤(-z가 앞)."""
    back = eye - at
    back /= np.linalg.norm(back)
    right = np.cross([0.0, 0.0, 1.0], back)
    right /= np.linalg.norm(right)
    up = np.cross(back, right)
    return np.stack([right, up, back], 1)


def quat_xyzw(R):
    w = math.sqrt(max(0.0, 1 + R[0, 0] + R[1, 1] + R[2, 2])) / 2
    x = math.copysign(math.sqrt(max(0.0, 1 + R[0, 0] - R[1, 1] - R[2, 2])) / 2, R[2, 1] - R[1, 2])
    y = math.copysign(math.sqrt(max(0.0, 1 - R[0, 0] + R[1, 1] - R[2, 2])) / 2, R[0, 2] - R[2, 0])
    z = math.copysign(math.sqrt(max(0.0, 1 - R[0, 0] - R[1, 1] + R[2, 2])) / 2, R[1, 0] - R[0, 1])
    return (x, y, z, w)


SIDE_R = look_at(SIDE_EYE, SIDE_AT)


def side_camera_cfg() -> CameraCfg:
    from isaaclab_newton.renderers import NewtonWarpRendererCfg

    focal = 18.0
    v_ap = 2 * focal * math.tan(math.radians(VFOV) / 2)
    return CameraCfg(
        prim_path="{ENV_REGEX_NS}/side_cam",
        offset=CameraCfg.OffsetCfg(pos=tuple(SIDE_EYE), rot=quat_xyzw(SIDE_R), convention="opengl"),
        spawn=sim_utils.PinholeCameraCfg(focal_length=focal, vertical_aperture=v_ap, horizontal_aperture=v_ap * W / H,
                                         clipping_range=(0.01, 5.0)),
        data_types=["rgb"], width=W, height=H, renderer_cfg=NewtonWarpRendererCfg(enable_shadows=True),
    )


def project(point, eye, axes):
    """세계 점 → 영상 픽셀(u, v). 카메라 뒤면 None."""
    rel = axes.T @ (point - eye)
    if rel[2] > -1e-4:
        return None
    f = (H / 2) / math.tan(math.radians(VFOV) / 2)
    return W / 2 + f * rel[0] / -rel[2], H / 2 - f * rel[1] / -rel[2]


def draw(img, spot_px, target_px, text):
    im = Image.fromarray(img[..., :3].astype(np.uint8))
    d = ImageDraw.Draw(im)
    if target_px:
        u, v = target_px
        d.line([(u - 10, v), (u + 10, v)], fill=(0, 220, 0), width=2)
        d.line([(u, v - 10), (u, v + 10)], fill=(0, 220, 0), width=2)
    if spot_px:
        u, v = spot_px
        d.ellipse([u - 5, v - 5, u + 5, v + 5], fill=(255, 30, 30))
    d.rectangle([0, 0, W, 22], fill=(0, 0, 0))
    d.text((6, 5), text, fill=(255, 255, 255))
    return np.asarray(im)


def main() -> int:
    cfg = WeldPipeEnvCfg()
    cfg.scene.num_envs = 1
    cfg.scene.wrist_cam = camera_cfg("newton")
    cfg.scene.side_cam = side_camera_cfg()
    with launch_simulation(cfg.sim, args):
        from isaaclab.envs import ManagerBasedRLEnv

        env = ManagerBasedRLEnv(cfg=cfg)
        n_act = env.action_manager.total_action_dim
        if args.policy:
            from isaaclab_rl.rsl_rl import RslRlVecEnvWrapper
            from isaaclab_rl.rsl_rl.utils import check_rsl_rl_version, create_rsl_rl_runner, handle_deprecated_rsl_rl_cfg
            from weld_tasks.agents import WeldPipePPORunnerCfg

            agent_cfg = handle_deprecated_rsl_rl_cfg(WeldPipePPORunnerCfg(), check_rsl_rl_version())
            wrapped = RslRlVecEnvWrapper(env, clip_actions=agent_cfg.clip_actions)
            runner = create_rsl_rl_runner(wrapped, agent_cfg)
            runner.load(str(args.policy))
            policy = runner.get_inference_policy(device=env.device)

            def act():
                with torch.inference_mode():
                    return policy(wrapped.get_observations()).detach().clone()
            name = args.policy.stem
        else:
            zero = torch.zeros(1, n_act, device=env.device)

            def act():
                return zero
            name = "zero"

        out = SIM / "out" / f"weld_pipe-{name}.mp4"
        if args.show:
            import tkinter as tk
            from PIL import ImageTk

            root = tk.Tk()
            root.title(f"weld_pipe {name}  (속도 x{args.speed})")
            label = tk.Label(root)
            label.pack()
            closed = []
            root.protocol("WM_DELETE_WINDOW", lambda: closed.append(1))
            writer = None
        else:
            writer = imageio.get_writer(out, fps=round(1 / env.step_dt), codec="libx264", quality=8)
        _, _, cp, cR = mdp._local(env.device)
        errors = []
        ep_range = range(10**9) if args.show else range(args.episodes)   # 창은 닫을 때까지 반복
        for ep in ep_range:
            if args.show and closed:
                break
            env.reset()
            for i in range(int(env.max_episode_length) - 1):
                if args.show and closed:
                    break
                t_frame = time.time()
                env.step(act())
                spot, valid, _ = mdp.spot(env)
                target, _ = mdp.seam_target(env)
                err = mdp.spot_error(env)[0].item() * 1000
                errors.append(err)
                p, R = mdp.head_pose(env)
                eye_w = (p + R @ cp)[0].cpu().numpy()
                axes_w = (R @ cR)[0].cpu().numpy()
                sp = spot[0].cpu().numpy() if bool(valid[0]) else None
                tg = target[0].cpu().numpy()
                t = (i + 1) * env.step_dt
                text = f"episode {ep + 1}  t={t:4.1f}s  progress {mdp.progress(env)[0].item():.2f}  error {err:5.1f} mm"
                wrist = draw(env.scene["wrist_cam"].data.output["rgb"][0].cpu().numpy(),
                             project(sp, eye_w, axes_w) if sp is not None else None, project(tg, eye_w, axes_w),
                             "wrist camera  " + text)
                side = draw(env.scene["side_cam"].data.output["rgb"][0].cpu().numpy(),
                            project(sp, SIDE_EYE, SIDE_R) if sp is not None else None, project(tg, SIDE_EYE, SIDE_R),
                            "side view")
                frame = np.concatenate([wrist, side], 1)
                if args.show:
                    photo = ImageTk.PhotoImage(Image.fromarray(frame))
                    label.configure(image=photo)
                    label.image = photo
                    root.update()
                    time.sleep(max(0.0, env.step_dt / args.speed - (time.time() - t_frame)))
                    continue
                writer.append_data(frame)
                if ep == 0 and i == int(3.0 / env.step_dt):
                    Image.fromarray(frame).save(out.with_suffix(".png"))
        if args.show:
            root.destroy()
            print(f"창 닫음. 본 동안 평균 오차 {np.mean(errors):.1f} mm")
        else:
            writer.close()
            print(f"영상 → {out}  (에피소드 {args.episodes}개, 평균 오차 {np.mean(errors):.1f} mm)")
            print(f"한 장(3초) → {out.with_suffix('.png')}")
        env.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
