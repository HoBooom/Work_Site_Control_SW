"""실물 카메라 한 장면 → 관제 화면용 세계(ADR 0018). 모델 없이 도는 계산만 모았다(검사는 tests/reality/).

한 장면의 흐름:
  영상(arm/frame, 브리지가 그린 글자·선이 있다) → overlay_mask로 그 픽셀을 뺀다
  깊이 모델(depth.py) → 배율 모르는 깊이 + 안쪽 값 K
  레이저 점(find_laser) → 삼각측량 깊이(laser_depth) → 배율(scale)
  점들(unproject) → 가장 큰 평면 = 작업판(fit_plane) → 작업판 좌표(ground_frame: 작업판이 z=0, 카메라 바로 아래가 원점)
  작업판 위로 솟은 점 → 물체 덩어리(objects_from_points: 바닥 윤곽 + 높이)
  용접할 대상(pick_target): 브리지가 낸 경로(arm/plan)에 가장 가까운 덩어리, 없으면 레이저 점이 닿은 덩어리
  → map 메시지(live_message, 계약 contracts/schemas/map.schema.json)

단위: 안에서는 mm. 카메라 축은 OpenCV(x 오른쪽, y 아래, z 앞).
"""

from __future__ import annotations

import base64
import math
from dataclasses import dataclass, field

import numpy as np

OVERLAY_TOP_PX = 40  # 브리지가 맨 위에 상태 글자를 쓴다(VISION SHEET ok …)
GL_FROM_CV = np.diag([1.0, -1.0, -1.0])  # OpenCV 카메라 축 → 계약의 카메라 축(-z를 보고 +y가 위)


# ── 영상 ──

def overlay_mask(rgb: np.ndarray) -> np.ndarray:
    """브리지가 영상 위에 그린 것(맨 위 글자, 노란 선·원, 초록 글자)을 True로. 그 픽셀은 깊이·물체에서 뺀다"""
    r, g, b = (rgb[..., i].astype(np.int16) for i in range(3))
    m = np.zeros(rgb.shape[:2], bool)
    m[:OVERLAY_TOP_PX] = True
    m |= (g > 190) & (r < 90) & (b < 90)  # 초록 글자
    m |= (r > 190) & (g > 190) & (b < 70)  # 노란 선·원
    m |= (b > 190) & (r < 80) & (g < 80)  # 파란 원(시작점)
    m |= (r > 190) & (b > 190) & (g < 80)  # 자홍 원(끝점)
    return _dilate(m, 2)


def overlay_path(rgb: np.ndarray, spot: tuple[float, float] | None = None, min_len_px: float = 40.0) -> np.ndarray | None:
    """브리지가 그린 노란 선(팀원 선 인식 결과)을 경로 픽셀로 되읽는다. arm/plan이 없을 때(찾는 중) 쓴다.
    레이저 둘레 노란 원은 빼고, 가장 긴 노란 묶음을 주축 방향으로 정렬해 몇 점으로 줄인다"""
    r, g, b = (rgb[..., i].astype(np.int16) for i in range(3))
    yel = (r > 190) & (g > 160) & (b < 90)
    yel[:OVERLAY_TOP_PX] = False
    best, best_len = None, min_len_px
    for comp in _components(yel):
        if len(comp) < 20:
            continue
        xy = comp[:, ::-1].astype(float)
        c = xy.mean(0)
        if spot is not None and np.linalg.norm(c - np.asarray(spot)) < 30:
            continue
        _, sv, vt = np.linalg.svd(xy - c, full_matrices=False)
        t = (xy - c) @ vt[0]
        length = float(t.max() - t.min())
        if length > best_len and sv[1] < 0.35 * sv[0]:  # 길쭉해야 선이다(원은 둘 다 비슷하다)
            best, best_len = (xy, c, vt[0], t), length
    if best is None:
        return None
    xy, c, ax, t = best
    edges = np.linspace(t.min(), t.max(), 9)
    out = []
    for a, b_ in zip(edges[:-1], edges[1:]):
        sel = (t >= a) & (t <= b_)
        if sel.any():
            out.append(xy[sel].mean(0))
    return np.array(out) if len(out) >= 2 else None


