"""작업물마다 다른 계산을 한곳에: 레이저 점이 맺히는 자리, 이음선 기준 오차, 눈(PerceptNet)의 정답.

- PipeGeom: 사각 파이프 윗면 직선(기존 mdp·seam_util 함수를 그대로 쓴다).
- PinGeom: 연결핀 밴드 오른쪽 이음 원의 호. 레이저 빛줄기와 관·밴드(원기둥)·밴드 옆면(고리 평면)의 교점을 직접 푼다.

작업물 좌표(작업물 원점 기준). 연결핀: 축은 y 방향, 축 높이 PIN_Z, 원 위의 각 θ는 위쪽 0°, 팔 쪽(-x) 음수,
점 = (r sinθ, SEAM_Y, PIN_Z + r cosθ). 호는 θ가 커지는 쪽으로 따라간다.
연결핀의 오차·정답은 빛줄기 기준(빛줄기와 이음선 점 사이 최단 거리, 빛줄기를 따라 잰 거리)이다. 이음선이 밴드 옆면에서
0.5mm라 빛이 밴드 모서리를 스치면 처음 닿는 곳이 밴드 윗면(이음선에서 약 3mm)으로 튀기 때문이다.
눈의 정답(카메라 좌표, mm): 0-2 레이저 점 → 가장 가까운 이음선 점, 3 거리 오차, 4-6 이음선 방향, 7-8 시작·끝까지 거리,
(연결핀만) 9-11 표면 법선. 둥근 면을 따라 레이저 방향도 돌려야 해서 법선을 함께 낸다.
"""

from __future__ import annotations

import math
from pathlib import Path

import torch

from . import mdp
from .seam_util import EDGE_CLIP, cam_rot, mark_spot, percept_labels, seam_state, spot_on_top
from .workpiece import COLLAR_R, COLLAR_W, PIN_ARC_DEG, PIN_LEN, PIN_Z, SEAM_Y, SIDE, TUBE_R, ensure_pin_usd

SIM = Path(__file__).resolve().parents[2]


class PipeGeom:
    name = "pipe"
    n_out = 9
    length = SIDE
    s_range = (-0.1, 1.1)

    def usd(self):
        return None

    def spot(self, env):
        return mdp.spot(env)

    def mark(self, env):
        mark_spot(env)

    def visible(self, env):
        return spot_on_top(env)

    def state(self, env):
        return seam_state(env)

    def labels(self, env):
        return percept_labels(env)

    def nearest(self, env):
        wp, wR = mdp.work_pose(env)
        tan = wR[:, :, 0]
        start = wp + (wR @ torch.tensor([-SIDE / 2, 0.0, SIDE], device=wp.device)).squeeze(-1)
        sp, _, _ = mdp.spot(env)
        return start + ((sp - start) * tan).sum(-1, keepdim=True) * tan


