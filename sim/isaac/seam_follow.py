"""눈(학습한 PerceptNet) + 손(역기구학)으로 이음선을 따라간다. 데이터 모으기·학습·평가를 한 파일에서.

    source ~/env_isaaclab/bin/activate
    export LD_PRELOAD=/lib/aarch64-linux-gnu/libgomp.so.1
    python sim/isaac/seam_follow.py data  --viz none        # 영상과 정답 모으기 → sim/out/percept_data.pt
    python sim/isaac/seam_follow.py train --viz none        # 눈 학습 → sim/out/percept_pipe.pt
    python sim/isaac/seam_follow.py eval  --viz none        # 학습에 안 쓴 토막 자리에서 따라가기
    python sim/isaac/seam_follow.py oracle --viz none       # 눈 대신 정답을 넣어 손(제어)만 확인
    python sim/isaac/seam_follow.py eval --show --speed 0.5 # 창에 띄워 보기(원격 데스크톱 화면에서)

설계(2026-12-03): 처음엔 학생이 관절 변화를 바로 내도록 가르쳤는데(student.py), 관절 5개라 같은 레이저 점을 내는
관절 조합이 여럿이어서 영상으로 알 수 없는 정답이 섞였다. 그래서 학습은 "영상에서 이음선이 어디 있나"만 맡고,
움직임은 역기구학(weldsim.solve_aim)으로 계산한다.

매 제어 단계(25Hz):
1. 눈: 손목 카메라 영상(레이저 점 둘레 192x192, 빨강 채널) + 관절 각 → 이음선까지 옆 거리, 거리 오차, 이음선 방향,
   시작·끝 가장자리까지 거리(모두 카메라 좌표).
2. 손: 관절 각으로 레이저 위치·방향·카메라 방향을 계산(순기구학)하고, 1의 값으로 이음선 위 다음 목표점을 정한다.
   처음 1초는 시작 가장자리를 겨누고, 그 뒤로는 이음선 방향으로 10mm/s, 끝 가장자리에서 멈춘다.
3. 목표점을 60mm 거리에서 겨누는 관절 각을 역기구학으로 풀어(지금 자세에서 이어서) 서보 목표로 보낸다.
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
parser.add_argument("mode", choices=["data", "train", "eval", "oracle", "dagger", "check"])
parser.add_argument("--task", choices=["pipe", "pin"], default="pipe", help="pipe = 사각 파이프 윗면 직선, pin = 연결핀 밴드 이음 호")
parser.add_argument("--rounds", type=int, default=3, help="dagger: 회차 수(몰기 → 데이터 보태기 → 이어서 학습)")
parser.add_argument("--finetune", action="store_true", help="train: --model 에서 이어서 학습")
parser.add_argument("--num_envs", type=int, default=32)
parser.add_argument("--data_steps", type=int, default=6000, help="data: 단계 수(장면 수 = 단계 x 환경)")
parser.add_argument("--epochs", type=int, default=20)
parser.add_argument("--episodes", type=int, default=2, help="eval/oracle: 판 수")
parser.add_argument("--start_noise", type=float, default=1.0, help="출발 자세 관절 흔들기(도). 1°는 레이저 점이 약 5mm 움직인다")
parser.add_argument("--start_s", type=float, default=0.1, help="출발 자리(이음선 위 0~1). 데모에서 작업자가 점을 토막 위에 맞춰 놓는 것을 흉내")
parser.add_argument("--data", type=Path, default=None, help="기본 sim/out/percept_data_<task>.pt")
parser.add_argument("--model", type=Path, default=None, help="기본 sim/out/percept_<task>.pt")
parser.add_argument("--show", action="store_true")
parser.add_argument("--dr", action="store_true", help="영상 무작위화(연기·아크·조명) 판: 학습 때 영상을 흔들고, 눈이 '점이 보이나'도 낸다")
parser.add_argument("--smoke", type=float, default=None, help="eval: 연기 세기 0~1을 영상에 입힌다")
parser.add_argument("--arc", type=float, default=None, help="eval: 아크 불빛 세기 0~1을 영상에 입힌다")
parser.add_argument("--p_each", type=float, default=0.5, help="--dr 학습: 연기·아크를 입힐 확률(항목마다)")
parser.add_argument("--ema", type=float, default=0.0, help="눈의 출력을 앞 장과 섞는 비율(0 = 끔). 아크 불빛에 흔들리는 판단을 부드럽게")
parser.add_argument("--trace", type=int, nargs="*", default=[], help="이 환경 번호들의 시간별 상태를 찍는다")
parser.add_argument("--speed", type=float, default=0.5)
add_launcher_args(parser)
args = parser.parse_args()
_dr = "_dr" if args.dr else ""
args.data = args.data or SIM / "out" / f"percept_data_{args.task}{_dr}.pt"
args.model = args.model or SIM / "out" / f"percept_{args.task}{_dr}.pt"

import numpy as np  # noqa: E402
import torch  # noqa: E402
import torch.nn.functional as F  # noqa: E402

import weldsim  # noqa: E402
from weld_tasks import mdp  # noqa: E402
from weld_tasks.cameras import camera_cfg  # noqa: E402
from weld_tasks.pipe_env_cfg import WeldPipeEnvCfg  # noqa: E402
from weld_tasks.geom import make as make_geom  # noqa: E402
from weld_tasks.seam_util import cam_rot, plan_at_s, spot_cfg  # noqa: E402
from weld_tasks.student_net import CROP, PerceptNet, cam_intrinsics, crop_gray  # noqa: E402

SPEED = 0.010          # 이음선 따라가는 속도(m/s). 연결핀은 끝단이 관 둘레를 크게 돌아야 해서 PIN_SPEED
PIN_SPEED = float(__import__("os").environ.get("PIN_SPEED", "0.003"))  # 5mm/s는 최대 1.4mm, 3mm/s는 0.64mm(눈=정답, 2026-12-03)
RAMP = 0.5             # 출발할 때 이 시간(s) 동안 속도를 0에서 천천히 올린다(갑자기 출발하면 서보가 늦어 점이 튄다)
MAX_STEP = 0.003       # 한 단계에 목표점을 지금 레이저 점에서 옮기는 최대 거리(m)
SPOT_MIN_PX = 15       # 잘라 낸 영상에서 밝은(빨강 SPOT_LEVEL 이상) 픽셀이 이보다 적으면 레이저 점이 안 보인다고 보고 멈춘다
LOST_FRAMES = 25       # 이만큼(1초) 연속 점이 안 보이면 그 판을 멈춘다. 그보다 짧으면 기다렸다 이어 간다
SPOT_LEVEL = 210       # 표면은 가장 밝아도 빨강 195(연결핀 윗면), 사각 파이프는 170 안팎(2026-12-03 확인)
TURN = float(__import__("os").environ.get("PIN_TURN", "0.05"))  # 연결핀: 한 단계에 법선 쪽으로 돌리는 비율
KI = float(__import__("os").environ.get("SEAM_KI", "0.2"))  # 옆 오차 적분 이득(한 단계에 옆 오차의 이 비율을 모은다)
TILT_DEG = float(__import__("os").environ.get("PIN_TILT", "0"))  # 연결핀: 밴드 반대쪽에서 기울어 들어오는 각
DZ = float(__import__("os").environ.get("WORK_DZ", "0.015"))  # 데이터: 작업물 높이 흔들기(m)
EDGE_IN = 0.003        # 시작·끝을 가장자리에서 이만큼 안쪽으로(레이저 점이 토막 밖으로 나가 안 보이는 일을 막는다)
GEOM = make_geom(args.task)
# 정답 → 학습 값(mm는 /10). 연결핀은 법선 3개가 더 있다
SCALE = torch.tensor([0.1, 0.1, 0.1, 0.1, 1, 1, 1, 0.1, 0.1, 1, 1, 1])[:GEOM.n_out]
WEIGHT = torch.tensor([3.0, 3.0, 1.0, 3.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0])[:GEOM.n_out]
N_HEAD = GEOM.n_out + (1 if args.dr else 0)   # --dr: 마지막 하나 = 레이저 점이 보이나(로짓)
SCALE_HEAD = torch.cat([SCALE, torch.ones(N_HEAD - GEOM.n_out)])
SMOKE_HIDE, ARC_HIDE = 0.85, 150.0  # 점 자리 연기 진하기·아크 밝기가 이 이상이면 "안 보인다"로 가르친다


class Arm:
    def __init__(self, env, placements):
        self.env = env
        self.dev = env.device
        lib = np.load(SIM / "out" / f"ik_plans_{args.task}.npz")
        self.place = torch.tensor(lib["place"], dtype=torch.float32, device=self.dev)
        self.plans = torch.tensor(lib["q"], dtype=torch.float32, device=self.dev)
        n = len(self.place)
        perm = torch.randperm(n, generator=torch.Generator().manual_seed(0))
        self.pool = perm[: int(n * 0.9)] if placements == "train" else perm[int(n * 0.9):]
        self.robot = env.scene["robot"]
        self.order = [self.robot.joint_names.index(j) for j in weldsim.JOINTS]
        self.default = self.robot.data.default_joint_pos.torch[:, self.order]
        self.act = torch.zeros(env.num_envs, env.action_manager.total_action_dim, device=self.dev)
        weldsim.LIMIT_MARGIN = math.radians(8.0)
        self.tgt_prev = None
        self.side_int = None
        self.mj = weldsim.Scene.load("scene_pipe")  # 순기구학·역기구학용(팔 부분만 쓴다)

    def q(self):
        return self.robot.data.joint_pos.torch[:, self.order]

    def send(self, q_target):
        self.act[:, self.order] = (q_target - self.default) / 0.5
        self.env.step(self.act)

    def place_work(self, idx, dz=None):
        """dz(m, 환경마다): 작업물을 위아래로 옮긴다(데이터 모을 때 거리 60mm ± 15mm를 고루 보이려고)."""
        env = self.env
        x, y, yaw = self.place[idx, 0], self.place[idx, 1], torch.deg2rad(self.place[idx, 2])
        pose = torch.zeros(env.num_envs, 7, device=self.dev)
        pose[:, 0], pose[:, 1] = x, y
        if dz is not None:
            pose[:, 2] = dz
        pose[:, :3] += env.scene.env_origins
        pose[:, 5], pose[:, 6] = torch.sin(yaw / 2), torch.cos(yaw / 2)
        env.scene["work"].write_root_pose_to_sim(pose)

    def set_q(self, q5):
        full = self.robot.data.joint_pos.torch.clone()
        full[:, self.order] = q5
        self.robot.write_joint_position_to_sim(full)
        self.robot.write_joint_velocity_to_sim(torch.zeros_like(full))
        self.robot.set_joint_position_target(full)

    def start(self, noise_deg):
        self.tgt_prev = None
        self.side_int = None
        self.env.reset()
        idx = self.pool[torch.randint(len(self.pool), (self.env.num_envs,))].to(self.dev)
        self.place_work(idx)
        plan = self.plans[idx]
        q0 = plan_at_s(plan, torch.full((self.env.num_envs,), args.start_s, device=self.dev))
        q0 = q0 + torch.deg2rad(torch.empty_like(q0).uniform_(-noise_deg, noise_deg))
        self.set_q(q0)
        self.send(q0)
        GEOM.mark(self.env)
        return plan

    def image(self):
        return crop_gray(self.env.scene["wrist_cam"].data.output["rgb"].torch)

    def control(self, y_mm, moving, t_move=None):
        """눈의 출력(카메라 좌표, mm) → 다음 관절 목표. 순기구학 값(레이저·카메라 자세)은 Isaac에서 읽는다
        (MuJoCo와 0.000mm로 같음을 확인했다. 실물에서는 MuJoCo 순기구학을 쓴다)."""
        env = self.env
        o, d = mdp.laser(env)
        Rc = cam_rot(env)
        side = (Rc @ (y_mm[:, 0:3] / 1000).unsqueeze(-1)).squeeze(-1)
        spot = o + (mdp.STANDOFF + y_mm[:, 3:4] / 1000) * d
        seam_pt = spot + side
        # 적분: 서보가 늦어 생기는 한쪽으로 치우친 옆 오차를 모아서 목표를 그만큼 더 민다(최대 2mm)
        if self.side_int is None:
            self.side_int = torch.zeros_like(side)
        self.side_int = (self.side_int + KI * side).clamp(-0.002, 0.002)
        tan = (Rc @ y_mm[:, 4:7].unsqueeze(-1)).squeeze(-1)
        if GEOM.name == "pipe":
            tan[:, 2] = 0.0   # 윗면은 수평
            normal = torch.tensor([0.0, 0.0, 1.0], device=self.dev).expand_as(tan)
            gain = 0.0
        else:
            n_est = (Rc @ y_mm[:, 9:12].unsqueeze(-1)).squeeze(-1)
            n_est = n_est / n_est.norm(dim=-1, keepdim=True).clamp(min=1e-6)
            # 둥근 면: 레이저 방향을 표면 법선 쪽으로 한 단계에 TURN 만큼만 돌린 방향을 목표로 준다
            # (한 번에 법선까지 돌리면 팔이 크게 움직여 레이저 점이 튄다. 2026-12-03 확인)
            # 관 둘레 방향: 법선 쪽으로 조금씩. 축 방향: 밴드 반대쪽에서 TILT 만큼 기울어 들어오게(이음선이 밴드 옆면에서
            # 0.5mm라 빛이 밴드 모서리를 스치면 관과 밴드를 번갈아 맞는다. 2026-12-03 확인).
            # axis = 방향 x 법선 = 밴드에서 멀어지는 쪽(밴드 오른쪽 이음 기준)
            t_est = (Rc @ y_mm[:, 4:7].unsqueeze(-1)).squeeze(-1)
            axis = torch.linalg.cross(t_est, n_est)
            axis = axis / axis.norm(dim=-1, keepdim=True).clamp(min=1e-6)
            d_ax = (d * axis).sum(-1, keepdim=True)
            d_pl = d - d_ax * axis
            want_pl = d_pl + TURN * (-n_est * d_pl.norm(dim=-1, keepdim=True) - d_pl)
            want_pl = want_pl / want_pl.norm(dim=-1, keepdim=True).clamp(min=1e-6)
            ax_goal = -math.sin(math.radians(TILT_DEG))
            ax_new = d_ax + TURN * (ax_goal - d_ax)
            want = want_pl * (1 - ax_new ** 2).clamp(min=0).sqrt() + ax_new * axis
            normal = -want / want.norm(dim=-1, keepdim=True).clamp(min=1e-6)
            gain = 0.3
        tan = tan / tan.norm(dim=-1, keepdim=True).clamp(min=1e-6)
        d0, d1 = y_mm[:, 7:8] / 1000, y_mm[:, 8:9] / 1000
        # 이음선 따라 진행은 이전 목표에서 한 칸(SPEED x dt)씩 앞으로 보낸다(지금 실제 자리에서 한 칸 앞으로 하면
        # 서보가 조금만 늦어도 실제 속도가 크게 줄었다. 2026-12-03 연결핀에서 확인). 옆·거리는 눈으로 매번 바로잡는다
        if self.tgt_prev is None:
            self.tgt_prev = seam_pt.clone()
        v = PIN_SPEED if GEOM.name == "pin" else SPEED
        if t_move is not None:   # 환경마다(기다린 시간을 뺀) 출발 뒤 시간으로 속도를 천천히 올린다
            tm = torch.as_tensor(t_move, dtype=torch.float32, device=self.dev).reshape(-1, 1)
            v = v * (tm / RAMP).clamp(0.0, 1.0)
        base = self.tgt_prev + (v * env.step_dt) * tan
        along_move = ((base - seam_pt) * tan).sum(-1, keepdim=True)
        along_move = torch.minimum(along_move, (d1 - EDGE_IN).clamp(min=0.0))
        step_along = torch.where(moving, along_move, EDGE_IN - d0)
        self.tgt_prev = (seam_pt + step_along * tan).clone()
        target = self.tgt_prev + self.side_int
        move = target - spot
        n = move.norm(dim=-1, keepdim=True)
        target = spot + move * (MAX_STEP / n.clamp(min=MAX_STEP))
        q_now = self.q().cpu().numpy()
        tgt = target.cpu().numpy()
        nrm = normal.cpu().numpy()
        out = np.empty_like(q_now)
        for i in range(env.num_envs):
            # 지금 자세에서 가장 적게 움직이는 풀이(수직 맞추기·손목 회전 당기기 끔). 자세는 계획(역기구학 모음)에서
            # 이미 좋은 것으로 시작하므로 이음선 50mm 동안은 크게 바뀌지 않는다
            a = weldsim.solve_aim(self.mj, tgt[i], nrm[i], mdp.STANDOFF, seed=q_now[i], iters=40,
                                  roll=float(q_now[i, 4]), direction_gain=gain, roll_gain=0.0, lock_roll=True)
            out[i] = a.q
        return torch.tensor(out, dtype=torch.float32, device=self.dev)


def spot_uv(env):
    """레이저 점의 잘라 낸 영상 속 픽셀(u, v). 카메라 해상도·화각은 frames.json, 자르기 CROP."""
    from weld_tasks.student_net import CROP, cam_intrinsics
    sp, _, _ = GEOM.spot(env)
    p, R = mdp.head_pose(env)
    _, _, cp, cR = mdp._local(env.device)
    rel = ((R @ cR).transpose(1, 2) @ (sp - (p + R @ cp)).unsqueeze(-1)).squeeze(-1)
    w, h, f = cam_intrinsics()
    z = (-rel[:, 2]).clamp(min=1e-4)
    return torch.stack([w / 2 + f * rel[:, 0] / z - CROP[2], h / 2 - f * rel[:, 1] / z - CROP[0]], -1)


def new_rec():
    return {"img": [], "q": [], "y": [], "vis": [], "uv": []}


def add_rec(rec, env, img, q, lab, keep):
    rec["img"].append(img[keep].cpu())
    rec["q"].append(q[keep].cpu())
    rec["y"].append(lab[keep].cpu())
    rec["vis"].append(GEOM.visible(env)[keep].cpu())
    rec["uv"].append(spot_uv(env)[keep].cpu())


def run_episode(arm, eye, view=None, rec=None):
    """eye(img, q) → 카메라 좌표 mm 9개. 오차 기록 (E, T, 3: 가로, 거리, s). rec(리스트 3개)를 주면 영상·관절·정답을 모은다."""
    env = arm.env
    arm.start(args.start_noise)
    errs = []
    lost = torch.zeros(env.num_envs, dtype=torch.bool, device=arm.dev)
    miss = torch.zeros(env.num_envs, dtype=torch.long, device=arm.dev)
    paused = torch.zeros(env.num_envs, dtype=torch.long, device=arm.dev)
    hold_q = arm.q()
    y_f = None
    for k in range(1, int(env.max_episode_length) - 2):
        t = k * env.step_dt
        moving = torch.full((env.num_envs, 1), t >= mdp.T_HOLD, device=arm.dev)
        img, q = arm.image(), arm.q()
        seen_img = img
        if args.smoke is not None or args.arc is not None:   # 연기·아크를 입힌 영상을 눈에 준다
            from weld_tasks.augment import corrupt
            seen_img, _, _ = corrupt(img, smoke=args.smoke or 0.0, arc=args.arc or 0.0)
        y = eye(seen_img, q)
        if args.ema > 0:   # 앞 장 판단과 섞는다(레이저 점이 보인다고 판단한 장만 섞어 넣는다)
            if y_f is None:
                y_f = y.clone()
            ok = (torch.sigmoid(y[:, GEOM.n_out]) > 0.5).unsqueeze(-1) if y.shape[1] > GEOM.n_out else torch.ones_like(y[:, :1], dtype=torch.bool)
            y_f = torch.where(ok, args.ema * y_f + (1 - args.ema) * y, y_f)
            y = torch.cat([y_f[:, :GEOM.n_out], y[:, GEOM.n_out:]], -1)
        if rec is not None:
            lab, valid = GEOM.labels(env)
            add_rec(rec, env, img, q, lab, valid & (lab[:, 3].abs() < 15))
        if args.dr and y.shape[1] > GEOM.n_out:
            seen = torch.sigmoid(y[:, GEOM.n_out]) > 0.5          # 눈이 판단한 "점이 보이나"
        elif args.dr:
            seen = GEOM.visible(env)                               # 눈=정답일 때
        else:
            seen = (img > SPOT_LEVEL).flatten(1).sum(-1) >= SPOT_MIN_PX
        miss = torch.where(seen, torch.zeros_like(miss), miss + 1)
        lost |= miss >= LOST_FRAMES
        # 안전: 점이 안 보이면 그 자리에서 기다리고(연기·아크는 잠깐 지나가는 일이 많다), 다시 보이면 이어 간다.
        # LOST_FRAMES 장 연속 안 보이면 그 판은 멈춘다. 기다리는 동안 진행 목표·적분은 그대로 둔다
        wait = (miss > 0) | lost
        prev_tgt = None if arm.tgt_prev is None else arm.tgt_prev.clone()
        prev_int = None if arm.side_int is None else arm.side_int.clone()
        cmd = arm.control(y, moving, t - mdp.T_HOLD - paused.float() * env.step_dt)
        if prev_tgt is not None:
            arm.tgt_prev = torch.where(wait.unsqueeze(-1), prev_tgt, arm.tgt_prev)
            arm.side_int = torch.where(wait.unsqueeze(-1), prev_int, arm.side_int)
        cmd = torch.where(wait.unsqueeze(-1), hold_q, cmd)
        hold_q = torch.where(wait.unsqueeze(-1), hold_q, q)
        paused += wait.long()
        arm.send(cmd)
        GEOM.mark(env)
        s, cross, so, valid = GEOM.state(env)
        errs.append(torch.stack([cross, so, s], -1))
        for i in (range(env.num_envs) if args.trace == [-1] else args.trace):
            if (args.trace == [-1] and cross[i] > 0.001) or (args.trace != [-1] and (k % 3 == 0 or cross[i] > 0.003)):
                print(f"    [{i}] t {t:4.2f} s {s[i] * 50:5.1f}mm 가로 {cross[i] * 1000:6.2f} 거리 {so[i] * 1000:6.2f} "
                      f"관절 {[round(math.degrees(v), 1) for v in arm.q()[i].tolist()]} 눈 {[round(v, 2) for v in y[i].tolist()]}",
                      flush=True)
        if view is not None and not view.frame(t, cross[0].item() * 1000, args.speed,
                                               eye_img=seen_img[0], eye_seen=bool(seen[0])):
            break
    run_episode.lost.append(lost.cpu())
    run_episode.paused.append(paused.float().cpu() / max(1, k))
    return torch.stack(errs, 1)


run_episode.lost = []
run_episode.paused = []


def report(label, e, dt):
    t = (torch.arange(e.shape[1]) + 1) * dt
    hold = (t >= 0.6) & (t < mdp.T_HOLD)
    move = t >= mdp.T_HOLD + 0.2   # 출발 뒤 끝까지(끝에 닿으면 그 자리를 겨누고 있다)
    for name, m in (("정지(시작점)", hold), ("이동(이음선)", move)):
        x = e[:, m.to(e.device)][..., :2].reshape(-1, 2) * 1000
        print(f"  {label} {name}: 가로 평균 {x[:, 0].mean():5.2f} / 95% {x[:, 0].quantile(.95):5.2f} / 최대 "
              f"{x[:, 0].max():6.2f} mm | 거리 평균 {x[:, 1].mean():5.2f} / 최대 {x[:, 1].max():5.2f} mm", flush=True)
    mx = (e[:, move.to(e.device), 0].max(1).values * 1000)
    worst = mx.argsort(descending=True)[:4]
    print(f"  {label} 가장 나쁜 판(번호: 이동 중 가로 최대 mm, 끝 진행 mm): "
          + ", ".join(f"{int(i)}: {mx[i]:.1f}, {e[i, -1, 2] * 50:.1f}" for i in worst), flush=True)
    print(f"  {label} 판 비율: 이동 중 가로 최대 0.5mm 이하 {(mx <= 0.5).float().mean() * 100:.0f}%, "
          f"1mm 이하 {(mx <= 1).float().mean() * 100:.0f}%, 3mm 넘음 {(mx > 3).float().mean() * 100:.0f}%", flush=True)
    if run_episode.lost:
        lost = torch.cat(run_episode.lost)
        pz = torch.cat(run_episode.paused)
        print(f"  {label} 레이저 점을 {LOST_FRAMES}장 연속 놓쳐 멈춘 판 {int(lost.sum())}/{len(lost)}, "
              f"점이 안 보여 기다린 시간 평균 {pz.mean() * 100:.0f}%", flush=True)
        run_episode.lost.clear()
        run_episode.paused.clear()
    fin = e[:, -1, 2] * 50
    print(f"  {label} 끝 진행: 평균 {fin.mean():.1f} / 최소 {fin.min():.1f} / 50 mm", flush=True)


def collect(arm):
    """눈 학습 데이터. 20단계마다 토막 자리·출발 자세를 새로 놓고(순간이동은 비싸서 가끔만), 그 사이에는
    이음선 위 위치 s를 훑으며 계획 자세에 천천히 바뀌는 흔들기를 더한 목표를 서보로 보낸다."""
    env = arm.env
    rec = new_rec()
    t0 = time.time()
    seg = 20
    for k in range(args.data_steps):
        if k % seg == 0:
            idx = arm.pool[torch.randint(len(arm.pool), (env.num_envs,))].to(arm.dev)
            # 절반은 높이 그대로, 절반은 ±DZ 안에서 위아래로(실물에서 14mm 가까워지자 눈이 틀렸다. 2026-12-03)
            dz = torch.empty(env.num_envs, device=arm.dev).uniform_(-DZ, DZ)
            dz = torch.where(torch.rand(env.num_envs, device=arm.dev) < 0.5, dz, torch.zeros_like(dz))
            arm.place_work(idx, dz)
            plan = arm.plans[idx]
            s0 = torch.empty(env.num_envs, device=arm.dev).uniform_(*GEOM.s_range)
            ds = torch.empty(env.num_envs, device=arm.dev).uniform_(-0.03, 0.03)
            amp = torch.rand(env.num_envs, 1, device=arm.dev)  # 이음선 위·근처를 많이
            j0 = torch.empty(env.num_envs, 5, device=arm.dev).uniform_(-1, 1) * amp
            j1 = torch.empty(env.num_envs, 5, device=arm.dev).uniform_(-1, 1) * amp
            j0[:, 4] *= 3.0
            j1[:, 4] *= 3.0
            arm.set_q(plan_at_s(plan, s0.clamp(0, 1)) + torch.deg2rad(j0))
        f = (k % seg) / seg
        s = s0 + ds * (k % seg)
        q = plan_at_s(plan, s.clamp(0, 1)) + torch.deg2rad(j0 * (1 - f) + j1 * f)
        arm.send(q)
        GEOM.mark(env)
        y, valid = GEOM.labels(env)
        keep = valid & (y[:, 3].abs() < 20)
        if k % seg >= 2:  # 순간이동 직후 흔들림은 뺀다
            add_rec(rec, env, arm.image(), arm.q(), y, keep)
        if (k + 1) % 500 == 0:
            print(f"  {k + 1}/{args.data_steps} 단계, {sum(len(i) for i in rec['img'])}장, {time.time() - t0:.0f}초", flush=True)
    data = {k: torch.cat(v) for k, v in rec.items()}
    torch.save(data, args.data)
    y = data["y"]
    print(f"저장 → {args.data}  {len(y)}장. 옆 거리 |평균| {y[:, :3].norm(dim=-1).mean():.2f}mm, "
          f"거리 오차 |평균| {y[:, 3].abs().mean():.2f}mm", flush=True)


def train_eye(dev):
    data = torch.load(args.data)
    img, q, y = data["img"], data["q"], data["y"] * SCALE
    vis_all = data.get("vis")
    uv_all = data.get("uv")
    n = len(img)
    perm = torch.randperm(n, generator=torch.Generator().manual_seed(0))
    val, tr = perm[: n // 20], perm[n // 20:]
    net = PerceptNet(N_HEAD).to(dev)
    if args.finetune and args.model.exists():
        net.load_state_dict(torch.load(args.model, map_location=dev)["model"])
    opt = torch.optim.AdamW(net.parameters(), lr=1e-3, weight_decay=1e-4)
    steps = args.epochs * (len(tr) // 256)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=1e-3, total_steps=steps)
    w = WEIGHT.to(dev)
    t0 = time.time()
    for ep in range(args.epochs):
        net.train()
        p = tr[torch.randperm(len(tr))]
        for i in range(0, len(p) - 255, 256):
            b = p[i:i + 256]
            if args.dr:   # 연기·아크·조명·스패터를 무작위로 입히고, 점이 가려졌으면 "안 보임"으로 가르친다
                from weld_tasks.augment import corrupt
                x, a_sp, g_sp = corrupt(img[b].to(dev, non_blocking=True), uv_all[b].to(dev), p_each=args.p_each)
                vis = vis_all[b].to(dev) & (a_sp < SMOKE_HIDE) & (g_sp < ARC_HIDE)
                out = net(x, q[b].to(dev))
                reg = (F.smooth_l1_loss(out[:, :GEOM.n_out], y[b].to(dev), reduction="none", beta=0.05) * w).mean(-1)
                m = vis.float()
                loss = (reg * m).sum() / m.sum().clamp(min=1) + 0.2 * F.binary_cross_entropy_with_logits(out[:, -1], m)
            else:
                x = img[b].to(dev, non_blocking=True).float()
                g = torch.empty(len(b), 1, 1, device=dev).uniform_(0.7, 1.3)
                o = torch.empty(len(b), 1, 1, device=dev).uniform_(-25, 25)
                x = (x * g + o + torch.randn_like(x) * 3).clamp(0, 255)
                loss = (F.smooth_l1_loss(net(x, q[b].to(dev)), y[b].to(dev), reduction="none", beta=0.05) * w).mean()
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step()
            sched.step()
        net.eval()
        with torch.no_grad():
            pr = torch.cat([net(img[val[i:i + 512]].to(dev), q[val[i:i + 512]].to(dev))[:, :GEOM.n_out].cpu()
                            for i in range(0, len(val), 512)]) / SCALE
        gt = y[val] / SCALE
        if args.dr:   # 깨끗한 영상에서 점이 보이는 것만 재고, 흔든 영상에서 "보이나" 맞힌 비율도 잰다
            vv = vis_all[val]
            pr, gt = pr[vv], gt[vv]
            from weld_tasks.augment import corrupt
            gen = torch.Generator(device=dev).manual_seed(0)
            hit = []
            with torch.no_grad():
                for i in range(0, min(len(val), 8192), 512):
                    bb = val[i:i + 512]
                    xa, a_sp, g_sp = corrupt(img[bb].to(dev), uv_all[bb].to(dev), p_each=0.5, gen=gen)
                    want = vis_all[bb].to(dev) & (a_sp < SMOKE_HIDE) & (g_sp < ARC_HIDE)
                    got = net(xa, q[bb].to(dev))[:, -1] > 0
                    hit.append((got == want).float().cpu())
            print(f"    흔든 영상에서 '점이 보이나' 맞힘 {torch.cat(hit).mean() * 100:.1f}%", flush=True)
        e = (pr - gt).abs()
        ang = torch.rad2deg(torch.acos((F.normalize(pr[:, 4:7], dim=-1) * gt[:, 4:7]).sum(-1).clamp(-1, 1)))
        print(f"  {ep + 1}/{args.epochs} ({time.time() - t0:.0f}초) 검증: 옆 거리 오차 {(pr[:, :3] - gt[:, :3]).norm(dim=-1).mean():.3f}mm"
              f"(95% {(pr[:, :3] - gt[:, :3]).norm(dim=-1).quantile(.95):.3f}), 거리 {e[:, 3].mean():.3f}mm, "
              f"방향 {ang.mean():.2f}°, 가장자리 {e[:, 7:9].mean():.2f}mm", flush=True)
    torch.save({"model": net.state_dict(), "crop": list(CROP), "image": list(cam_intrinsics()[:2]), "scale": SCALE.tolist(),
                "outputs": "side_cam(3) mm, standoff_err mm, tangent_cam(3), d_start mm, d_end mm"
                + (", normal_cam(3)" if GEOM.n_out == 12 else "") + (", visible_logit" if args.dr else ""),
                "task": args.task, "n_out": GEOM.n_out, "dr": args.dr}, args.model)
    print(f"저장 → {args.model}", flush=True)


def dagger(env):
    """눈에 대한 DAgger: 지금 눈으로 몰면서 만난 영상에 정답을 달아 데이터에 보태고, 이어서 학습한다(학습 자리만)."""
    arm = Arm(env, "train")
    scale = SCALE_HEAD.to(env.device)
    for r in range(args.rounds):
        net = PerceptNet(N_HEAD).to(env.device)
        net.load_state_dict(torch.load(args.model, map_location=env.device)["model"])
        net.eval()

        def eye(img, q):
            with torch.inference_mode():
                return net(img, q) / scale
        rec = new_rec()
        es = []
        for _ in range(args.episodes):
            if args.dr:   # 연기·아크 세기를 판마다 무작위로(몰면서 만나는 상태를 넓힌다)
                args.smoke, args.arc = float(torch.rand(1)) * 0.7, float(torch.rand(1)) * 0.7
            es.append(run_episode(arm, eye, rec=rec))
        args.smoke = args.arc = None
        print(f"{r + 1}회차 몰기(학습 자리):", flush=True)
        report("눈=학습", torch.cat(es), env.step_dt)
        data = torch.load(args.data)
        new = {k: torch.cat(v) for k, v in rec.items()}
        data = {k: torch.cat([data[k], new[k]]) for k in data}
        torch.save(data, args.data)
        print(f"  데이터 {len(new['y'])}장 보탬 → 모두 {len(data['y'])}장", flush=True)
        args.finetune = True
        train_eye(env.device)
    env.close()
    return 0


def main() -> int:
    if args.mode == "train":
        train_eye("cuda:0")
        return 0
    cfg = WeldPipeEnvCfg()
    cfg.scene.num_envs = 1 if args.show else args.num_envs
    cfg.scene.wrist_cam = camera_cfg("newton")
    cfg.scene.spot = spot_cfg()
    v = PIN_SPEED if GEOM.name == "pin" else SPEED
    cfg.episode_length_s = max(cfg.episode_length_s, mdp.T_HOLD + RAMP + GEOM.length / v + 0.8)
    if GEOM.usd() is not None:
        cfg.scene.work.spawn.usd_path = str(GEOM.usd())
    cfg.events.reset_work = None
    cfg.events.reset_joints.params["position_range"] = (0.0, 0.0)
    cfg.terminations.too_close = None
    cfg.rewards.too_close = None
    if args.show:
        from weld_tasks.view import add_cameras
        add_cameras(cfg)
    torch.manual_seed(1)
    with launch_simulation(cfg.sim, args):
        from isaaclab.envs import ManagerBasedRLEnv

        env = ManagerBasedRLEnv(cfg=cfg)
        if args.mode == "data":
            collect(Arm(env, "train"))
            env.close()
            return 0
        if args.mode == "dagger":
            return dagger(env)
        if args.mode == "check":   # 시작 자세에서 영상 한 장과 계산값(레이저 점 자리, 정답)을 본다
            from PIL import Image
            arm = Arm(env, "test")
            arm.start(args.start_noise if args.trace else 0.0)   # --trace 를 주면 평가와 같은 출발 흔들기
            for _ in range(3):
                arm.send(arm.q())
            sp, valid, t = GEOM.spot(env)
            lab, _ = GEOM.labels(env)
            st = GEOM.state(env)
            rgb = env.scene["wrist_cam"].data.output["rgb"].torch[0, ..., :3].cpu().numpy()
            print(f"유효 {valid[:4].tolist()}, 거리 {(t[:4] * 1000).tolist()}, 상태 s {st[0][:4].tolist()} 가로 {(st[1][:4] * 1000).tolist()}")
            print(f"정답 0번 {[round(v, 2) for v in lab[0].tolist()]}, 밝은 픽셀 {(arm.image() > 240).flatten(1).sum(-1)[:4].tolist()}")
            n_bright = (arm.image() > SPOT_LEVEL).flatten(1).sum(-1)
            print(f"모든 환경: 빨강 {SPOT_LEVEL} 넘는 픽셀 {n_bright.tolist()}, 잘라 낸 영상 속 레이저 점 {spot_uv(env).round().int().tolist()}")
            from PIL import Image as _I
            _I.fromarray(arm.image()[0].cpu().numpy()).save(SIM / "out" / f"check_{args.task}_crop.png")
            for i in args.trace if args.trace != [-1] else []:
                _I.fromarray(env.scene["wrist_cam"].data.output["rgb"].torch[i, ..., :3].cpu().numpy()).save(SIM / "out" / f"check_{args.task}_env{i}.png")
                print(f"  환경 {i}: 밝은 픽셀 {int(n_bright[i])}, 점 {spot_uv(env)[i].round().tolist()}, 유효 {bool(valid[i])}, 거리 {t[i].item() * 1000:.1f}mm")
            out = SIM / "out" / f"check_{args.task}.png"
            Image.fromarray(rgb).save(out)
            print(f"영상 → {out}")
            env.close()
            return 0
        arm = Arm(env, "test")
        if args.mode == "oracle":
            def eye(img, q):
                return GEOM.labels(env)[0]
        else:
            net = PerceptNet(N_HEAD).to(env.device)
            net.load_state_dict(torch.load(args.model, map_location=env.device)["model"])
            net.eval()
            scale = SCALE_HEAD.to(env.device)

            def eye(img, q):
                with torch.inference_mode():
                    return net(img, q) / scale
        view = None
        if args.show:
            from weld_tasks.view import Viewer
            view = Viewer(env, f"눈+역기구학 {args.task} ({args.mode}, 속도 x{args.speed}) - 창을 닫으면 끝", geom=GEOM)
        es = []
        for ep in range(10**9 if args.show else args.episodes):
            if view is not None and view.closed:
                break
            t0 = time.time()
            es.append(run_episode(arm, eye, view))
            print(f"  판 {ep + 1} ({time.time() - t0:.0f}초)", flush=True)
        report("눈=정답" if args.mode == "oracle" else "눈=학습", torch.cat(es), env.step_dt)
        if view is not None:
            view.close()
        env.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
