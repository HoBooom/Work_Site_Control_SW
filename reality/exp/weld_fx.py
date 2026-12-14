"""용접 외란(아크광·연기·스패터)을 3D로 입히고, 둘러보기 지도로 되살리는 시험대(ADR 0027). Spark에서:

  PATH=$HOME/env_depth/bin:$PATH python reality/exp/weld_fx.py data/wm/weldfx data/scans/<scan_id> … [--views 8] [--export frontend/public/weld-fx]

왜: 실물 팔은 레이저로 용접을 흉내 내서 아크·연기가 없다. 가상으로 입히면 '깨끗한 원본'이 정답으로 남는다(정답이 있는 시험대).
예전 외란(sim --smoke --glare)은 화면에 붙은 2D 필터였다. 여기서는 둘러보기가 준 깊이·자세로 3D에서 만든다:
  아크   이음선(대상 핀의 밑동 둘레, 밑동 쪽 한 점)에 아주 밝은 점광원. 면은 거리²에 반비례해 밝아지고(법선, 핀이 던지는 그림자),
         카메라 자동 노출이 내려가 주변이 어두워지고, 아크 자리는 포화되고 빛이 번진다(HDR로 더한 뒤 노출·잡음·8비트로 찍는다)
  연기   아크에서 피어오르는 3D 밀도장(위로 갈수록 퍼짐 + 흔들림 + 잡음). 빛줄기마다 깊이까지 행진: 가림(투과율) + 아크 빛의 산란(앞 산란)
  스패터 아크에서 튀는 불꽃(포물선, 노출 시간만큼 줄)
시각 t마다 연기 무늬·불꽃·아크 깜빡임이 바뀐다. 같은 자세에서 노출을 번갈아 찍은 두 장(짧은 t, 긴 t+1)도 만든다(HDR-NSFF의 입력 방식).

되살리기(같은 자로 잰다):
  none     외란 그대로
  2d       영상 하나만: 포화 메우기(Telea) + 어둠 걷기(Dark Channel Prior) + 국소 밝기(CLAHE)
  map      둘러보기 지도(그 시점을 빼고 배운 스플랫)를 그 자세에서 그려 길잡이로: 지금 영상 ÷ 지도 = 빛·노출의 느린 배율을 재서 나누고,
           포화·연기·잡음으로 못 믿을 픽셀만 지도로 메운다(지금 영상의 살아 있는 것은 남긴다)
  hdr      노출 둘을 HDR로 합친 뒤 2d와 같은 보정
  hdr_map  노출 둘을 HDR로 합친 것(포화·어둠 잡음이 준다)에 map과 같은 길잡이
재는 것: 깨끗한 원본과의 PSNR(밝기 배율 하나 맞춤, 구역 안 / 아크 150mm 안), SSIM, 이음선 윤곽(핀 밑동 둘레를 투영해 법선마다 가장 센 경계를
깨끗한 원본과 견준다: 오차 mm, 찾은 몫 %). 나오는 것: <out>/bench.json, <out>/<scan>/*.jpg(띠 그림), --export면 화면용 그림과 manifest.json"""
import json
import math
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import splat as SP  # noqa: E402
from devfig_look import build, upright  # noqa: E402
from looks import SPLAT_OPTS  # noqa: E402

STEPS = 2000
LEVELS = {   # 아크 세기(1m에서 주변 빛의 몇 배 · m²), 연기 밀도(1/m), 둘레 안개(1/m), 불꽃 수
    "약": dict(arc=0.15, smoke=8.0, haze=0.25, sparks=10),
    "중": dict(arc=0.5, smoke=20.0, haze=0.6, sparks=25),
    "강": dict(arc=1.5, smoke=45.0, haze=1.2, sparks=50),
}
METHODS = ("none", "2d", "map", "hdr", "hdr_map", "maponly")
LONG = 4.0          # 긴 노출 = 짧은 노출 × 4
ARC_RGB = np.array([0.92, 0.97, 1.0])     # 강철 아크: 푸른 흰빛
SPARK_RGB = np.array([1.0, 0.62, 0.25])
SMOKE_RGB = np.array([0.80, 0.78, 0.74])  # 연기 알베도(회색, 조금 누렇게)


def s2l(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, np.float32) / 255.0
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def l2s(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return (np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(x, 1 / 2.4) - 0.055) * 255.0 + 0.5).astype(np.uint8)


def lum(x: np.ndarray) -> np.ndarray:
    return x[..., 0] * 0.2126 + x[..., 1] * 0.7152 + x[..., 2] * 0.0722


# ── 3D 잡음(연기 무늬). 격자 값 잡음 + 세 겹 ──
class Noise3:
    def __init__(self, seed: int, n: int = 64):
        self.g = np.random.default_rng(seed).random((n, n, n)).astype(np.float32)
        self.n = n

    def __call__(self, P: np.ndarray) -> np.ndarray:
        n = self.n
        i0 = np.floor(P).astype(np.int64)
        f = (P - i0).astype(np.float32)
        f = f * f * (3 - 2 * f)
        out = np.zeros(len(P), np.float32)
        for dx in (0, 1):
            for dy in (0, 1):
                for dz in (0, 1):
                    w = (f[:, 0] if dx else 1 - f[:, 0]) * (f[:, 1] if dy else 1 - f[:, 1]) * (f[:, 2] if dz else 1 - f[:, 2])
                    out += w * self.g[(i0[:, 0] + dx) % n, (i0[:, 1] + dy) % n, (i0[:, 2] + dz) % n]
        return out

    def fbm(self, P: np.ndarray) -> np.ndarray:
        return (self(P) * 0.55 + self(P * 2.03 + 17.1) * 0.3 + self(P * 4.11 + 41.7) * 0.15)


