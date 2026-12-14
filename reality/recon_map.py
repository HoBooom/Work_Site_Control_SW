"""둘러보기 지도 2판의 뒷부분(ADR 0020): 채우기·물체 이름표·지도 조립. 앞부분(대응점·보정·삼각측량)은 recon.py.

  채우기    한 장 깊이 모델(MoGe-2)은 모양은 좋지만 길이가 틀린다 → 시점마다 삼각측량한 깊이(팔 길이에서 온 mm)에
            칸마다 비율을 맞춰(매끈한 비율 그림) 무늬 없는 곳(흰 종이)을 메운다. 깊이가 꺾이는 가장자리는 버린다
  투표      채운 점은 두 시점 넘게 같은 자리(8mm 칸)를 가리켜야 남긴다. 삼각측량 점은 그대로 남긴다
  물체      MM-Grounding-DINO(글로 찾기) → SAM 2.1(윤곽) → 그 픽셀의 3D 점 → 시점끼리 겹치는 것을 하나로(ConceptGraphs 방식).
            이름표 없는 솟은 덩어리도 놓치지 않게 기하 덩어리를 더한다
  ReconWorld  world.py의 WorldBuilder와 같은 쓰임새(add·message). 둘러보는 동안은 삼각측량 점만, 끝나면 모두

고도화(ADR 0021):
  이름     탐지 모델의 글 토큰 점수를 이름마다 따로 모아 1등·2등을 낸다. 여러 시점의 표가 갈리면 이름을 붙이지 않는다
  깊이     윤곽(SAM) 안의 삼각측량 점에 그 윤곽의 깊이를 한 번 더 맞춘다. 작업대는 조각 단위로 정해 붙이고,
           작업대가 보인 자리 아래의 점(작업대를 뚫고 본 것)은 버린다
  모양     물체마다 높이 격자(4mm 칸, 두 시점 넘게 본 칸만)를 낸다 → 웹이 흰 덩어리 모양 그대로 그린다
  속도     한 장 깊이·탐지·윤곽은 시점이 올 때 뒤에서 미리 돌린다(끝난 뒤에는 기하 계산만)

numpy만 쓰는 부분(채우기 맞추기·투표·합치기)은 맥에서 검사한다(tests/reality/test_recon_map.py). 모델은 Spark에만 있다.
맥 Mock(가상 팔): 대응점은 렌더러 깊이·진짜 자세로 만들고(SimMatcher), 한 장 깊이는 렌더러 깊이를 일부러 틀어 쓴다(SimDepth).
"""
from __future__ import annotations

import copy
import json
import math
import os
import queue
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

import frame_fit as FF
import recon as RC
from kinematics import GL_TO_CV, quat_to_R
from perceive import _b64, convex_hull, objects_from_points, quat_xyzw

# 글로 찾을 물체. target은 용접할 대상(연결핀), 나머지는 주변 물체. 현장마다 바꾼다(world.py --prompts)
PROMPTS = {
    "target": ["brass cylinder", "metal pipe", "metal rod"],
    "objects": ["sheet of paper", "cable", "laptop", "keyboard", "computer mouse", "monitor", "cup", "bottle", "box", "book",
                "phone", "tape", "screwdriver", "pliers", "power strip", "clamp", "chair", "paper cutter", "plastic container"],
}
FRAME_KO = {"brass cylinder": "금속 원통", "metal pipe": "금속 관", "metal rod": "금속 막대"}  # 프레임 과제에서는 연결핀이 아니다(ADR 0037)
KO = {"brass cylinder": "연결핀", "metal pipe": "연결핀", "metal rod": "연결핀", "sheet of paper": "종이", "cable": "전선",
      "laptop": "노트북", "keyboard": "키보드", "computer mouse": "마우스", "monitor": "모니터", "cup": "컵", "bottle": "병",
      "box": "상자", "book": "책", "phone": "전화기", "tape": "테이프", "screwdriver": "드라이버", "pliers": "펜치",
      "power strip": "멀티탭", "clamp": "클램프", "chair": "의자", "paper cutter": "재단기", "plastic container": "플라스틱 통"}


# ── 삼각측량 → 점 구름, 시점마다 드문드문한 깊이 ──
# 이보다 낮은 물체는 '납작한 것'(종이)으로 보고 화면에 덩어리로 내지 않는다. 먼 작업대의 높이 오차가 ±10mm라
# 6mm로 두면 종이가 7~10mm 두께의 판으로 떴다(실물 4번 둘러보기). 전선(12mm~)은 남는다
FLAT_MM = 10.0
FLAT_LABELS = ("sheet of paper",)  # 작업대에 붙어 있는 것: 작업대 점을 고를 때 물체로 치지 않는다
TRI_SHAPE_MIN, TRI_SHAPE_COVER = 300, 0.5  # 물체 모양을 삼각측량 점으로 만드는 조건: 점 수, 채운 점 격자 대비 덮은 칸의 몫


def _in_mask(mask: np.ndarray | None, px: np.ndarray) -> np.ndarray:
    if mask is None:
        return np.zeros(len(px), bool)
    u = np.clip(np.round(px).astype(int), 0, [mask.shape[1] - 1, mask.shape[0] - 1])
    return mask[u[:, 1], u[:, 0]]


def sparse_depths(rig: RC.Rig, frames: list[dict], M: dict, min_conf: float = 0.5, max_sampson: float = 2.0,
                  T: list | None = None, not_table: dict | None = None) -> dict:
    """점(밑동 mm)·색, 그리고 시점마다 (픽셀, 카메라 깊이 mm). 쌍의 두 쪽 모두에 깊이를 준다.
    T: 시점마다 다듬은 자세(RC.refine_views). 없으면 관절 자세 그대로.
    not_table(시점 번호 → 물체 픽셀): 주면 "obj"에 점마다 '물체 픽셀에서 나왔나'를 돌려준다(작업대 휨을 잴 때 뺀다)"""
    T = [rig.pose(f["joints_deg"]) for f in frames] if T is None else T
    P, C, Ang, Ob = [], [], [], []
    per = {i: ([], []) for i in range(len(frames))}
    for (i, j), (xa, xb, c) in M.items():
        s = RC.sampson_px(rig, rig.p, T[i], T[j], xa, xb)
        keep = (c >= min_conf) & (np.abs(s) < max_sampson)
        if keep.sum() < 20:
            continue
        p3, ok, za, ang = RC.triangulate(rig, T[i], T[j], xa[keep], xb[keep])
        if ok.sum() < 10:
            continue
        p3, pa, pb = p3[ok], xa[keep][ok], xb[keep][ok]
        Ang.append(za[ok] * (0.7 / rig.f()) / np.maximum(np.radians(ang[ok]), 1e-6))  # 깊이 오차 어림(mm): 0.7px 어긋남일 때
        zb = ((p3 - T[j][:3, 3]) @ T[j][:3, :3])[:, 2]
        per[i][0].append(pa)
        per[i][1].append(za[ok])
        per[j][0].append(pb)
        per[j][1].append(zb)
        P.append(p3)
        Ob.append(_in_mask(not_table.get(i), pa) | _in_mask(not_table.get(j), pb) if not_table else np.zeros(len(p3), bool))
        rgb = frames[i].get("rgb")
        if rgb is not None:
            u = np.clip(np.round(pa).astype(int), 0, [rgb.shape[1] - 1, rgb.shape[0] - 1])
            C.append(rgb[u[:, 1], u[:, 0]])
        else:
            C.append(np.full((len(p3), 3), 160, np.uint8))
    sparse = {i: (np.concatenate(a), np.concatenate(b)) for i, (a, b) in per.items() if a}
    if not P:
        return {"P": np.zeros((0, 3)), "C": np.zeros((0, 3), np.uint8), "sigma": np.zeros(0), "sparse": {}, "T": T, "obj": np.zeros(0, bool)}
    return {"P": np.concatenate(P), "C": np.concatenate(C), "sigma": np.concatenate(Ang), "sparse": sparse, "T": T, "obj": np.concatenate(Ob)}


# ── 채우기: 한 장 깊이를 삼각측량 깊이에 맞춘다 ──
def _blur(a: np.ndarray, sigma: float) -> np.ndarray:
    r = max(1, int(math.ceil(3 * sigma)))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    out = a.astype(float)
    for ax in (0, 1):
        pad = [(r, r) if d == ax else (0, 0) for d in (0, 1)]
        out = np.apply_along_axis(lambda v: np.convolve(v, k, mode="valid"), ax, np.pad(out, pad, mode="constant"))
    return out


def _upsample(g: np.ndarray, H: int, W: int, cell: int) -> np.ndarray:
    """칸 그림(칸 가운데가 값) → 픽셀 그림, 두 방향 선형"""
    gy = np.clip((np.arange(H) + 0.5) / cell - 0.5, 0, g.shape[0] - 1)
    gx = np.clip((np.arange(W) + 0.5) / cell - 0.5, 0, g.shape[1] - 1)
    y0, x0 = np.floor(gy).astype(int), np.floor(gx).astype(int)
    y1, x1 = np.minimum(y0 + 1, g.shape[0] - 1), np.minimum(x0 + 1, g.shape[1] - 1)
    fy, fx = (gy - y0)[:, None], (gx - x0)[None, :]
    return (g[y0][:, x0] * (1 - fy) * (1 - fx) + g[y0][:, x1] * (1 - fy) * fx + g[y1][:, x0] * fy * (1 - fx) + g[y1][:, x1] * fy * fx)


def depth_edges(D: np.ndarray, rel: float = 0.04) -> np.ndarray:
    """깊이가 이웃 픽셀과 rel 넘게 꺾이는 곳(물체 가장자리의 뜬 점). 그 둘레 1픽셀까지"""
    e = np.zeros(D.shape, bool)
    with np.errstate(invalid="ignore", divide="ignore"):
        dx = np.abs(D[:, 1:] - D[:, :-1]) / np.minimum(D[:, 1:], D[:, :-1]) > rel
        dy = np.abs(D[1:, :] - D[:-1, :]) / np.minimum(D[1:, :], D[:-1, :]) > rel
    e[:, 1:] |= dx
    e[:, :-1] |= dx
    e[1:, :] |= dy
    e[:-1, :] |= dy
    e[1:, :] |= e[:-1, :].copy()
    e[:, 1:] |= e[:, :-1].copy()
    return e | ~np.isfinite(D)


def _irls(A: np.ndarray, y: np.ndarray, scale: float, iters: int = 6) -> np.ndarray:
    """튀는 값에 덜 끌리는 최소제곱(무게 = 1 ÷ (1 + (잔차 ÷ scale)²))"""
    w = np.ones(len(y))
    x = np.zeros(A.shape[1])
    for _ in range(iters):
        Aw = A * w[:, None]
        x = np.linalg.lstsq(Aw.T @ A + 1e-9 * np.eye(A.shape[1]), Aw.T @ y, rcond=None)[0]
        w = 1.0 / (1.0 + ((A @ x - y) / scale) ** 2)
    return x