class PinGeom:
    name = "pin"
    n_out = 12
    a0, a1 = (math.radians(a) for a in PIN_ARC_DEG)
    length = TUBE_R * (math.radians(PIN_ARC_DEG[1]) - math.radians(PIN_ARC_DEG[0]))
    s_range = (-0.15, 1.15)

    def usd(self):
        return ensure_pin_usd(SIM / "out" / "usd_pin_work" / "pin_work.usda")

    def _local_ray(self, env):
        wp, wR = mdp.work_pose(env)
        o, d = mdp.laser(env)
        Rt = wR.transpose(1, 2)
        return wp, wR, (Rt @ (o - wp).unsqueeze(-1)).squeeze(-1), (Rt @ d.unsqueeze(-1)).squeeze(-1)

    def _hit(self, env):
        """빛줄기가 처음 닿는 곳(작업물 좌표)과 거리 t. 관 옆면, 밴드 옆면(원기둥), 밴드 양 옆 고리 평면을 본다."""
        wp, wR, o, d = self._local_ray(env)
        ox, oy, oz = o[:, 0], o[:, 1], o[:, 2] - PIN_Z
        dx, dy, dz = d[:, 0], d[:, 1], d[:, 2]
        inf = torch.full_like(ox, float("inf"))
        best = inf.clone()
        a = (dx * dx + dz * dz).clamp(min=1e-12)
        b = 2 * (ox * dx + oz * dz)
        for r, ylim, inside in ((TUBE_R, PIN_LEN / 2, False), (COLLAR_R, COLLAR_W / 2, True)):
            c = ox * ox + oz * oz - r * r
            disc = b * b - 4 * a * c
            t = (-b - disc.clamp(min=0).sqrt()) / (2 * a)
            y = oy + t * dy
            ok = (disc >= 0) & (t > 1e-4) & (y.abs() <= ylim)
            if not inside:
                ok &= y.abs() >= COLLAR_W / 2   # 밴드 안쪽 구간의 관은 밴드에 덮여 있다
            best = torch.where(ok & (t < best), t, best)
        for yf in (-COLLAR_W / 2, COLLAR_W / 2):
            t = (yf - oy) / torch.where(dy.abs() < 1e-9, torch.full_like(dy, 1e-9), dy)
            px, pz = ox + t * dx, oz + t * dz
            rho = (px * px + pz * pz).sqrt()
            ok = (t > 1e-4) & (rho >= TUBE_R) & (rho <= COLLAR_R)
            best = torch.where(ok & (t < best), t, best)
        valid = best < 0.5
        t = torch.where(valid, best, torch.full_like(best, 0.5))
        p_local = o + t.unsqueeze(-1) * d
        return wp, wR, p_local, valid, t

    def spot(self, env):
        wp, wR, p, valid, t = self._hit(env)
        return wp + (wR @ p.unsqueeze(-1)).squeeze(-1), valid, t

    def visible(self, env):
        return self._hit(env)[3]

    def mark(self, env):
        sp, valid, _ = self.spot(env)
        pose = torch.zeros(env.num_envs, 7, device=env.device)
        pose[:, :3] = torch.where(valid.unsqueeze(-1), sp, torch.full_like(sp, -1.0)) + env.scene.env_origins
        pose[:, 6] = 1.0
        env.scene["spot"].write_root_pose_to_sim(pose)

    def _seam(self, p_local):
        """레이저 점(작업물 좌표)의 원 위 각 θ, 그 각의 이음선 점·방향·법선(작업물 좌표)."""
        th = torch.atan2(p_local[:, 0], p_local[:, 2] - PIN_Z)
        st, ct = torch.sin(th), torch.cos(th)
        z = torch.zeros_like(th)
        pt = torch.stack([TUBE_R * st, torch.full_like(th, SEAM_Y), PIN_Z + TUBE_R * ct], -1)
        tan = torch.stack([ct, z, -st], -1)
        nrm = torch.stack([st, z, ct], -1)
        return th, pt, tan, nrm

    def _beam(self, env):
        """빛줄기 기준 값(작업물 좌표): 이음선 점(빛이 닿은 곳의 각), 빛줄기에서 그 점까지 최단 벡터, 빛줄기를 따라 그 점까지 거리.
        빛이 밴드 모서리를 스쳐 밴드에 닿아도 빛줄기가 이음선을 얼마나 비켜 가는지로 잰다(역기구학 선생의 기준과 같다)."""
        wp, wR, o, d = self._local_ray(env)
        _, _, p, valid, t = self._hit(env)
        th, pt, tan, nrm = self._seam(p)
        along = ((pt - o) * d).sum(-1, keepdim=True)
        miss = pt - (o + along * d)
        return wp, wR, th, pt, tan, nrm, miss, along.squeeze(-1), valid

    def state(self, env):
        _, _, th, _, _, _, miss, along, valid = self._beam(env)
        s = ((th - self.a0) / (self.a1 - self.a0)).clamp(0, 1)
        bad = torch.full_like(along, 0.2)
        return (torch.where(valid, s, torch.zeros_like(s)), torch.where(valid, miss.norm(dim=-1), bad),
                torch.where(valid, (along - mdp.STANDOFF).abs(), bad), valid)

    def nearest(self, env):
        wp, wR, p, _, _ = self._hit(env)
        _, pt, _, _ = self._seam(p)
        return wp + (wR @ pt.unsqueeze(-1)).squeeze(-1)

    def labels(self, env):
        """빛줄기 기준: 0-2 = 빛줄기에서 이음선 점까지 최단 벡터, 3 = 빛줄기를 따라 이음선 점까지 거리 - 60mm.
        제어는 '추정 레이저 점(빛줄기 위 60mm+거리 오차) + 옆 벡터'를 이음선 점으로 쓰므로 그대로 맞는다."""
        wp, wR, th, pt, tan, nrm, miss, along, valid = self._beam(env)
        Rc = cam_rot(env)
        to_cam = Rc.transpose(1, 2) @ wR
        side_c = (to_cam @ miss.unsqueeze(-1)).squeeze(-1) * 1000
        tan_c = (to_cam @ tan.unsqueeze(-1)).squeeze(-1)
        nrm_c = (to_cam @ nrm.unsqueeze(-1)).squeeze(-1)
        so = (along - mdp.STANDOFF).unsqueeze(-1) * 1000
        d0 = (TUBE_R * (th - self.a0) * 1000).unsqueeze(-1).clamp(*EDGE_CLIP)
        d1 = (TUBE_R * (self.a1 - th) * 1000).unsqueeze(-1).clamp(*EDGE_CLIP)
        return torch.cat([side_c, so, tan_c, d0, d1, nrm_c], -1), valid


def make(name: str):
    return {"pipe": PipeGeom, "pin": PinGeom}[name]()