# ── 장면 기하 ──
def heightfield(P_mm: np.ndarray, cell: float = 4.0, R: float = 560.0) -> tuple:
    """지도 점(작업대 위 높이)으로 칸마다 가장 높은 값. 그림자 판정에 쓴다"""
    n = int(2 * R / cell)
    H = np.zeros((n, n), np.float32)
    ij = np.floor((P_mm[:, :2] + R) / cell).astype(int)
    ok = (ij >= 0).all(1) & (ij < n).all(1) & (P_mm[:, 2] > 3.0)
    np.maximum.at(H, (ij[ok, 0], ij[ok, 1]), P_mm[ok, 2].astype(np.float32))
    H = cv2.dilate(H, np.ones((2, 2), np.uint8))
    return H, cell, R


def h_at(hf, xy_mm: np.ndarray) -> np.ndarray:
    H, cell, R = hf
    ij = np.clip(np.floor((xy_mm + R) / cell).astype(int), 0, H.shape[0] - 1)
    return H[ij[..., 0], ij[..., 1]]


def cam_rays(K: np.ndarray, W: int, H: int, step: int) -> tuple:
    vs, us = np.mgrid[0:H:step, 0:W:step]
    d = np.stack([(us - K[0, 2]) / K[0, 0], (vs - K[1, 2]) / K[1, 1], np.ones_like(us, float)], -1)
    return vs, us, d


def to_world(viewmat: np.ndarray, d_cam: np.ndarray, z: np.ndarray) -> np.ndarray:
    Tcw = np.linalg.inv(viewmat)
    return (d_cam * z[..., None]) @ Tcw[:3, :3].T + Tcw[:3, 3]


def project(viewmat: np.ndarray, K: np.ndarray, X: np.ndarray) -> tuple:
    Xc = X @ viewmat[:3, :3].T + viewmat[:3, 3]
    z = Xc[..., 2]
    return np.stack([K[0, 0] * Xc[..., 0] / z + K[0, 2], K[1, 1] * Xc[..., 1] / z + K[1, 2]], -1), z


class Weld:
    """한 용접 자리. A: 아크 자리(작업대 m), S: 작업대 면(mm → mm), hf: 높이 칸"""

    def __init__(self, A: np.ndarray, S, hf, level: dict):
        self.A, self.S, self.hf, self.lv = np.asarray(A, float), S, hf, level

    def arc_power(self, t: int) -> float:
        return self.lv["arc"] * (1.0 + 0.25 * math.sin(2.3 * t + 0.7) * math.cos(1.1 * t))    # 깜빡임

    def surface_light(self, X: np.ndarray, n: np.ndarray, t: int) -> np.ndarray:
        """면이 아크에서 받는 빛(주변 빛 = 1 기준). 그림자: 면 → 아크 사이를 16번 짚어 높이 칸보다 낮으면 가림"""
        L = self.A - X
        r2 = np.maximum((L ** 2).sum(-1), 1e-4)
        cos = np.clip((n * L).sum(-1) / np.sqrt(r2), 0.0, 1.0)
        lit = np.ones(X.shape[:-1], np.float32)
        for s in np.linspace(0.08, 0.92, 16):
            Q = (X + (self.A - X) * s) * 1000.0
            hq = h_at(self.hf, Q[..., :2]) + self.S(Q[..., :2].reshape(-1, 2)).reshape(Q.shape[:-1])
            lit *= np.where(Q[..., 2] < hq - 2.0, 0.15, 1.0)          # 0.15: 둘레에서 되튄 빛
        return self.arc_power(t) * cos * lit / r2

    def density(self, X: np.ndarray, t: int, noise: Noise3) -> np.ndarray:
        """연기 밀도(1/m). 아크에서 위로: 폭이 높이에 따라 퍼지고 가운데 줄이 흔들린다 + 둘레의 옅은 안개"""
        h = X[..., 2] - self.A[2]
        hp = np.maximum(h, 0.0)
        drift = np.stack([0.18 * hp + 0.012 * np.sin(18 * hp + 0.9 * t), 0.06 * hp + 0.012 * np.cos(15 * hp + 0.6 * t)], -1)
        d2 = ((X[..., :2] - self.A[:2] - drift) ** 2).sum(-1)
        sig = 0.006 + 0.28 * hp
        plume = self.lv["smoke"] * (0.006 / sig) ** 1.2 * np.exp(-d2 / (2 * sig ** 2)) * (h > -0.004)
        r = np.sqrt(((X[..., :2] - self.A[:2]) ** 2).sum(-1))
        haze = self.lv["haze"] * np.exp(-r / 0.18) * np.exp(-hp / 0.12) * (h > -0.01)
        q = noise.fbm(np.stack([X[..., 0] * 45, X[..., 1] * 45, X[..., 2] * 45 - 0.9 * t], -1).reshape(-1, 3)).reshape(h.shape)
        return (plume * (0.25 + 1.5 * q ** 2) + haze * (0.6 + 0.8 * q)).astype(np.float32)