def align_depth(D: np.ndarray, px: np.ndarray, z: np.ndarray, cell: int = 40, sigma: float = 1.2, min_n: int = 3,
                base: str = "plane", taper: float = 3.0):
    """한 장 깊이 D(단위 아무거나)를 드문드문한 깊이 z(mm, 픽셀 px)에 맞춘다. 두 겹으로:
      바탕  화면 전체에 식 하나. affine: z = s·D + t(한 장 깊이 모델은 모양이 '배율·밀림'까지만 맞는다), plane: z = D·exp(a + b·x + c·y),
            scale: z = s·D. 점이 없는 곳(흰 종이 한가운데)까지 이 식이 뻗는다
      다듬기 칸(cell px)마다 남은 비율 log(z ÷ 바탕)의 중앙값을 점 수로 무게 줘 매끈하게 더한다. 점에서 멀수록 0으로 줄인다(taper)
    base="local"은 바탕 없이 칸 비율만 퍼뜨린다(처음 쓴 방식: 종이 한가운데에서 둘레 값을 그대로 끌고 가 30~50mm 솟은 띠가 생겼다).
    돌려주는 값: (맞춘 깊이 mm (H, W), 받침 (H, W: 둘레에 점이 얼마나 있나), 보고) 또는 None(점이 모자라다)"""
    H, W = D.shape
    u = np.clip(np.round(px[:, 0]).astype(int), 0, W - 1)
    v = np.clip(np.round(px[:, 1]).astype(int), 0, H - 1)
    d = D[v, u]
    ok = np.isfinite(d) & (d > 1e-9) & (z > 0)
    if ok.sum() < 30:
        return None
    u, v, d, z = u[ok], v[ok], d[ok], z[ok]
    rho0 = float(np.median(np.log(z / d)))
    keep = np.abs(np.log(z / d) - rho0) < 0.4  # 통째 비율에서 1.5배 넘게 벗어난 점(잘못 맞은 대응점)은 뺀다
    u, v, d, z = u[keep], v[keep], d[keep], z[keep]
    xs, ys = np.arange(W) / W - 0.5, np.arange(H) / H - 0.5
    rep = {"n": int(len(z)), "base": base}
    if base == "affine":
        s0 = math.exp(rho0)
        st = _irls(np.stack([d * s0, np.full(len(d), float(np.median(z)))], 1), z, 0.03 * float(np.median(z)))
        Z0 = D * (s0 * st[0]) + st[1] * float(np.median(z))
        rep.update(scale=round(s0 * st[0], 4), shift_mm=round(st[1] * float(np.median(z)), 1))
    elif base == "plane":
        c = _irls(np.stack([np.ones(len(d)), xs[u], ys[v]], 1), np.log(z / d), 0.03)
        Z0 = D * np.exp(c[0] + c[1] * xs[None, :] + c[2] * ys[:, None])
        rep.update(scale=round(math.exp(c[0]), 4))
    else:
        Z0 = D * math.exp(rho0)
        rep.update(scale=round(math.exp(rho0), 4))
    Z0 = np.where(Z0 > 1.0, Z0, np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        r = np.log(z / Z0[v, u])
    fin = np.isfinite(r) & (np.abs(r) < 0.4)
    u, v, r, z = u[fin], v[fin], r[fin], z[fin]
    rep["base_resid_pct"] = round(float(np.median(np.abs(r))) * 100, 2) if len(r) else None
    gh, gw = int(math.ceil(H / cell)), int(math.ceil(W / cell))
    gi = (v // cell) * gw + (u // cell)
    order = np.lexsort((r, gi))
    gs, rs = gi[order], r[order]
    starts = np.flatnonzero(np.r_[True, gs[1:] != gs[:-1]])
    counts = np.diff(np.r_[starts, len(gs)])
    med = rs[starts + counts // 2]
    S, Wt = np.zeros(gh * gw), np.zeros(gh * gw)
    m = counts >= min_n
    Wt[gs[starts][m]] = np.minimum(counts[m], 30)
    S[gs[starts][m]] = med[m] * Wt[gs[starts][m]]
    S, Wt = _blur(S.reshape(gh, gw), sigma), _blur(Wt.reshape(gh, gw), sigma)
    fld = np.where(Wt > 1e-9, S / np.maximum(Wt, 1e-9), 0.0)
    if base != "local":
        fld = fld * Wt / (Wt + taper)
    Z = Z0 * np.exp(_upsample(fld, H, W, cell))
    sup = _upsample(Wt, H, W, cell)
    with np.errstate(invalid="ignore"):
        resid = np.abs(np.log(z / Z[v, u]))
    rep["resid_pct"] = round(float(np.nanmedian(resid)) * 100, 2) if len(resid) else None
    return Z.astype(np.float32), sup.astype(np.float32), rep


def align_segments(D: np.ndarray, Z: np.ndarray, px: np.ndarray, z: np.ndarray, lab: np.ndarray, min_share: float = 0.04,
                   min_n: int = 300, min_spread: float = 0.08) -> list[dict]:
    """깊이가 끊긴 곳으로 나뉜 넓은 조각마다 따로 맞춘다(Z를 그 자리에서 고친다).
    한 장 깊이 모델은 이어진 면 안의 모양은 잘 내지만, 떨어진 면끼리의 거리 비율은 틀린다. 실물 책상 끝 시점에서
    책상과 그 아래 의자의 비율이 1.5배 넘게 어긋나, 화면 전체 식 하나로 맞추면 수가 많은 의자 쪽 점이 이기고
    책상 점은 '잘못 맞은 대응점'으로 버려졌다(책상이 80mm 넘게 꺼졌다).
    조각의 점이 한쪽에 몰려 있으면(화면 폭·높이의 min_spread 안) 기울기 없이 배율만 맞춘다"""
    H, W = D.shape
    if not len(z):
        return []
    u = np.clip(np.round(px[:, 0]).astype(int), 0, W - 1)
    v = np.clip(np.round(px[:, 1]).astype(int), 0, H - 1)
    k_of = lab[v, u]
    area = np.bincount(lab.ravel())
    cnt = np.bincount(k_of, minlength=len(area))
    out = []
    for k in np.flatnonzero((area >= min_share * H * W) & (cnt >= min_n)):
        if k == 0:
            continue
        m = k_of == k
        wide = min(float(np.std(u[m])) / W, float(np.std(v[m])) / H) >= min_spread
        al = align_depth(D, px[m], z[m], base="plane" if wide else "scale")
        if al is None:
            continue
        seg = lab == k
        with np.errstate(invalid="ignore", divide="ignore"):
            d = np.log(al[0][seg] / Z[seg])
        d = d[np.isfinite(d)]
        Z[seg] = al[0][seg]
        out.append({"px": int(area[k]), "n": int(cnt[k]), "base": "plane" if wide else "scale",
                    "shift_pct": round(float(np.median(d)) * 100, 1) if len(d) else None, "resid_pct": al[2]["resid_pct"]})
    return out


def normals_from_depth(rays: np.ndarray, Z: np.ndarray) -> np.ndarray:
    """깊이 그림 → 카메라 좌표 법선 (H, W, 3), 카메라 쪽을 본다. rays는 픽셀마다 z=1 빛줄기 (H, W, 3)"""
    Pc = rays * Z[..., None]
    du = np.zeros_like(Pc)
    dv = np.zeros_like(Pc)
    du[:, 1:-1] = Pc[:, 2:] - Pc[:, :-2]
    dv[1:-1, :] = Pc[2:, :] - Pc[:-2, :]
    n = np.cross(du, dv)
    n /= np.linalg.norm(n, axis=-1, keepdims=True) + 1e-12
    flip = (n * Pc).sum(-1) > 0
    n[flip] *= -1
    return n


def flat_on_table(h: np.ndarray, normal_dot: np.ndarray, sparse_px: np.ndarray, sparse_h: np.ndarray, cell: int = 40,
                  tol_mm: float = 12.0, max_deg: float = 15.0, raised_mm: float = 4.0) -> np.ndarray:
    """작업대 면에 붙일 픽셀 (H, W). 한 장 깊이 모델은 무늬 없는 평평한 곳(흰 종이)에서 몇 mm~십몇 mm 울퉁불퉁하다
    (실물: 가린 곳 오차 3~15mm). 맞춘 높이가 작업대에서 tol_mm 안이고, 모델의 법선이 작업대 법선과 max_deg 안이면
    그곳은 작업대에 놓인 평평한 면이다 → 높이를 0으로. 단, 그 칸의 삼각측량 점이 raised_mm 넘게 솟았다고 하면 붙이지 않는다
    (낮고 평평한 물체를 지우지 않게)"""
    H, W = h.shape
    with np.errstate(invalid="ignore"):
        snap = (np.abs(h) < tol_mm) & (normal_dot > math.cos(math.radians(max_deg)))
    if len(sparse_h):
        gh, gw = int(math.ceil(H / cell)), int(math.ceil(W / cell))
        u = np.clip(sparse_px[:, 0].astype(int), 0, W - 1) // cell
        v = np.clip(sparse_px[:, 1].astype(int), 0, H - 1) // cell
        gi = v * gw + u
        order = np.lexsort((sparse_h, gi))
        gs, hs = gi[order], sparse_h[order]
        starts = np.flatnonzero(np.r_[True, gs[1:] != gs[:-1]])
        counts = np.diff(np.r_[starts, len(gs)])
        med = hs[starts + counts // 2]
        raised = np.zeros(gh * gw, bool)
        raised[gs[starts][(counts >= 3) & (np.abs(med) > raised_mm)]] = True
        snap &= ~np.kron(raised.reshape(gh, gw), np.ones((cell, cell), bool))[:H, :W]
    return snap


def _group_median(g: np.ndarray, x: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray]:
    """묶음 번호 g(0..n-1)마다 x의 개수와 중앙값"""
    cnt, med = np.zeros(n, np.int64), np.zeros(n)
    if not len(g):
        return cnt, med
    order = np.lexsort((x, g))
    gs, xs = g[order], x[order]
    starts = np.flatnonzero(np.r_[True, gs[1:] != gs[:-1]])
    counts = np.diff(np.r_[starts, len(gs)])
    cnt[gs[starts]] = counts
    med[gs[starts]] = xs[starts + counts // 2]
    return cnt, med


def segments(edges: np.ndarray, normal: np.ndarray | None = None, crease_deg: float = 30.0) -> np.ndarray:
    """깊이가 꺾이는 곳(edges)과 법선이 꺾이는 곳(물체가 작업대에 닿는 모서리)으로 화면을 조각낸다. 0 = 경계, 1.. = 조각"""
    from scipy import ndimage  # noqa: PLC0415
    cut = edges.copy()
    if normal is not None:
        c = math.cos(math.radians(crease_deg))
        with np.errstate(invalid="ignore"):
            dx = (normal[:, 1:] * normal[:, :-1]).sum(-1) < c
            dy = (normal[1:, :] * normal[:-1, :]).sum(-1) < c
        cut[:, 1:] |= dx
        cut[1:, :] |= dy
    return ndimage.label(~cut)[0]


def table_snap(h: np.ndarray, normal_dot: np.ndarray, lab: np.ndarray, valid: np.ndarray, sparse_px: np.ndarray, sparse_h: np.ndarray,
               sparse_z: np.ndarray | None = None, normal: np.ndarray | None = None, xy: np.ndarray | None = None, cell: int = 40,
               min_px: int = 1500, max_deg: float = 15.0, tol_mm: float = 12.0, anchored_tol: float = 30.0, free_tol: float = 15.0,
               raised_mm: float = 4.0, raised_rel: float = 0.02, min_anchor: int = 10, slope_deg: float = 8.0, min_in: float = 0.5,
               loose_deg: float = 25.0, conflict_n: int = 50, conflict_share: float = 0.3) -> tuple[np.ndarray, list[dict], np.ndarray]:
    """작업대에 붙일 픽셀. 두 가지를 합친다:
      픽셀마다  법선이 작업대와 max_deg 안이고 높이가 tol_mm 안(flat_on_table과 같다: 가까운 작업대·흰 종이)
      조각마다  한 장 깊이 모델의 오차는 천천히 변한다(면이 통째로 뜨거나 기운다). 넓은 조각의 높이에 면 하나를 튀는 값에 덜 끌리게 맞추고
                (xy가 있으면 작업대 좌표 a + b·X + c·Y, 없으면 화면 좌표), 그 조각이 작업대인지를 이렇게 본다:
                  면이 거의 눕는다(기울기 slope_deg 안. xy가 있을 때만), 조각의 반(min_in) 넘게 그 면에서 tol_mm 안이다,
                  면이 작업대 둘레다(작업대 높이의 삼각측량 점이 min_anchor개 넘게 있으면 anchored_tol, 없으면 free_tol mm 안)
                작업대로 정한 조각에서는 그 면에서 tol_mm 안이고 법선이 '그 조각의 평균 법선'과 loose_deg 안인 픽셀을 붙인다.
                모델의 법선을 작업대 법선과 바로 견주지 않는 까닭: 깊이는 삼각측량에 맞춰 기울기를 고치지만(align_depth의 b·x + c·y)
                법선은 모델이 낸 그대로라, 가까운 시점에서 통째로 17° 어긋나 있었다(실물 2번 둘러보기 4·5번 시점: 붙임 1~4%).
                면을 조각 전체로 맞추니 삼각측량 점 하나하나의 흔들림(먼 곳 ±10mm)도 고르게 된다
    칸(cell px)의 삼각측량 점이 솟았다고 하면(중앙 높이가 raised_mm와 카메라 거리의 raised_rel 중 큰 쪽을 넘으면) 그 칸은 붙이지 않는다
    (낮고 무늬 있는 물체를 지우지 않게. 먼 곳은 삼각측량이 흔들리니 문턱을 거리에 맞춘다)
    돌려주는 값: (붙일 픽셀, 조각마다의 판정, 버릴 픽셀). 버릴 픽셀은 조각의 삼각측량 점 가운데 작업대 높이가 conflict_share 넘게
    (conflict_n개 넘게) 있는데 맞춘 면이 slope_deg보다 가파른 조각이다: 점이 한쪽에만 있어 기울기를 잘못 뻗은 것(실물 16번 시점)"""
    H, W = h.shape
    cosd = math.cos(math.radians(max_deg))
    with np.errstate(invalid="ignore"):
        flat = valid & np.isfinite(h) & (normal_dot > cosd)
        snap = flat & (np.abs(h) < tol_mm)
    n = int(lab.max()) + 1
    use = valid & np.isfinite(h) & np.isfinite(normal_dot)
    area = np.bincount(lab.ravel(), weights=use.ravel().astype(float), minlength=n)
    has = len(sparse_h) > 0
    u = np.clip(sparse_px[:, 0].astype(int), 0, W - 1) if has else np.zeros(0, int)
    v = np.clip(sparse_px[:, 1].astype(int), 0, H - 1) if has else np.zeros(0, int)
    thr = np.maximum(raised_mm, raised_rel * sparse_z) if has and sparse_z is not None else np.full(len(sparse_h), raised_mm)
    on_table = np.bincount(lab[v, u], weights=(np.abs(sparse_h) <= thr).astype(float), minlength=n) if has else np.zeros(n)
    n_anchor = np.bincount(lab[v, u], minlength=n) if has else np.zeros(n)
    drop = np.zeros((H, W), bool)
    xs, ys = np.arange(W) / W - 0.5, np.arange(H) / H - 0.5
    cosl = math.cos(math.radians(loose_deg))
    info = []
    for k in np.flatnonzero(area >= min_px):
        if k == 0:
            continue
        vv, uu = np.nonzero((lab == k) & use)
        if xy is not None:
            X, Y = xy[vv, uu, 0].astype(float) / 100.0, xy[vv, uu, 1].astype(float) / 100.0
        else:
            X, Y = xs[uu], ys[vv]
        hk = h[vv, uu].astype(float)
        st = max(1, len(vv) // 4000)
        c = _irls(np.stack([np.ones(len(vv[::st])), X[::st], Y[::st]], 1), hk[::st], 4.0)
        fit = c[0] + c[1] * X + c[2] * Y
        ok = np.abs(hk - fit) < tol_mm
        rec = {"px": int(area[k]), "table_anchors": int(on_table[k]), "in": round(float(ok.mean()), 2)}
        if xy is not None:
            rec["slope_deg"] = round(math.degrees(math.atan(math.hypot(c[1], c[2]) / 100.0)), 1)
        info.append(rec)
        if ok.mean() < min_in or rec.get("slope_deg", 0.0) > slope_deg:
            rec["as"] = "other"
            if on_table[k] >= conflict_n and on_table[k] >= conflict_share * n_anchor[k] and rec.get("slope_deg", 0.0) > slope_deg:
                rec["as"] = "conflict"  # 삼각측량은 '여기는 작업대'라는데 채운 깊이는 가파르다 → 이 시점의 이 조각은 믿지 않는다
                drop[vv, uu] = True
            continue
        lift = float(np.median(fit[ok]))
        rec["lift_mm"] = round(lift, 1)
        if abs(lift) > (anchored_tol if on_table[k] >= min_anchor else free_tol):
            rec["as"] = "far"
            continue
        if normal is not None:
            nm = normal[vv[ok], uu[ok]].astype(float)
            nm = nm[np.isfinite(nm).all(1)].mean(0)
            nm /= np.linalg.norm(nm) + 1e-12
            with np.errstate(invalid="ignore"):
                ok &= normal[vv, uu] @ nm > cosl
        else:
            ok &= normal_dot[vv, uu] > cosl
        snap[vv[ok], uu[ok]] = True
        rec["as"] = "table"
    if has:
        gh, gw = int(math.ceil(H / cell)), int(math.ceil(W / cell))
        gi = (v // cell) * gw + (u // cell)
        gc, gm = _group_median(gi, sparse_h, gh * gw)
        _, gt = _group_median(gi, thr, gh * gw)
        raised = (gc >= 3) & (np.abs(gm) > gt)
        snap &= ~np.kron(raised.reshape(gh, gw), np.ones((cell, cell), bool))[:H, :W]
    return snap & ~drop, info, drop


def refine_in_mask(Z: np.ndarray, mask: np.ndarray, sparse_px: np.ndarray, sparse_z: np.ndarray, min_n: int = 8, clip: float = 0.2,
                   taper: float = 4.0, holdout: bool = False) -> dict | None:
    """윤곽(mask) 안의 삼각측량 점에 그 윤곽의 깊이를 한 번 더 맞춘다(Z를 그 자리에서 고친다).
    바탕 맞추기는 화면 전체, 다듬기는 네모 칸(40px) 단위라 물체와 작업대의 점이 섞인다. 윤곽은 물체 하나라서 섞이지 않는다.
    고친 비율과 점 수를 돌려준다. holdout이면 점의 반으로 맞추고 나머지 반으로 앞뒤 오차(%)를 잰다(실험용)"""
    H, W = Z.shape
    if not len(sparse_z):
        return None
    u = np.clip(np.round(sparse_px[:, 0]).astype(int), 0, W - 1)
    v = np.clip(np.round(sparse_px[:, 1]).astype(int), 0, H - 1)
    with np.errstate(invalid="ignore", divide="ignore"):
        r = np.log(sparse_z / Z[v, u])
    ok = mask[v, u] & np.isfinite(r) & (np.abs(r) < 0.4)
    r = r[ok]
    if len(r) < min_n:
        return None
    out = {"n": int(len(r))}
    fit = r
    if holdout and len(r) >= 2 * min_n:
        fit, test = r[::2], r[1::2]
    corr = float(np.clip(np.median(fit), -clip, clip)) * len(fit) / (len(fit) + taper)
    if holdout and len(r) >= 2 * min_n:
        out.update(held_before_pct=round(float(np.median(np.abs(test))) * 100, 2), held_after_pct=round(float(np.median(np.abs(test - corr))) * 100, 2))
    Z[mask] *= math.exp(corr)
    out["corr_pct"] = round(corr * 100, 2)
    return out


def erode(mask: np.ndarray, px: int = 2) -> np.ndarray:
    """윤곽 가장자리 px 픽셀을 깎는다(가장자리 픽셀의 깊이는 물체와 배경이 섞인다). 가는 물체(전선)가 사라지면 깎지 않는다"""
    from scipy import ndimage  # noqa: PLC0415
    e = ndimage.binary_erosion(mask, iterations=px)
    return e if e.sum() >= 0.3 * mask.sum() else mask


def height_grid(P: np.ndarray, view: np.ndarray | None = None, cell: float = 4.0, need: int = 1, max_cells: int = 150,
                min_h: float = 0.0, q: float = 0.85, min_pts: int = 1) -> dict | None:
    """물체의 점(작업대 좌표) → 위에서 본 높이 격자. 칸 높이는 그 칸 점들의 q 분위 높이(기본 85%: 튀는 점에 덜 끌린다).
    min_pts: 칸에 점이 이만큼은 있어야 찬 칸으로 본다(삼각측량 점으로 만들 때: 한두 점짜리 칸은 믿지 않는다).
    view(점마다 본 시점 번호)를 주면 need 시점 넘게 본 칸만 남긴다. 그다음 1칸 구멍을 메우고, 3×3 중앙값으로 고르고, 작은 섬을 지운다.
    돌려주는 값: {"x0", "y0", "cell", "h": (rows, cols) mm(0 = 빈 칸)} 또는 None"""
    from scipy import ndimage  # noqa: PLC0415
    if len(P) < 3:
        return None
    ext = float(max(np.ptp(P[:, 0]), np.ptp(P[:, 1])))
    while ext / cell > max_cells - 2:
        cell *= 1.5
    x0, y0 = math.floor(P[:, 0].min() / cell) * cell, math.floor(P[:, 1].min() / cell) * cell
    ci = np.floor((P[:, 0] - x0) / cell).astype(int)
    ri = np.floor((P[:, 1] - y0) / cell).astype(int)
    cols, rows = int(ci.max()) + 1, int(ri.max()) + 1
    g = ri * cols + ci
    order = np.lexsort((P[:, 2], g))
    gs, zs = g[order], P[order, 2]
    starts = np.flatnonzero(np.r_[True, gs[1:] != gs[:-1]])
    counts = np.diff(np.r_[starts, len(gs)])
    top = zs[np.minimum(starts + (counts * q).astype(int), starts + counts - 1)]
    h = np.zeros(rows * cols)
    h[gs[starts]] = np.maximum(top, 0.5)
    filled = np.zeros(rows * cols, bool)
    filled[gs[starts]] = counts >= min_pts
    if view is not None and need > 1:
        seen = np.unique(np.stack([g, view], 1), axis=0)[:, 0]
        nv = np.bincount(seen, minlength=rows * cols)
        filled &= nv >= need
    h, filled = h.reshape(rows, cols), filled.reshape(rows, cols)
    closed = ndimage.binary_closing(np.pad(filled, 1), structure=np.ones((3, 3), bool))[1:-1, 1:-1]
    hole = closed & ~filled
    if hole.any():  # 구멍은 둘레 칸의 평균 높이로
        s = ndimage.uniform_filter(np.where(filled, h, 0.0), 3, mode="constant")
        w = ndimage.uniform_filter(filled.astype(float), 3, mode="constant")
        h = np.where(hole & (w > 0), s / np.maximum(w, 1e-9), h)
        filled = filled | (hole & (w > 0))
    hm = ndimage.median_filter(np.where(filled, h, np.nan), size=3, mode="nearest")
    h = np.where(filled, np.where(np.isfinite(hm), hm, h), 0.0)
    lab, n = ndimage.label(filled, structure=np.ones((3, 3), int))
    if n > 1:
        size = np.bincount(lab.ravel(), minlength=n + 1)
        size[0] = 0
        keep = size >= max(3, 0.2 * size.max())
        filled &= keep[lab]
    h = np.where(filled & (h >= min_h), np.maximum(h, 0.5), 0.0)
    if not (h > 0).any():
        return None
    rr, cc = np.nonzero(h > 0)
    h = h[rr.min():rr.max() + 1, cc.min():cc.max() + 1]
    return {"x0": x0 + cc.min() * cell, "y0": y0 + rr.min() * cell, "cell": cell, "h": h}


def grid_outline(g: dict) -> tuple[np.ndarray, float]:
    """높이 격자 → 바닥 윤곽(볼록 껍질)과 높이(찬 칸의 95% 높이)"""
    rr, cc = np.nonzero(g["h"] > 0)
    corners = np.concatenate([np.stack([g["x0"] + (cc + dx) * g["cell"], g["y0"] + (rr + dy) * g["cell"]], 1)
                              for dx, dy in ((0, 0), (1, 0), (0, 1), (1, 1))]).astype(float)
    return convex_hull(corners), float(np.percentile(g["h"][g["h"] > 0], 95))


def backproject(rig: RC.Rig, T: np.ndarray, Z: np.ndarray, valid: np.ndarray, stride: int = 3) -> tuple[np.ndarray, np.ndarray]:
    """깊이 그림 → 밑동 좌표 점(mm)과 그 픽셀 번호(v·W + u)"""
    H, W = Z.shape
    vs, us = np.mgrid[stride // 2:H:stride, stride // 2:W:stride]
    us, vs = us.ravel(), vs.ravel()
    ok = valid[vs, us] & np.isfinite(Z[vs, us]) & (Z[vs, us] > 0)
    us, vs = us[ok], vs[ok]
    Pc = rig.rays(np.stack([us, vs], 1).astype(float)) * Z[vs, us][:, None]
    return Pc @ T[:3, :3].T + T[:3, 3], vs * W + us


# ── 작업대 좌표 ──
def table_frame(P: np.ndarray, radius: float = 600.0) -> tuple[np.ndarray, dict]:
    """점 구름에서 작업대 면을 찾아, 그 면이 z = 0이 되게 하는 4×4(밑동 좌표 → 작업대 좌표)와 보고.
    보정이 잘 됐으면 거의 그대로다(기울기 1° 안, 높이 몇 mm 안)"""
    A = np.eye(4)
    near = P[(np.hypot(P[:, 0], P[:, 1]) < radius) & (np.abs(P[:, 2]) < 80)]
    fit = RC.fit_plane(near, tol=3.0) if len(near) > 500 else None
    if fit is None:
        return A, {"tilt_deg": None, "z_mm": None}
    n, d, inl, rms = fit
    z = np.array([0.0, 0.0, 1.0])
    ax = np.cross(n, z)
    s, c = float(np.linalg.norm(ax)), float(n @ z)
    if s > 1e-9:
        k = ax / s
        K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
        A[:3, :3] = np.eye(3) + s * K + (1 - c) * K @ K
    A[2, 3] = -d
    return A, {"tilt_deg": round(math.degrees(math.acos(min(1.0, c))), 2), "z_mm": round(d / float(n[2]), 1), "rms_mm": round(rms, 2),
               "inlier": round(float(inl.mean()), 3)}


class Surface:
    """작업대 면의 느린 휨: 바닥 칸(cell mm)마다의 높이(mm). 부르면 그 자리의 높이를 두 방향 선형으로 준다"""

    def __init__(self, x0: float, y0: float, cell: float, g: np.ndarray):
        self.x0, self.y0, self.cell, self.g = x0, y0, cell, g

    def __call__(self, xy: np.ndarray) -> np.ndarray:
        g = self.g
        fx = np.clip((xy[..., 0] - self.x0) / self.cell - 0.5, 0, g.shape[1] - 1)
        fy = np.clip((xy[..., 1] - self.y0) / self.cell - 0.5, 0, g.shape[0] - 1)
        fx, fy = np.nan_to_num(fx), np.nan_to_num(fy)
        x0, y0 = np.floor(fx).astype(int), np.floor(fy).astype(int)
        x1, y1 = np.minimum(x0 + 1, g.shape[1] - 1), np.minimum(y0 + 1, g.shape[0] - 1)
        ax, ay = fx - x0, fy - y0
        return g[y0, x0] * (1 - ay) * (1 - ax) + g[y0, x1] * (1 - ay) * ax + g[y1, x0] * ay * (1 - ax) + g[y1, x1] * ay * ax


def table_surface(P: np.ndarray, sigma: np.ndarray | None = None, cell: float = 40.0, radius: float = 560.0, band: float = 30.0,
                  min_n: int = 40, max_abs: float = 20.0) -> tuple[Surface, dict]:
    """삼각측량 점(작업대 좌표)에서 작업대 면의 느린 휨을 잰다. 진짜 작업대는 평평하다. 그런데 보정에 남은 오차 때문에
    만든 작업대는 몇 mm 휘어 나온다(실물: 밑동 가까이가 5~6mm 높다) → 그만큼을 빼서 편다(높이는 '그 자리 작업대에서'가 된다).
    칸마다 높이의 가장 흔한 값(1mm 눈금 막대그림의 꼭대기: 작업대가 가장 넓다. 물체는 위에 따로 선다)을 찾고,
    2차 곡면을 튀는 값에 덜 끌리게 맞춰 거기서 8mm 넘게 벗어난 칸(물체가 덮은 칸)과 빈 칸은 곡면 값으로 메운 뒤 매끈하게 한다"""
    n = int(math.ceil(2 * radius / cell))
    m = (np.abs(P[:, 2]) < band) & (np.abs(P[:, 0]) < radius) & (np.abs(P[:, 1]) < radius)
    if sigma is not None:
        m &= sigma < 6.0
    g0 = np.zeros((n, n))
    if m.sum() < 500:
        return Surface(-radius, -radius, cell, g0), {"cells": 0}
    x, y, z = P[m, 0], P[m, 1], P[m, 2]
    ci = np.clip(((y + radius) / cell).astype(int), 0, n - 1) * n + np.clip(((x + radius) / cell).astype(int), 0, n - 1)
    nb = int(2 * band)
    hist = np.bincount(ci * nb + np.clip((z + band).astype(int), 0, nb - 1), minlength=n * n * nb).reshape(n * n, nb).astype(float)
    sm = hist.copy()
    for d, w in ((1, 0.7), (2, 0.3)):
        sm[:, d:] += w * hist[:, :-d]
        sm[:, :-d] += w * hist[:, d:]
    cnt = hist.sum(1)
    pk = sm.argmax(1)
    lo, hi = np.clip(pk - 2, 0, nb - 1), np.clip(pk + 2, 0, nb - 1)
    idx = np.arange(nb)[None, :]
    w = hist * ((idx >= lo[:, None]) & (idx <= hi[:, None]))
    mode = (w * (idx + 0.5)).sum(1) / np.maximum(w.sum(1), 1e-9) - band
    ok = cnt >= min_n
    cy, cx = np.divmod(np.arange(n * n), n)
    X, Y = (cx + 0.5) * cell - radius, (cy + 0.5) * cell - radius
    A = np.stack([np.ones(n * n), X / radius, Y / radius, (X / radius) ** 2, (Y / radius) ** 2, X * Y / radius ** 2], 1)
    c = _irls(A[ok] * np.sqrt(np.minimum(cnt[ok], 400))[:, None], mode[ok] * np.sqrt(np.minimum(cnt[ok], 400)), 2.0 * 20.0) if ok.sum() >= 12 else np.zeros(6)
    quad = A @ c
    use = ok & (np.abs(mode - quad) < 8.0)
    g = np.where(use, mode, quad).reshape(n, n)
    g = np.clip(_blur(np.pad(g, 3, mode="edge"), 1.0)[3:-3, 3:-3], -max_abs, max_abs)
    near = use & (np.hypot(X, Y) < 250)
    far = use & (np.hypot(X, Y) >= 350)
    info = {"cells": int(use.sum()), "covered": int((ok & ~use).sum()), "min_mm": round(float(g.reshape(-1)[use].min()), 1) if use.any() else None,
            "max_mm": round(float(g.reshape(-1)[use].max()), 1) if use.any() else None,
            "near_mm": round(float(np.average(mode[near], weights=cnt[near])), 1) if near.any() else None,
            "far_mm": round(float(np.average(mode[far], weights=cnt[far])), 1) if far.any() else None}
    return Surface(-radius, -radius, cell, g), info


def apply(A: np.ndarray, P: np.ndarray) -> np.ndarray:
    return P @ A[:3, :3].T + A[:3, 3]


# ── 투표·조립 ──
def _key(P: np.ndarray, size: float) -> np.ndarray:
    g = np.floor(P / size).astype(np.int64) + 20000
    return (g[:, 0] << 42) | (g[:, 1] << 21) | g[:, 2]


def _key2(P: np.ndarray, size: float) -> np.ndarray:
    g = np.floor(P[:, :2] / size).astype(np.int64) + 20000
    return (g[:, 0] << 21) | g[:, 1]


def assemble(tri_P: np.ndarray, tri_C: np.ndarray, fills: list, voxel: float = 4.0, vote: float = 8.0, min_views: int = 2,
             radius: float = 520.0, z_range: tuple[float, float] = (-30.0, 400.0), tri_weight: float = 4.0,
             tri_sigma: np.ndarray | None = None, max_sigma: float = 8.0, table_seen: np.ndarray | None = None,
             table_cell: float = 8.0) -> tuple[np.ndarray, np.ndarray, dict]:
    """삼각측량 점 + 시점마다 채운 점 → 지도 점(작업대 좌표)·색.
    채운 점은 vote mm 칸을 min_views 시점 넘게 가리켜야 남는다. 그다음 바닥 칸(voxel mm) 기둥마다 높이로 묶어,
    얇은 묶음(작업대·윗면)은 한 점으로(시점마다 몇 mm 어긋난 면이 두꺼운 판이 되지 않게), 두꺼운 묶음(옆면)은 voxel mm마다 한 점.
    table_seen: 두 시점 넘게 '여기는 작업대'라고 본 바닥 칸(table_cell mm)의 열쇠(_key2). 작업대는 비치지 않으니 그 칸에서는
      · 작업대 아래의 점은 버린다(작업대를 뚫고 본 것 = 깊이 오차)
      · 삼각측량 점이 자기 오차(2.5σ + 3mm) 안에서 작업대와 구별되지 않으면 작업대 높이로 내린다(먼 작업대의 ±10mm 흔들림)"""
    def inside(P):
        return (np.hypot(P[:, 0], P[:, 1]) < radius) & (P[:, 2] > z_range[0]) & (P[:, 2] < z_range[1])

    def crop(P, C):
        m = inside(P)
        return P[m], C[m]

    # 삼각측량 점의 무게: 깊이 오차 어림(거리 ÷ 시차 각에 비례)이 작을수록 무겁게. max_sigma mm를 넘는 점(멀고 시차가 작다)은 버린다
    if tri_sigma is None:
        tw = np.full(len(tri_P), tri_weight)
    else:
        good = tri_sigma < max_sigma
        tri_P, tri_C, tri_sigma = tri_P[good], tri_C[good], tri_sigma[good]
        tw = tri_weight * np.clip(2.0 / np.maximum(tri_sigma, 1e-6), 0.25, 2.0) ** 2
    m = inside(tri_P)
    tw, sg = tw[m], (tri_sigma[m] if tri_sigma is not None else np.full(int(m.sum()), 2.0))
    tri_P, tri_C = tri_P[m].copy(), tri_C[m]
    fills = [crop(P, C) for P, C in fills]
    st_table = {"below_dropped": 0, "tri_flattened": 0}
    if table_seen is not None and len(table_seen):
        on = np.isin(_key2(tri_P, table_cell), table_seen)
        gate = 2.5 * sg + 3.0
        drop = on & (tri_P[:, 2] < -gate)
        flat = on & (np.abs(tri_P[:, 2]) <= gate)
        tri_P[flat, 2] = 0.0
        tri_P, tri_C, tw = tri_P[~drop], tri_C[~drop], tw[~drop]
        st_table["below_dropped"] += int(drop.sum())
        st_table["tri_flattened"] = int(flat.sum())
        kept_f = []
        for P, C in fills:
            bad = np.isin(_key2(P, table_cell), table_seen) & (P[:, 2] < -6.0)
            st_table["below_dropped"] += int(bad.sum())
            kept_f.append((P[~bad], C[~bad]))
        fills = kept_f
    n_fill = sum(len(P) for P, _ in fills)
    kept = 0
    X, C, Wg = [tri_P], [tri_C.astype(float)], [tw]
    if n_fill:
        per = [np.unique(_key(P, vote)) for P, _ in fills]
        keys, cnt = np.unique(np.concatenate(per + [np.unique(_key(tri_P, vote))] * min_views), return_counts=True)
        good = keys[cnt >= min_views]
        for P, Cc in fills:
            m = np.isin(_key(P, vote), good)
            kept += int(m.sum())
            X.append(P[m])
            C.append(Cc[m].astype(float))
            Wg.append(np.ones(int(m.sum())))
    X, C, Wg = np.concatenate(X), np.concatenate(C), np.concatenate(Wg)
    if not len(X):
        return np.zeros((0, 3)), np.zeros((0, 3)), {"tri": 0, "fill": 0, "fill_kept": 0}
    col = np.floor(X[:, :2] / voxel).astype(np.int64) + 20000
    col = (col[:, 0] << 21) | col[:, 1]
    o = np.lexsort((X[:, 2], col))
    X, C, Wg, col = X[o], C[o], Wg[o], col[o]
    brk = np.r_[True, (col[1:] != col[:-1]) | (np.diff(X[:, 2]) > 1.5 * voxel)]
    cid = np.cumsum(brk) - 1
    starts = np.flatnonzero(brk)
    zmin = X[starts, 2]
    zmax = X[np.r_[starts[1:] - 1, len(X) - 1], 2]
    thick = (zmax - zmin) > 3.0 * voxel  # 12mm 넘게 이어진 묶음만 옆면으로 본다(시점마다 몇 mm 어긋난 면은 한 겹으로)
    sub = np.where(thick[cid], np.floor((X[:, 2] - zmin[cid]) / voxel).astype(np.int64), 0)
    grp = cid * 256 + np.minimum(sub, 255)
    _, inv = np.unique(grp, return_inverse=True)
    wsum = np.bincount(inv, Wg)
    Pout = np.stack([np.bincount(inv, Wg * X[:, k]) / wsum for k in range(3)], 1)
    Cout = np.stack([np.bincount(inv, Wg * C[:, k]) / wsum for k in range(3)], 1)
    return Pout, Cout, {"tri": int(len(tri_P)), "fill": int(n_fill), "fill_kept": kept, **st_table}


# ── 물체: 시점마다 찾은 것을 3D에서 하나로 ──
@dataclass
class Det:
    view: int
    label: str
    score: float
    P: np.ndarray  # 작업대 좌표 점
    alt: str | None = None       # 탐지 모델의 2등 이름과 점수(이름 투표에서 반대표가 된다)
    alt_score: float = 0.0
    T: np.ndarray | None = None  # 이 윤곽 안에 든 삼각측량 점(작업대 좌표). 모양은 되도록 이것으로 만든다


@dataclass
class Obj:
    label: str | None    # None = 여러 시점이 봤지만 이름이 갈렸다(이름 없는 물체)
    score: float
    views: int
    P: np.ndarray        # 여러 시점이 함께 가리킨 칸의 가운데(작업대 좌표)
    labels: dict = field(default_factory=dict)
    members: list = field(default_factory=list)   # 합친 Det의 번호(dets 목록에서)
    share: float = 1.0                             # 뽑힌 이름이 받은 표의 몫(0~1)


def merge_detections(dets: list[Det], voxel: float = 8.0, min_overlap: float = 0.25, min_views: int = 3, min_score: float = 0.3,
                     target: tuple = (), min_share: float = 0.55, keep_unnamed: bool = False) -> list[Obj]:
    """시점마다 찾은 것(이름·점)을 3D에서 겹치면 하나로(ConceptGraphs 방식: 기하 겹침으로 잇고 이름은 점수 투표).
    겹침 = 함께 든 칸 ÷ 각자의 칸. 두 쪽 모두 min_overlap을 넘거나(같은 것을 다른 쪽에서 봤다),
    이름이 같고 작은 쪽이 거의 다 들어가면(큰 것의 일부만 봤다) 잇는다.
    남기는 것: min_views 시점 넘게 봤고, 뽑힌 이름의 평균 점수가 min_score 넘는 것(한두 시점에서만 잡힌 이름은 대개 틀렸다).
    target 이름들은 한 가지로 센다(연결핀을 'metal rod'로도 'brass cylinder'로도 부른다).
    이름 투표(ADR 0021): 시점마다 1등 이름에 그 점수를, 2등 이름에도 그 점수를 표로 준다. 뽑힌 이름의 몫이 min_share에 못 미치거나
    그 이름으로 본 시점이 min_views에 못 미치면 틀린 이름을 다는 대신 이름을 비운다(keep_unnamed일 때. 아니면 버린다)"""
    def fam(lb):
        return "\0target" if lb in target else lb

    work = []
    for di in sorted(range(len(dets)), key=lambda k: -dets[k].score):
        d = dets[di]
        keys = np.unique(_key(d.P, voxel))
        if len(keys) < 3:
            continue
        best, bo = None, 0.0
        for w in work:
            inter = np.intersect1d(keys, w["keys"], assume_unique=True).size
            a, b = inter / len(keys), inter / len(w["keys"])
            ok = min(a, b) >= min_overlap or (max(a, b) >= 0.6 and fam(d.label) in w["fam"])
            if ok and max(a, b) > bo:
                best, bo = w, max(a, b)
        if best is None:
            best = {"keys": keys, "cnt": {}, "labels": {}, "fam": {}, "views": set(), "n": 0, "members": [], "votes": {}, "fam_views": {}}
            work.append(best)
        for k in keys.tolist():
            best["cnt"][k] = best["cnt"].get(k, 0) + 1
        best["keys"] = np.union1d(best["keys"], keys)
        best["labels"].setdefault(d.label, []).append(d.score)
        best["fam"].setdefault(fam(d.label), []).append(d.score)
        best["views"].add(d.view)
        best["n"] += 1
        best["members"].append(di)
        best["votes"][fam(d.label)] = best["votes"].get(fam(d.label), 0.0) + d.score
        best["fam_views"].setdefault(fam(d.label), set()).add(d.view)
        if d.alt and fam(d.alt) != fam(d.label):
            best["votes"][fam(d.alt)] = best["votes"].get(fam(d.alt), 0.0) + d.alt_score
    out = []
    for w in work:
        top = max(w["fam"], key=lambda k: sum(w["fam"][k]))
        score = float(np.mean(w["fam"][top]))
        share = w["votes"][top] / max(sum(w["votes"].values()), 1e-9)
        named = len(w["fam_views"][top]) >= min_views and score >= min_score and share >= min_share
        if not named and not (keep_unnamed and len(w["views"]) >= min_views):
            continue
        need = max(2, int(math.ceil(0.3 * w["n"])))
        core = np.array([k for k, c in w["cnt"].items() if c >= need], np.int64)
        if len(core) < 3:
            continue
        g = np.stack([(core >> 42) & 0x1FFFFF, (core >> 21) & 0x1FFFFF, core & 0x1FFFFF], 1) - 20000
        label = max((lb for lb in w["labels"] if fam(lb) == top), key=lambda lb: sum(w["labels"][lb])) if named else None
        out.append(Obj(label, round(score, 3), len(w["fam_views"][top]) if named else len(w["views"]), (g + 0.5) * voxel,
                       {k: round(v, 3) for k, v in w["votes"].items()}, list(w["members"]), round(share, 3)))
    # 같은 자리를 차지한 둘(이름만 다르게 두 번 잡힌 것): 점수 합이 큰 쪽만
    out.sort(key=lambda o: (o.label is None, -max(o.labels.values())))
    keep: list[Obj] = []
    for o in out:
        ko = np.unique(_key(o.P, voxel))
        if all(np.intersect1d(ko, np.unique(_key(q.P, voxel))).size < 0.5 * min(len(ko), len(np.unique(_key(q.P, voxel)))) for q in keep):
            keep.append(o)
    return keep


def hull_area(poly: np.ndarray) -> float:
    x, y = poly[:, 0], poly[:, 1]
    return 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def poly_centroid(poly: np.ndarray) -> np.ndarray:
    """다각형의 넓이 중심 (2,). 꼭짓점 평균은 꼭짓점이 한쪽에 몰리면(같은 윤곽이라도 계산마다 꼭짓점 수가 다르다) 몇 mm씩 흔들린다.
    넓이가 없으면(점·선) 꼭짓점 평균"""
    poly = np.asarray(poly, float)[:, :2]
    x, y = poly[:, 0], poly[:, 1]
    xn, yn = np.roll(x, -1), np.roll(y, -1)
    cr = x * yn - xn * y
    a2 = float(cr.sum())
    if abs(a2) < 1e-6:
        return poly.mean(0)
    return np.array([float(((x + xn) * cr).sum()), float(((y + yn) * cr).sum())]) / (3.0 * a2)


def obj_shape(P: np.ndarray, cell: float = 8.0) -> tuple[np.ndarray, float]:
    """바닥 윤곽(볼록 껍질, (K, 2))과 높이(작업대에서 95% 높이)"""
    c = np.unique(np.floor(P[:, :2] / cell).astype(np.int64), axis=0)
    corners = np.concatenate([(c + o) * cell for o in ((0, 0), (1, 0), (0, 1), (1, 1))]).astype(float)
    return convex_hull(corners), float(max(0.0, np.percentile(P[:, 2], 95)))


def _inside(p: np.ndarray, poly: np.ndarray) -> bool:
    x, y, n, c = p[0], p[1], len(poly), False
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        if (a[1] > y) != (b[1] > y) and x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1] + 1e-12) + a[0]:
            c = not c
    return c


def _dist_poly(p: np.ndarray, poly: np.ndarray) -> float:
    """점에서 다각형까지 거리(안이면 0)"""
    if _inside(p, poly):
        return 0.0
    best = 1e18
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        ab = b - a
        t = float(np.clip(((p - a) @ ab) / (ab @ ab + 1e-12), 0, 1))
        best = min(best, float(np.linalg.norm(p - (a + t * ab))))
    return best


# ── 모델(Spark) ──
class MoGe2:
    """MoGe-2(CVPR 2025, Ruicheng/moge-2-vitl-normal): 한 장 → 깊이(m)와 법선. 모양은 좋고 길이는 믿지 않는다.
    영상은 바로 세워 넣는다: 실물 카메라는 180° 뒤집혀 달렸고, 뒤집힌 채로 넣으면 더 틀린다
    (2026-12-08 실물 57장: 가린 곳 오차 중간 고리 11.9 → 8.5mm, 법선 어긋남 23° → 8°)"""
    name = "moge2"

    def __init__(self, repo: str = "microsoft/moge-2-vitl-normal"):  # 2026-12: Ruicheng 저장소는 가중치를 지우고 microsoft로 옮겼다(가중치 CC BY-NC-SA 4.0)
        import torch
        from moge.model.v2 import MoGeModel
        self.torch = torch
        self.m = MoGeModel.from_pretrained(repo).to("cuda").eval()
        self.last_normal = None
        self.half = "half" in RC.RECON_OPT  # 무게를 fp16으로 들고, 결과를 GPU에서 줄여 옮긴다(1.35배)
        self.res = int(os.environ.get("RECON_MOGE_RES", "9"))
        if self.half:
            self.m.half()

    def __call__(self, frame: dict) -> np.ndarray:
        flip = bool(frame.get("flip"))
        rgb = frame["rgb"][::-1, ::-1].copy() if flip else frame["rgb"]
        torch = self.torch
        x = torch.from_numpy(rgb).cuda().permute(2, 0, 1).float() / 255
        if self.half:  # 맵은 깊이를 fp16, 법선을 int8로 저장한다: GPU에서 줄여 옮긴다(이 기계는 GPU → CPU 복사가 느리다)
            with torch.autocast("cuda", dtype=torch.float16):
                o = self.m.infer(x.half(), resolution_level=self.res)
            d = o["depth"].masked_fill(~o["mask"], float("nan")).half().cpu().numpy().astype(np.float32)
            n = (o["normal"].float().clamp(-1, 1) * 127).to(torch.int8).cpu().numpy().astype(np.float32) / 127.0 if "normal" in o else None
        else:
            o = self.m.infer(x, resolution_level=self.res)
            d = o["depth"].float().cpu().numpy()
            d[~o["mask"].cpu().numpy()] = np.nan
            n = o["normal"].float().cpu().numpy() if "normal" in o else None
        if flip:
            d = d[::-1, ::-1].copy()
            n = None if n is None else n[::-1, ::-1].copy() * np.array([-1.0, -1.0, 1.0], np.float32)
        self.last_normal = n  # 카메라 좌표, 카메라 쪽을 본다
        return d


class Detector:
    """MM-Grounding-DINO-L(openmmlab-community/mm_grounding_dino_large_all): 글 → 상자.
    고도화(ADR 0021):
      · 이름마다 점수를 따로 낸다. 이 모델은 상자마다 글 토큰 점수를 주는데, 기본 후처리는 문턱을 넘은 토큰을 이어 붙여
        'sheet laptop' 같은 섞인 이름을 낸다(목록에 없는 이름이라 버려졌다). 여기서는 이름(구)마다 그 토큰들의 가장 큰 점수를 그 이름의
        점수로 삼아 1등과 2등을 돌려준다 → 버려지던 상자가 살고, 2등과의 차이로 '헷갈린다'를 안다
      · 영상을 키우지 않는다. 기본은 짧은 변 800px로 키운다(640×480 → 1067×800). short_side=640이면 853×640
      · 반정밀(fp16)으로 돌린다(실물 7장: 결과 같고 1.87 → 1.38초)"""

    def __init__(self, repo: str = "openmmlab-community/mm_grounding_dino_large_all", short_side: int = 640, half: bool = True):
        import torch
        from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor
        self.torch = torch
        self.p = AutoProcessor.from_pretrained(repo)
        self.m = AutoModelForZeroShotObjectDetection.from_pretrained(repo).cuda().eval()
        self.half, self.short = half, short_side
        if short_side:
            self.p.image_processor.size = {"shortest_edge": short_side, "longest_edge": int(short_side * 1333 / 800)}
        if "msda" in RC.RECON_OPT:  # 변형 어텐션을 쌓지 않고 층마다 더한다(fp16). 1.51배, 상자 98.5% 같음
            patch_msda(fp16=True)
        if "half" in RC.RECON_OPT:
            self.m.half()
        if RC.RECON_OPT & {"compile", "compile_det"}:
            self.m.model.forward = torch.compile(self.m.model.forward, dynamic=False)

    def _spans(self, ids: list[int]) -> list[list[int]]:
        """글 토큰 자리 → 이름(마침표로 끊은 구)마다의 자리"""
        tok = self.p.tokenizer
        dot, special = tok.convert_tokens_to_ids("."), set(tok.all_special_ids)
        spans, cur = [], []
        for k, t in enumerate(ids):
            if t in special:
                continue
            if t == dot:
                spans.append(cur)
                cur = []
            else:
                cur.append(k)
        if cur:
            spans.append(cur)
        return spans

    def __call__(self, rgb: np.ndarray, labels: list[str], threshold: float = 0.3) -> list[tuple]:
        """→ [(이름, 점수, [x0, y0, x1, y1], 2등 이름, 2등 점수)]"""
        from PIL import Image
        torch = self.torch
        img = Image.fromarray(rgb)
        text = ". ".join(lb.lower() for lb in labels) + "."
        inp = self.p(images=img, text=text, return_tensors="pt").to("cuda")
        with torch.no_grad(), torch.autocast("cuda", dtype=torch.float16, enabled=self.half):
            out = self.m(**inp)
        spans = self._spans(inp["input_ids"][0].tolist())
        if len(spans) != len(labels):
            raise RuntimeError("이름 %d개인데 글 토큰 묶음이 %d개다" % (len(labels), len(spans)))
        prob = out.logits[0].float().sigmoid()                                           # (상자 후보, 글 토큰)
        per = torch.stack([prob[:, sp].max(1).values for sp in spans], 1)                # (상자 후보, 이름)
        top = per.topk(min(2, per.shape[1]), dim=1)
        keep = (top.values[:, 0] >= threshold).nonzero()[:, 0]
        W, H = img.size
        cx, cy, w, h = out.pred_boxes[0].float()[keep].unbind(1)
        box = torch.stack([(cx - w / 2) * W, (cy - h / 2) * H, (cx + w / 2) * W, (cy + h / 2) * H], 1).cpu().numpy()
        v, ix = top.values[keep].cpu().numpy(), top.indices[keep].cpu().numpy()
        return [(labels[int(ix[k, 0])], float(v[k, 0]), [float(x) for x in box[k]],
                 labels[int(ix[k, 1])] if ix.shape[1] > 1 else None, float(v[k, 1]) if ix.shape[1] > 1 else 0.0) for k in range(len(keep))]


_MSDA_ORIG = None


def patch_msda(fp16: bool = True) -> None:
    """MM-Grounding-DINO 변형 어텐션(전용 커널이 없을 때 쓰는 순수 PyTorch 판)을 같은 계산으로 바꾼다(2026-12-13).
    원래: 다섯 층(level)을 grid_sample한 뒤 모두 쌓아(8×32×54,560×5×4 fp32 = 1.1GB) 곱하고 더한다 → 물체 찾기 시간의 절반 넘게 메모리를 옮겼다.
    여기: 층마다 뽑자마자 무게를 곱해 더해 둔다(쌓지 않는다). fp16이면 값·격자도 fp16"""
    global _MSDA_ORIG
    import torch
    import torch.nn.functional as F
    import transformers.models.mm_grounding_dino.modeling_mm_grounding_dino as M
    cls = M.MultiScaleDeformableAttention
    if _MSDA_ORIG is None:
        _MSDA_ORIG = cls.forward
    dt = torch.float16 if fp16 else torch.float32

    def forward(self, value, value_spatial_shapes, value_spatial_shapes_list, level_start_index, sampling_locations, attention_weights, im2col_step):
        B, _, H, D = value.shape
        _, Q, _, L, P, _ = sampling_locations.shape
        with torch.autocast("cuda", enabled=False):
            vals = value.to(dt).split([h * w for h, w in value_spatial_shapes_list], dim=1)
            grids = (2 * sampling_locations - 1).to(dt)
            aw = attention_weights.to(dt).transpose(1, 2).reshape(B * H, 1, Q, L, P)
            out = None
            for lv, (h, w) in enumerate(value_spatial_shapes_list):
                v = vals[lv].flatten(2).transpose(1, 2).reshape(B * H, D, h, w)
                g = grids[:, :, :, lv].transpose(1, 2).flatten(0, 1)
                s = F.grid_sample(v, g, mode="bilinear", padding_mode="zeros", align_corners=False)  # (BH, D, Q, P)
                c = (s * aw[:, :, :, lv]).sum(-1)
                out = c if out is None else out.add_(c)
        return out.view(B, H * D, Q).transpose(1, 2).contiguous().to(value.dtype)
    cls.forward = forward


def unpatch_msda() -> None:
    if _MSDA_ORIG is not None:
        import transformers.models.mm_grounding_dino.modeling_mm_grounding_dino as M
        M.MultiScaleDeformableAttention.forward = _MSDA_ORIG


class Segmenter:
    """SAM 2.1-L(facebook/sam2.1-hiera-large): 상자 → 윤곽. 반정밀(fp16)으로 돌린다(0.46 → 0.19초)"""

    def __init__(self, repo: str = "facebook/sam2.1-hiera-large", half: bool = True):
        import torch
        from transformers import Sam2Model, Sam2Processor
        self.torch = torch
        self.p = Sam2Processor.from_pretrained(repo)
        self.m = Sam2Model.from_pretrained(repo).cuda().eval()
        self.half = half
        if "half" in RC.RECON_OPT:  # 무게를 fp16으로(autocast가 부를 때마다 무게를 바꿔 복사하지 않게). 1.09배
            self.m.half()

    def __call__(self, rgb: np.ndarray, boxes: list[list[float]]) -> np.ndarray:
        from PIL import Image
        if not boxes:
            return np.zeros((0,) + rgb.shape[:2], bool)
        inp = self.p(images=Image.fromarray(rgb), input_boxes=[boxes], return_tensors="pt").to("cuda")
        with self.torch.no_grad(), self.torch.autocast("cuda", dtype=self.torch.float16, enabled=self.half):
            out = self.m(**inp)
        masks = self.p.post_process_masks(out.pred_masks.float().cpu(), inp["original_sizes"])[0]  # (상자, 후보 3, H, W)
        best = out.iou_scores[0].float().argmax(-1).cpu().numpy()
        return np.stack([masks[k, int(best[k])].numpy() > 0 for k in range(len(boxes))])


class Lazy:
    """모델을 처음 쓸 때 올린다(저장해 둔 결과로 다시 계산할 때는 올리지 않는다: world.py --replay --cache)"""

    def __init__(self, make, name: str = "model"):
        self._make, self._m, self.name = make, None, name

    def _get(self):
        if self._m is None:
            self._m = self._make()
        return self._m

    def __call__(self, *a, **k):
        return self._get()(*a, **k)

    def pair(self, fa, fb):
        m = self._get()
        return m.pair(fa, fb) if hasattr(m, "pair") else m(fa["rgb"], fb["rgb"])

    @property
    def last_normal(self):
        return getattr(self._m, "last_normal", None)


# ── Mock(맥, 가상 팔) ──
class SimMatcher:
    """가상 팔: 렌더러 깊이와 진짜 자세로 대응점을 만든다(RoMa 자리). 0.3px 흔들림"""

    def __init__(self, stride: int = 6, noise_px: float = 0.3, seed: int = 0):
        self.stride, self.noise, self.rng = stride, noise_px, np.random.default_rng(seed)

    def pair(self, fa: dict, fb: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        da, db, Ta, Tb, f = fa["depth_mm"], fb["depth_mm"], fa["T_true"], fb["T_true"], fa["f_true"]
        H, W = da.shape
        vs, us = np.mgrid[self.stride // 2:H:self.stride, self.stride // 2:W:self.stride]
        us, vs = us.ravel().astype(float), vs.ravel().astype(float)
        z = da[vs.astype(int), us.astype(int)]
        ok = z > 0
        us, vs, z = us[ok], vs[ok], z[ok]
        Pb = np.stack([(us - W / 2) / f * z, (vs - H / 2) / f * z, z], 1) @ Ta[:3, :3].T + Ta[:3, 3]
        Pc = (Pb - Tb[:3, 3]) @ Tb[:3, :3]
        with np.errstate(divide="ignore", invalid="ignore"):
            ub, vb = Pc[:, 0] / Pc[:, 2] * f + W / 2, Pc[:, 1] / Pc[:, 2] * f + H / 2
        ok = (Pc[:, 2] > 1) & (ub > 1) & (ub < W - 2) & (vb > 1) & (vb < H - 2)
        us, vs, ub, vb, zb = us[ok], vs[ok], ub[ok], vb[ok], Pc[ok, 2]
        seen = np.abs(db[np.round(vb).astype(int), np.round(ub).astype(int)] - zb) < np.maximum(3.0, 0.02 * zb)  # 가려지지 않았다
        xa = np.stack([us, vs], 1)[seen]
        xb = np.stack([ub, vb], 1)[seen] + self.rng.normal(0, self.noise, (int(seen.sum()), 2))
        return xa, xb, np.ones(len(xa))


class SimDepth:
    """가상 팔: 렌더러 깊이를 일부러 틀어(길이 1.6배 + 화면 따라 ±8% 굽이) 한 장 깊이 모델 자리에 쓴다"""
    name = "sim-mono"

    def __call__(self, frame: dict) -> np.ndarray:
        d = frame["depth_mm"].astype(np.float32)
        H, W = d.shape
        vs, us = np.mgrid[0:H, 0:W]
        warp = 1.0 + 0.08 * np.sin(us / W * 3.1) * np.cos(vs / H * 2.3)
        out = d * 1.6e-3 * warp
        out[d <= 0] = np.nan
        return out


def _decode(b64: str, rgb: bool = True) -> np.ndarray:
    import base64
    import io

    from PIL import Image
    im = Image.open(io.BytesIO(base64.b64decode(b64)))
    return np.array(im.convert("RGB")) if rgb else np.array(im, dtype=np.float32)


# ── 둘러보기 지도 2판 ──
class ReconWorld:
    """world.py의 WorldBuilder와 같은 쓰임새. 시점이 올 때마다 이웃 시점과 대응점을 찾아 삼각측량 점을 쌓고(scanning),
    마지막 시점에서 보정 다듬기 → 채우기 → 물체까지 한 번에 한다(ready)"""

    def __init__(self, place, matcher, mono=None, detector=None, segmenter=None, rig: RC.Rig | None = None, voxel_mm: float = 4.0,
                 radius_mm: float = 520.0, prompts: dict | None = None, refine_above_px: float = 1.5, max_points: int = 60000,
                 fill_max_mm: float = 450.0, out_dir: Path | None = None, log=print, background: bool = True, cache: bool = False,
                 refine_views: bool = True):
        self.place, self.matcher, self.mono, self.detector, self.segmenter = place, matcher, mono, detector, segmenter
        self.rig0, self.voxel, self.radius = rig, voxel_mm, radius_mm
        self.prompts = prompts or PROMPTS
        self.refine_above_px, self.max_points, self.out_dir, self.log = refine_above_px, max_points, out_dir, log
        self.refine_views = refine_views  # 시점마다 자세 다듬기(ADR 0022)
        self.time_fix = os.environ.get("WORLD_TIME_FIX", "1") != "0"  # 움직이며 찍은 시점의 영상 ↔ 관절 각 시각 차이를 푼다(ADR 0032). 끄는 것은 실험용(WORLD_TIME_FIX=0)
        self._rf: tuple | None = None
        self.refine_kw: dict = {}  # RC.refine_views에 넘길 값(실험용)
        self._sparse: dict = {}
        self.fill_max_mm = fill_max_mm  # 카메라에서 이보다 먼 곳은 채우지 않는다(한 장 깊이의 오차는 거리에 비례: 먼 고리 15mm)
        # 한 장 깊이·탐지·윤곽은 자세와 상관없다 → 시점이 오면 뒤에서(일꾼 한 줄) 미리 돌린다. 끝난 뒤에는 기하 계산만 남는다(ADR 0021)
        self.background, self.cache = background, cache  # cache: 시점마다의 모델 결과·대응점을 out_dir/<scan>/cache에 두고 다시 쓴다(--replay)
        self._q: queue.Queue = queue.Queue()
        self._th: threading.Thread | None = None
        self._gen = 0
        self.Zs: dict = {}
        self.keep_diag = False
        self.keep_look = False  # 끝난 뒤 사진 지도·스플랫을 만들 재료를 남긴다(world.py --looks)
        self.look: dict | None = None
        self.last_summary: dict = {}
        # 끝단(막대)이 찍히는 자리(ADR 0035): 대응점·한 장 깊이·물체에서 뺀다. 끝 픽셀은 장착 값을 다시 맞출 때 쓴다. 실물 영상에만(가상 팔 제외)
        self.tool = RC.load_tool_view() if os.environ.get("WORLD_TOOL_VIEW", "1") != "0" else None
        self.reset(None, 0)

    def reset(self, scan_id: str | None, total: int) -> None:
        self.scan_id, self.total, self.done = scan_id, total, False
        self._gen += 1                 # 앞 둘러보기의 남은 일은 버린다
        self.pre: dict = {}            # 시점 번호 → {"D", "N", "dets", "masks"} (모델 결과)
        self._masks: dict = {}         # 시점 번호 → 가장자리를 깎은 윤곽들
        self._mcache: dict | None = None
        self._mhit = 0
        self._rf = None                # 미리 시작한 시점 자세 다듬기 (스레드, 결과 상자)
        self._dt = None                # 영상 ↔ 관절 각 시각 차이를 푼 보고(ADR 0032, 한 번만)
        self._sparse = {}
        self.rig = copy.deepcopy(self.rig0) if self.rig0 is not None else None
        self.frames: list[dict] = []   # 고리 시점(지도에 쓴다)
        self.homes: list[dict] = []    # 시작·끝 자세
        self.M: dict = {}
        self.tri: list = []            # 둘러보는 동안 쌓는 삼각측량 점 (P, C)
        self.final = None              # 끝난 뒤: {"P", "C", "objects", ...}
        self.A = np.eye(4)             # 밑동 좌표 → 작업대 좌표
        self.S = Surface(0.0, 0.0, 1.0, np.zeros((1, 1)))  # 작업대 면의 느린 휨(끝난 뒤에 잰다)
        self.diag: list[dict] = []
        self.report: dict = {}
        self.look = None               # 끝난 뒤: 사진 지도·스플랫을 만들 재료(keep_look일 때)
        self.frame = None              # 끝난 뒤: 찾은 프레임 각재(frame_fit, ADR 0037)

    # ── 시점 하나 ──
    def _frame(self, view: dict) -> dict:
        rgb = _decode(view["jpeg"])
        f = {"seq": int(view.get("seq") or 0), "ring": view.get("ring"), "joints_deg": view["joints_deg"], "laser_px": view.get("laser_px"),
             "laser": view.get("laser", "always_on"), "rgb": rgb}
        if self.tool is not None and not view.get("depth_png") and self.tool["mask"].shape == rgb.shape[:2]:
            f["tool_mask"] = self.tool["mask"]
        if view.get("joint_rate_deg_s"):  # 움직이는 중에 찍은 시점(ADR 0032): 시각 차이를 풀 때 쓴다(_time_fix)
            f["rate"] = {k: float(v) for k, v in view["joint_rate_deg_s"].items()}
        if view.get("depth_png") and view.get("camera"):  # 가상 팔: Mock 대응점·깊이의 재료
            c = view["camera"]
            x, y, z, w = c["orientation_xyzw"]
            T = np.eye(4)
            T[:3, :3] = self.place.R.T @ quat_to_R([w, x, y, z]) @ GL_TO_CV
            T[:3, 3] = self.place.to_base(np.array(c["position_mm"], float))[0]
            f.update(depth_mm=_decode(view["depth_png"], rgb=False), T_true=T,
                     f_true=rgb.shape[0] / 2 / math.tan(math.radians(c.get("fov_deg") or 60.0) / 2))
        return f

    def _rig_for(self, f: dict) -> RC.Rig:
        h, w = f["rgb"].shape[:2]
        if "f_true" in f:  # 가상 팔: 카메라 돌림 없음, 초점거리는 모델 값
            return RC.Rig(roll_deg=0.0, f0=f["f_true"], size=(w, h))
        rig = RC.real_rig()
        if tuple(rig.size) != (w, h):  # 다른 크기로 찍었다: 초점거리를 너비 비로
            rig.f0, rig.size = rig.f0 * w / rig.size[0], (w, h)
        return rig

    # ── 시점마다의 모델 일(자세와 상관없다) ──
    def _labels(self) -> list[str]:
        return list(self.prompts["target"]) + list(self.prompts["objects"])

    def _cache_dir(self) -> Path | None:
        if not (self.cache and self.out_dir is not None and self.scan_id):
            return None
        d = Path(self.out_dir) / self.scan_id / "cache"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _perceive(self, f: dict) -> dict:
        """한 장 깊이·법선, 글로 찾은 상자와 그 윤곽. 실물 영상은 바로 세워 넣고 결과를 되돌린다"""
        labels = self._labels()
        cd = self._cache_dir()
        tag = json.dumps({"labels": labels, "mono": getattr(self.mono, "name", None) if self.mono is not None else None,
                          "det": self.detector is not None and self.segmenter is not None})
        path = cd / f"{f['seq']:03d}.npz" if cd is not None else None
        if path is not None and path.exists():
            z = np.load(path, allow_pickle=False)
            if str(z["tag"]) == tag:
                c: dict = {"cached": True}
                if z["D"].size:
                    c["D"] = z["D"].astype(np.float32)
                if z["N"].size:
                    c["N"] = z["N"].astype(np.float32) / 127.0
                if "dets" in z.files:
                    c["dets"] = [tuple(d) for d in json.loads(str(z["dets"]))]
                    shp = tuple(int(v) for v in z["mshape"])
                    c["masks"] = np.unpackbits(z["masks"])[: int(np.prod(shp))].reshape(shp).astype(bool)
                return c
        c, t0 = {}, time.time()
        if self.mono is not None:
            c["D"] = self.mono(f)
            n = getattr(self.mono, "last_normal", None)
            if n is not None:
                c["N"] = n
        c["sec_mono"] = time.time() - t0
        if self.detector is not None and self.segmenter is not None:
            H, W = f["rgb"].shape[:2]
            t1 = time.time()
            rgb = f["rgb"][::-1, ::-1].copy() if f.get("flip") else f["rgb"]
            found = [d for d in self.detector(rgb, labels) if (d[2][2] - d[2][0]) * (d[2][3] - d[2][1]) < 0.5 * W * H]  # 화면 절반을 넘는 상자는 배경
            c["sec_det"] = time.time() - t1
            t1 = time.time()
            masks = self.segmenter(rgb, [d[2] for d in found]) if found else np.zeros((0, H, W), bool)
            c["sec_seg"] = time.time() - t1
            if f.get("flip"):
                masks = masks[:, ::-1, ::-1]
                found = [(lb, sc, [W - b[2], H - b[3], W - b[0], H - b[1]], al, als) for lb, sc, b, al, als in found]
            c["dets"], c["masks"] = found, np.ascontiguousarray(masks)
        if path is not None:
            extra = {}
            if "dets" in c:
                extra = {"dets": json.dumps(c["dets"]), "masks": np.packbits(c["masks"]), "mshape": np.array(c["masks"].shape)}
            n8 = np.clip(np.nan_to_num(c["N"]) * 127.0, -127, 127).astype(np.int8) if "N" in c else np.zeros(0, np.int8)
            np.savez_compressed(path, tag=tag, D=c["D"].astype(np.float16) if "D" in c else np.zeros(0, np.float16), N=n8, **extra)
        return c

    @staticmethod
    def _strip_tool(c: dict, f: dict) -> dict:
        """끝단(막대) 픽셀을 한 장 깊이·물체 윤곽에서 뺀다. 막대가 대부분인 물체는 버린다(우리 막대를 '금속 막대'로 찾았다, 2026-12-12)"""
        tm = f.get("tool_mask")
        if tm is None:
            return c
        if c.get("D") is not None and c["D"].shape == tm.shape:
            c["D"] = c["D"].copy()
            c["D"][tm] = np.nan
        if c.get("masks") is not None and len(c.get("dets") or []):
            m = c["masks"]
            keep = [k for k in range(len(m)) if m[k].sum() == 0 or (m[k] & tm).sum() < 0.3 * m[k].sum()]
            m = m[keep] & ~tm[None]
            c["masks"], c["dets"] = m, [c["dets"][k] for k in keep]
        return c

    def _submit(self, i: int, f: dict) -> None:
        if not self.background:
            self.pre[i] = self._strip_tool(self._perceive(f), f)
            return
        if self._th is None:
            self._th = threading.Thread(target=self._work, daemon=True)
            self._th.start()
        self._q.put((self._gen, i, f))

    def _work(self) -> None:
        while True:
            gen, i, f = self._q.get()
            try:
                if gen == self._gen:
                    c = self._strip_tool(self._perceive(f), f)
                    if gen == self._gen:
                        self.pre[i] = c
            except Exception as e:  # noqa: BLE001  한 시점이 안 되면 그 시점만 채우기·물체에서 빠진다
                self.log("시점 인식 실패:", f.get("seq"), repr(e)[:200])
            finally:
                self._q.task_done()

    def _match(self, fa: dict, fb: dict):
        """대응점. cache면 저장해 둔 것(matches.npz)을 먼저 본다"""
        if self.cache and self._mcache is None:
            self._mcache = {}
            path = Path(self.out_dir) / self.scan_id / "matches.npz" if self.out_dir is not None and self.scan_id else None
            if path is not None and path.exists():
                z = np.load(path)
                self._mcache = {k: z[k] for k in z.files}
        key = f"{fa['seq']}_{fb['seq']}"
        if self._mcache and key in self._mcache:
            a = self._mcache[key]
            self._mhit += 1
            return a[:, :2], a[:, 2:4], a[:, 4]
        return RC.match_pair(fa, fb, self.matcher)

    def add(self, view: dict) -> dict:
        if view["scan_id"] != self.scan_id:
            self.reset(view["scan_id"], int(view.get("total") or 0))
        f = self._frame(view)
        if self.rig is None:
            self.rig = self._rig_for(f)
        f["flip"] = abs((self.rig.roll_deg % 360.0) - 180.0) < 45.0  # 카메라가 뒤집혀 달렸다 → 모델에는 바로 세워 넣는다
        T = self.rig.pose(f["joints_deg"])
        new_pts = 0
        if f["ring"] in RC.RINGS:
            self.frames.append(f)
            j = len(self.frames) - 1
            self._submit(j, f)
            Tj = T
            for (a, b) in RC.pair_list(self.frames):
                if b != j:
                    continue
                m = self._match(self.frames[a], f)
                self.M[(a, b)] = m
                xa, xb, c = m
                Ta = self.rig.pose(self.frames[a]["joints_deg"])
                keep = (c >= 0.5) & (np.abs(RC.sampson_px(self.rig, self.rig.p, Ta, Tj, xa, xb)) < 3.0)
                if keep.sum() < 20:
                    continue
                P, ok, _, _ = RC.triangulate(self.rig, Ta, Tj, xa[keep], xb[keep])
                if ok.sum() < 10:
                    continue
                u = np.clip(np.round(xa[keep][ok]).astype(int), 0, [self.rig.size[0] - 1, self.rig.size[1] - 1])
                self.tri.append((P[ok], self.frames[a]["rgb"][u[:, 1], u[:, 0]]))
                new_pts += int(ok.sum())
        else:
            self.homes.append(f)
        if not view.get("last") and int(view.get("total") or 0) and int(view["seq"]) == int(view["total"]) - 2:
            self._start_refine()  # 다음이 마지막 시점이다
        if view.get("last"):
            self.done = True
            self.finish()
        return {"seq": f["seq"], "ring": f["ring"], "cam_height_mm": round(float(T[2, 3]), 1), "scale": 1.0, "how": "arm",
                "tilt_fix_deg": 0.0, "points": new_pts, "cells": sum(len(p) for p, _ in self.tri)}

    # ── 끝: 보정 다듬기 → 삼각측량 → 채우기 → 물체 ──
    def finish(self) -> None:
        t0, rig, frames = time.time(), self.rig, self.frames
        rep: dict = {"views": len(frames), "pairs": len(self.M), "matches": int(sum(len(v[0]) for v in self.M.values()))}
        sec: dict = {}
        if len(frames) < 3 or not self.M:
            self.final = {"P": np.zeros((0, 3)), "C": np.zeros((0, 3)), "objects": []}
            self.report = rep
            return
        # 0. 움직이며 찍은 시점이 있으면 영상 ↔ 관절 각 시각 차이부터 푼다(ADR 0032). 뒤의 모든 계산이 고친 관절 각을 쓴다
        tf = self._time_fix()
        if tf and tf.get("moving_views"):
            rep["time_offset"] = tf
        # 1. 보정: 저장해 둔 값으로 에피폴라 오차가 크면(팔을 다시 조립했다·카메라가 돌았다) 이 둘러보기로 다시 맞춘다
        S = RC.subsample(self.M, 200)
        T = [rig.pose(f["joints_deg"]) for f in frames]
        before = float(np.median(np.abs(np.concatenate([RC.sampson_px(rig, rig.p, T[i], T[j], xa, xb) for (i, j), (xa, xb, _) in S.items()])))) if S else 0.0
        rep["sampson_px"] = round(before, 2)
        # 움직이며 찍은 둘러보기(ADR 0032)로는 다시 맞추지 않는다: 남은 오차는 시점마다의 시각 흔들림이라 장착 값 8개에 넣으면 값이 틀어진다
        # (실물 2026-12-10: 1.75px에서 다시 맞추자 이음선이 25~32mm 옮겨 갔다). 그 흔들림은 아래 시점마다 자세 다듬기가 맡는다
        moving = sum(1 for f in frames if f.get("rate"))
        if moving and before > self.refine_above_px:
            rep["recalibrate_skipped"] = f"움직이며 찍은 시점 {moving}"
        if before > self.refine_above_px and len(S) >= 20 and not (moving and os.environ.get("WORLD_SWEEP_RECAL", "0") != "1"):
            try:
                r2 = copy.deepcopy(rig)
                tip = None
                if self.tool is not None and self.tool.get("tip_px") and self.tool.get("tip_tool_mm") is not None and frames[0].get("tool_mask") is not None:
                    tip = {"px": self.tool["tip_px"], "P": RC.tip_in_chain_camera(self.tool["tip_tool_mm"])}
                cr = RC.calibrate(r2, frames, self.M, log=lambda *a: None, tip=tip)
                if cr["sampson_px_after"][0] < 0.8 * before:
                    self.rig = rig = r2
                    rep["recalibrated"] = {"sampson_px": cr["sampson_px_after"], "f_px": cr["f_px"], "params": cr["params"]}
            except Exception as e:  # noqa: BLE001  보정이 안 되면 저장한 값으로 간다
                rep["recalibrate_error"] = str(e)[:200]
        sec["calib"] = round(time.time() - t0, 1)
        # 뒤에서 돌던 모델 일이 끝나기를 기다린다
        t1 = time.time()
        if self.background and self._th is not None:
            self._q.join()
        sec["wait_models"] = round(time.time() - t1, 1)
        got = [c for c in self.pre.values() if not c.get("cached")]
        if got:
            rep["per_view_sec"] = {k: round(float(np.mean([c.get("sec_" + k, 0.0) for c in got])), 2) for k in ("mono", "det", "seg")}
        # 2. 시점마다 자세 다듬기(ADR 0022): 장착 값 8개로는 안 잡히는 시점마다의 어긋남(서보 유격·처짐)
        t1 = time.time()
        nt, Tv = None, None
        if self.refine_views:
            rf, self._rf = self._rf, None
            if rf is not None:  # 마지막 고리 시점에서 미리 시작해 둔 것(팔이 시작 자세로 돌아오는 동안 뒤에서 돈다)
                rf[0].join()
                box = rf[1]
                if box.get("n") == len(frames) and "T" in box and "recalibrated" not in rep:
                    Tv, nt, rep["view_refine"] = box["T"], box["nt"], dict(box["rep"], early=True)
            if Tv is None:
                try:
                    nt = self._not_table()
                    Tv, rep["view_refine"] = RC.refine_views(rig, frames, self.M, not_table=nt, log=lambda *a: None, **self.refine_kw)
                except Exception as e:  # noqa: BLE001  안 되면 관절 자세 그대로 간다
                    rep["view_refine"] = {"error": str(e)[:200]}
        if nt is None:
            nt = self._not_table()
        sec["view_refine"] = round(time.time() - t1, 1)
        # 3. 삼각측량
        t1 = time.time()
        sd = sparse_depths(rig, frames, self.M, T=Tv, not_table=nt)
        self._sparse = sd["sparse"]
        self.A, rep["table"] = table_frame(sd["P"], self.radius)
        triP, triC = apply(self.A, sd["P"]), sd["C"]
        rep["tri_points"] = int(len(triP))
        # 작업대 면의 느린 휨(남은 오차)을 재서 편다. 물체 픽셀에서 나온 점은 빼고 잰다(낮고 넓은 물체가 작업대 높이를 끌어올리지 않게)
        bare = ~sd["obj"]
        self.S, rep["table_surface"] = table_surface(triP[bare], sd["sigma"][bare])
        rep["table_surface"]["object_points"] = int(sd["obj"].sum())
        triP[:, 2] -= self.S(triP[:, :2])
        sec["triangulate"] = round(time.time() - t1, 1)
        # 4. 채우기: 한 장 깊이를 삼각측량에 맞추고 → 윤곽 안에서 한 번 더 맞추고 → 작업대 조각을 붙인다
        t1 = time.time()
        W, H = rig.size
        vs, us = np.mgrid[0:H, 0:W]
        rays = rig.rays(np.stack([us.ravel(), vs.ravel()], 1).astype(float)).reshape(H, W, 3)
        fills, fit, snapped = [], [], 0
        refine, seg_as, tvotes, seg_shift = [], {"table": 0, "far": 0, "other": 0, "conflict": 0}, [], []
        self.Zs, self._masks = {}, {}
        for i, f in enumerate(frames):
            pre = self.pre.get(i) or {}
            if i not in sd["sparse"] or pre.get("D") is None:
                continue
            D = pre["D"]
            spx, sz = sd["sparse"][i]
            near = sz < 1.3 * self.fill_max_mm  # 채울 거리 안의 점으로만 맞춘다(책상 끝 너머 바닥·의자에 끌려가지 않게)
            al = align_depth(D, spx[near], sz[near]) if near.sum() >= 200 else None
            if al is None:
                al = align_depth(D, spx, sz)
            if al is None:
                continue
            Z, sup, info = al
            AT = self.A @ sd["T"][i]
            edges = depth_edges(D)
            sa = align_segments(D, Z, spx, sz, segments(edges))  # 떨어진 면(책상과 그 아래 의자)은 면마다 따로 맞춘다
            info["segments"] = sa
            seg_shift += [abs(r["shift_pct"]) for r in sa if r["shift_pct"] is not None]
            dets = pre.get("dets") or []
            ms, done, rf = [], np.zeros((H, W), bool), []
            for k in sorted(range(len(dets)), key=lambda k: -dets[k][1]):  # 점수 높은 윤곽부터, 이미 고친 픽셀은 두 번 고치지 않는다
                m = erode(pre["masks"][k]) & ~edges
                r = refine_in_mask(Z, m & ~done, spx, sz)
                done |= m
                ms.append((k, m))
                if r is not None:
                    rf.append(dict(r, view=i, label=dets[k][0]))
            self._masks[i] = dict(ms)
            refine += rf
            valid = ~edges & np.isfinite(Z) & (Z > 0) & (Z < self.fill_max_mm)
            N = pre.get("N")
            if N is None:
                N = normals_from_depth(rays, np.nan_to_num(Z, nan=1.0))
            Pi = (rays * Z[..., None]) @ AT[:3, :3].T + AT[:3, 3]
            h = Pi[..., 2] - self.S(Pi[..., :2])
            Ps = (rig.rays(spx) * sz[:, None]) @ AT[:3, :3].T + AT[:3, 3]
            sh = Ps[:, 2] - self.S(Ps[:, :2])
            ndot, lab = N @ AT[2, :3], segments(edges, N)
            snap, sinfo, drop = table_snap(h, ndot, lab, valid, spx, sh, sz, normal=N, xy=Pi[..., :2])
            valid &= ~drop
            snap &= valid
            for r in sinfo:
                seg_as[r["as"]] += 1
            self.Zs[i] = (Z, valid, snap, AT)
            P, pix = self._lift(i, valid, 3, rays)
            fills.append((P, f["rgb"].reshape(-1, 3)[pix]))
            sn = snap.reshape(-1)[pix]
            snapped += int(sn.sum())
            tvotes.append(np.unique(_key2(P[sn], 8.0)))
            fit.append(info["resid_pct"])
            if self.keep_diag:
                self.diag.append({"i": i, "seq": f["seq"], "ring": f["ring"], "Z": Z, "valid": valid, "snap": snap, "fit": info, "segments": sinfo, "h": h.astype(np.float32), "ndot": ndot.astype(np.float32), "lab": lab,
                                  "dets": [{"label": dets[k][0], "score": round(dets[k][1], 2), "box": [round(v) for v in dets[k][2]],
                                            "alt": dets[k][3], "alt_score": round(dets[k][4], 2), "mask": m} for k, m in ms]})
        table_seen = None
        if tvotes:  # 두 시점 넘게 '여기는 작업대'라고 본 바닥 칸
            keys, cnt = np.unique(np.concatenate(tvotes), return_counts=True)
            table_seen = keys[cnt >= 2]
        if fills:
            rep["fill"] = {"views": len(fills), "resid_pct_median": round(float(np.median(fit)), 2) if fit else None,
                           "resid_pct_max": round(float(np.max(fit)), 2) if fit else None, "snapped_to_table": snapped,
                           "segments": seg_as, "segment_align": {"n": len(seg_shift), "shift_pct_median": round(float(np.median(seg_shift)), 1) if seg_shift else None,
                                                                    "shift_pct_max": round(float(np.max(seg_shift)), 1) if seg_shift else None,
                                                                    "over_10pct": int(sum(x > 10 for x in seg_shift))},
                           "table_cells_seen": int(len(table_seen)) if table_seen is not None else 0}
            if refine:
                by: dict = {}
                for r in refine:
                    by.setdefault(r["label"], []).append(r["corr_pct"])
                rep["mask_refine"] = {"masks": len(refine), "corr_pct_median_abs": round(float(np.median([abs(r["corr_pct"]) for r in refine])), 2),
                                      "corr_pct_p90_abs": round(float(np.percentile([abs(r["corr_pct"]) for r in refine], 90)), 2),
                                      "by_label": {k: [len(v), round(float(np.median(v)), 2), round(float(np.max(np.abs(v))), 2)] for k, v in by.items()}}
        sec["fill"] = round(time.time() - t1, 1)
        t1 = time.time()
        P, C, st = assemble(triP, triC, fills, voxel=self.voxel, radius=self.radius, tri_sigma=sd["sigma"], table_seen=table_seen)
        rep["assemble"] = st
        sec["assemble"] = round(time.time() - t1, 1)
        # 5. 물체
        t1 = time.time()
        objs = self._objects(rays, P)
        # 5-2. 프레임(ADR 0037): 지도 점에 각재 뼈대를 맞춘다. 찾으면 각재를 물체로 잘못 잡은 덩어리는 빼고, 연결핀 대상은 두지 않는다
        self.frame = None
        if os.environ.get("WORLD_FRAME", "auto") != "off":
            try:
                self.frame = FF.fit(P)
            except Exception as e:  # noqa: BLE001  못 맞추면 프레임 없이 간다
                rep["frame_error"] = str(e)[:200]
        if self.frame is not None:
            keep = [o for o in objs if not FF.on_frame(self.frame, o["center"], o["height"])]
            rep["frame"] = dict(self.frame["fit"], bars=len(self.frame["bars"]), dropped_objects=len(objs) - len(keep))
            objs = keep
            for o in objs:
                if o["kind"] == "target":
                    o["kind"] = "object"
                if o["label"] in self.prompts["target"]:
                    o["label_ko"] = FRAME_KO.get(o["label"], o["label"])
        sec["objects"] = round(time.time() - t1, 1)
        rep["objects"] = [{"label": o["label"], "kind": o["kind"], "height_mm": round(o["height"], 1), "views": o["views"],
                           "score": o["score"], **({"votes": o["votes"], "share": o["share"]} if o.get("votes") else {}),
                           **({"shape_from": o["shape_from"], "tri_points": o["tri_points"]} if o.get("shape_from") else {})} for o in objs]
        rep["seconds"] = dict(sec, total=round(time.time() - t0, 1))
        self.final = {"P": P, "C": C, "objects": objs}
        self.report = rep
        self.log("둘러보기 지도 2판:", json.dumps(rep, ensure_ascii=False))
        if self.out_dir is not None and self.scan_id:
            d = Path(self.out_dir) / self.scan_id
            d.mkdir(parents=True, exist_ok=True)
            np.savez_compressed(d / "map_v2.npz", P=P.astype(np.float32), C=np.clip(C, 0, 255).astype(np.uint8), A=self.A,
                                surface=self.S.g.astype(np.float32), surface_meta=np.array([self.S.x0, self.S.y0, self.S.cell]),
                                table_seen=table_seen if table_seen is not None else np.zeros(0, np.int64))
            (d / "map_v2.json").write_text(json.dumps({"report": rep, "rig": rig.to_json(), "objects": [
                {**{k: (v.tolist() if isinstance(v, np.ndarray) else v) for k, v in o.items() if k not in ("P", "vw", "grid", "tri")},
                 **({"grid": {"x0": float(o["grid"]["x0"]), "y0": float(o["grid"]["y0"]), "cell": float(o["grid"]["cell"]),
                              "h": np.round(o["grid"]["h"], 1).tolist()}} if o.get("grid") else {})} for o in objs]},
                ensure_ascii=False, indent=1))
            if self._mhit < len(self.M):
                RC.save_matches(d / "matches.npz", frames, self.M)
        # 보이는 모습(사진 지도·스플랫, ADR 0023)을 만들 재료: 시점마다의 깊이·자세는 여기서만 남긴다(다음 둘러보기가 시작되면 버린다)
        self.look = {"scan_id": self.scan_id, "rig": rig, "frames": frames, "Zs": self.Zs, "S": self.S, "objects": objs, "P": P, "C": C,
                     "fill_max_mm": self.fill_max_mm} if self.keep_look and self.Zs else None
        if not self.keep_diag:
            self.Zs, self._masks, self._sparse = {}, {}, {}
        self.pre = {}

    def _lift(self, i: int, mask: np.ndarray, stride: int, rays: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """시점 i의 픽셀(mask) → 작업대 좌표 점과 픽셀 번호. 작업대에 붙일 픽셀은 빛줄기가 작업대와 만나는 점으로"""
        Z, valid, snap, AT = self.Zs[i]
        H, W = Z.shape
        vs, us = np.mgrid[stride // 2:H:stride, stride // 2:W:stride]
        us, vs = us.ravel(), vs.ravel()
        ok = (valid & mask)[vs, us]
        us, vs = us[ok], vs[ok]
        d = rays[vs, us] @ AT[:3, :3].T          # 작업대 좌표에서의 빛줄기(z=1 길이)
        t = Z[vs, us].astype(float)
        sn = snap[vs, us] & (d[:, 2] < -1e-3)
        t[sn] = -AT[2, 3] / d[sn, 2]
        P = AT[:3, 3] + d * t[:, None]
        if sn.any():  # 붙일 픽셀: 빛줄기가 (휜) 작업대 면과 만나는 점. 한 번 더 고쳐 잡는다
            t[sn] = (self.S(P[sn, :2]) - AT[2, 3]) / d[sn, 2]
            P = AT[:3, 3] + d * t[:, None]
        P[:, 2] -= self.S(P[:, :2])               # 작업대 면의 휨을 편다: 높이는 그 자리 작업대에서
        P[sn, 2] = 0.0
        return P, vs * W + us

    def _not_table(self) -> dict:
        """시점 번호 → 물체로 찾은 픽셀(윤곽을 4px 넓힌 것). 종이처럼 납작한 것은 작업대로 친다"""
        from scipy import ndimage  # noqa: PLC0415
        out = {}
        for i, pre in self.pre.items():
            dets, masks = (pre or {}).get("dets") or [], (pre or {}).get("masks")
            use = [k for k, d in enumerate(dets) if d[0] not in FLAT_LABELS]
            if masks is None or not use:
                continue
            out[i] = ndimage.binary_dilation(masks[use].any(0), iterations=4)
        return out

    def _shape(self, pts: np.ndarray, vw: np.ndarray, tri: np.ndarray) -> tuple[dict | None, str]:
        """물체의 높이 격자. 삼각측량 점이 넉넉하면 그것으로(칸마다 중앙값), 아니면 채운 점으로(칸마다 85%).
        왜: 채운 점은 한 장 깊이를 맞춘 것이라 둥근 등이 뭉개지고 폭이 넓어진다(핀: 꼭대기 39.5mm·폭 48mm, 실제 42.7·42.7).
            삼각측량 점의 칸 중앙값은 실제 원기둥과 RMS 1.3~1.7mm로 맞는다. 다만 무늬 없는 물체는 삼각측량 점이 없다 → 채운 점으로"""
        nv = len(set(vw.tolist()))
        g = height_grid(pts, vw, need=max(2, int(math.ceil(0.25 * nv))) if nv >= 3 else 1)
        if g is None or len(tri) < TRI_SHAPE_MIN:
            return g, "fill"
        gt = height_grid(tri, q=0.5, min_pts=4)
        if gt is None or abs(gt["cell"] - g["cell"]) > 1e-6 or (gt["h"] > 0).sum() < TRI_SHAPE_COVER * (g["h"] > 0).sum():
            return g, "fill"
        return gt, "tri"

    def _time_fix(self) -> dict | None:
        """움직이며 찍은 시점의 관절 각을 영상이 찍힌 때로 옮긴다(ADR 0032, RC.time_offset). 한 번만. 읽은 값은 joints_read에 둔다"""
        if self._dt is not None or self.rig is None or not self.M or not self.time_fix:
            return self._dt
        try:
            dt, rep = RC.time_offset(self.rig, self.frames, self.M)
        except Exception as e:  # noqa: BLE001  안 되면 읽은 관절 각 그대로
            dt, rep = None, {"error": str(e)[:200]}
        self._dt = rep
        if dt:
            for f in self.frames:
                if f.get("rate"):
                    f["joints_read"] = dict(f["joints_deg"])
                    f["joints_deg"] = RC.shifted(f, dt)
            self.log(f"영상 ↔ 관절 각 시각 차이 {dt:+.0f}ms(에피폴라 {rep.get('px_before')} → {rep.get('px_after')}px, 밑동 {rep.get('shift_deg')}°)")
        return rep

    def _start_refine(self) -> None:
        """시점 자세 다듬기를 뒤에서 미리 시작한다. 마지막 고리 시점 뒤에 팔이 시작 자세로 돌아오는 15초가 비어 있다"""
        if not self.refine_views or self._rf is not None or len(self.frames) < 3 or not self.M:
            return
        self._time_fix()
        n, rig, frames, M = len(self.frames), self.rig, list(self.frames), dict(self.M)
        box: dict = {"n": n}

        def run():
            try:
                if self.background and self._th is not None:
                    self._q.join()  # 윤곽(물체 픽셀)이 다 나온 뒤에
                box["nt"] = self._not_table()
                box["T"], box["rep"] = RC.refine_views(rig, frames, M, not_table=box["nt"], log=lambda *a: None, **self.refine_kw)
            except Exception as e:  # noqa: BLE001  finish가 다시 해 본다
                box["error"] = str(e)[:200]

        th = threading.Thread(target=run, daemon=True)
        th.start()
        self._rf = (th, box)

    def _home_point(self) -> np.ndarray | None:
        """시작 자세의 광축이 작업대와 만나는 점(작업대 좌표). 시작 자세는 작업물 바로 위다"""
        if not self.homes or self.rig is None:
            return None
        T = self.A @ self.rig.pose(self.homes[0]["joints_deg"])
        o, d = T[:3, 3], T[:3, 2]
        if d[2] > -1e-3:
            return None
        return o + d * (-o[2] / d[2])

    def _objects(self, rays: np.ndarray, P: np.ndarray) -> list[dict]:
        """윤곽 픽셀 → 3D 점 → 시점끼리 합치기 → 이름 투표 → 높이 격자(모양). 이름 없는 솟은 덩어리도 더한다"""
        dets: list[Det] = []
        for i in sorted(self._masks):
            found = (self.pre.get(i) or {}).get("dets") or []
            for k, m in self._masks[i].items():
                lb, sc, _box, alt, alts = found[k]
                Pd, _ = self._lift(i, m, 2, rays)
                Pd = Pd[(np.hypot(Pd[:, 0], Pd[:, 1]) < self.radius) & (Pd[:, 2] > -15) & (Pd[:, 2] < 400)]
                if len(Pd) >= 30:
                    Pt = np.zeros((0, 3))
                    if i in self._sparse:  # 이 윤곽 안에 든 삼각측량 점
                        spx, sz = self._sparse[i]
                        ins = _in_mask(m, spx)
                        AT = self.Zs[i][3]
                        Pt = (self.rig.rays(spx[ins]) * sz[ins, None]) @ AT[:3, :3].T + AT[:3, 3]
                        Pt[:, 2] -= self.S(Pt[:, :2])
                        Pt = Pt[(np.hypot(Pt[:, 0], Pt[:, 1]) < self.radius) & (Pt[:, 2] > -15) & (Pt[:, 2] < 400)]
                    dets.append(Det(i, lb, sc, Pd, alt, alts, Pt))
        target = tuple(self.prompts["target"])
        out = []
        for o in merge_detections(dets, target=target, keep_unnamed=True):
            pts = np.concatenate([dets[k].P for k in o.members])
            vw = np.concatenate([np.full(len(dets[k].P), dets[k].view) for k in o.members])
            tri = np.concatenate([dets[k].T for k in o.members])
            g, src = self._shape(pts, vw, tri)
            if g is None:
                continue
            hull, h = grid_outline(g)
            if len(hull) < 3 or (o.label is None and h < 8.0):  # 이름도 없고 낮다: 그릴 것이 없다
                continue
            if h < FLAT_MM:  # 납작한 것(종이): 모양은 살리되 얇은 판으로
                g["h"] = np.where(g["h"] > 0, 0.5, 0.0)
                h = 0.5
            out.append({"label": o.label, "score": o.score, "views": o.views, "footprint": hull, "height": h, "kind": "object",
                        "center": pts[:, :2].mean(0), "weight": max(o.labels.values()), "P": pts, "vw": vw, "grid": g, "tri": tri,
                        "shape_from": src, "tri_points": int(len(tri)),
                        "votes": {("target" if k == "\0target" else k): v for k, v in o.labels.items()}, "share": o.share})
        # 대상 이름이 붙은 조각이 맞닿아 있으면 한 물체다(연결핀의 몸통과 끝을 따로 잡는다)
        tg = [o for o in out if o["label"] in target]
        tg.sort(key=lambda o: -o["weight"])
        for a in tg:
            for b in tg:
                if a is b or not any(a is o for o in out) or not any(b is o for o in out) or a["weight"] < b["weight"]:
                    continue
                ka, kb = np.unique(_key(a["P"], 16.0)), np.unique(_key(np.concatenate([b["P"] + d for d in
                                                                                         (np.array([dx, dy, 0.0]) for dx in (-16, 0, 16) for dy in (-16, 0, 16))]), 16.0))
                if np.intersect1d(ka, kb).size:
                    a["P"], a["vw"] = np.concatenate([a["P"], b["P"]]), np.concatenate([a["vw"], b["vw"]])
                    a["tri"] = np.concatenate([a["tri"], b["tri"]])
                    g, src = self._shape(a["P"], a["vw"], a["tri"])
                    if g is not None:
                        a["grid"], a["shape_from"], a["tri_points"] = g, src, int(len(a["tri"]))
                        a["footprint"], a["height"] = grid_outline(g)
                    a["views"], a["center"] = max(a["views"], b["views"]), a["P"][:, :2].mean(0)
                    out[:] = [o for o in out if o is not b]

        def covered(c):  # 이미 낸 물체의 격자가 이 자리를 덮는가
            for o in out:
                g = o["grid"]
                ci, ri = int((c[0] - g["x0"]) // g["cell"]), int((c[1] - g["y0"]) // g["cell"])
                if 0 <= ri < g["h"].shape[0] and 0 <= ci < g["h"].shape[1] and g["h"][ri, ci] > 6.0:
                    return True
            return False

        # 이름표 없는 솟은 덩어리(인식 모델이 모르는 물체도 장애물이다)
        if len(P):
            for b in objects_from_points(P, cell_mm=6.0, min_h=12.0, min_cells=6):
                c = P[b.idx, :2].mean(0)
                if np.hypot(*c) < 80.0 or covered(c):  # 밑동 바로 둘레는 팔 자신
                    continue
                g = height_grid(P[b.idx], cell=max(4.0, self.voxel), min_h=4.0)
                fp, hh = grid_outline(g) if g is not None else (b.footprint, float(b.height))
                out.append({"label": None, "score": None, "views": None, "footprint": fp if len(fp) >= 3 else b.footprint, "height": hh,
                            "kind": "object", "center": c, "weight": 0.0, **({"grid": g} if g is not None else {})})
        # 용접할 대상: 대상 이름표가 붙은 것 중 점수 합이 큰 것. 없으면 시작 자세 광축에 가장 가까운 솟은 덩어리
        cand = [o for o in out if o["label"] in target]
        hp = self._home_point()
        if cand:
            if hp is not None:
                near = [o for o in cand if _dist_poly(hp[:2], o["footprint"]) < 100.0]
                cand = near or cand
            max(cand, key=lambda o: o["weight"])["kind"] = "target"
        elif hp is not None:
            raised = [o for o in out if o["height"] > 10.0]
            if raised:
                k = min(raised, key=lambda o: _dist_poly(hp[:2], o["footprint"]))
                if _dist_poly(hp[:2], k["footprint"]) < 60.0:
                    k["kind"] = "target"
        return out

    # ── world 메시지 ──
    def _scan_points(self) -> tuple[np.ndarray, np.ndarray]:
        if not self.tri:
            return np.zeros((0, 3)), np.zeros((0, 3))
        P = np.concatenate([p for p, _ in self.tri])
        C = np.concatenate([c for _, c in self.tri]).astype(float)
        m = (np.hypot(P[:, 0], P[:, 1]) < self.radius) & (P[:, 2] > -30) & (P[:, 2] < 400)
        P, C = P[m], C[m]
        if not len(P):
            return P, C
        _, inv = np.unique(_key(P, self.voxel), return_inverse=True)
        n = np.bincount(inv)
        return (np.stack([np.bincount(inv, P[:, k]) / n for k in range(3)], 1), np.stack([np.bincount(inv, C[:, k]) / n for k in range(3)], 1))

    def message(self, phase: str) -> dict:
        if self.final is not None:
            P, C, objs = self.final["P"], self.final["C"], self.final["objects"]
        else:
            (P, C), objs = self._scan_points(), []
        if len(P) > self.max_points:  # 화면에 보낼 만큼만(작업대 먼 곳부터 솎는다)
            keep = np.argsort(np.hypot(P[:, 0], P[:, 1]) - 40.0 * (P[:, 2] > 8))[: self.max_points]
            P, C = P[keep], C[keep]
        site = self.place.to_site(P) if len(P) else np.zeros((0, 3))
        mm = np.round(site).clip(-32768, 32767).astype("<i2")
        body = {"map_id": (self.scan_id or "scan")[:64], "phase": phase, "views": len(self.frames) + len(self.homes), "voxel_mm": self.voxel,
                "count": int(len(mm)), "points": _b64(mm), "colors": _b64(np.clip(C, 0, 255).astype(np.uint8)),
                "depth_source": "roma-v2+" + getattr(self.mono, "name", "none"), "scale_source": "arm",
                "base_mm": [round(float(v), 1) for v in self.place.to_site(np.zeros(3))[0]]}
        if self.total:
            body["views_total"] = self.total
        poses = []
        if self.rig is not None:
            fov = math.degrees(2 * math.atan(self.rig.size[1] / 2 / self.rig.f()))
            for f in self.frames:
                T = self.A @ self.rig.pose(f["joints_deg"])
                poses.append({"position_mm": [round(float(x), 1) for x in self.place.to_site(T[:3, 3])[0]],
                              "orientation_xyzw": quat_xyzw(self.place.R @ T[:3, :3] @ GL_TO_CV), "fov_deg": round(fov, 2)})
        if poses:
            body["view_poses"] = poses[:96]  # chase 둘러보기는 67곳(계약 maxItems 96)
            body["camera"] = poses[-1]
        if self.homes and self.rig is not None:  # 끝나면 팔은 시작 자세에 있다: 웹이 지금 장면(live)을 이 카메라에 맞춰 겹친다
            T = self.A @ self.rig.pose(self.homes[-1]["joints_deg"])
            body["camera"] = {"position_mm": [round(float(x), 1) for x in self.place.to_site(T[:3, 3])[0]],
                              "orientation_xyzw": quat_xyzw(self.place.R @ T[:3, :3] @ GL_TO_CV),
                              "fov_deg": round(math.degrees(2 * math.atan(self.rig.size[1] / 2 / self.rig.f())), 2)}
        out = []
        for k, o in enumerate(objs[:64]):
            if o["height"] < FLAT_MM and o["kind"] != "target":  # 납작한 것(종이)은 바닥이다: 기록(map_v2.json)에만 남긴다
                continue
            fp = self.place.to_site(np.c_[o["footprint"], np.zeros(len(o["footprint"]))])
            if len(fp) < 3:
                continue
            item = {"id": f"obj-{k + 1}", "kind": o["kind"], "footprint_mm": [[round(float(x), 1) for x in p] for p in fp[:64]],
                    "height_mm": round(max(o["height"], 0.0), 1)}
            if o["label"]:
                item.update(label=o.get("label_ko") or KO.get(o["label"], o["label"]), confidence=round(float(o["score"]), 2), seen_views=int(o["views"]))
            g = o.get("grid")
            if g is not None and g["h"].shape[0] <= 160 and g["h"].shape[1] <= 160:  # 실제 모양(높이 격자): 웹이 흰 덩어리 모양 그대로 그린다
                step = 0.5
                while float(g["h"].max()) / step > 255:
                    step *= 2
                q = np.clip(np.round(g["h"] / step), 0, 255).astype(np.uint8)
                q[(g["h"] > 0) & (q == 0)] = 1
                o0, ou, ov = self.place.to_site(np.array([[g["x0"], g["y0"], 0.0], [g["x0"] + g["cell"], g["y0"], 0.0],
                                                           [g["x0"], g["y0"] + g["cell"], 0.0]]))
                item["shape"] = {"origin_mm": [round(float(x), 1) for x in o0], "u_mm": [round(float(x), 3) for x in ou - o0],
                                 "v_mm": [round(float(x), 3) for x in ov - o0], "cols": int(q.shape[1]), "rows": int(q.shape[0]),
                                 "step_mm": step, "heights": _b64(q)}
            out.append(item)
        if out:
            body["objects"] = out
        fr = getattr(self, "frame", None)
        if fr is not None and self.final is not None:
            def site(p):
                return [round(float(x), 1) for x in self.place.to_site(np.array([p], float))[0]]
            body["frame"] = {"profile_mm": fr["profile_mm"],
                             "bars": [{"id": b["id"], "kind": b["kind"], "a_mm": site(b["a_mm"]), "b_mm": site(b["b_mm"])} for b in fr["bars"]],
                             "joints": [{"id": j["id"], "kind": j["kind"], "at_mm": site(j["at_mm"])} for j in fr["joints"]]}
        self.last_summary = {"points": int(len(mm)), "objects": len(out), "labelled": sum(1 for o in objs if o["label"]),
                             "target": next((o["label"] or "덩어리" for o in objs if o["kind"] == "target"), None),
                             "heights": [round(o["height"]) for o in objs[:8]], **({"report": self.report} if self.final is not None else {})}
        return body

    def look_message(self) -> dict:
        """대상(연결핀)을 바라보는 팔 자세(world/look, ADR 0029). 지도가 끝난 뒤(final)에만. 바라보는 점 = 대상 윤곽 가운데, 높이의 절반"""
        import look_pose as LP  # noqa: PLC0415

        body = {"map_id": (self.scan_id or "scan")[:64]}
        tgt = next((o for o in (self.final or {}).get("objects", []) if o["kind"] == "target"), None)
        if tgt is None or self.rig is None or not self.homes:
            return {**body, "status": "no_target", "message": "지도에 대상이 없다" if tgt is None else "시작 자세를 모른다"}
        fp = np.asarray(tgt["footprint"], float)
        # 바라보는 점 = 윤곽의 넓이 중심. 꼭짓점 평균을 쓰던 때는 같은 둘러보기를 다시 계산해도 바라보는 점이 9~16mm,
        # 관절이 2~4° 달랐다(실물 2026-12-10: 윤곽을 싼 네모는 0.0mm 같았는데 꼭짓점 수가 달랐다)
        aim = np.r_[poly_centroid(fp), max(float(tgt["height"]), 10.0) / 2.0]
        site = lambda p: [round(float(v), 1) for v in self.place.to_site(np.asarray(p, float))[0]]  # noqa: E731
        body.update(target_mm=site(aim), label=KO.get(tgt["label"], tgt["label"]) if tgt["label"] else "대상")
        r = LP.solve(self.rig, self.A, aim, self.homes[-1]["joints_deg"])
        if r is None:
            return {**body, "status": "unreachable", "message": "대상을 둘러보기 범위 안의 자세로 바라볼 수 없다(밑동에 너무 가깝거나 멀다)"}
        return {**body, "status": "ok", "joints_deg": r["joints_deg"], "camera_mm": site(r["camera_mm"]), "distance_mm": r["distance_mm"],
                "down_deg": r["down_deg"], "center_err_px": r["center_err_px"]}

    def weld_message(self, view: dict, seam: int | None = None) -> dict:
        """바라보기 자세에서 찍은 한 장(arm/view ring look) → 연결핀 칼라 이음선 경로(world/weld, ADR 0030). 지도가 끝난 뒤에만"""
        import weld_path as WP  # noqa: PLC0415

        body = {"map_id": (self.scan_id or "scan")[:64]}
        tgt = next((o for o in (self.final or {}).get("objects", []) if o["kind"] == "target"), None)
        if tgt is None or self.rig is None:
            return {**body, "status": "no_pin", "message": "지도에 대상이 없다"}
        label = KO.get(tgt["label"], tgt["label"]) if tgt.get("label") else "대상"
        body["label"] = label
        beam = WP.beam_from_views(self.rig, self.A, [{"joints_deg": f["joints_deg"], "laser_px": f.get("laser_px"), "ring": f["ring"]}
                                                     for f in self.frames + self.homes])
        if beam is None:
            return {**body, "status": "unreachable", "message": "둘러보기의 레이저 점이 모자라 레이저 줄기를 모른다"}
        rgb = _decode(view["jpeg"])
        gray = rgb.astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
        q = {k: float(v) for k, v in view["joints_deg"].items()}
        pin, rep = WP.fit_pin(self.rig, self.A, tgt, gray, q, mask=WP.laser_mask(rgb, view.get("laser_px")))
        if pin is None:
            return {**body, "status": "no_seam" if "칼라" in rep.get("why", "") else "no_pin", "message": rep.get("why", "")[:500]}
        r = WP.plan(self.rig, self.A, beam, pin, q, seam=seam)
        site = lambda P: [[round(float(v), 1) for v in p] for p in self.place.to_site(self.A_inv(np.asarray(P, float)))]  # noqa: E731
        body["pin"] = pin.to_json()
        if r["status"] != "ok":
            return {**body, "status": "unreachable", "message": f"레이저가 닿는 둘레가 {r['length_mm']:.0f}mm뿐이다(바라보기 자세에서 칼라 끝)"}
        J = WP.order_from(r["joints"], q)
        flip = J is not r["joints"]
        px, P = (r["px"][::-1], r["points_mm"][::-1]) if flip else (r["px"], r["points_mm"])
        w, h = self.rig.size
        conf = float(min(1.0, 0.4 + 0.3 * min(1.0, min(pin.scores) / 40.0) + 0.3 * min(1.0, r["length_mm"] / 25.0)))
        return {**body, "status": "ok", "plan_id": f"w-{(self.scan_id or 'scan')[-12:]}-{'plus' if r['seam'] else 'minus'}"[:64],
                "seam": "plus" if r["seam"] else "minus",
                "path_px": [[round(float(min(max(x, 0), w - 1)), 1), round(float(min(max(y, 0), h - 1)), 1)] for x, y in px],
                "frame_size": [int(w), int(h)], "seam_mm": site(P), "joints_path": [[round(float(v), 2) for v in j] for j in J],
                "return_deg": [round(q[n], 2) for n in WP.JOINTS], "length_mm": round(r["length_mm"], 1),
                "standoff_mm": [round(v, 1) for v in r["standoff_mm"]], "incidence_deg": round(r["incidence_deg"], 1),
                "clear_mm": round(r["clear_mm"], 1), "confidence": round(conf, 3),
                "step_ms": int(round(WP.STEP_MM / WP.SPEED_MM_S * 1000)), "dwell_ms": 1200,
                "message": f"칼라 끝 둘레 {r['length_mm']:.0f}mm, 레이저 {r['standoff_mm'][0]:.0f}~{r['standoff_mm'][1]:.0f}mm"}

    def A_inv(self, P: np.ndarray) -> np.ndarray:
        """작업대 좌표 → 밑동 좌표(place.to_site는 밑동 좌표를 받는다)"""
        Ai = np.linalg.inv(self.A)
        return P @ Ai[:3, :3].T + Ai[:3, 3]

    def home_drift(self) -> tuple[float, float] | None:
        if len(self.homes) < 2 or self.rig is None:
            return None
        D = np.linalg.inv(self.rig.pose(self.homes[0]["joints_deg"])) @ self.rig.pose(self.homes[-1]["joints_deg"])
        ang = math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(D[:3, :3]) - 1) / 2))))
        return round(ang, 2), round(float(np.linalg.norm(D[:3, 3])), 1)
