"""화각 칸 다시 보기(ADR 0028): 한 번 세운 둘러보기 지도(world) 위에서, 손목 카메라가 지금 보는 칸만 새 영상으로 다시 본다.

한 장마다:
  1 자세     카메라→밑동(OpenCV 축, mm). 관절 각 · 둘러보기 시작 자세 · 가상 팔 진짜 자세 중 하나(live.py가 고른다)
  2 지도 깊이 world 물체 높이 격자 + 작업대(z=0)로 만든 4mm 높이 격자 위로 빛줄기를 행진시켜 '지도가 맞다면 보였을 깊이'
  3 맞추기   모델 깊이 × 배율 = 지도 깊이(비의 중앙값 → 크게 어긋난 픽셀을 빼고 다시). 가상 팔 렌더러 깊이는 그대로
  4 칸       맞춘 깊이를 밑동 좌표로 펴서 칸마다 지금 높이(중앙값). 지도보다 솟음·꺼짐을 칸마다 세어 3장 연달으면 바뀜
  5 화각     화각 안에서 보인 칸들의 지금 색·높이를 위에서 본 격자 한 장으로(view). 웹은 이것만 컬러로 그린다
낸다: world/live 본문(contracts/schemas/world-live.schema.json). numpy·scipy만(맥 Mock에서도 돈다).
"""
from __future__ import annotations

import base64
import io
import math
import time
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

BOX_MM = (-120.0, 560.0, -560.0, 560.0)  # 밑동 좌표 x0, x1, y0, y1(photo.BOX_MM보다 조금 넓게)


@dataclass
class Cfg:
    cell: float = 4.0          # 바뀜 격자 한 칸(mm). world 물체 높이 격자와 같다
    rise_mm: float = 15.0      # 지도(이웃 3×3 칸의 가장 높은 곳)보다 이만큼 넘게 솟으면 '솟음'
    drop_mm: float = 15.0      # 물체 안쪽 칸(이웃 3×3 칸의 가장 낮은 곳)보다 이만큼 넘게 낮으면 '꺼짐'
    need: int = 3              # 연달아 이만큼 다르게 봐야 바뀜으로 올린다
    clear: int = 3             # 연달아 이만큼 지도대로 보이면 되돌린다
    min_cells: int = 6         # 바뀜 덩어리의 가장 작은 칸 수(4mm 칸 6개 ≈ 100mm²)
    min_pts: int = 1           # 칸 하나의 높이를 믿을 깊이 점 수(먼 곳은 칸마다 점이 하나뿐이다. 흔들림은 need장 연달음이 거른다)
    stride: int = 4            # 깊이 픽셀을 몇 칸마다
    max_range_mm: float = 900.0  # 이보다 먼 곳은 보지 않는다(작업대 밖 바닥)
    fit_tol: float = 0.08      # 맞추기에서 '지도대로'로 볼 깊이 차(비율)
    tiles: tuple = (4, 3)      # 배율을 따로 맞출 화면 조각(가로, 세로). 깊이 모델은 화면 안에서도 배율이 다르다
    tile_min: int = 40         # 조각 배율을 믿을 '지도대로' 점 수(모자라면 화면 전체 배율)
    err_k: float = 2.5         # 솟음·꺼짐 기준 = max(rise_mm, err_k × 이 장면의 높이 오차 중앙값)
    judge_max_err: float = 15.0  # 이 장면의 높이 오차 중앙값이 이보다 크면 바뀜을 판단하지 않는다(색만)
    frame_margin_mm: float = 60.0  # 프레임 각재 선에서 이 안의 칸과 앞판 너머는 판단하지 않는다(ADR 0037: 각재는 높이 격자에 없다)
    judge_r_mm: float = 480.0  # 밑동에서 이보다 먼 칸은 판단하지 않는다(지도 구역 밖: 책상 너머·의자)
    near_mm: float = 70.0      # 카메라에서 이보다 가까운 점은 버린다(화면 가장자리의 우리 끝단·렌즈 앞)
    cam_gap_mm: float = 40.0   # 카메라 높이에서 이만큼 안쪽보다 높은 점은 버린다(작업대 위 물체가 카메라 높이까지 솟을 리 없다)
    removed_share: float = 0.6  # 없어짐은 물체 단위: 그 물체에서 본 칸의 이 몫 넘게 꺼져야 낸다(가는 핀을 깊이 모델이 납작하게 내도 '없어짐'이 되지 않게)
    nb: int = 5                # 지도 높이를 견줄 이웃(칸). 지도 물체 윤곽이 번진 만큼(±2칸 = 8mm)은 봐준다
    target_share: float = 0.2  # 용접 대상은 몸통 칸의 이 몫이 꺼지면 '사라짐'(옮겨짐)으로 본다(world/target, ADR 0031). 실물: 제자리 0~0.9%, 옮긴 뒤 28~55%
    target_near_mm: float = 300.0  # 이 규칙은 카메라가 대상에서 이 안에 있을 때만(바라보기 자세 150~180mm). 멀리서는 물체 단위 '없어짐'(60%)만
    target_min_cells: int = 12  # 그리고 꺼진 칸이 이만큼은 돼야 한다(4mm 칸 12개 ≈ 190mm²)
    min_fit: float = 0.25      # 지도대로 맞은 픽셀이 이 몫보다 적으면 깊이를 못 믿는다(no_depth)
    view_max: int = 160        # 화각 격자 한 변의 칸 수 상한
    h_step: float = 1.0        # height_png 한 눈금(mm)
    vis_tol_mm: float = 6.0    # 칸이 보이는지: 칸까지 깊이가 지도 깊이보다 이만큼(+2%) 넘게 멀면 가려졌다


# ── 카메라 ──
class Pinhole:
    """가상 팔: 세로 화각만 아는 바늘구멍 카메라"""

    def __init__(self, w: int, h: int, fov_deg: float):
        self.size = (int(w), int(h))
        self.f = (h / 2.0) / math.tan(math.radians(fov_deg) / 2.0)
        self.fov_deg = float(fov_deg)

    def rays(self, px: np.ndarray) -> np.ndarray:
        x = (np.asarray(px, float) - np.array([self.size[0] / 2.0, self.size[1] / 2.0])) / self.f
        return np.concatenate([x, np.ones((len(x), 1))], 1)

    def project(self, Pc: np.ndarray) -> np.ndarray:
        return Pc[:, :2] / Pc[:, 2:3] * self.f + np.array([self.size[0] / 2.0, self.size[1] / 2.0])


