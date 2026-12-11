"""용접 현장 영상 흉내: 손목 카메라 잘라 낸 영상(192x192, 빨강 채널, uint8)에 연기·아크 불빛·스패터·조명 변화를 입힌다.

가상 렌더러(Newton Warp)는 조명·재질·연기를 실제처럼 그리지 못해서, 렌더된 영상 위에 덧칠하는 방식이다(실물과 같다는
보장은 없다. 실제 용접 영상으로 맞춰 봐야 한다). 학습할 때 무작위로 입히고, 평가할 때는 정해진 세기로 입혀 잰다.

- 조명: 밝기·대비·감마
- 연기: 저주파 무늬의 반투명 회색/흰색 막(짙으면 레이저 점이 가려진다)
- 아크 불빛: 아주 밝은 번짐 1~3개(가운데는 255로 포화), 줄무늬 반사
- 스패터: 작고 밝은 점 여러 개(레이저 점과 헷갈리게 하는 방해물)
- 반짝이는 금속 겉면의 긴 밝은 띠(놋쇠 핀)
- 잡음, 흐림(초점·움직임)

corrupt()는 레이저 점 자리(uv, 잘라 낸 영상 픽셀)에서 연기 막의 진하기와 아크 번짐 세기도 돌려준다.
점이 "보인다"의 정답을 만들 때 쓴다(연기 진하기 0.85 이상 또는 아크 번짐이 점보다 밝으면 안 보인다고 본다).
"""

from __future__ import annotations

import torch
import torch.nn.functional as F

S = 192


def _field(n, cells, dev, gen=None):
    """저주파 무늬 0~1 (n, S, S)."""
    base = torch.rand(n, 1, cells, cells, device=dev, generator=gen)
    return F.interpolate(base, size=(S, S), mode="bicubic", align_corners=False).clamp(0, 1)[:, 0]


def _blobs(n, k, dev, r_lo, r_hi, gen=None):
    """가우스 번짐 k개를 더한 지도 (n, S, S)와 가운데 좌표."""
    ys, xs = torch.meshgrid(torch.arange(S, device=dev, dtype=torch.float32),
                            torch.arange(S, device=dev, dtype=torch.float32), indexing="ij")
    out = torch.zeros(n, S, S, device=dev)
    for _ in range(k):
        cx = torch.rand(n, 1, 1, device=dev, generator=gen) * S
        cy = torch.rand(n, 1, 1, device=dev, generator=gen) * S
        r = r_lo + torch.rand(n, 1, 1, device=dev, generator=gen) * (r_hi - r_lo)
        out = out + torch.exp(-((xs - cx) ** 2 + (ys - cy) ** 2) / (2 * r * r))
    return out


def corrupt(img: torch.Tensor, uv: torch.Tensor | None = None, smoke: float | None = None, arc: float | None = None,
            p_each: float = 0.5, gen=None):
    """img (n, S, S) uint8 → (영상 uint8, 점 자리 연기 진하기 (n,), 점 자리 아크 밝기 (n,)).

    smoke·arc를 주면 그 세기(0~1)로 모두에 입힌다(평가용). None이면 항목마다 p_each 확률로 무작위 세기(학습용).
    """
    n, dev = img.shape[0], img.device
    x = img.float()

    def pick(level):
        if level is not None:
            return torch.full((n, 1, 1), float(level), device=dev)
        on = (torch.rand(n, 1, 1, device=dev, generator=gen) < p_each).float()
        return on * torch.rand(n, 1, 1, device=dev, generator=gen)

    rand = lambda *shape: torch.rand(*shape, device=dev, generator=gen)  # noqa: E731
    train = smoke is None and arc is None
    if train:  # 조명
        gain = 0.6 + 0.8 * rand(n, 1, 1)
        gamma = 0.7 + 0.6 * rand(n, 1, 1)
        x = 255.0 * (x / 255.0).clamp(1e-4, 1).pow(gamma) * gain + (rand(n, 1, 1) - 0.5) * 50
    # 연기
    s_lvl = pick(smoke)
    alpha = (s_lvl * (0.5 + 0.7 * _field(n, 5, dev, gen))).clamp(0, 0.97)
    tone = 120 + 120 * rand(n, 1, 1)
    x = x * (1 - alpha) + tone * alpha
    # 아크 불빛
    a_lvl = pick(arc)
    k = 1 + int(rand(1).item() * 3)
    glow = _blobs(n, k, dev, 6.0, 45.0, gen) * a_lvl * 400.0
    streak = (_field(n, 3, dev, gen) > 0.75).float() * a_lvl * 120.0 * (rand(n, 1, 1) < 0.5).float()
    x = x + glow + streak
    if train:  # 반짝이는 금속 겉면: 관 길이 방향으로 길게 뻗은 밝은 띠 1~3개(실물 놋쇠 핀 사진, 2026-12-03)
        sh_on = (rand(n, 1, 1) < 0.5).float()
        ys, xs = torch.meshgrid(torch.arange(S, device=dev, dtype=torch.float32),
                                torch.arange(S, device=dev, dtype=torch.float32), indexing="ij")
        for _ in range(1 + int(rand(1).item() * 3)):
            th = rand(n, 1, 1) * 3.1416
            cx, cy = rand(n, 1, 1) * S, rand(n, 1, 1) * S
            wd = 3 + 12 * rand(n, 1, 1)
            dist = (xs - cx) * torch.sin(th) - (ys - cy) * torch.cos(th)
            x = x + sh_on * torch.exp(-dist ** 2 / (2 * wd * wd)) * _field(n, 4, dev, gen) * (60 + 140 * rand(n, 1, 1))
    if train:  # 스패터
        sp_on = (rand(n, 1, 1) < 0.3).float()
        dots = (_blobs(n, 6, dev, 0.8, 2.0, gen) > 0.6).float()
        x = x + sp_on * dots * 200.0
    # 잡음과 흐림
    x = x + torch.randn(x.shape, device=dev, generator=gen) * (2 + 6 * rand(n, 1, 1))
    if train and rand(1).item() < 0.5:   # 흐림: 실물은 가까워서 초점이 덜 맞는다(3·5·7 크기 중 하나)
        k = (3, 5, 7)[int(rand(1).item() * 3)]
        x = F.avg_pool2d(x.unsqueeze(1), k, 1, k // 2)[:, 0]
    out = x.clamp(0, 255).to(torch.uint8)
    if uv is None:
        return out, None, None
    ui = uv[:, 0].round().long().clamp(0, S - 1)
    vi = uv[:, 1].round().long().clamp(0, S - 1)
    ar = torch.arange(n, device=dev)
    return out, alpha[ar, vi, ui], glow[ar, vi, ui] + streak[ar, vi, ui]