def _dilate(m: np.ndarray, r: int) -> np.ndarray:
    out = m.copy()
    h, w = m.shape
    P = np.pad(m, r)
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            out |= P[r + dy:r + dy + h, r + dx:r + dx + w]
    return out


def _components(mask: np.ndarray, conn8: bool = True) -> list[np.ndarray]:
    """True 픽셀의 이웃 묶음들. 각 묶음은 (N, 2) [행, 열]. 작은 마스크(레이저 심, 물체 칸 격자)에만 쓴다"""
    seen = np.zeros(mask.shape, bool)
    h, w = mask.shape
    steps = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)] if conn8 else [(-1, 0), (1, 0), (0, -1), (0, 1)]
    out = []
    for y0, x0 in zip(*np.nonzero(mask)):
        if seen[y0, x0]:
            continue
        seen[y0, x0] = True
        stack, comp = [(y0, x0)], []
        while stack:
            y, x = stack.pop()
            comp.append((y, x))
            for dy, dx in steps:
                yy, xx = y + dy, x + dx
                if 0 <= yy < h and 0 <= xx < w and mask[yy, xx] and not seen[yy, xx]:
                    seen[yy, xx] = True
                    stack.append((yy, xx))
        out.append(np.array(comp))
    return out


def find_laser(rgb: np.ndarray, ignore: np.ndarray | None = None, min_halo: int = 8) -> tuple[float, float] | None:
    """레이저 점 픽셀(u, v). 레이저는 가운데가 하얗게 포화되고 둘레가 빨갛다. 빨간 칠(작업물의 붉은 표시)은 하얀 심이 없어 빠진다"""
    r, g, b = (rgb[..., i].astype(np.int16) for i in range(3))
    core = (r > 235) & (g > 185) & (b > 185)
    if ignore is not None:
        core &= ~ignore
    red = (r - np.maximum(g, b)) > 60
    best, best_halo = None, min_halo - 1
    h, w = core.shape
    for comp in _components(core):
        if len(comp) > 4000:  # 넓게 하얀 곳(종이 반사)은 레이저가 아니다
            continue
        cy, cx = comp.mean(0)
        y0, y1, x0, x1 = int(max(0, cy - 14)), int(min(h, cy + 15)), int(max(0, cx - 14)), int(min(w, cx + 15))
        halo = int(red[y0:y1, x0:x1].sum())
        if halo > best_halo:
            best, best_halo = (float(cx), float(cy)), halo
    return best


# ── 기하 ──

def scale_K(K: np.ndarray, from_wh: tuple[int, int], to_wh: tuple[int, int]) -> np.ndarray:
    """해상도를 바꾼 영상의 안쪽 값(잘라 내지 않고 늘이거나 줄인 경우)"""
    sx, sy = to_wh[0] / from_wh[0], to_wh[1] / from_wh[1]
    K2 = np.array(K, float).copy()
    K2[0] *= sx
    K2[1] *= sy
    return K2


def laser_depth(spot_uv: tuple[float, float], K: np.ndarray, baseline_mm: float) -> float | None:
    """레이저가 카메라 광축과 나란하고 baseline_mm만큼 옆에서 나간다고 보면, 점이 화면 가운데에서 r 픽셀 떨어졌을 때
    깊이 z = f · b / r(삼각측량). 점이 가운데에 너무 가까우면(r 작음) 믿을 수 없어 None"""
    u, v = spot_uv
    f = (K[0, 0] + K[1, 1]) / 2
    r = math.hypot(u - K[0, 2], v - K[1, 2])
    if r < 15:
        return None
    return f * baseline_mm / r