class RigCam:
    """실물: 보정한 Rig(초점거리·렌즈 휨). 영상 크기가 보정 때와 다르면 픽셀을 늘인다"""

    def __init__(self, rig, w: int, h: int):
        self.rig, self.size = rig, (int(w), int(h))
        self.k = np.array([rig.size[0] / w, rig.size[1] / h])
        self.fov_deg = math.degrees(2 * math.atan((rig.size[1] / 2.0) / rig.f()))

    def rays(self, px: np.ndarray) -> np.ndarray:
        return self.rig.rays(np.asarray(px, float) * self.k)

    def project(self, Pc: np.ndarray) -> np.ndarray:
        return self.rig.project(Pc) / self.k


# ── 지도 → 높이 격자 ──
def _decode_u8(b64: str, n: int) -> np.ndarray:
    a = np.frombuffer(base64.b64decode(b64), np.uint8)
    return a[:n] if len(a) >= n else np.pad(a, (0, n - len(a)))


def _in_poly(x: np.ndarray, y: np.ndarray, poly: np.ndarray) -> np.ndarray:
    inside = np.zeros(x.shape, bool)
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        hit = ((y1 > y) != (y2 > y)) & (x < (x2 - x1) * (y - y1) / ((y2 - y1) + 1e-12) + x1)
        inside ^= hit
    return inside


def target_status(target: dict | None, wl: dict, lw=None) -> dict:
    """지도의 용접 대상이 지금도 제자리에 있나(world/target, ADR 0031). target = world.objects의 kind target, wl = 방금 낸 world/live 몸통.
    lost는 '없어짐'이 대상 물체에 걸렸을 때다. 바뀜은 카메라가 떠나도 남으므로, 새 지도가 올 때까지 lost로 남는다"""
    if not target:
        return {"status": "no_target"}
    out = {"object_id": str(target["id"])[:64]}
    if target.get("label"):
        out["label"] = str(target["label"])[:80]
    gone = next((c for c in wl.get("changes") or [] if c.get("kind") == "removed" and c.get("object_id") == target["id"]), None)
    if gone is not None:
        return dict(out, status="lost", lost_ts=int(gone.get("first_ts") or wl.get("ts") or 0))
    # 대상은 물체 단위 '없어짐'(몸통의 60%)보다 일찍 본다: 단단한 물체라 몸통의 한쪽만 비어도 옮겨진 것이고, 그러면 낸 경로를 못 쓴다
    # 가까이서(바라보기 자세쯤) 볼 때만: 멀리서는 깊이 모델이 가는 핀을 납작하게 내 몸통 일부가 꺼져 보일 수 있다
    poly = np.asarray(target.get("footprint_mm") or [], float)
    cam = (wl.get("camera") or {}).get("position_mm")
    if lw is not None and cam and len(poly) >= 3:
        # 윤곽 점은 [x, y] 또는 [x, y, z](사이트 좌표). z가 없으면 작업대 높이로 본다
        cz = float(poly[:, 2].mean()) if poly.shape[1] >= 3 else float(wl.get("table_z_mm") or 0.0)
        near = float(np.linalg.norm(np.asarray(cam, float)[:3] - np.array([*poly[:, :2].mean(0), cz]))) <= lw.cfg.target_near_mm
        share = lw.gone_share(str(target["id"]))
        if share is not None:
            out["gone_pct"] = round(100.0 * share[0], 1)
            if near and share[0] >= lw.cfg.target_share and share[1] >= lw.cfg.target_min_cells:
                return dict(out, status="lost", lost_ts=int(share[2] or wl.get("ts") or 0))
    if wl.get("status") != "ok":
        return dict(out, status="unknown", message=str(wl.get("message") or wl.get("status") or "")[:200])
    fp = wl.get("footprint_mm")
    if fp and len(poly) >= 3:
        c = poly.mean(0)
        if bool(_in_poly(np.array([c[0]]), np.array([c[1]]), np.asarray(fp, float))[0]):
            return dict(out, status="present")
    return dict(out, status="unknown", message="대상이 화각 밖이다")


