"""학생 신경망: 손목 카메라 영상(레이저 점 둘레를 잘라 낸 흑백) + 관절 각 + 움직이는 중인지 → 다음 관절 변화.

정답(이음선 위치)은 받지 않는다. 실물에서도 얻을 수 있는 것만 받는다:
- 영상: 손목 카메라(해상도·화각은 weld_arm.frames.json, 2026-12-03 실물 보정 960x600)에서 레이저 점(60mm일 때 자리)
  둘레 CROP 를 잘라 빨강 채널만. 레이저 점은 거리에 따라 영상에서 옆으로 움직여서 거리를 알려 준다
  (실물: 40mm 802px, 50mm 743px, 60mm 713px, 70mm 688px).
- 관절 각 5개(서보가 알려 주는 값), 움직이는 중인지(0 = 시작점에서 기다림, 1 = 이음선을 따라 감).
출력: 다음 제어 단계의 관절 목표 - 지금 관절 각(라디안) x DQ_SCALE.
MIC-711D에 올리기 쉽게 작게 만든다(약 0.6M 변수).
"""

from __future__ import annotations

import torch
from torch import nn

import json as _json
import math as _math
from pathlib import Path as _Path

import numpy as _np


def cam_intrinsics():
    """손목 카메라 (가로, 세로, 초점거리 픽셀). 주점은 영상 가운데."""
    loc = _json.loads((_Path(__file__).resolve().parents[2] / "model" / "weld_arm.frames.json").read_text())["wrist_cam_local"]
    w, h = loc["resolution"]
    return w, h, (h / 2) / _math.tan(_math.radians(loc["fovy_deg"]) / 2)


def _crop_at_60mm():
    """레이저 점이 60mm일 때 영상 자리를 가운데로 192x192 (y0, y1, x0, x1)."""
    f = _json.loads((_Path(__file__).resolve().parents[2] / "model" / "weld_arm.frames.json").read_text())
    cp, cR = _np.array(f["wrist_cam"]["pos"]), _np.array(f["wrist_cam"]["axes"]).T
    p = cR.T @ (_np.array(f["laser"]["pos"]) + 0.06 * _np.array(f["laser"]["axes"][2]) - cp)  # OpenGL 카메라
    w, h, fpx = cam_intrinsics()
    u, v = w / 2 + fpx * p[0] / -p[2], h / 2 - fpx * p[1] / -p[2]
    x0 = int(min(max(round(u) - 96, 0), w - 192))
    y0 = int(min(max(round(v) - 96, 0), h - 192))
    return (y0, y0 + 192, x0, x0 + 192)


CROP = _crop_at_60mm()  # y0, y1, x0, x1 (192x192, 원본 해상도). 2026-12-03 보정 전에는 (144, 336, 53, 245) @640x480
DQ_SCALE = 100.0           # 라디안 x 100 (0.01rad = 1)


SPOT_RATIO, SPOT_MIN_RED, SPOT_DENSE_K, SPOT_RADIUS = 2.2, 60, 15, 30


