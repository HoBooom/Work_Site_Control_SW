"""용접선 따라가기 과제의 관찰·보상·끝내기 함수.

모든 위치는 각 환경의 원점 기준(m). 팔 받침이 원점에 고정돼 있어서 받침 기준과 같다.
레이저 점은 작업물 윗면(평면)과 레이저 빛줄기가 만나는 곳으로 직접 계산한다(작업물은 기울지 않는다).
쿼터니언은 Isaac Lab 3.0 순서(x, y, z, w)다.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import torch

from .workpiece import SIDE

SIM = Path(__file__).resolve().parents[2]
_FRAMES = json.loads((SIM / "model" / "weld_arm.frames.json").read_text(encoding="utf-8"))
STANDOFF = 0.06      # 레이저 끝과 표면 거리(m)
T_HOLD = 1.0         # 시작점에서 기다리는 시간(s)
T_TRAVEL = 5.0       # 이음선 끝까지 가는 시간(s). 50mm / 5s = 10 mm/s
_cache: dict = {}


def quat_xyzw_to_mat(q: torch.Tensor) -> torch.Tensor:
    x, y, z, w = q.unbind(-1)
    return torch.stack([
        torch.stack([1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], -1),
        torch.stack([2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)], -1),
        torch.stack([2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)], -1),
    ], -2)


def _local(device):
    """끝단 기준 레이저 위치·방향, 카메라 위치·축(관절 0의 MuJoCo 값에서 구한다)."""
    if device not in _cache:
        hp = torch.tensor(_FRAMES["tool_head"]["pos"], device=device)
        hR = torch.tensor(_FRAMES["tool_head"]["axes"], device=device).T
        lp = hR.T @ (torch.tensor(_FRAMES["laser"]["pos"], device=device) - hp)
        ld = hR.T @ torch.tensor(_FRAMES["laser"]["axes"][2], device=device)
        cp = hR.T @ (torch.tensor(_FRAMES["wrist_cam"]["pos"], device=device) - hp)
        cR = hR.T @ torch.tensor(_FRAMES["wrist_cam"]["axes"], device=device).T
        _cache[device] = (lp, ld, cp, cR)
    return _cache[device]


def head_pose(env):
    robot = env.scene["robot"]
    if "head_idx" not in _cache:
        _cache["head_idx"] = robot.find_bodies("tool_head")[0][0]
    pose = robot.data.body_link_pose_w.torch[:, _cache["head_idx"]]
    return pose[:, :3] - env.scene.env_origins, quat_xyzw_to_mat(pose[:, 3:7])


def laser(env):
    """레이저가 나가는 점과 방향."""
    p, R = head_pose(env)
    lp, ld, _, _ = _local(env.device)
    return p + R @ lp, R @ ld


def work_pose(env):
    """작업물 원점 위치와 z축 회전 행렬."""
    pose = env.scene["work"].data.root_link_pose_w.torch
    return pose[:, :3] - env.scene.env_origins, quat_xyzw_to_mat(pose[:, 3:7])


def progress(env) -> torch.Tensor:
    t = env.episode_length_buf.float() * env.step_dt
    return ((t - T_HOLD) / T_TRAVEL).clamp(0.0, 1.0)


def seam_target(env):
    """지금 겨눠야 할 이음선 위 점과 이음선 방향."""
    wp, wR = work_pose(env)
    s = progress(env)
    half = SIDE / 2
    local = torch.stack([-half + s * SIDE, torch.zeros_like(s), torch.full_like(s, SIDE)], -1)
    target = wp + (wR @ local.unsqueeze(-1)).squeeze(-1)
    tangent = wR[:, :, 0]
    return target, tangent


def spot(env):
    """레이저 점(작업물 윗면 위)과 유효 여부. 레이저가 아래를 향하지 않으면 유효하지 않다."""
    o, d = laser(env)
    top = work_pose(env)[0][:, 2] + SIDE
    dz = d[:, 2]
    valid = dz < -0.2
    t = ((top - o[:, 2]) / dz.clamp(max=-1e-3)).clamp(0.0, 0.5)
    return o + t.unsqueeze(-1) * d, valid, t


def spot_error(env) -> torch.Tensor:
    target, _ = seam_target(env)
    p, valid, _ = spot(env)
    err = torch.linalg.norm(p - target, dim=-1)
    return torch.where(valid, err, torch.full_like(err, 0.2))


# ---------- 관찰 ----------

def obs_spot_to_target(env) -> torch.Tensor:
    target, _ = seam_target(env)
    p, valid, _ = spot(env)
    return torch.where(valid.unsqueeze(-1), target - p, torch.zeros_like(p)).clamp(-0.1, 0.1) * 10.0


def obs_laser(env) -> torch.Tensor:
    o, d = laser(env)
    return torch.cat([o, d], -1)


def obs_seam(env) -> torch.Tensor:
    target, tangent = seam_target(env)
    return torch.cat([target, tangent, progress(env).unsqueeze(-1)], -1)


def obs_standoff_error(env) -> torch.Tensor:
    _, valid, t = spot(env)
    return torch.where(valid, t - STANDOFF, torch.zeros_like(t)).unsqueeze(-1) * 10.0


# ---------- 보상 ----------

def rew_track(env, scale: float) -> torch.Tensor:
    return torch.exp(-spot_error(env) / scale)


def rew_standoff(env) -> torch.Tensor:
    _, valid, t = spot(env)
    return torch.where(valid, (t - STANDOFF).abs(), torch.full_like(t, 0.1))


def rew_incidence(env) -> torch.Tensor:
    """표면에 수직(아래)일수록 1."""
    _, d = laser(env)
    return (-d[:, 2]).clamp(min=0.0)


def rew_spot_in_view(env) -> torch.Tensor:
    """레이저 점이 손목 카메라 화면 안(가장자리 10% 안쪽)에 있으면 1. 가림은 보지 않는다."""
    p, R = head_pose(env)
    _, _, cp, cR = _local(env.device)
    eye = p + R @ cp
    axes = R @ cR  # 열 = 카메라 x, y, z (USD 카메라: -z가 앞, +y가 위)
    sp, valid, _ = spot(env)
    rel = (axes.transpose(1, 2) @ (sp - eye).unsqueeze(-1)).squeeze(-1)
    front = -rel[:, 2]
    fov = _FRAMES["wrist_cam_local"]["fovy_deg"]
    w, h = _FRAMES["wrist_cam_local"]["resolution"]
    tan_v = math.tan(math.radians(fov) / 2) * 0.9
    tan_h = tan_v * w / h
    inside = (front > 0.01) & (rel[:, 0].abs() < tan_h * front) & (rel[:, 1].abs() < tan_v * front)
    return (inside & valid).float()


def rew_invalid(env) -> torch.Tensor:
    return (~spot(env)[1]).float()


# ---------- 끝내기 ----------

def too_close(env, margin: float = 0.015) -> torch.Tensor:
    """레이저 끝이나 끝단 원점이 작업물 윗면에 margin보다 가까우면 끝낸다(충돌 대신 쓰는 간단한 기준)."""
    o, _ = laser(env)
    p, _ = head_pose(env)
    top = work_pose(env)[0][:, 2] + SIDE
    return (o[:, 2] < top + margin) | (p[:, 2] < top + margin)
