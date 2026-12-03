"""학생(손목 카메라만 보고 이음선을 따라가는 신경망)을 역기구학 선생으로 가르친다. 행동 복제 + DAgger.

    source ~/env_isaaclab/bin/activate
    LD_PRELOAD=/lib/aarch64-linux-gnu/libgomp.so.1 python sim/isaac/student.py --viz none
    (먼저 ~/env_isaaclab/bin/python sim/ik_library.py 로 sim/out/ik_plans_pipe.npz 를 만든다)

흐름(한 프로세스 안에서):
1. 판마다 환경별로 역기구학 모음에서 토막 자리 하나를 골라 토막을 놓고, 팔은 시작점 자세에 관절 ±START_NOISE 도를
   더한 데서 출발한다(학생이 영상으로 시작점을 맞추는 법도 배우게).
2. 0회차: 선생이 몬다. 매 단계 (영상, 관절 각, 움직이는 중인지)와 선생의 정답 행동을 모은다.
   정답 = 지금 레이저 점의 이음선 위 자리에서 한 칸(0.4mm) 앞의 계획 자세 - 지금 관절 각(Runner.episode).
3. 학습 → k회차: 학생이 몰고(일부 환경은 선생), 학생이 간 상태에서의 선생 정답을 더 모은다(DAgger) → 다시 학습.
4. 평가: 학생 혼자 몬다. 가로·따라·거리 오차(mm)를 찍고 모델을 sim/out/student_pipe.pt 로 저장한다.
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path

from isaaclab.app import add_launcher_args, launch_simulation

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(SIM))

parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
parser.add_argument("--num_envs", type=int, default=64)
parser.add_argument("--teacher_rounds", type=int, default=6, help="0회차에 선생이 모는 판 수")
parser.add_argument("--dagger_rounds", type=int, default=6)
parser.add_argument("--dagger_episodes", type=int, default=3, help="DAgger 회차마다 모는 판 수")
parser.add_argument("--epochs", type=int, default=4, help="회차마다 학습 횟수(모은 데이터 전체를 몇 번 보나)")
parser.add_argument("--eval_episodes", type=int, default=2)
parser.add_argument("--start_noise", type=float, default=2.0, help="출발 자세 관절 흔들기(도)")
parser.add_argument("--out", type=Path, default=SIM / "out" / "student_pipe.pt")
parser.add_argument("--eval_only", action="store_true", help="--out 모델을 불러 평가만")
parser.add_argument("--diag", action="store_true", help="평가 때 학생 행동과 선생 정답을 시간별로 비교해 찍는다")
parser.add_argument("--spot_check", action="store_true", help="레이저 점 표시가 영상의 맞는 자리에 찍히나만 보고 끝낸다")
add_launcher_args(parser)
args = parser.parse_args()

import numpy as np  # noqa: E402
import torch  # noqa: E402
import torch.nn.functional as F  # noqa: E402

import weldsim  # noqa: E402
from weld_tasks import mdp  # noqa: E402
from weld_tasks.cameras import camera_cfg  # noqa: E402
from weld_tasks.pipe_env_cfg import WeldPipeEnvCfg  # noqa: E402
from weld_tasks.seam_util import N_PTS, plan_at_s, seam_state, spot_cfg  # noqa: E402
from weld_tasks.student_net import DQ_SCALE, StudentNet, crop_gray  # noqa: E402



class Runner:
    def __init__(self, env):
        self.env = env
        self.dev = env.device
        lib = np.load(SIM / "out" / "ik_plans_pipe.npz")
        self.place = torch.tensor(lib["place"], dtype=torch.float32, device=self.dev)
        self.plans = torch.tensor(lib["q"], dtype=torch.float32, device=self.dev)
        n = len(self.place)
        perm = torch.randperm(n, generator=torch.Generator().manual_seed(0))
        self.train_ids, self.test_ids = perm[: int(n * 0.9)], perm[int(n * 0.9):]  # 평가는 학습에 안 쓴 자리
        robot = env.scene["robot"]
        self.robot = robot
        self.order = [robot.joint_names.index(j) for j in weldsim.JOINTS]
        self.default = robot.data.default_joint_pos.torch[:, self.order]
        self.diag = None
        self.act = torch.zeros(env.num_envs, env.action_manager.total_action_dim, device=self.dev)

    def mark(self):
        """레이저 점 자리에 작은 빨간 공을 옮긴다(장면 속 물체. 손목 카메라에 찍힌다). 영상을 읽기 전에 부른다."""
        env = self.env
        sp, valid, _ = mdp.spot(env)
        pose = torch.zeros(env.num_envs, 7, device=self.dev)
        pose[:, :3] = torch.where(valid.unsqueeze(-1), sp, torch.full_like(sp, -1.0)) + env.scene.env_origins
        pose[:, 6] = 1.0
        env.scene["spot"].write_root_pose_to_sim(pose)

    def q(self):
        return self.robot.data.joint_pos.torch[:, self.order]

    def send(self, q_target):
        self.act[:, self.order] = (q_target - self.default) / 0.5
        self.env.step(self.act)

    def plan_at(self, plan, t):
        s = min(max((t - mdp.T_HOLD) / mdp.T_TRAVEL, 0.0), 1.0) * (N_PTS - 1)
        i0 = min(int(s), N_PTS - 2)
        f = s - i0
        return plan[:, i0] * (1 - f) + plan[:, i0 + 1] * f

    def start(self, test: bool):
        env = self.env
        env.reset()
        pool = self.test_ids if test else self.train_ids
        idx = pool[torch.randint(len(pool), (env.num_envs,))].to(self.dev)
        x, y, yaw = self.place[idx, 0], self.place[idx, 1], torch.deg2rad(self.place[idx, 2])
        pose = torch.zeros(env.num_envs, 7, device=self.dev)
        pose[:, 0], pose[:, 1] = x, y
        pose[:, :3] += env.scene.env_origins
        pose[:, 5], pose[:, 6] = torch.sin(yaw / 2), torch.cos(yaw / 2)  # xyzw
        env.scene["work"].write_root_pose_to_sim(pose)
        plan = self.plans[idx]
        q0 = self.robot.data.joint_pos.torch.clone()
        noise = torch.deg2rad(torch.empty(env.num_envs, 5, device=self.dev).uniform_(-args.start_noise, args.start_noise))
        q0[:, self.order] = plan[:, 0] + noise
        self.robot.write_joint_position_to_sim(q0)
        self.robot.write_joint_velocity_to_sim(torch.zeros_like(q0))
        self.robot.set_joint_position_target(q0)
        self.send(plan[:, 0] + noise)  # 한 단계 돌려 카메라 영상을 새로 받는다
        self.mark()
        return plan

    def episode(self, plan, net, student_mask, record):
        """한 판. student_mask인 환경은 학생이, 나머지는 선생이 몬다. 기록과 오차를 돌려준다.

        선생의 정답 = "지금 레이저 점이 이음선 위 어디쯤인지(s)"에서 한 칸(0.4mm) 앞의 계획 자세 - 지금 관절 각.
        시각이 아니라 지금 자리를 기준으로 해서, 영상에서 보이는 것(옆으로 벗어남·거리·이음선 방향)만으로 정답이 정해진다.
        정지 단계(처음 1초)에는 시작점(s=0)을 겨눈다. 학생이 너무 벗어나면(가로 3mm, 거리 5mm) 그 판은 선생이 넘겨받는다.
        """
        env = self.env
        cam = env.scene["wrist_cam"]
        mask = student_mask.clone()
        ds = env.step_dt / mdp.T_TRAVEL
        imgs, qs, progs, labels, errs = [], [], [], [], []
        took = torch.zeros(env.num_envs, dtype=torch.bool, device=self.dev)
        for k in range(1, int(env.max_episode_length) - 2):
            t = k * env.step_dt
            img = crop_gray(cam.data.output["rgb"].torch)
            q = self.q()
            moving = torch.full((env.num_envs,), float(t >= mdp.T_HOLD), device=self.dev)
            s_cur, cross, so, valid = seam_state(env)
            s_next = torch.where(moving > 0, (s_cur + ds).clamp(0, 1), torch.zeros_like(s_cur))
            target = plan_at_s(plan, s_next)
            label = ((target - q) * DQ_SCALE).clamp(-5, 5)
            if record:
                imgs.append(img.cpu())
                qs.append(q.cpu())
                progs.append(moving.cpu())
                labels.append(label.cpu())
            cmd = target
            if net is not None and mask.any():
                with torch.inference_mode():
                    dq = net(img, q, moving).clamp(-5, 5) / DQ_SCALE
                cmd = torch.where(mask.unsqueeze(-1), q + dq, target)
                if self.diag is not None:
                    tang = plan_at_s(plan, (s_cur + 0.02).clamp(0, 1)) - plan_at_s(plan, (s_cur - 0.02).clamp(0, 1))
                    tang = tang / tang.norm(dim=-1, keepdim=True).clamp(min=1e-9)
                    self.diag.append(torch.stack([
                        (label * tang).sum(-1), (dq * DQ_SCALE * tang).sum(-1),
                        (label - (label * tang).sum(-1, keepdim=True) * tang).norm(dim=-1),
                        (dq * DQ_SCALE - label).norm(dim=-1), s_cur, cross, so], -1).cpu())
            self.send(cmd)
            self.mark()
            s_cur, cross, so, valid = seam_state(env)
            errs.append(torch.stack([cross, so, s_cur], -1))
            if record:
                bad = (cross > 0.003) | (so > 0.005) | ~valid
                took |= mask & bad
                mask &= ~bad
        e = torch.stack(errs, 1)  # (E, T, 3)
        rec = (torch.cat(imgs), torch.cat(qs), torch.cat(progs), torch.cat(labels)) if record else None
        return rec, e, took


def report(label, e, dt):
    t = (torch.arange(e.shape[1]) + 1) * dt
    hold = (t >= 0.6) & (t < mdp.T_HOLD)
    move = (t >= mdp.T_HOLD) & (t <= mdp.T_HOLD + mdp.T_TRAVEL)
    for name, m in (("정지", hold), ("이동", move)):
        x = e[:, m.to(e.device)][..., :2].reshape(-1, 2) * 1000
        print(f"  {label} {name}: 가로 평균 {x[:, 0].mean():5.2f} / 95% {x[:, 0].quantile(.95):5.2f} / 최대 "
              f"{x[:, 0].max():6.2f} mm | 거리 평균 {x[:, 1].mean():5.2f} / 최대 {x[:, 1].max():5.2f} mm", flush=True)
    print(f"  {label} 끝에서 이음선 진행 평균 {e[:, -1, 2].mean() * 50:.1f} / 50 mm", flush=True)


def train(net, opt, data, epochs, dev):
    imgs, qs, progs, labels = data
    n = len(imgs)
    net.train()
    for ep in range(epochs):
        perm = torch.randperm(n)
        tot = 0.0
        for i in range(0, n - 255, 256):
            b = perm[i:i + 256]
            img = imgs[b].to(dev, non_blocking=True)
            # 밝기·대비를 조금 흔든다(조명 차이에 덜 민감하게)
            g = torch.empty(len(b), 1, 1, device=dev).uniform_(0.7, 1.3)
            o = torch.empty(len(b), 1, 1, device=dev).uniform_(-25, 25)
            img = (img.float() * g + o).clamp(0, 255)
            pred = net(img, qs[b].to(dev), progs[b].to(dev))
            loss = F.smooth_l1_loss(pred, labels[b].to(dev), beta=0.05)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step()
            tot += loss.item() * len(b)
        print(f"    학습 {ep + 1}/{epochs}: 손실 {tot / n:.4f} (데이터 {n}장)", flush=True)
    net.eval()


def main() -> int:
    cfg = WeldPipeEnvCfg()
    cfg.scene.num_envs = args.num_envs
    cfg.scene.wrist_cam = camera_cfg("newton")
    cfg.scene.spot = spot_cfg()
    cfg.events.reset_work = None
    cfg.events.reset_joints.params["position_range"] = (0.0, 0.0)
    cfg.terminations.too_close = None
    cfg.rewards.too_close = None
    torch.manual_seed(0)
    with launch_simulation(cfg.sim, args):
        from isaaclab.envs import ManagerBasedRLEnv

        env = ManagerBasedRLEnv(cfg=cfg)
        run = Runner(env)
        dev = env.device
        net = StudentNet().to(dev)
        print(f"학생 변수 {sum(p.numel() for p in net.parameters()) / 1e6:.2f}M, 토막 자리 모음 {len(run.place)}곳", flush=True)
        if args.spot_check:
            from PIL import Image

            for so in (0.0, 0.01, -0.01):
                plan = run.start(test=True)
                rgb = env.scene["wrist_cam"].data.output["rgb"].torch[0, ..., :3].cpu().numpy()
                red = (rgb[..., 0].astype(int) - rgb[..., 1].astype(int)) > 80
                ys, xs = np.nonzero(red)
                _, _, t = mdp.spot(env)
                print(f"  거리 {t[0].item() * 1000:.1f}mm: 빨간 점 픽셀 {len(xs)}개, 가운데 "
                      f"({xs.mean() if len(xs) else float('nan'):.1f}, {ys.mean() if len(ys) else float('nan'):.1f})", flush=True)
                Image.fromarray(rgb).save(SIM / "out" / "student_spot_check.png")
                break
            env.close()
            return 0
        everyone = torch.ones(env.num_envs, dtype=torch.bool, device=dev)
        if args.eval_only:
            net.load_state_dict(torch.load(args.out, map_location=dev)["model"])
            net.eval()
        else:
            opt = torch.optim.AdamW(net.parameters(), lr=1e-3, weight_decay=1e-4)
            data = None

            def add(rec):
                nonlocal data
                data = rec if data is None else tuple(torch.cat([a, b]) for a, b in zip(data, rec))

            t0 = time.time()
            print("0회차: 선생이 몬다", flush=True)
            for i in range(args.teacher_rounds):
                plan = run.start(test=False)
                rec, e, _ = run.episode(plan, None, ~everyone, record=True)
                add(rec)
                print(f"    판 {i + 1}/{args.teacher_rounds} ({time.time() - t0:.0f}초, 데이터 {len(data[0])}장)", flush=True)
            report("선생", e, env.step_dt)
            train(net, opt, data, args.epochs + 2, dev)
            for r in range(1, args.dagger_rounds + 1):
                beta = max(0.0, 0.3 - 0.1 * (r - 1))  # 선생이 모는 환경 비율
                print(f"{r}회차(DAgger): 학생이 몬다, 선생 비율 {beta:.2f}  ({time.time() - t0:.0f}초)", flush=True)
                for _ in range(args.dagger_episodes):
                    plan = run.start(test=False)
                    mask = torch.rand(env.num_envs, device=dev) >= beta
                    rec, e, took = run.episode(plan, net, mask, record=True)
                    add(rec)
                print(f"  선생이 넘겨받은 환경 {int(took.sum())}/{int(mask.sum())}", flush=True)
                report("학생(학습 자리, 넘겨받기 전까지 포함)", e[mask], env.step_dt)
                for g in opt.param_groups:
                    g["lr"] = 1e-3 * (0.7 ** r)
                train(net, opt, data, args.epochs, dev)
            args.out.parent.mkdir(exist_ok=True)
            torch.save({"model": net.state_dict(), "crop": [144, 336, 53, 245], "dq_scale": DQ_SCALE,
                        "joints": list(weldsim.JOINTS)}, args.out)
            print(f"모델 저장 → {args.out}  (모두 {time.time() - t0:.0f}초)", flush=True)
        print("평가: 학습에 안 쓴 토막 자리, 학생 혼자", flush=True)
        if args.diag:
            run.diag = []
        es = []
        for _ in range(args.eval_episodes):
            plan = run.start(test=True)
            _, e, _ = run.episode(plan, net, everyone, record=False)
            es.append(e)
        report("학생(새 자리)", torch.cat(es), env.step_dt)
        if args.diag:
            d = torch.stack(run.diag, 1)  # (E, T*episodes, 7)
            T = d.shape[1] // args.eval_episodes
            d = torch.cat([d[:, i * T:(i + 1) * T] for i in range(args.eval_episodes)])
            print("시간  | 앞으로(선생/학생) | 옆 정답 크기 | 학생-선생 차이 | s(mm) | 가로 mm 평균/최대 | 거리 mm")
            for k in range(0, T, 10):
                x = d[:, k]
                print(f"{(k + 1) * env.step_dt:4.1f}s | {x[:, 0].mean():6.3f} / {x[:, 1].mean():6.3f} | {x[:, 2].mean():6.3f} | "
                      f"{x[:, 3].mean():6.3f} | {x[:, 4].mean() * 50:5.1f} | {x[:, 5].mean() * 1000:5.2f} / {x[:, 5].max() * 1000:6.2f} | "
                      f"{x[:, 6].mean() * 1000:5.2f}")
            fin = d[:, -1, 4] * 50
            print("끝 진행(mm) 환경별:", [round(v, 1) for v in fin.tolist()])
        env.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