@dataclass
class Grid:
    x0: float
    y0: float
    cell: float
    E: np.ndarray            # 칸마다 지도 높이(작업대에서, mm)
    obj: np.ndarray          # 칸마다 world 물체 번호(-1 = 없음)
    ids: list[str] = field(default_factory=list)

    @property
    def shape(self) -> tuple[int, int]:
        return self.E.shape

    def centers(self) -> tuple[np.ndarray, np.ndarray]:
        h, w = self.E.shape
        return self.x0 + (np.arange(w) + 0.5) * self.cell, self.y0 + (np.arange(h) + 0.5) * self.cell

    def idx(self, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        c = np.floor((x - self.x0) / self.cell).astype(int)
        r = np.floor((y - self.y0) / self.cell).astype(int)
        ok = (c >= 0) & (r >= 0) & (c < self.E.shape[1]) & (r < self.E.shape[0])
        return r, c, ok

    def height_at(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        r, c, ok = self.idx(x, y)
        out = np.zeros(np.shape(x), float)
        out[ok] = self.E[r[ok], c[ok]]
        return out


def world_grid(world: dict, place, cell: float = 4.0, box=BOX_MM) -> Grid:
    """world 메시지(사이트 좌표) → 밑동 좌표 높이 격자. 물체는 shape(높이 격자), 없으면 윤곽 × 높이"""
    x0, x1, y0, y1 = box
    W, H = int(round((x1 - x0) / cell)), int(round((y1 - y0) / cell))
    g = Grid(x0, y0, cell, np.zeros((H, W), np.float32), np.full((H, W), -1, np.int16))
    xs, ys = g.centers()
    for k, o in enumerate(world.get("objects") or []):
        g.ids.append(str(o.get("id", f"obj-{k + 1}")))
        sh = o.get("shape")
        if sh:
            o0 = place.to_base(np.array(sh["origin_mm"], float))[0]
            ub = place.to_base(np.array(sh["origin_mm"], float) + np.array(sh["u_mm"], float))[0] - o0
            vb = place.to_base(np.array(sh["origin_mm"], float) + np.array(sh["v_mm"], float))[0] - o0
            cols, rows = int(sh["cols"]), int(sh["rows"])
            hq = _decode_u8(sh["heights"], cols * rows).reshape(rows, cols).astype(np.float32) * float(sh["step_mm"])
            corners = np.array([o0, o0 + ub * cols, o0 + vb * rows, o0 + ub * cols + vb * rows])[:, :2]
            ci = np.flatnonzero((xs >= corners[:, 0].min() - cell) & (xs <= corners[:, 0].max() + cell))
            ri = np.flatnonzero((ys >= corners[:, 1].min() - cell) & (ys <= corners[:, 1].max() + cell))
            if not len(ci) or not len(ri):
                continue
            yy, xx = np.meshgrid(ys[ri], xs[ci], indexing="ij")
            A = np.array([[ub[0], vb[0]], [ub[1], vb[1]]])
            uv = np.linalg.solve(A, np.stack([xx.ravel() - o0[0], yy.ravel() - o0[1]]))
            cc, rr = np.floor(uv[0]).astype(int), np.floor(uv[1]).astype(int)
            inside = (cc >= 0) & (rr >= 0) & (cc < cols) & (rr < rows)
            h = np.zeros(len(cc), np.float32)
            h[inside] = hq[rr[inside], cc[inside]]
            h = h.reshape(yy.shape)
        else:
            fp = np.array(o.get("footprint_mm") or [], float)
            if len(fp) < 3:
                continue
            fb = place.to_base(np.c_[fp, np.zeros(len(fp))])[:, :2]
            ci = np.flatnonzero((xs >= fb[:, 0].min() - cell) & (xs <= fb[:, 0].max() + cell))
            ri = np.flatnonzero((ys >= fb[:, 1].min() - cell) & (ys <= fb[:, 1].max() + cell))
            if not len(ci) or not len(ri):
                continue
            yy, xx = np.meshgrid(ys[ri], xs[ci], indexing="ij")
            h = np.where(_in_poly(xx, yy, fb), float(o.get("height_mm", 0.0)), 0.0).astype(np.float32)
        sub, sid = g.E[np.ix_(ri, ci)], g.obj[np.ix_(ri, ci)]
        win = h > np.maximum(sub, 0.5)
        g.E[np.ix_(ri, ci)] = np.where(win, h, sub)
        g.obj[np.ix_(ri, ci)] = np.where(win, k, sid)
    return g


def frame_zone(world: dict, place, xs: np.ndarray, ys: np.ndarray, margin: float) -> np.ndarray | None:
    """world.frame의 각재 가운데 선(밑동 좌표 xy)에서 margin 안인 칸. 프레임이 없으면 None"""
    bars = (world.get("frame") or {}).get("bars") or []
    if not bars:
        return None
    X, Y = np.meshgrid(xs, ys)
    P = np.stack([X.ravel(), Y.ravel()], 1)
    near = np.zeros(len(P), bool)
    for b in bars:
        a2 = place.to_base(np.array(b["a_mm"], float))[0][:2]
        b2 = place.to_base(np.array(b["b_mm"], float))[0][:2]
        d = b2 - a2
        L2 = float(d @ d)
        t = np.zeros(len(P)) if L2 < 1e-9 else np.clip((P - a2) @ d / L2, 0.0, 1.0)
        near |= np.hypot(*(P - (a2 + t[:, None] * d)).T) < margin
        if b.get("kind") == "top" and L2 > 1e-9:
            # 앞판 너머: 기둥 사이 창으로 보이는 것은 지도(책상 높이 격자)와 견줄 수 없다
            n = np.array([-d[1], d[0]]) / math.sqrt(L2)
            base = place.to_base(np.array(world.get("base_mm") or [0.0, 0.0, 0.0], float))[0][:2] if world.get("base_mm") else np.zeros(2)
            if (base - a2) @ n > 0:  # n은 팔 밑동에서 멀어지는 쪽
                n = -n
            near |= (P - a2) @ n > -margin
    return near.reshape(X.shape)


# ── 빛줄기 ──
def march(g: Grid, o: np.ndarray, D: np.ndarray, n_max: int = 256) -> np.ndarray:
    """밑동 좌표 빛줄기 o + z·D(z = 카메라 z축 깊이) → 지도 윗면에 처음 닿는 z. 못 닿으면 inf"""
    hmax = float(g.E.max()) + 2.0
    dz = D[:, 2]
    z_tab = np.where(dz < -1e-6, -o[2] / np.where(dz < -1e-6, dz, -1.0), np.inf)
    if hmax <= 2.5 or o[2] <= 0:
        return z_tab
    z_in = np.where(dz < -1e-6, np.maximum((hmax - o[2]) / np.where(dz < -1e-6, dz, -1.0), 0.0), np.inf)
    seg = np.where(np.isfinite(z_tab), z_tab - z_in, 0.0)
    horiz = seg * np.hypot(D[:, 0], D[:, 1])
    n = int(np.clip(np.nanmax(np.where(np.isfinite(horiz), horiz, 0.0)) / (g.cell / 2.0) + 2, 8, n_max)) if len(D) else 8
    out = z_tab.copy()
    todo = np.flatnonzero(np.isfinite(z_tab) & (seg > 0))
    if not len(todo):
        return out
    t = np.linspace(0.0, 1.0, n)
    Z = z_in[todo, None] + seg[todo, None] * t[None, :]                    # (N, n)
    P = o[None, None, :] + Z[..., None] * D[todo, None, :]                 # (N, n, 3)
    Hs = g.height_at(P[..., 0], P[..., 1])
    below = P[..., 2] <= Hs
    hit = below.any(1)
    k = np.argmax(below, 1)
    kk = np.flatnonzero(hit & (k > 0))
    # 앞 칸(위)과 닿은 칸 사이를 곧게 이어 닿은 자리를 다듬는다
    a = P[kk, k[kk] - 1, 2] - Hs[kk, k[kk] - 1]
    b = P[kk, k[kk], 2] - Hs[kk, k[kk]]
    f = np.clip(a / np.maximum(a - b, 1e-6), 0, 1)
    zz = Z[kk, k[kk] - 1] + f * (Z[kk, k[kk]] - Z[kk, k[kk] - 1])
    out[todo[kk]] = zz
    k0 = np.flatnonzero(hit & (k == 0))
    out[todo[k0]] = Z[k0, 0]
    return out


def tile_scale(s: float, keep: np.ndarray, d_model: np.ndarray, d_map: np.ndarray, uu: np.ndarray, vv: np.ndarray,
               W: int, H: int, tiles=(4, 3), n_min: int = 40) -> tuple[np.ndarray, int]:
    """화면 조각마다 배율(지도대로 맞은 점만으로) → 점마다 배율(조각 가운데 사이를 겹선형으로). 바뀐 점은 keep에 없어 배율에 끼지 않는다"""
    tx, ty = tiles
    ci = np.clip((uu / W * tx).astype(int), 0, tx - 1)
    ri = np.clip((vv / H * ty).astype(int), 0, ty - 1)
    S = np.full((ty, tx), s, float)
    n_ok = 0
    for r in range(ty):
        for c in range(tx):
            m = keep & (ri == r) & (ci == c)
            if m.sum() >= n_min:
                S[r, c] = float(np.median(d_map[m] / d_model[m]))
                n_ok += 1
    # 조각 가운데 사이를 겹선형으로(조각 경계에 계단이 지지 않게)
    fx = np.clip(uu / W * tx - 0.5, 0, tx - 1)
    fy = np.clip(vv / H * ty - 0.5, 0, ty - 1)
    x0, y0 = np.floor(fx).astype(int), np.floor(fy).astype(int)
    x1, y1 = np.minimum(x0 + 1, tx - 1), np.minimum(y0 + 1, ty - 1)
    ax, ay = fx - x0, fy - y0
    out = (S[y0, x0] * (1 - ax) * (1 - ay) + S[y0, x1] * ax * (1 - ay) + S[y1, x0] * (1 - ax) * ay + S[y1, x1] * ax * ay)
    return out, n_ok


def fit_scale(d_model: np.ndarray, d_map: np.ndarray, tol: float, mode: bool = False) -> tuple[float | None, np.ndarray]:
    """모델 깊이 × s = 지도 깊이. 비의 중앙값 → 지도대로 맞은 픽셀(차 < tol)만으로 다시. 바뀐 곳은 빠진다.
    mode면 중앙값 대신 가장 많이 모인 값에서 시작한다(화면의 절반이 바뀐 장면용)"""
    ok = np.isfinite(d_model) & np.isfinite(d_map) & (d_model > 0) & (d_map > 0)
    if ok.sum() < 30:
        return None, np.zeros_like(ok)
    # 최빈에서 시작: 가까이서 본 대상이 옮겨지면 화면의 절반이 지도와 다르고, 옛 자리(지도가 더 가깝다)와 새 자리(지도가 더 멀다)가
    # 비를 양쪽으로 끌어 중앙값이 어긋난다. 그대로인 곳은 한 값에 몰린다
    lr = np.log(d_map[ok] / d_model[ok])
    lo, hi = np.percentile(lr, [2, 98])
    if mode and hi - lo > 1e-6:
        w = max(tol / 2.0, (hi - lo) / 200.0)
        hist, edges = np.histogram(lr, bins=max(8, int(math.ceil((hi - lo) / w))), range=(lo, hi))
        hist = np.convolve(hist, [0.25, 0.5, 0.25], mode="same")
        k = int(hist.argmax())
        s = float(np.exp(0.5 * (edges[k] + edges[k + 1])))
    else:
        s = float(np.exp(np.median(lr)))
    for _ in range(3):
        keep = ok & (np.abs(s * d_model - d_map) < tol * d_map)
        if keep.sum() < 30:
            return None, keep
        s = float(np.median(d_map[keep] / d_model[keep]))
    return s, keep


def _png(a: np.ndarray) -> str:
    buf = io.BytesIO()
    Image.fromarray(a).save(buf, "PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()


def _jpg(a: np.ndarray, q: int = 85) -> str:
    buf = io.BytesIO()
    Image.fromarray(a).save(buf, "JPEG", quality=q)
    return base64.b64encode(buf.getvalue()).decode()


def _hull(pts: np.ndarray) -> np.ndarray:
    """2D 볼록 껍질(모노톤 사슬). 점이 적으면 그대로"""
    p = np.unique(np.round(pts, 2), axis=0)
    if len(p) < 3:
        return p
    p = p[np.lexsort((p[:, 1], p[:, 0]))]

    def half(seq):
        h = []
        for q in seq:
            while len(h) >= 2 and ((h[-1][0] - h[-2][0]) * (q[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (q[0] - h[-2][0])) <= 0:
                h.pop()
            h.append(q)
        return h

    lo, up = half(p), half(p[::-1])
    return np.array(lo[:-1] + up[:-1])


# ── 다시 보기 ──
class LiveWorld:
    def __init__(self, place, cfg: Cfg | None = None):
        self.place, self.cfg = place, cfg or Cfg()
        self.map_id: str | None = None
        self.grid: Grid | None = None
        self.prev: list[dict] = []
        self.n = 0

    def set_world(self, world: dict) -> bool:
        """새 지도면 바뀜을 비운다. 같은 map_id를 다시 받으면(retained 재연결) 그대로 둔다"""
        mid = str(world.get("map_id") or "")
        if mid == self.map_id and self.grid is not None:
            return False
        self.map_id = mid
        self.grid = world_grid(world, self.place, self.cfg.cell)
        sh = self.grid.shape
        self.up = np.zeros(sh, np.int16)
        self.down = np.zeros(sh, np.int16)
        self.okc = np.zeros(sh, np.int16)
        self.state = np.zeros(sh, np.int8)       # 0 지도대로, 1 솟음(새로 생김), 2 꺼짐(없어짐)
        self.h_obs = np.zeros(sh, np.float32)
        self.chg_ts = np.zeros(sh, np.int64)
        self.first_ts = np.zeros(sh, np.int64)
        self.streak_ts = np.zeros(sh, np.int64)
        # 물체 몸통이 꺼졌나(대상 사라짐, ADR 0031): 연달아 꺼져 보인 장 수 · 그대로 보인 장 수 · 확정 · 처음 그렇게 본 시각
        self.t_down = np.zeros(sh, np.int16)
        self.t_ok = np.zeros(sh, np.int16)
        self.t_gone = np.zeros(sh, bool)
        self.t_first = np.zeros(sh, np.int64)
        self.t_streak = np.zeros(sh, np.int64)
        from scipy import ndimage  # noqa: PLC0415
        self.Emax = ndimage.maximum_filter(self.grid.E, self.cfg.nb)
        self.Emin = ndimage.minimum_filter(self.grid.E, self.cfg.nb)
        xs, ys = self.grid.centers()
        self.judge_zone = np.hypot(*np.meshgrid(xs, ys)) <= self.cfg.judge_r_mm
        # 프레임(ADR 0037)은 높이 격자에 없다(각재라 칸마다 높이 하나로 못 그린다). 각재 둘레는 바뀜을 판단하지 않는다:
        # 그대로 두면 지금 본 각재가 지도보다 솟아 보여 '새로 생김'이 된다(2026-12-13 실물: 6개)
        self.frame_zone = frame_zone(world, self.place, xs, ys, self.cfg.frame_margin_mm)
        if self.frame_zone is not None:
            self.judge_zone &= ~self.frame_zone
        self.prev = []
        return True

    @property
    def table_z(self) -> float:
        return float(self.place.to_site(np.zeros(3))[0][2])

    def base_body(self, ts_ms: int, status: str, message: str | None = None) -> dict:
        body = {"v": 1, "ts": int(ts_ms), "map_id": (self.map_id or "none")[:64], "status": status,
                "table_z_mm": round(self.table_z, 1), "changes": self.changes_msg()}
        if message:
            body["message"] = message[:300]
        return body

    # 한 장
    def step(self, rgb: np.ndarray, depth: np.ndarray | None, cam, T: np.ndarray, ts_ms: int, *, scaled: bool = False,
             pose_source: str = "home", depth_source: str = "mono-depth", stats: dict | None = None) -> dict:
        """rgb (H, W, 3), depth (h, w) 카메라 z 깊이(모델 단위, scaled면 mm), cam(Pinhole·RigCam), T 카메라→밑동(OpenCV, mm)"""
        t0 = time.time()
        c, g = self.cfg, self.grid
        if g is None:
            return self.base_body(ts_ms, "no_world", "둘러보기 지도(world)를 아직 받지 못했다")
        H, W = rgb.shape[:2]
        R, o = T[:3, :3], T[:3, 3]
        # 1 지도 깊이(성긴 픽셀 격자)
        us = np.arange(c.stride / 2.0, W, c.stride)
        vs = np.arange(c.stride / 2.0, H, c.stride)
        uu, vv = np.meshgrid(us, vs)
        px = np.c_[uu.ravel(), vv.ravel()] * np.array([cam.size[0] / W, cam.size[1] / H])
        Dc = cam.rays(px)
        Db = Dc @ R.T
        z_map = march(g, o, Db)
        P_map = o + z_map[:, None] * Db
        far = np.hypot(P_map[:, 0] - o[0], P_map[:, 1] - o[1]) > c.max_range_mm
        z_map = np.where(far, np.inf, z_map)
        # 2 지금 깊이(맞춘 것)
        status, s, keep, n_tiles = "ok", 1.0, None, 0
        z_now = None
        d = None
        if depth is not None:
            dh, dw = depth.shape[:2]
            di = np.clip((vv.ravel() * dh / H).astype(int), 0, dh - 1)
            dj = np.clip((uu.ravel() * dw / W).astype(int), 0, dw - 1)
            d = depth[di, dj].astype(float)

        def align(mode: bool):
            """모델 깊이를 지도 깊이에 맞춘다 → (상태, 배율, 지도대로 맞은 점, 조각 수, 맞춘 깊이)"""
            if scaled:
                kp_ = np.isfinite(d) & (d > 0) & np.isfinite(z_map) & (np.abs(d - z_map) < c.fit_tol * z_map)
                return "ok", 1.0, kp_, 0, np.where(np.isfinite(d) & (d > 0), d, np.nan)
            s_, kp_ = fit_scale(d, z_map, c.fit_tol, mode=mode)
            if s_ is None or kp_.sum() < c.min_fit * np.isfinite(z_map).sum():
                return "no_depth", s_ or 1.0, kp_, 0, None
            sp, nt = tile_scale(s_, kp_, d, z_map, uu.ravel(), vv.ravel(), W, H, c.tiles, c.tile_min)
            return "ok", s_, kp_, nt, sp * d

        def cells(zn, kp_):
            """맞춘 깊이 → 칸마다 지금 높이(칸 행, 열, 높이 중앙값, 그 칸의 점 절반 넘게가 '지도대로' 맞았나)"""
            okz = np.isfinite(zn) & (zn > c.near_mm)
            P = o + zn[okz, None] * Db[okz]
            inr = (np.hypot(P[:, 0] - o[0], P[:, 1] - o[1]) < c.max_range_mm) & (P[:, 2] < o[2] - c.cam_gap_mm)
            k_ = kp_[okz][inr]
            P = P[inr]
            r, cc, ok = g.idx(P[:, 0], P[:, 1])
            r, cc, z, k_ = r[ok], cc[ok], P[ok, 2], k_[ok]
            if not len(z):
                return None
            key = r * g.shape[1] + cc
            order = np.lexsort((z, key))
            key, z, k_ = key[order], z[order], k_[order]
            uniq, start, cnt = np.unique(key, return_index=True, return_counts=True)
            med_ = z[start + cnt // 2]
            fit_ = 2 * np.add.reduceat(k_.astype(np.int32), start) >= cnt
            m = cnt >= c.min_pts
            uniq, med_, fit_ = uniq[m], med_[m], fit_[m]
            return uniq // g.shape[1], uniq % g.shape[1], med_, fit_

        C = None
        if d is not None:
            status, s, keep, n_tiles, z_now = align(False)
            C = cells(z_now, keep) if z_now is not None else None
        else:
            status = "no_depth"
        # 3 칸마다 지금 높이
        seen = np.zeros(g.shape, bool)
        err = None
        judged, thr, judged_drop = False, c.rise_mm, False
        err0 = None
        if C is not None:
            err0 = float(np.median(np.abs(C[2] - g.E[C[0], C[1]])))  # 이 장면의 깊이 오차(바뀐 곳이 소수면 중앙값이 거른다)
            judged = err0 <= c.judge_max_err
        if C is not None:
            rr, ccc, med, _fitc = C
            seen[rr, ccc] = True
            self.h_obs[rr, ccc] = med
            thr = max(c.rise_mm, c.err_k * err0)  # 깊이 오차가 크면 기준을 올리고, 너무 크면(judged 아님) 판단하지 않는다
            rise = med > self.Emax[rr, ccc] + thr
            thr_d = max(c.drop_mm, c.err_k * err0)
            drop = (self.Emin[rr, ccc] > thr_d) & (med < self.Emin[rr, ccc] - thr_d)
            same = ~rise & ~drop
            outz = ~self.judge_zone[rr, ccc]
            rise &= ~outz
            drop &= ~outz
            same &= ~outz
            if not judged:  # 판단하지 않는다(셈은 끊긴다)
                rise[:] = False
                drop[:] = False
                same[:] = False
            begin = (rise & (self.up[rr, ccc] == 0)) | (drop & (self.down[rr, ccc] == 0))  # 다르게 보이기 시작한 장
            self.streak_ts[rr[begin], ccc[begin]] = ts_ms
            self.up[rr, ccc] = np.where(rise, self.up[rr, ccc] + 1, 0)
            self.down[rr, ccc] = np.where(drop, self.down[rr, ccc] + 1, 0)
            self.okc[rr, ccc] = np.where(same, self.okc[rr, ccc] + 1, 0)
            st = self.state[rr, ccc]
            st = np.where(self.up[rr, ccc] >= c.need, 1, st)
            st = np.where(self.down[rr, ccc] >= c.need, 2, st)
            st = np.where(self.okc[rr, ccc] >= c.clear, 0, st)
            newly = (st > 0) & (self.state[rr, ccc] == 0)
            self.first_ts[rr[newly], ccc[newly]] = self.streak_ts[rr[newly], ccc[newly]]  # 확정한 장이 아니라 처음 다르게 본 장의 시각
            self.chg_ts[rr[(rise | drop)], ccc[(rise | drop)]] = ts_ms
            self.state[rr, ccc] = st
            if same.any():
                err = float(np.median(np.abs(med[same] - g.E[rr[same], ccc[same]])))
            elif not judged:
                err = err0
        # 3b 지도 물체의 몸통이 꺼졌나(대상이 사라졌나, ADR 0031). 위의 바뀜 판단과 따로 센다.
        # 지도와 크게 어긋난 장면은 깊이가 나쁜 것일 수도, 가까이서 본 대상이 옮겨져 화면의 절반이 실제로 바뀐 것일 수도 있다
        # (실물 2026-12-10: 사람이 핀을 옮겼는데 높이 오차 21.8mm·'깊이를 못 맞춤'으로 판단을 쉬어 사라짐을 60초 못 잡았다).
        # 그런 장면은 배율을 '가장 많이 모인 값'에서 다시 맞추고, 지도대로 맞은 칸만의 오차가 작으면 물체 몸통의 꺼짐만 센다.
        # 바뀜(새로 생김·없어짐) 판단에는 쓰지 않는다: 써 보니 실물 172장에서 거짓 경보가 159~254 → 223~309cm²로 늘었다
        TC, e_t = (C, err0) if judged else (None, None)
        if d is not None and not scaled and not judged:
            _st2, _s2, keep2, _nt2, z2 = align(True)
            C2 = cells(z2, keep2) if z2 is not None else None
            if C2 is not None:
                dif2 = np.abs(C2[2] - g.E[C2[0], C2[1]])
                if C2[3].sum() >= max(30, c.min_fit * len(dif2)):
                    e2 = float(np.median(dif2[C2[3]]))
                    if e2 <= c.judge_max_err:
                        TC, e_t = C2, e2
        if TC is not None:
            r2, c2, m2, _ = TC
            thr_t = max(c.drop_mm, c.err_k * e_t)
            body = (self.Emin[r2, c2] > thr_t) & self.judge_zone[r2, c2]
            d2 = body & (m2 < self.Emin[r2, c2] - thr_t)
            s2 = body & ~d2
            b2 = d2 & (self.t_down[r2, c2] == 0)
            self.t_streak[r2[b2], c2[b2]] = ts_ms
            self.t_down[r2, c2] = np.where(d2, self.t_down[r2, c2] + 1, 0)
            self.t_ok[r2, c2] = np.where(s2, self.t_ok[r2, c2] + 1, 0)
            was = self.t_gone[r2, c2]
            now_gone = np.where(self.t_down[r2, c2] >= c.need, True, np.where(self.t_ok[r2, c2] >= c.clear, False, was))
            nw = now_gone & ~was
            self.t_first[r2[nw], c2[nw]] = self.t_streak[r2[nw], c2[nw]]
            self.t_gone[r2, c2] = now_gone
            judged_drop = True
        # 4 바뀜 덩어리
        changes = self._regions(seen)
        self.prev = changes
        # 5 화각 칸
        body = self.base_body(ts_ms, status, None if status == "ok" else "깊이를 지도에 맞추지 못해 색만 칠한다")
        body.update(pose_source=pose_source, depth_source=depth_source[:64])
        body["camera"] = self._camera_msg(T, cam)
        fp = self._footprint(T, cam)
        if fp is not None:
            body["footprint_mm"] = fp
        view = self._view(rgb, cam, T, z_map.reshape(uu.shape), us, vs, seen)
        if view is not None:
            body["view"] = view
        st = dict(stats or {})
        if depth is not None and not scaled and s:
            st["align_scale"] = round(float(s), 4)
        if depth is not None and keep is not None and np.isfinite(z_map).any():
            st["fit_pct"] = round(100.0 * float(keep.sum()) / float(np.isfinite(z_map).sum()), 1)
        if err is not None:
            st["align_err_mm"] = round(err, 2)
        if z_now is not None:
            st["judged"] = bool(judged)
            st["judged_removed"] = bool(judged_drop)
            st["rise_mm"] = round(float(thr), 1)
            if not scaled and depth is not None:
                st["tiles"] = int(n_tiles)
        st["changed_cells"] = int((self.state > 0).sum())
        st["ms"] = int(1000 * (time.time() - t0))
        body["stats"] = st
        self.n += 1
        return body

    def gone_share(self, object_id: str) -> tuple[float, int, int] | None:
        """지도 물체 하나의 몸통(안쪽 칸) 가운데 꺼짐으로 확정된 몫, 그 칸 수, 처음 그렇게 보인 시각(ms). 판단한 칸이 없으면 None"""
        g, c = self.grid, self.cfg
        if g is None or object_id not in g.ids:
            return None
        body = (g.obj == g.ids.index(object_id)) & (self.Emin > c.drop_mm)
        gone = body & self.t_gone
        kept = body & ~self.t_gone & (self.t_ok >= c.clear)
        n = int(gone.sum()) + int(kept.sum())
        if n == 0:
            return None
        # 처음 그렇게 보인 시각 = 꺼진 칸들의 가운데 값. 가장 이른 값을 쓰면, 대상 가장자리에서 처음부터 꺼져 보이던 칸 몇 개가
        # 옮기기 한참 전의 시각을 낸다(가상 팔 2026-12-10: 옮긴 지 1.8초 만에 확정했는데 lost_ts는 40초 전이었다)
        ts = self.t_first[gone]
        return gone.sum() / n, int(gone.sum()), int(np.median(ts[ts > 0])) if (ts > 0).any() else 0

    def _regions(self, seen: np.ndarray) -> list[dict]:
        from scipy import ndimage  # noqa: PLC0415
        c, g = self.cfg, self.grid
        xs, ys = g.centers()
        out = []
        for kind, code in (("added", 1), ("removed", 2)):
            mask = self.state == code
            # 먼 곳은 깊이 점이 칸보다 성겨 바뀐 칸 사이에 빈칸이 낀다: 한 칸 넓혀 묶고, 높이는 바뀐 칸에서만 잰다
            grown = ndimage.binary_dilation(mask, np.ones((3, 3), bool)) & (self.okc < c.clear)
            lab, n = ndimage.label(grown, structure=np.ones((3, 3)))
            for k in range(1, n + 1):
                reg = lab == k
                rr, cc = np.nonzero(reg & mask)
                if len(rr) == 0 or reg.sum() < c.min_cells:
                    continue
                if reg.sum() > 2 * len(rr) + 8:  # 넓힌 몫이 지나치면(점 하나짜리 칸들) 바뀐 칸만
                    reg = mask & reg
                if kind == "removed" and c.nb > 3:
                    # 견줄 이웃(nb)만큼 깎여 잡혔다: 지도 물체 칸 안에서 되돌려 넓혀 실제 윤곽을 낸다
                    reg = ndimage.binary_dilation(reg, np.ones((3, 3), bool), iterations=(c.nb - 1) // 2) & (g.E > c.drop_mm)
                rr, cc = np.nonzero(reg)
                if len(rr) < c.min_cells:
                    continue
                half = g.cell / 2.0
                pts = np.concatenate([np.c_[xs[cc] + dx, ys[rr] + dy] for dx in (-half, half) for dy in (-half, half)])
                hull = _hull(pts)
                if len(hull) < 3:
                    continue
                site = self.place.to_site(np.c_[hull, np.zeros(len(hull))])[:, :2]
                mr, mc = np.nonzero(lab == k)
                core = mask[mr, mc]
                if kind == "added":
                    hgt = float(np.percentile(self.h_obs[mr[core], mc[core]], 90))
                else:
                    hgt = float(g.E[rr, cc].max())
                item = {"kind": kind, "polygon_mm": [[round(float(a), 1), round(float(b), 1)] for a, b in site[:64]],
                        "height_mm": round(min(max(hgt, 0.0), 600.0), 1), "area_mm2": round(float(len(rr) * g.cell ** 2), 1),
                        "first_ts": int(self.first_ts[rr, cc][self.first_ts[rr, cc] > 0].min() if (self.first_ts[rr, cc] > 0).any() else 0),
                        "last_ts": int(self.chg_ts[rr, cc].max()), "in_view": bool(seen[rr, cc].any()), "_cells": set(zip(rr.tolist(), cc.tolist()))}
                if kind == "removed":
                    ob = g.obj[rr, cc]
                    ob = ob[ob >= 0]
                    if len(ob):
                        k_ob = int(np.bincount(ob).argmax())
                        item["object_id"] = g.ids[k_ob][:64]
                        # 확정된 칸만 센다: 꺼짐으로 올라간 칸 vs 지도대로 clear장 연달아 본 칸
                        body = (g.obj == k_ob) & (self.Emin > c.drop_mm)
                        gone = (body & (self.state == 2)).sum()
                        kept = (body & (self.state == 0) & (self.okc >= c.clear)).sum()
                        if gone < c.removed_share * (gone + kept):
                            continue
                out.append(item)
        # id를 앞 장과 겹치는 것끼리 이어 준다(화면 이름표가 깜빡이지 않게)
        used = set()
        for it in out:
            best, bo = None, 0
            for p in self.prev:
                if p["kind"] != it["kind"] or p["id"] in used:
                    continue
                ov = len(it["_cells"] & p.get("_cells", set()))
                if ov > bo:
                    best, bo = p, ov
            if best is not None:
                it["id"] = best["id"]
                it["first_ts"] = min(it["first_ts"] or best["first_ts"], best["first_ts"] or it["first_ts"])
            else:
                self.n_ids = getattr(self, "n_ids", 0) + 1
                it["id"] = f"chg-{self.n_ids}"
            used.add(it["id"])
        out.sort(key=lambda d: -d["area_mm2"])
        return out[:32]

    def changes_msg(self) -> list[dict]:
        return [{k: v for k, v in d.items() if not k.startswith("_")} for d in self.prev]

    def _camera_msg(self, T: np.ndarray, cam) -> dict:
        from perceive import quat_xyzw  # noqa: PLC0415
        GL_TO_CV = np.diag([1.0, -1.0, -1.0])
        Rs = self.place.R @ T[:3, :3] @ GL_TO_CV
        ps = self.place.to_site(T[:3, 3])[0]
        return {"position_mm": [round(float(v), 1) for v in ps], "orientation_xyzw": [round(float(v), 6) for v in quat_xyzw(Rs)],
                "fov_deg": round(float(cam.fov_deg), 2), "aspect": round(cam.size[0] / cam.size[1], 4)}

    def _footprint(self, T: np.ndarray, cam) -> list | None:
        """화각 네 귀퉁이 빛줄기가 작업대에 닿는 자리(멀면 max_range로 자른다)"""
        w, h = cam.size
        corners = np.array([[0, 0], [w / 2, 0], [w, 0], [w, h / 2], [w, h], [w / 2, h], [0, h], [0, h / 2]], float)
        D = cam.rays(corners) @ T[:3, :3].T
        o = T[:3, 3]
        pts = []
        for d in D:
            hz = math.hypot(d[0], d[1])
            t = -o[2] / d[2] if d[2] < -1e-6 else np.inf
            tmax = self.cfg.max_range_mm / max(hz, 1e-6)
            t = min(t, tmax)
            p = o + t * d
            pts.append([p[0], p[1], 0.0])
        site = self.place.to_site(np.array(pts))[:, :2]
        return [[round(float(a), 1), round(float(b), 1)] for a, b in site]

    def _view(self, rgb, cam, T, z_map_img, us, vs, seen) -> dict | None:
        """화각 안에서 보인 칸들: 위에서 본 격자(색 = 지금 영상, 높이 = 바뀐 칸은 지금 높이, 아니면 지도 높이)"""
        c, g = self.cfg, self.grid
        R, o = T[:3, :3], T[:3, 3]
        fp = np.array(self._footprint(T, cam))
        fb = self.place.to_base(np.c_[fp, np.full(len(fp), self.table_z)])[:, :2]
        lo, hi = fb.min(0) - g.cell, fb.max(0) + g.cell
        lo = np.maximum(lo, [g.x0, g.y0])
        hi = np.minimum(hi, [g.x0 + g.shape[1] * g.cell, g.y0 + g.shape[0] * g.cell])
        if np.any(hi - lo < 2):
            return None
        res = float(np.clip(max(hi - lo) / c.view_max, 1.0, g.cell))
        nx, ny = int(math.ceil((hi[0] - lo[0]) / res)), int(math.ceil((hi[1] - lo[1]) / res))
        xs = lo[0] + (np.arange(nx) + 0.5) * res
        ys = lo[1] + (np.arange(ny) + 0.5) * res
        yy, xx = np.meshgrid(ys, xs, indexing="ij")
        r, cc, ok = g.idx(xx, yy)
        hm = np.zeros(xx.shape, np.float32)
        hm[ok] = g.E[r[ok], cc[ok]]
        st = np.zeros(xx.shape, np.int8)
        st[ok] = self.state[r[ok], cc[ok]]
        obs = np.zeros(xx.shape, np.float32)
        obs[ok] = self.h_obs[r[ok], cc[ok]]
        sn = np.zeros(xx.shape, bool)
        sn[ok] = seen[r[ok], cc[ok]]
        h = np.where((st > 0) & sn, obs, hm)
        P = np.stack([xx, yy, h], -1).reshape(-1, 3)
        Pc = (P - o) @ R
        front = Pc[:, 2] > 5.0
        uv = np.full((len(P), 2), -1.0)
        uv[front] = cam.project(Pc[front])
        Hh, Ww = rgb.shape[:2]
        uvi = uv * np.array([Ww / cam.size[0], Hh / cam.size[1]])
        inside = front & (uvi[:, 0] >= 0) & (uvi[:, 1] >= 0) & (uvi[:, 0] < Ww - 1) & (uvi[:, 1] < Hh - 1)
        # 가림: 칸까지 깊이가 그 픽셀의 지도 깊이보다 멀면 가려졌다(바뀐 칸은 지금 높이로 이미 비췄다)
        si = np.clip(np.round((uvi[:, 1] - vs[0]) / (vs[1] - vs[0] if len(vs) > 1 else 1)).astype(int), 0, len(vs) - 1)
        sj = np.clip(np.round((uvi[:, 0] - us[0]) / (us[1] - us[0] if len(us) > 1 else 1)).astype(int), 0, len(us) - 1)
        zm = z_map_img[si, sj]
        vis = inside & ((Pc[:, 2] <= zm * 1.02 + c.vis_tol_mm) | ~np.isfinite(zm) | (st.ravel() > 0))
        vis &= np.hypot(P[:, 0] - o[0], P[:, 1] - o[1]) < c.max_range_mm
        if vis.sum() < 4:
            return None
        col = np.zeros((len(P), 3), np.uint8)
        ui = uvi[vis].astype(int)
        col[vis] = rgb[ui[:, 1], ui[:, 0]]
        hp = np.zeros(len(P), np.uint8)
        hp[vis] = np.clip(1 + np.round(np.maximum(h.ravel()[vis], 0) / c.h_step), 1, 255).astype(np.uint8)
        o0 = self.place.to_site(np.array([[lo[0], lo[1], 0.0], [lo[0] + res, lo[1], 0.0], [lo[0], lo[1] + res, 0.0]]))
        return {"origin_mm": [round(float(v), 1) for v in o0[0]], "u_mm": [round(float(v), 4) for v in o0[1] - o0[0]],
                "v_mm": [round(float(v), 4) for v in o0[2] - o0[0]], "width": nx, "height": ny,
                "jpeg": _jpg(col.reshape(ny, nx, 3)), "height_png": _png(hp.reshape(ny, nx)), "h_step_mm": c.h_step,
                "seen": int(vis.sum())}

# ── 시작 자세 확인 ──
def pose_score(live_rgb: np.ndarray, home_rgb: np.ndarray, size=(160, 100), grid=(4, 4)) -> tuple[float, float]:
    """지금 영상이 둘러보기 시작 자세 영상과 같은 자리에서 찍은 것인가. (조각 정규 상관 중앙값, 전체 어긋남 px@160)"""
    def g(a):
        im = Image.fromarray(a).convert("L").resize(size, Image.BILINEAR)
        x = np.asarray(im, np.float32)
        return x - x.mean()

    a, b = g(live_rgb), g(home_rgb)
    F = np.fft.fft2(a) * np.conj(np.fft.fft2(b))
    corr = np.fft.ifft2(F / np.maximum(np.abs(F), 1e-6)).real
    dy, dx = np.unravel_index(np.argmax(corr), corr.shape)
    dy = dy - size[1] if dy > size[1] // 2 else dy
    dx = dx - size[0] if dx > size[0] // 2 else dx
    hs, ws = size[1] // grid[1], size[0] // grid[0]
    nccs = []
    for i in range(grid[1]):
        for j in range(grid[0]):
            pa = a[i * hs:(i + 1) * hs, j * ws:(j + 1) * ws]
            pb = b[i * hs:(i + 1) * hs, j * ws:(j + 1) * ws]
            pa, pb = pa - pa.mean(), pb - pb.mean()
            den = math.sqrt(float((pa * pa).sum() * (pb * pb).sum())) + 1e-6
            nccs.append(float((pa * pb).sum()) / den)
    return float(np.median(nccs)), float(math.hypot(dx, dy))