def crop_gray(rgb: torch.Tensor) -> torch.Tensor:
    """(N, H, W, 3|4) uint8 → (N, 192, 192) uint8. 빨강 채널만 쓰고, 레이저 점 한 덩어리만 255로 칠한다.

    점 찾기(실물 tools/seam-eye/eye_preview.py 의 paint_spot 과 똑같이):
    1. 후보 = 빨강이 초록·파랑의 2.2배보다 크고 60 넘는 픽셀. 레이저 점은 초록/빨강 0.1~0.2,
       구리색 핀의 반사광은 0.5~0.8이라 걸러진다(2026-12-03 실물 사진 5장에서 확인).
    2. 후보가 가장 빽빽한 곳(15x15 평균의 최대)에서 30px 안의 후보만 칠한다(멀리 떨어진 붉은 반사 점은 뺀다).
    예전 규칙(빨강 - max(초록, 파랑) > 40 전부)은 실물 구리색 핀에서 그림의 절반을 칠했다.
    """
    y0, y1, x0, x1 = CROP
    c = rgb[:, y0:y1, x0:x1, :3].to(torch.int16)
    red = c[..., 0]
    cand = (red.float() > SPOT_RATIO * torch.maximum(c[..., 1], c[..., 2]).float()) & (red > SPOT_MIN_RED)
    dens = torch.nn.functional.avg_pool2d(cand.float().unsqueeze(1), SPOT_DENSE_K, 1, SPOT_DENSE_K // 2)[:, 0]
    n, h, w = dens.shape
    idx = dens.flatten(1).argmax(-1)
    cy, cx = (idx // w).view(n, 1, 1), (idx % w).view(n, 1, 1)
    yy = torch.arange(h, device=red.device).view(1, h, 1)
    xx = torch.arange(w, device=red.device).view(1, 1, w)
    near = (yy - cy) ** 2 + (xx - cx) ** 2 <= SPOT_RADIUS ** 2
    spot = cand & near
    return torch.where(spot, torch.full_like(red, 255), red).to(torch.uint8).contiguous()


class StudentNet(nn.Module):
    def __init__(self):
        super().__init__()

        def block(i, o, k, s):
            return nn.Sequential(nn.Conv2d(i, o, k, s, k // 2), nn.BatchNorm2d(o), nn.ReLU(inplace=True))

        # 입력 1채널 + 좌표 2채널(위치를 정밀하게 읽게)
        self.cnn = nn.Sequential(
            block(3, 24, 5, 2),    # 96
            block(24, 32, 3, 2),   # 48
            block(32, 48, 3, 2),   # 24
            block(48, 64, 3, 2),   # 12
            block(64, 64, 3, 2),   # 6
        )
        self.fc_img = nn.Sequential(nn.Flatten(), nn.Linear(64 * 6 * 6, 256), nn.ReLU(inplace=True))
        self.head = nn.Sequential(nn.Linear(256 + 6, 256), nn.ReLU(inplace=True), nn.Linear(256, 128),
                                  nn.ReLU(inplace=True), nn.Linear(128, 5))
        ys, xs = torch.meshgrid(torch.linspace(-1, 1, 192), torch.linspace(-1, 1, 192), indexing="ij")
        self.register_buffer("coords", torch.stack([xs, ys])[None])

    def forward(self, img_u8: torch.Tensor, q: torch.Tensor, prog: torch.Tensor) -> torch.Tensor:
        x = img_u8.float().unsqueeze(1) / 255.0 - 0.5
        x = torch.cat([x, self.coords.expand(x.shape[0], -1, -1, -1)], 1)
        f = self.fc_img(self.cnn(x))
        return self.head(torch.cat([f, q, prog.unsqueeze(-1)], -1))


class PerceptNet(nn.Module):
    """눈: 영상(+관절 각) → 이음선이 레이저 점에서 어디 있는지(카메라 좌표). 움직임은 계산(역기구학)이 맡는다.

    출력 9개(mm 단위는 /10 해서 학습):
      0-2 레이저 점 → 가장 가까운 이음선 점(카메라 좌표, mm)
      3   거리 오차(레이저 끝에서 표면까지 - 60mm, mm)
      4-6 이음선 방향(카메라 좌표, 단위 벡터. 진행 방향 쪽 부호)
      7-8 시작 가장자리·끝 가장자리까지 이음선을 따라 잰 거리(mm, -10~20으로 자름)
    """

    def __init__(self, n_out: int = 9):
        super().__init__()

        def block(i, o, k, s):
            return nn.Sequential(nn.Conv2d(i, o, k, s, k // 2), nn.BatchNorm2d(o), nn.ReLU(inplace=True))

        self.cnn = nn.Sequential(block(3, 24, 5, 2), block(24, 32, 3, 2), block(32, 48, 3, 2), block(48, 64, 3, 2),
                                 block(64, 64, 3, 2))
        self.fc_img = nn.Sequential(nn.Flatten(), nn.Linear(64 * 6 * 6, 256), nn.ReLU(inplace=True))
        self.head = nn.Sequential(nn.Linear(256 + 5, 256), nn.ReLU(inplace=True), nn.Linear(256, 128),
                                  nn.ReLU(inplace=True), nn.Linear(128, n_out))
        ys, xs = torch.meshgrid(torch.linspace(-1, 1, 192), torch.linspace(-1, 1, 192), indexing="ij")
        self.register_buffer("coords", torch.stack([xs, ys])[None])

    def forward(self, img_u8: torch.Tensor, q: torch.Tensor) -> torch.Tensor:
        x = img_u8.float().unsqueeze(1) / 255.0 - 0.5
        x = torch.cat([x, self.coords.expand(x.shape[0], -1, -1, -1)], 1)
        return self.head(torch.cat([self.fc_img(self.cnn(x)), q], -1))
