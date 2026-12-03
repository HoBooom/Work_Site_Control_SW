"""학생 신경망: 손목 카메라 영상(레이저 점 둘레를 잘라 낸 흑백) + 관절 각 + 움직이는 중인지 → 다음 관절 변화.

정답(이음선 위치)은 받지 않는다. 실물에서도 얻을 수 있는 것만 받는다:
- 영상: 손목 카메라 640x480에서 레이저 점(60mm일 때 (149, 240) 픽셀) 둘레 CROP 를 잘라 빨강 채널만.
  레이저 점은 거리에 따라 영상에서 옆으로 움직여서(50mm 119px, 70mm 171px) 거리를 알려 준다.
- 관절 각 5개(서보가 알려 주는 값), 움직이는 중인지(0 = 시작점에서 기다림, 1 = 이음선을 따라 감).
출력: 다음 제어 단계의 관절 목표 - 지금 관절 각(라디안) x DQ_SCALE.
MIC-711D에 올리기 쉽게 작게 만든다(약 0.6M 변수).
"""

from __future__ import annotations

import torch
from torch import nn

CROP = (144, 336, 53, 245)  # y0, y1, x0, x1 (192x192, 원본 해상도)
DQ_SCALE = 100.0           # 라디안 x 100 (0.01rad = 1)


def crop_gray(rgb: torch.Tensor) -> torch.Tensor:
    """(N, 480, 640, 3|4) uint8 → (N, 192, 192) uint8. 빨강 채널만 쓴다(빨간 레이저 점이 가장 밝게 보인다)."""
    y0, y1, x0, x1 = CROP
    return rgb[:, y0:y1, x0:x1, 0].contiguous()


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