def unproject(depth: np.ndarray, K: np.ndarray, stride: int = 1, mask: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    """깊이 그림 → 카메라 좌표 점(N, 3)과 그 픽셀(N, 2: u, v)"""
    h, w = depth.shape
    vs, us = np.mgrid[0:h:stride, 0:w:stride]
    us, vs = us.ravel(), vs.ravel()
    d = depth[vs, us]
    ok = np.isfinite(d) & (d > 0)
    if mask is not None:
        ok &= ~mask[vs, us]
    us, vs, d = us[ok], vs[ok], d[ok]
    P = np.stack([(us - K[0, 2]) / K[0, 0] * d, (vs - K[1, 2]) / K[1, 1] * d, d], 1)
    return P, np.stack([us, vs], 1)


def fit_plane(P: np.ndarray, tol: float, iters: int = 300, seed: int = 0) -> tuple[np.ndarray, float, np.ndarray]:
    """가장 많은 점이 올라앉는 평면 n·x + d = 0(RANSAC 뒤 맞은 점으로 최소제곱). n은 카메라(원점) 쪽을 보게 한다(d > 0).
    돌려주는 값: n, d, 맞은 점 마스크"""
    rng = np.random.default_rng(seed)
    n_best, d_best, best = None, 0.0, -1
    N = len(P)
    sub = P if N <= 20000 else P[rng.choice(N, 20000, replace=False)]
    for _ in range(iters):
        a, b, c = sub[rng.choice(len(sub), 3, replace=False)]
        n = np.cross(b - a, c - a)
        nn = np.linalg.norm(n)
        if nn < 1e-9:
            continue
        n /= nn
        d = -float(n @ a)
        cnt = int((np.abs(sub @ n + d) < tol).sum())
        if cnt > best:
            n_best, d_best, best = n, d, cnt
    inl = np.abs(P @ n_best + d_best) < tol
    Q = P[inl]
    c = Q.mean(0)
    _, _, vt = np.linalg.svd(Q - c, full_matrices=False)
    n = vt[2]
    d = -float(n @ c)
    if d < 0:
        n, d = -n, -d
    return n, d, np.abs(P @ n + d) < tol


@dataclass
class Ground:
    """작업판 좌표: 작업판이 z=0(위가 +z), 원점은 카메라 바로 아래, +x는 카메라가 보는 쪽을 작업판에 눕힌 방향"""
    R: np.ndarray  # 카메라 → 작업판 회전
    foot: np.ndarray  # 카메라 좌표에서 본 원점(카메라 바로 아래 작업판 위 점)
    height: float  # 카메라 높이(mm)

    def from_cam(self, P: np.ndarray) -> np.ndarray:
        return (np.atleast_2d(P) - self.foot) @ self.R.T

    def camera_position(self) -> np.ndarray:
        return self.from_cam(np.zeros(3))[0]


FLAT_MIN = 0.35  # 광축의 수평 성분이 이보다 작으면 '거의 바로 아래를 본다'(손목 카메라는 자주 그렇다)


def ground_frame(n: np.ndarray, d: float) -> Ground:
    """+x(앞)는 광축을 작업판에 눕힌 방향. 거의 바로 아래를 볼 때는 영상 위쪽(-y)을 앞으로 한다:
    그래야 뒤따라 보는 화면의 왼쪽·오른쪽이 카메라 영상과 같다(광축으로 잡으면 미세한 기울기에 따라 앞이 영상 아래가 되어 뒤집힌다)"""
    z = n / np.linalg.norm(n)
    fwd = np.array([0.0, 0.0, 1.0])
    x = fwd - (fwd @ z) * z
    if np.linalg.norm(x) < FLAT_MIN:
        x = np.array([0.0, -1.0, 0.0]) - (np.array([0.0, -1.0, 0.0]) @ z) * z
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    return Ground(R=np.stack([x, y, z]), foot=-d * z, height=float(d))


# ── 물체 ──

def convex_hull(pts: np.ndarray) -> np.ndarray:
    """2D 볼록 껍질(시계 반대, monotone chain)"""
    P = np.unique(np.round(pts, 3), axis=0)
    if len(P) < 3:
        return P
    P = P[np.lexsort((P[:, 1], P[:, 0]))]

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for p in P:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in P[::-1]:
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return np.array(lower[:-1] + upper[:-1])


@dataclass
class Blob:
    footprint: np.ndarray  # (K, 2) 작업판 위 윤곽 mm
    height: float
    idx: np.ndarray  # 이 덩어리에 든 점 번호
    center: np.ndarray = field(default_factory=lambda: np.zeros(2))


def objects_from_points(Pg: np.ndarray, cell_mm: float = 4.0, min_h: float = 5.0, min_cells: int = 10,
                        max_h: float = 400.0) -> list[Blob]:
    """작업판 위로 min_h 넘게 솟은 점들을 바닥 칸 격자에서 이웃끼리 묶어 덩어리로. 큰 것부터"""
    up = np.nonzero((Pg[:, 2] > min_h) & (Pg[:, 2] < max_h))[0]
    if len(up) < min_cells:
        return []
    ij = np.floor(Pg[up, :2] / cell_mm).astype(np.int64)
    lo = ij.min(0)
    ij -= lo
    shape = tuple(ij.max(0) + 1)
    if shape[0] * shape[1] > 4_000_000:  # 이상하게 넓으면(배율이 크게 틀림) 덩어리를 내지 않는다
        return []
    occ = np.zeros(shape, bool)
    occ[ij[:, 0], ij[:, 1]] = True
    cell_of = {}
    for k, (a, b) in enumerate(map(tuple, ij)):
        cell_of.setdefault((a, b), []).append(up[k])
    blobs = []
    for comp in _components(occ):
        if len(comp) < min_cells:
            continue
        idx = np.concatenate([cell_of[(a, b)] for a, b in map(tuple, comp)])
        corners = np.concatenate([(comp + o + lo) * cell_mm for o in ((0, 0), (1, 0), (0, 1), (1, 1))])
        hull = convex_hull(corners.astype(float))
        h = float(np.percentile(Pg[idx, 2], 95))
        blobs.append(Blob(hull, h, idx, Pg[idx, :2].mean(0)))
    return sorted(blobs, key=lambda b: len(b.idx), reverse=True)


def _dist_to_polyline(p: np.ndarray, L: np.ndarray) -> float:
    if len(L) == 1:
        return float(np.linalg.norm(p - L[0]))
    best = np.inf
    for a, b in zip(L[:-1], L[1:]):
        ab = b - a
        t = np.clip((p - a) @ ab / max(ab @ ab, 1e-9), 0, 1)
        best = min(best, float(np.linalg.norm(p - (a + t * ab))))
    return best


def _inside(p: np.ndarray, poly: np.ndarray) -> bool:
    inside = False
    for (x1, y1), (x2, y2) in zip(poly, np.roll(poly, -1, 0)):
        if (y1 > p[1]) != (y2 > p[1]) and p[0] < (x2 - x1) * (p[1] - y1) / (y2 - y1 + 1e-12) + x1:
            inside = not inside
    return inside


def pick_target(blobs: list[Blob], path_g: np.ndarray | None, spot_g: np.ndarray | None, near_mm: float = 25.0) -> int | None:
    """용접할 대상 덩어리 번호. 경로가 있으면 경로에 가장 가까운 것(near_mm 안), 없으면 레이저 점이 닿은(안에 든) 것"""
    if not blobs:
        return None
    if path_g is not None and len(path_g):
        d = [min(_dist_to_polyline(np.asarray(v, float), path_g[:, :2]) for v in b.footprint) if not any(_inside(p, b.footprint) for p in path_g[:, :2]) else 0.0
             for b in blobs]
        k = int(np.argmin(d))
        return k if d[k] < near_mm else None
    if spot_g is not None:
        for k, b in enumerate(blobs):
            if _inside(spot_g[:2], b.footprint):
                return k
        d = [_dist_to_polyline(spot_g[:2], np.vstack([b.footprint, b.footprint[:1]])) for b in blobs]
        k = int(np.argmin(d))
        return k if d[k] < near_mm else None
    return None


def strip_mask(Pg: np.ndarray, path_g: np.ndarray, half_mm: float) -> np.ndarray:
    """경로(작업판 위 꺾은선)에서 half_mm 안에 드는 점. 용접할 자리를 촘촘히 보내려고"""
    L = path_g[:, :2]
    best = np.full(len(Pg), np.inf)
    for a, b in zip(L[:-1], L[1:]):
        ab = b - a
        t = np.clip((Pg[:, :2] - a) @ ab / max(ab @ ab, 1e-9), 0, 1)
        best = np.minimum(best, np.linalg.norm(Pg[:, :2] - (a + t[:, None] * ab), axis=1))
    return best < half_mm


def path_on_ground(path_px: np.ndarray, depth: np.ndarray, K: np.ndarray, g: Ground) -> np.ndarray:
    """경로 픽셀 → 작업판 좌표(그 픽셀의 깊이 둘레 5×5 중앙값으로 올린다)"""
    h, w = depth.shape
    out = []
    for u, v in np.asarray(path_px, float):
        iu, iv = int(np.clip(round(u), 2, w - 3)), int(np.clip(round(v), 2, h - 3))
        patch = depth[iv - 2:iv + 3, iu - 2:iu + 3]
        patch = patch[np.isfinite(patch) & (patch > 0)]
        if not len(patch):
            continue
        z = float(np.median(patch))
        out.append([(u - K[0, 2]) / K[0, 0] * z, (v - K[1, 2]) / K[1, 1] * z, z])
    return g.from_cam(np.array(out)) if out else np.zeros((0, 3))


# ── 메시지 ──

def quat_xyzw(R: np.ndarray) -> list[float]:
    m = R
    tr = m[0, 0] + m[1, 1] + m[2, 2]
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        q = [(m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s, 0.25 * s]
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2
        q = [0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s, (m[2, 1] - m[1, 2]) / s]
    elif m[1, 1] > m[2, 2]:
        s = math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2
        q = [(m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s, (m[0, 2] - m[2, 0]) / s]
    else:
        s = math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2
        q = [(m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s, (m[1, 0] - m[0, 1]) / s]
    q = np.array(q) / np.linalg.norm(q)
    return [round(float(v), 6) for v in q]


@dataclass
class SitePlace:
    """작업판 좌표 → 사이트 좌표(mm): 셀 자리(site-config의 cell pose)에 작업판 원점을 둔다"""
    origin_mm: np.ndarray
    yaw_deg: float = 0.0

    @property
    def R(self) -> np.ndarray:
        c, s = math.cos(math.radians(self.yaw_deg)), math.sin(math.radians(self.yaw_deg))
        return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])

    def to_site(self, Pg: np.ndarray) -> np.ndarray:
        return np.atleast_2d(Pg) @ self.R.T + self.origin_mm


def _b64(a: np.ndarray) -> str:
    return base64.b64encode(np.ascontiguousarray(a).tobytes()).decode()


def live_message(map_id: str, place: SitePlace, g: Ground, K: np.ndarray, image_hw: tuple[int, int],
                 pts_g: np.ndarray, colors: np.ndarray, blobs: list[Blob], target: int | None,
                 path_g: np.ndarray | None, spot_g: np.ndarray | None, scale_source: str, depth_source: str,
                 model_version: str | None = None, max_points: int = 30000) -> dict:
    """계약 map(phase live) 몸통(v·ts 빼고)"""
    if len(pts_g) > max_points:
        pick = np.linspace(0, len(pts_g) - 1, max_points).astype(int)
        pts_g, colors = pts_g[pick], colors[pick]
    mm = np.round(place.to_site(pts_g)).clip(-32768, 32767).astype("<i2") if len(pts_g) else np.zeros((0, 3), "<i2")
    R_site = place.R @ g.R @ GL_FROM_CV
    cam = place.to_site(g.camera_position())[0]
    fov = math.degrees(2 * math.atan(image_hw[0] / 2 / K[1, 1]))
    body = {
        "map_id": map_id,
        "phase": "live",
        "views": 1,
        "voxel_mm": 2,
        "count": int(len(mm)),
        "points": _b64(mm),
        "colors": _b64(np.clip(colors, 0, 255).astype(np.uint8)),
        "depth_source": depth_source,
        "scale_source": scale_source,
        "camera": {"position_mm": [round(float(v), 1) for v in cam], "orientation_xyzw": quat_xyzw(R_site),
                   "fov_deg": round(float(fov), 2)},
    }
    objs = []
    for k, b in enumerate(blobs[:64]):
        fp = place.to_site(np.c_[b.footprint, np.zeros(len(b.footprint))])
        if len(fp) < 3:
            continue
        o = {"id": f"obj-{k + 1}", "kind": "target" if k == target else "object",
             "footprint_mm": [[round(float(v), 1) for v in p] for p in fp[:64]], "height_mm": round(max(b.height, 0.0), 1)}
        objs.append(o)
    if objs:
        body["objects"] = objs
    if path_g is not None and len(path_g) >= 2:
        body["seams"] = [{"id": "seam-1", "points_mm": [[round(float(v), 1) for v in p] for p in place.to_site(path_g)],
                          "confidence": 0.8}]
    if spot_g is not None:
        body["laser_spot_mm"] = [round(float(v), 1) for v in place.to_site(spot_g)[0]]
    if model_version:
        body["model_version"] = model_version
    return body