def normals(Xw: np.ndarray, snap: np.ndarray) -> np.ndarray:
    """세계 점(낮은 해상도)에서 면 법선. 작업대에 붙은 픽셀은 위(0,0,1)"""
    Xs = np.stack([cv2.GaussianBlur(Xw[..., i].astype(np.float32), (5, 5), 1.2) for i in range(3)], -1)
    du = np.gradient(Xs, axis=1)
    dv = np.gradient(Xs, axis=0)
    n = np.cross(du, dv)
    n /= np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-9)
    n *= np.where(n[..., 2:3] < 0, -1.0, 1.0)
    n[snap] = (0.0, 0.0, 1.0)
    return n


def render_fx(clean: np.ndarray, depth: np.ndarray, snap: np.ndarray, viewmat: np.ndarray, K: np.ndarray, weld: Weld,
              t: int, gain: float, noise: Noise3, rng, shutter: float, auto: float | None = None) -> dict:
    """외란을 입힌 영상 한 장. gain: 노출(자동 노출 값에 곱함, 짧은 = 1, 긴 = LONG). shutter: 노출 시간(s, 불꽃 줄 길이).
    돌려주는 값: ldr(uint8), exposure, hdr(노출 전 장면 빛, 깨끗한 영상 = 1 기준), smoke_T(빛줄기 투과율, 낮은 해상도 → 원래 크기)"""
    H, W = depth.shape
    st = 4
    vs, us, d = cam_rays(K, W, H, st)
    hS, wS = vs.shape
    z = depth[vs, us].astype(float)
    known = z > 0
    zf = np.where(known, z, 0.6)                                    # 깊이를 모르는 곳은 0.6m 뒤 면으로
    Xw = to_world(viewmat, d, zf)
    n = normals(Xw, snap[vs, us] & known)
    n[~known] = -(Xw[~known] - np.linalg.inv(viewmat)[:3, 3]) / np.linalg.norm(Xw[~known] - np.linalg.inv(viewmat)[:3, 3], axis=-1, keepdims=True)
    E = weld.surface_light(Xw, n, t)                                # (hS, wS)
    # 연기: 카메라에서 면까지 깊이로 40번 행진(빛줄기 길이 = dz × |d|)
    C = np.linalg.inv(viewmat)[:3, 3]
    nz = 40
    zmax = np.minimum(zf, 0.9)
    tau = np.zeros((hS, wS), np.float32)
    S = np.zeros((hS, wS, 3), np.float32)
    amb = float(s2l(clean).mean())
    dlen = np.linalg.norm(d, axis=-1)
    P = weld.arc_power(t)
    for k in range(nz):
        zk = 0.01 + (k + 0.5) / nz * (zmax - 0.01)
        dz = (zmax - 0.01) / nz
        X = to_world(viewmat, d, zk)
        rho = weld.density(X, t, noise)
        ds = dz * dlen
        Lv = X - weld.A
        r2 = np.maximum((Lv ** 2).sum(-1), 2.5e-5)
        to_cam = C - X
        cos = (Lv * to_cam).sum(-1) / np.sqrt(r2) / np.maximum(np.linalg.norm(to_cam, axis=-1), 1e-6)
        g = 0.55
        phase = (1 - g * g) / (1 + g * g - 2 * g * cos) ** 1.5
        Tk = np.exp(-tau)
        src = rho * ds * Tk * 0.85
        S += src[..., None] * SMOKE_RGB * (amb + 0.25 * (P * phase / r2)[..., None] * ARC_RGB)   # 0.25: 연기가 빛을 먹는 몫
        tau += rho * ds
    T = np.exp(-tau)
    up = lambda a: cv2.resize(a.astype(np.float32), (W, H), interpolation=cv2.INTER_LINEAR)   # noqa: E731
    Lc = s2l(clean)
    hdr = Lc * (1.0 + up(E)[..., None] * ARC_RGB) * up(T)[..., None] + np.stack([up(S[..., c]) for c in range(3)], -1)
    # 아크 자체: 보이면 아주 밝은 점 + 번짐(핵·후광·넓은 꼬리), 가려지면 후광만 약하게
    (ua, va), za = project(viewmat, K, weld.A[None])[0][0], project(viewmat, K, weld.A[None])[1][0]
    if za > 0:
        ui, vi = int(round(ua)), int(round(va))
        vis = 1.0
        if 0 <= ui < W and 0 <= vi < H and 0 < depth[vi, ui] < za - 0.006:
            vis = 0.08
        yy, xx = np.mgrid[0:H, 0:W]
        rr = np.hypot(xx - ua, yy - va)
        core = P * 2.0e4 * vis * np.exp(-rr ** 2 / (2 * 2.5 ** 2))
        halo = P * 60.0 * (vis * 0.7 + 0.3) * np.exp(-rr ** 2 / (2 * 18.0 ** 2))
        tail = P * 6.0 / (1 + (rr / 40.0) ** 2) ** 1.4
        hdr += (core + halo + tail)[..., None] * ARC_RGB
    # 스패터: 포물선 줄(노출 시간만큼)
    spark = np.zeros((H, W, 3), np.float32)
    for _ in range(int(weld.lv["sparks"] * (shutter / (1 / 60)) ** 0.3)):
        v = rng.normal(size=3)
        v[2] = abs(v[2]) + 0.3
        v = v / np.linalg.norm(v) * rng.uniform(0.4, 1.8)
        t0 = rng.uniform(0.0, 0.12)
        taus = np.linspace(t0, t0 + shutter, 6)
        pts = weld.A + v * taus[:, None] + 0.5 * np.array([0, 0, -9.8]) * taus[:, None] ** 2
        pts = pts[pts[:, 2] > weld.A[2] - 0.003]
        if len(pts) < 2:
            continue
        uv, zz = project(viewmat, K, pts)
        if (zz <= 0.01).any():
            continue
        mid = uv[len(uv) // 2]
        mi, mj = int(np.clip(mid[1], 0, H - 1)), int(np.clip(mid[0], 0, W - 1))
        if 0 < depth[mi, mj] < zz[len(zz) // 2] - 0.005:
            continue
        b = rng.uniform(15, 60) * min(1.0, (1 / 60) / shutter) ** 0.5     # 길게 찍으면 한 픽셀에 머무는 시간이 짧다
        cv2.polylines(spark, [np.round(uv * 4).astype(np.int32)], False, (b, b, b), 1, cv2.LINE_8, shift=2)
    hdr += cv2.GaussianBlur(spark, (3, 3), 0.7)[..., :1] * SPARK_RGB
    veil = 0.0008 * P * 2.0e4 * 2 * math.pi * 2.5 ** 2 / (H * W) * (1.0 if za > 0 else 0.0)   # 렌즈 안 흐린 빛
    hdr += veil
    # 자동 노출: 깨끗한 영상의 기하 평균 밝기를 지키되, 밝은 곳(98번째)이 4배를 넘지 않게(카메라는 하이라이트를 지킨다)
    if auto is None:
        Y = lum(hdr)
        Yc = lum(Lc)
        key = float(np.exp(np.log(Yc + 1e-3).mean()) / np.exp(np.log(Y + 1e-3).mean()))
        auto = min(key, 4.0 / float(np.percentile(Y, 98)))
    e = auto * gain
    x = np.clip(hdr * e, 0, 1.5)
    FW = 4000.0                                                       # 픽셀 하나가 받는 광자(포화) · 읽기 잡음 3
    noisy = (rng.poisson(np.clip(x, 0, 1.2) * FW) + rng.normal(0, 3.0, x.shape)) / FW
    return {"ldr": l2s(noisy), "exposure": float(e), "auto": float(auto), "hdr": hdr.astype(np.float32), "T": up(T)}


# ── 되살리기 ──
def r_2d(img: np.ndarray) -> np.ndarray:
    """영상 하나만 쓰는 보정(공정한 기준): 밝기 맞추기 → 잡음 줄이기 → 포화 메우기 → 어둠 걷기(Dark Channel Prior) → 약한 국소 밝기"""
    lin = s2l(img)
    k = 0.2 / max(float(np.median(lum(lin))), 1e-4)
    base = l2s(lin * min(k, 16.0))
    base = cv2.fastNlMeansDenoisingColored(base, None, 5, 5, 7, 21)
    sat = cv2.dilate((img.max(-1) >= 250).astype(np.uint8), np.ones((7, 7), np.uint8))
    out = cv2.inpaint(base, sat, 5, cv2.INPAINT_TELEA) if sat.any() else base
    I = out.astype(np.float32) / 255.0
    dark = cv2.erode(I.min(-1), np.ones((15, 15), np.uint8))
    flat = dark.ravel()
    top = np.argsort(flat)[-max(1, flat.size // 1000):]
    A = np.clip(I.reshape(-1, 3)[top].mean(0), 0.3, 1.0)
    t = 1.0 - 0.85 * cv2.erode((I / A).min(-1), np.ones((15, 15), np.uint8))
    t = np.maximum(cv2.GaussianBlur(t, (0, 0), 6), 0.25)
    J = np.clip((I - A) / t[..., None] + A, 0, 1)
    lab = cv2.cvtColor((J * 255).astype(np.uint8), cv2.COLOR_RGB2LAB)
    lab[..., 0] = cv2.createCLAHE(clipLimit=1.5, tileGridSize=(8, 8)).apply(lab[..., 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)


def hdr_merge(shots: list[tuple[np.ndarray, float]]) -> np.ndarray:
    """노출 여럿 → 장면 빛(선형). 모자 무게(포화·어둠은 0에 가깝게)"""
    num, den = 0.0, 0.0
    for img, e in shots:
        v = img.astype(np.float32) / 255.0
        w = np.clip(1.0 - np.abs(2 * v - 1) ** 4, 0.0, 1.0)
        w[img.max(-1) >= 250] = 0.0
        w = w.min(-1, keepdims=True) + 1e-4
        num = num + w * s2l(img) / e
        den = den + w
    return num / den


def r_map(cur_lin: np.ndarray, sat: np.ndarray, map_img: np.ndarray, alpha: np.ndarray, noise_floor: float) -> tuple[np.ndarray, np.ndarray]:
    """지도를 길잡이로. cur_lin: 지금 영상(선형, 노출 몫 그대로), sat: 포화 픽셀, noise_floor: 이보다 어두우면 잡음이 크다.
    1) 지금 ÷ 지도 = 빛·노출 배율 G(채널마다)를 믿을 픽셀로 잰다: 넓게(1/12 크기, 2번 되풀이) + 좁게(1/4 크기, 아크 가까이의 빠른 변화)
    2) 지금 ÷ G = 깨끗한 겉모습 추정. 3) 지도와 크게 다르고 결이 눌린 곳(연기)·포화·어둠 잡음만 지도로 메운다(부드럽게)"""
    H, W = alpha.shape
    M = s2l(map_img)
    have = alpha > 0.5
    good = have & ~sat & (lum(cur_lin) > noise_floor) & (lum(M) > 0.01)
    lr = np.log(np.maximum(cur_lin, 1e-5)) - np.log(np.maximum(M, 1e-5))
    w = good.astype(np.float32)
    s = 1 / 12
    small = lambda a: cv2.resize(a, (int(W * s), int(H * s)), interpolation=cv2.INTER_AREA)   # noqa: E731
    big = lambda a: cv2.resize(a, (W, H), interpolation=cv2.INTER_LINEAR)                     # noqa: E731
    G = np.zeros_like(lr)
    for _ in range(2):
        for c in range(3):
            num = cv2.GaussianBlur(small(lr[..., c] * w), (0, 0), 3)
            den = cv2.GaussianBlur(small(w), (0, 0), 3)
            G[..., c] = big(num / np.maximum(den, 1e-4))
        res = np.abs(lr - G).mean(-1)
        w = good * np.exp(-(res / 0.35) ** 2)
    # 둘째 겹: 아크 가까이는 빛이 빨리 변한다(핀 한쪽만 밝다). 1/4 크기에서 좁게(약 12px) 남은 배율을 더 잰다
    # (좁은 창마다 a·지도 + b로 안개까지 푸는 유도 필터 방식도 해 봤다: 잡음을 키워 PSNR이 3dB 떨어졌다)
    s4 = 1 / 4
    sm4 = lambda a: cv2.resize(a, (int(W * s4), int(H * s4)), interpolation=cv2.INTER_AREA)   # noqa: E731
    r = lr - G
    w2 = good * np.exp(-(np.abs(r).mean(-1) / 0.6) ** 2)
    for c in range(3):
        num = cv2.GaussianBlur(sm4(r[..., c] * w2), (0, 0), 3)
        den = cv2.GaussianBlur(sm4(w2), (0, 0), 3)
        G[..., c] += big(num / np.maximum(den, 0.05) * np.minimum(den / 0.05, 1.0))
    est = cur_lin / np.exp(G)
    diff = cv2.GaussianBlur(np.abs(np.log(lum(est) + 0.01) - np.log(lum(M) + 0.01)), (0, 0), 4)
    wm = np.clip((diff - 0.25) / 0.35, 0, 1)
    # 결이 살아 있으면 지금 영상을 믿는다: 연기는 대비를 눌러 평평하게 만든다. 국소 대비(로그 밝기의 표준편차)가 지도의 60%를 넘으면 덜 메운다
    ls = lambda q: np.sqrt(np.maximum(cv2.GaussianBlur(q * q, (0, 0), 3) - cv2.GaussianBlur(q, (0, 0), 3) ** 2, 0))   # noqa: E731
    q = ls(np.log(lum(est) + 0.01)) / np.maximum(ls(np.log(lum(M) + 0.01)), 0.03)
    wm *= 1.0 - np.clip((q - 0.4) / 0.3, 0, 1)
    wm = np.maximum(wm, cv2.GaussianBlur(sat.astype(np.float32), (0, 0), 4) * 2)
    wm = np.maximum(wm, np.clip((noise_floor * 2.5 - lum(cur_lin)) / (noise_floor * 2), 0, 1))
    wm = np.clip(wm, 0, 1) * have
    out = est * (1 - wm[..., None]) + M * wm[..., None]
    return l2s(out), wm


def restore_all(shot: dict, longshot: dict, map_img: np.ndarray, alpha: np.ndarray) -> tuple[dict, dict]:
    img = shot["ldr"]
    out = {"none": img, "2d": r_2d(img)}
    nf = 6.0 / 4000.0                                                # 읽기 잡음 3 → 신호가 잡음의 두 배쯤 되는 바닥
    sat = img.max(-1) >= 250
    out["map"], wm = r_map(s2l(img), sat, map_img, alpha, nf)
    rad = hdr_merge([(img, shot["exposure"]), (longshot["ldr"], longshot["exposure"])])
    tm = rad * shot["exposure"]
    out["hdr"] = r_2d(l2s(tm / (1 + tm)) if tm.max() > 1 else l2s(tm))
    sat2 = (img.max(-1) >= 250) & (longshot["ldr"].max(-1) >= 250)
    out["hdr_map"], wm2 = r_map(rad * shot["exposure"], sat2, map_img, alpha, nf / LONG)
    out["maponly"] = np.where(alpha[..., None] > 0.5, map_img, img).astype(np.uint8)   # 견줄 것: 지도 그림만(지금 영상을 버림)
    return out, {"map": wm, "hdr_map": wm2}


# ── 재기 ──
def psnr_gain(img: np.ndarray, ref: np.ndarray, m: np.ndarray) -> float | None:
    if m.sum() < 50:
        return None
    return round(SP.psnr_gain(img, ref, m), 2)


def ssim_gray(a: np.ndarray, b: np.ndarray, m: np.ndarray) -> float | None:
    if m.sum() < 50:
        return None
    x, y = lum(a.astype(np.float32) / 255), lum(b.astype(np.float32) / 255)
    x = x * float(np.median(y[m]) / max(np.median(x[m]), 1e-3))
    g = lambda q: cv2.GaussianBlur(q, (11, 11), 1.5)   # noqa: E731
    mx, my = g(x), g(y)
    vx, vy, cxy = g(x * x) - mx ** 2, g(y * y) - my ** 2, g(x * y) - mx * my
    s = ((2 * mx * my + 1e-4) * (2 * cxy + 9e-4)) / ((mx ** 2 + my ** 2 + 1e-4) * (vx + vy + 9e-4))
    return round(float(s[m].mean()), 4)


class Seam:
    """대상 핀 밑동 둘레(이음선). 2mm마다 점과 작업대 위 바깥 법선"""

    def __init__(self, fp_mm: np.ndarray, S):
        fp = np.asarray(fp_mm, float)
        fp = np.vstack([fp, fp[:1]])
        seg = np.diff(fp, axis=0)
        L = np.hypot(seg[:, 0], seg[:, 1])
        s = np.arange(0, L.sum(), 2.0)
        cum = np.r_[0, np.cumsum(L)]
        j = np.clip(np.searchsorted(cum, s, side="right") - 1, 0, len(seg) - 1)
        f = (s - cum[j]) / np.maximum(L[j], 1e-9)
        xy = fp[j] + seg[j] * f[:, None]
        tng = seg[j] / np.maximum(L[j], 1e-9)[:, None]
        nrm = np.stack([tng[:, 1], -tng[:, 0]], 1)
        c = fp[:-1].mean(0)
        nrm *= np.where(((xy - c) * nrm).sum(1) < 0, -1.0, 1.0)[:, None]
        self.xy, self.n = xy, nrm
        self.z = S(xy)

    def world(self, off_mm: float = 0.0) -> np.ndarray:
        xy = self.xy + self.n * off_mm
        return np.c_[xy, self.z] / 1000.0

    def profiles(self, viewmat, K, depth) -> dict | None:
        """이 시점에서 보이는 둘레 점: 영상 자리, 영상 법선, 깊이(mm)"""
        H, W = depth.shape
        uv, z = project(viewmat, K, self.world())
        uv2, _ = project(viewmat, K, self.world(1.0))
        nimg = uv2 - uv
        nimg /= np.maximum(np.linalg.norm(nimg, axis=1, keepdims=True), 1e-9)
        ui, vi = np.round(uv[:, 0]).astype(int), np.round(uv[:, 1]).astype(int)
        inside = (z > 0) & (ui >= 20) & (ui < W - 20) & (vi >= 20) & (vi < H - 20)
        vis = np.zeros(len(z), bool)
        vis[inside] = depth[vi[inside], ui[inside]] > z[inside] - 0.008
        vis[inside] &= depth[vi[inside], ui[inside]] > 0
        if vis.sum() < 8:
            return None
        return {"uv": uv[vis], "n": nimg[vis], "z_mm": z[vis] * 1000.0}

    @staticmethod
    def edges(img: np.ndarray, pr: dict, center: np.ndarray | None = None, half: float = 6.0) -> tuple[np.ndarray, np.ndarray]:
        """법선마다 가장 센 밝기 경계의 자리(px, 법선 방향)와 세기. center가 있으면 그 자리 ±half 안에서만 찾는다"""
        g = cv2.GaussianBlur(lum(img.astype(np.float32)), (0, 0), 1.0)
        g = g / max(float(np.median(g)), 1.0) * 100.0
        c0 = np.zeros(len(pr["uv"])) if center is None else center
        ts = np.arange(-half, half + 0.01, 0.5)
        P = pr["uv"][:, None, :] + pr["n"][:, None, :] * (c0[:, None] + ts[None, :])[..., None]
        prof = cv2.remap(g, P[..., 0].astype(np.float32), P[..., 1].astype(np.float32), cv2.INTER_LINEAR)
        der = np.abs(np.diff(prof, axis=1))
        k = der.argmax(1)
        kk = np.clip(k, 1, der.shape[1] - 2)
        r = np.arange(len(k))
        a, b, c = der[r, kk - 1], der[r, kk], der[r, kk + 1]
        sub = np.where(np.abs(a - 2 * b + c) > 1e-6, 0.5 * (a - c) / (a - 2 * b + c), 0.0)
        pos = c0 + ts[kk] + 0.25 + np.clip(np.nan_to_num(sub), -1, 1) * 0.5
        return pos, der.max(1)


def seam_score(img, ref_pos, ref_c, pr, strong) -> dict:
    """깨끗한 원본의 경계 자리 ±6px 안에서 찾는다. 찾음 = 2px(약 0.5mm) 안 + 세기가 원본의 35% 넘음"""
    pos, c = Seam.edges(img, pr, center=ref_pos)
    dpx = np.abs(pos - ref_pos)[strong]
    mm = dpx * pr["z_mm"][strong] / K_F
    found = (dpx <= 2.0) & (c[strong] >= 0.35 * ref_c[strong])
    return {"seam_mm": round(float(np.median(mm)), 2), "seam_p90_mm": round(float(np.percentile(mm, 90)), 2),
            "seam_found_pct": round(100 * float(found.mean()), 1), "seam_points": int(strong.sum())}


K_F = 1.0


# ── 한 둘러보기 ──
def target_of(look: dict) -> dict | None:
    t = [o for o in look["objects"] if o.get("kind") == "target"]
    return t[0] if t else None


def pick_views(data, seam: Seam, want: int) -> list[int]:
    ok = []
    for k in range(len(data["idx"])):
        pr = seam.profiles(data["viewmat"][k], data["K"], data["depth"][k])
        if pr is not None and len(pr["uv"]) >= 15:
            ok.append(k)
    step = max(1, len(ok) // want)
    return ok[::step][:want]


def one_scan(scan: Path, out: Path, want: int, export: Path | None, rows_strip: list) -> dict:
    global K_F
    t0 = time.time()
    wb, place = build(scan)
    look = wb.look
    rig, frames, Zs, S = look["rig"], look["frames"], look["Zs"], look["S"]
    data = SP.prepare(rig, frames, Zs, S, fill_max_mm=look["fill_max_mm"])
    K_F = float(data["K"][0, 0])
    W, H = data["size"]
    tg = target_of(look)
    if tg is None:
        print(scan.name, "대상 없음: 건너뜀", flush=True)
        return {"scan": scan.name, "skipped": "no target"}
    seam = Seam(np.asarray(tg["footprint"], float)[:, :2], S)
    j = int(np.argmin(np.hypot(seam.xy[:, 0], seam.xy[:, 1])))          # 밑동 쪽 둘레 한 점에서 용접
    A = np.r_[seam.xy[j] + seam.n[j] * 1.5, seam.z[j] + 3.0] / 1000.0
    P = np.asarray(look["P"], float).copy()
    hf = heightfield(P)
    P[:, 2] += S(P[:, :2])
    C = np.asarray(look["C"])
    ks = pick_views(data, seam, want)
    hold = {int(data["idx"][k]) for k in ks}
    t1 = time.time()
    g, rep = SP.train(data, P, C, steps=STEPS, hold=hold, log=lambda *a: None, **SPLAT_OPTS)
    g = SP.clip_zone(g)
    row = {"scan": scan.name, "views": len(Zs), "held": sorted(hold), "target": {"label": tg.get("label"), "height_mm": round(float(tg["height"]), 1)},
           "arc_mm": [round(float(v) * 1000, 1) for v in A], "splat_count": rep["count"], "train_s": round(time.time() - t1, 1), "levels": {}}
    noise = Noise3(7)
    pics = {}
    for lname, lv in LEVELS.items():
        weld = Weld(A, S, hf, lv)
        per = {m: [] for m in METHODS}
        for n, k in enumerate(ks):
            clean = data["rgb"][k]
            depth, snap, vm = data["depth"][k], data["snap"][k], data["viewmat"][k]
            rng = np.random.default_rng(1000 * n + list(LEVELS).index(lname))
            sh = render_fx(clean, depth, snap, vm, data["K"], weld, t=2 * n, gain=1.0, noise=noise, rng=rng, shutter=1 / 60)
            lo = render_fx(clean, depth, snap, vm, data["K"], weld, t=2 * n + 1, gain=LONG, noise=noise, rng=rng, shutter=LONG / 60, auto=sh["auto"])
            img, al = SP.render(g, vm, data["K"], data["size"], near=SPLAT_OPTS.get("near", 0.02))[0::2]
            outs, wms = restore_all(sh, lo, img, al)
            zone = (data["cls"][k] == SP.IN) & (depth > 0)
            Xw = to_world(vm, cam_rays(data["K"], W, H, 1)[2], np.where(depth > 0, depth, 0.0))
            near = zone & (np.linalg.norm(Xw - A, axis=-1) < 0.15)
            pr = seam.profiles(vm, data["K"], depth)
            ref_pos, ref_c = Seam.edges(clean, pr, half=10.0)
            strong = ref_c >= np.percentile(ref_c, 50)
            for m in METHODS:
                im = outs[m]
                per[m].append({"view": int(data["idx"][k]), "zone_psnr": psnr_gain(im, clean, zone), "near_psnr": psnr_gain(im, clean, near),
                               "ssim": ssim_gray(im, clean, zone), "sat_pct": round(100 * float((im.max(-1) >= 250)[zone].mean()), 2),
                               **seam_score(im, ref_pos, ref_c, pr, strong)})
            per["map"][-1]["from_map_pct"] = round(100 * float(wms["map"][zone].mean()), 1)
            per["hdr_map"][-1]["from_map_pct"] = round(100 * float(wms["hdr_map"][zone].mean()), 1)
            flip = bool(frames[int(data["idx"][k])].get("flip"))
            pics[(lname, n)] = {"clean": upright(clean, flip), "short": upright(sh["ldr"], flip), "long": upright(lo["ldr"], flip),
                                "mapdraw": upright(np.where(al[..., None] > 0.5, img, 0).astype(np.uint8), flip),
                                **{m: upright(outs[m], flip) for m in METHODS},
                                "wm": upright((wms["hdr_map"] * 255).astype(np.uint8), flip), "seam": (pr, flip)}
        mean = {m: {key: (round(float(np.mean(v)), 2) if (v := [r[key] for r in per[m] if r.get(key) is not None]) else None)
                    for key in ("zone_psnr", "near_psnr", "ssim", "seam_mm", "seam_p90_mm", "seam_found_pct", "sat_pct", "from_map_pct")}
                for m in METHODS}
        row["levels"][lname] = {"params": lv, "per_view": per, "mean": mean}
        print(scan.name, lname, json.dumps({m: {a: b for a, b in v.items() if b is not None} for m, v in mean.items()}, ensure_ascii=False), flush=True)
    row["seconds"] = round(time.time() - t0, 1)
    sd = out / scan.name
    sd.mkdir(parents=True, exist_ok=True)
    best = max(range(len(ks)), key=lambda n: row["levels"]["중"]["per_view"]["none"][n]["sat_pct"])  # 아크가 가장 잘 보이는 시점
    row["show_view"] = int(data["idx"][ks[best]])
    for lname in LEVELS:
        strip(pics[(lname, best)], sd / f"strip-{lname}.jpg")
    rows_strip.append((scan.name, pics, best))
    if export is not None:
        ed = export / scan.name
        ed.mkdir(parents=True, exist_ok=True)
        save = lambda a, p: Image.fromarray(np.ascontiguousarray(a)).resize((640, 400), Image.LANCZOS).save(p, quality=86)   # noqa: E731
        save(pics[("중", best)]["clean"], ed / "clean.jpg")
        for lname in LEVELS:
            for key in ("short", "2d", "map", "hdr_map"):
                save(pics[(lname, best)][key], ed / f"{lname}-{key}.jpg")
    return row


def strip(p: dict, path: Path) -> None:
    """한 시점: 깨끗한 원본 · 외란(짧은) · 외란(긴) · 2D · 지도 길잡이 · HDR+지도 · 지도에서 가져온 몫"""
    keys = ["clean", "short", "long", "2d", "map", "hdr_map", "wm"]
    tiles = []
    pr, flip = p["seam"]
    for kk in keys:
        a = p[kk]
        if kk == "clean":                                   # 이음선 윤곽 점(재는 자리)을 원본 위에 찍는다
            a = a.copy()
            H, W = a.shape[:2]
            for u, v in pr["uv"]:
                if flip:
                    u, v = W - 1 - u, H - 1 - v
                cv2.circle(a, (int(round(u)), int(round(v))), 3, (40, 120, 255), -1)
        if a.ndim == 2:
            a = np.repeat(a[..., None], 3, -1)
        tiles.append(cv2.resize(a, (480, 300), interpolation=cv2.INTER_AREA))
    Image.fromarray(np.concatenate(tiles, 1)).save(path, quality=88)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    opts = sys.argv[1:]
    out = Path(args[0])
    out.mkdir(parents=True, exist_ok=True)
    want = int(opts[opts.index("--views") + 1]) if "--views" in opts else 8
    export = Path(opts[opts.index("--export") + 1]) if "--export" in opts else None
    scans = [Path(a) for a in args[1:] if Path(a).is_dir() and a not in (str(export),)]
    rows, strips = [], []
    for s in scans:
        rows.append(one_scan(s, out, want, export, strips))
        (out / "bench.json").write_text(json.dumps({"levels": LEVELS, "methods": METHODS, "scans": rows}, ensure_ascii=False, indent=1))
    if export is not None:
        man = {"note": "미리 계산한 결과(가상 외란을 실물 둘러보기 영상에 입힘, ADR 0027). 숫자는 시점 여럿의 평균",
               "levels": list(LEVELS), "scans": []}
        def glare(r):   # 아크가 가장 잘 보이는 둘러보기를 먼저(현장 화면은 첫 장부터 보여 준다)
            v = r["levels"]["중"]["per_view"]["none"]
            return max(x["sat_pct"] for x in v)
        for r in sorted((r for r in rows if not r.get("skipped")), key=glare, reverse=True):
            man["scans"].append({"scan": r["scan"], "view": r["show_view"], "target": r["target"],
                                 "mean": {ln: {m: {k: v for k, v in r["levels"][ln]["mean"][m].items() if v is not None} for m in METHODS} for ln in LEVELS}})
        (export / "manifest.json").write_text(json.dumps(man, ensure_ascii=False, indent=1))
    print("끝", out, flush=True)


if __name__ == "__main__":
    main()
