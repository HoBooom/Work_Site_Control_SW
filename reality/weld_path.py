"""지도로 낸 연결핀 이음선 따라가기(ADR 0030). numpy + scipy, world.py가 바라보기 자세의 영상을 받은 뒤 부른다.

  beam_from_views(rig, A, views)          둘러보기의 레이저 점들로 레이저 줄기(카메라 좌표 직선)를 맞춘다(recon.fit_beam)
  fit_pin(rig, A, target, gray, q)        지도의 대상(연결핀) → 원기둥(축·반지름)을 바라보기 영상의 윤곽에 맞추고, 칼라 두 끝(이음선) 자리를 찾는다
  plan(rig, A, beam, pin, q, ...)         한 이음선 둘레를 레이저가 지나가게 하는 관절 경로(standoff·입사각·부딪힘 검사)
  make_message(...)                       world/weld 본문

순서: 둘러보기 지도(대상의 높이 격자) → 원기둥 첫 값(격자의 주축·높이) → 바라보기 영상에서 원기둥 윤곽 두 줄이 영상 경계와 맞게(가까운 칼라 둘레만)
→ 축을 따라 단면 원을 투영해 영상 경계가 가장 센 두 자리 = 칼라 두 끝 → 이음선 = 그 자리의 관 표면 원(칼라 바깥 0.8mm)
→ 둘레 각마다 레이저가 그 점에 standoff로 닿는 관절 각(least_squares, 앞 점에서 이어 푼다) → 이어지는 가장 긴 구간.
영상 좌표는 원본 프레임 픽셀, 길이 mm, 작업대 좌표(A: 밑동 → 작업대).
"""
from __future__ import annotations

import math

import numpy as np

JOINTS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll")
STANDOFF_MM = 110.0      # 레이저 출구(카메라 옆 30mm)에서 이음선 점까지
MAX_INCIDENCE_DEG = 50.0  # 레이저와 표면 법선 사이(레이저 점은 길쭉해지지만 이음선 위에 남는다. 칼라에 가리는지는 따로 본다)
ARC_DEG = 70.0           # 위쪽에서 양옆으로 이만큼까지 둘레를 본다
STEP_MM = 1.0            # 경로 점 간격(둘레)
MIN_LENGTH_MM = 15.0
SPEED_MM_S = 3.0         # 레이저 점 속도(용접처럼 천천히)
COLLAR_MM = 3.0          # 칼라 두께(관 반지름보다 이만큼 크다)
FILLET_MM = 0.8          # 이음선 점: 칼라 끝에서 관 쪽으로
MIN_LINK_MM = 30.0       # 손목 마디·카메라 높이(작업대 위)
MIN_CLEAR_MM = 30.0      # 카메라·레이저 출구와 핀 표면 사이
MAX_PERP_MM = 0.6        # 레이저 줄기가 점을 비켜 가는 거리
MAX_JUMP_DEG = 6.0       # 이웃 경로 점 사이 관절 변화
BOUNDS = np.array([[-90.0, 90.0], [-110.0, -40.0], [-15.0, 95.0], [20.0, 95.0]])  # 쉬는 자세(위팔 −113°·아래팔 90°) ~ 둘러보기 높은 자세 사이


# ── 레이저 줄기 ──
def beam_from_views(rig, A: np.ndarray, views: list[dict]):
    """둘러보기 시점들(joints_deg, laser_px)의 레이저 점이 작업대(높이 0)에 맺혔다고 보고 줄기를 맞춘다.
    물체 위에 맺힌 점(맞춘 줄기와 8mm 넘게 다른 것)은 빼고 다시 맞춘다. 돌려주는 값: {x_inf, b_mm, views, res_px} 또는 None"""
    import recon as RC  # noqa: PLC0415

    xs, zs = [], []
    for v in views:
        if not v.get("laser_px") or v.get("ring") == "home":
            continue
        T = A @ rig.pose(v["joints_deg"])
        r = rig.rays(np.array([v["laser_px"]], float))[0]
        d = T[:3, :3] @ r
        if d[2] >= -1e-6:
            continue
        z = -T[2, 3] / d[2]  # 카메라 깊이(r의 z = 1)
        if 30.0 < z < 450.0:
            xs.append(r[:2])
            zs.append(z)
    if len(zs) < 6:
        return None
    xs, zs = np.array(xs), np.array(zs)
    keep = np.ones(len(zs), bool)
    fb = None
    for _ in range(3):
        fb = RC.fit_beam(xs[keep], zs[keep], rig.f())
        if fb is None:
            return None
        k2 = np.abs(RC.beam_depth(xs, fb[0]) - zs) < 8.0
        if k2.sum() < 6 or (k2 == keep).all():
            break
        keep = k2
    (x0, b), res = fb
    return {"x_inf": np.asarray(x0, float), "b_mm": np.asarray(b, float), "views": int(keep.sum()), "res_px": float(np.median(res))}


def beam_world(rig, A, beam, q: dict):
    """그 자세의 레이저 출구(카메라 면 위, mm)와 방향(작업대 좌표)"""
    T = A @ rig.pose(q)
    R, t = T[:3, :3], T[:3, 3]
    d = np.r_[beam["x_inf"], 1.0]
    d /= np.linalg.norm(d)
    return R @ np.r_[beam["b_mm"], 0.0] + t, R @ d


# ── 원기둥(연결핀) ──
class Pin:
    """누운 관 + 가운데 칼라. C0 = 축 위 한 점, u = 축 방향, r = 관 반지름, seams = 칼라 두 끝의 축 자리 s(mm)"""

    def __init__(self, C0, u, r, seams=(), scores=()):
        self.C0, self.u, self.r = np.asarray(C0, float), np.asarray(u, float) / np.linalg.norm(u), float(r)
        self.seams, self.scores = list(seams), list(scores)

    def basis(self):
        """축에 수직인 두 방향: e_up(위쪽에 가까운), e_side"""
        up = np.array([0.0, 0.0, 1.0])
        e_up = up - (up @ self.u) * self.u
        e_up /= np.linalg.norm(e_up)
        return e_up, np.cross(self.u, e_up)

    def ring(self, s: float, rad: float, th: np.ndarray):
        """축 자리 s, 반지름 rad의 단면 원 위 점과 바깥 법선(th = 위쪽에서 잰 둘레 각, rad)"""
        e_up, e_side = self.basis()
        N = np.cos(th)[:, None] * e_up + np.sin(th)[:, None] * e_side
        return self.C0 + s * self.u + rad * N, N

    def to_json(self) -> dict:
        return {"c0_mm": [round(float(v), 2) for v in self.C0], "axis": [round(float(v), 4) for v in self.u], "r_mm": round(self.r, 2),
                "seams_s_mm": [round(float(v), 1) for v in self.seams]}


def _camera(rig, A, q):
    T = A @ rig.pose(q)
    return T[:3, :3], T[:3, 3]


def _proj(rig, R, t, P):
    Pc = (np.asarray(P, float) - t) @ R
    return rig.project(Pc), Pc[:, 2]


def _edges(gray: np.ndarray, top_px: int = 40) -> np.ndarray:
    from scipy import ndimage as ndi  # noqa: PLC0415

    g = ndi.gaussian_filter(np.asarray(gray, float), 1.5)
    m = np.hypot(ndi.sobel(g, 1), ndi.sobel(g, 0))
    m[:top_px] = 0.0  # 위 띠: 팀원 인식 글씨
    return m


def laser_mask(rgb: np.ndarray, laser_px=None, grow_px: int = 18) -> np.ndarray:
    """레이저 점 둘레(빨간 둘레 픽셀 + 알려 준 자리)를 True로. 이음선 찾기에서 뺀다: 점의 밝은 테두리가 칼라 끝보다 센 경계라
    2026-12-10 실물(핀을 옮긴 뒤 둘러보기)에서 경로가 칼라 끝이 아니라 레이저 점 자리로 잡혔다"""
    from scipy import ndimage as ndi  # noqa: PLC0415

    x = np.asarray(rgb, np.int16)
    red = ((x[..., 0] - np.maximum(x[..., 1], x[..., 2])) > 110) & (x[..., 0] > 200)
    red = ndi.binary_opening(red, iterations=1)
    m = ndi.binary_dilation(red, iterations=grow_px) if red.any() else red
    if laser_px is not None:
        yy, xx = np.ogrid[:x.shape[0], :x.shape[1]]
        m |= (xx - float(laser_px[0])) ** 2 + (yy - float(laser_px[1])) ** 2 <= (grow_px + 8) ** 2
    return m


def _samp(img, uv):
    from scipy import ndimage as ndi  # noqa: PLC0415

    return ndi.map_coordinates(img, [uv[:, 1], uv[:, 0]], order=1, mode="constant")


def _inside(uv, size, top_px=42):
    return (uv[:, 0] > 2) & (uv[:, 0] < size[0] - 3) & (uv[:, 1] > top_px) & (uv[:, 1] < size[1] - 3)


def _silhouette(pin: Pin, O: np.ndarray, ss: np.ndarray):
    """카메라 자리 O에서 본 원기둥 윤곽 두 줄(축 자리 ss마다 접점)"""
    out = []
    for sgn in (1.0, -1.0):
        pts = []
        for s in ss:
            Cs = pin.C0 + s * pin.u
            Op = O - ((O - Cs) @ pin.u) * pin.u
            e1 = Op - Cs
            d = float(np.linalg.norm(e1))
            if d <= pin.r:
                return []
            e1 /= d
            e2 = np.cross(pin.u, e1)
            a = math.acos(pin.r / d)
            pts.append(Cs + pin.r * (math.cos(a) * e1 + sgn * math.sin(a) * e2))
        out.append(np.array(pts))
    return out


def pin_guess(target: dict) -> Pin | None:
    """지도의 대상 높이 격자 → 원기둥 첫 값(높이가 꼭대기의 60%를 넘는 칸들의 주축, 반지름 = 높이의 절반)"""
    g = target.get("grid")
    if not g:
        return None
    H = np.asarray(g["h"], float)
    if H.size == 0 or H.max() < 10.0:
        return None
    yy, xx = np.mgrid[0:H.shape[0], 0:H.shape[1]]
    X = g["x0"] + (xx + 0.5) * g["cell"]
    Y = g["y0"] + (yy + 0.5) * g["cell"]
    sel = H > 0.6 * H.max()
    if sel.sum() < 6:
        return None
    P, w = np.c_[X[sel], Y[sel]], H[sel]
    c = (P * w[:, None]).sum(0) / w.sum()
    C = ((P - c) * w[:, None]).T @ (P - c) / w.sum()
    ev, evec = np.linalg.eigh(C)
    if ev[1] < 4.0 * ev[0]:
        return None  # 길쭉하지 않다(누운 관이 아니다)
    u = evec[:, 1]
    r = float(np.median(H[sel])) / 2.0
    return Pin([c[0], c[1], r], [u[0], u[1], 0.0], r)


def fit_pin(rig, A, target: dict, gray: np.ndarray, q: dict, span=(-60.0, 60.0), mask: np.ndarray | None = None) -> tuple[Pin | None, dict]:
    """바라보기 영상에 원기둥을 맞추고 칼라 두 끝을 찾는다. mask(True = 쓰지 않는 픽셀, 레이저 점 둘레). (Pin 또는 None, 보고)"""
    from scipy.optimize import minimize  # noqa: PLC0415
    from scipy.signal import find_peaks  # noqa: PLC0415

    rep: dict = {}
    p0 = pin_guess(target)
    if p0 is None:
        return None, {"why": "지도의 대상이 누운 관 모양이 아니다"}
    R, t = _camera(rig, A, q)
    gm = _edges(gray)
    if mask is not None:
        gm[mask] = 0.0
        rep["masked_px"] = int(mask.sum())
    size = rig.size
    yaw0 = math.atan2(p0.u[1], p0.u[0])

    def make(x):
        cx, cy, yaw, r, z = x
        return Pin([cx, cy, z], [math.cos(yaw), math.sin(yaw), 0.0], r)

    # 칼라는 대상의 가운데쯤: 칼라 둘레(축 −40 ~ +70mm)의 윤곽만 맞춘다(관 끝은 둥글고 지도 격자가 거칠다)
    def sil_cost(x, ss):
        cx, cy, yaw, r, z = x
        if not (15.0 < r < 26.0) or not (r - 2.0 <= z <= r + 10.0):
            return 0.0
        tot, n = 0.0, 0
        for L in _silhouette(make(x), t, ss):
            uv, zc = _proj(rig, R, t, L)
            k = _inside(uv, size) & (zc > 0)
            if k.sum() >= 10:
                tot += float(_samp(gm, uv[k]).sum())
                n += int(k.sum())
        return -tot / max(n, 1) if n >= 30 else 0.0

    ss = np.linspace(-40.0, 70.0, 111)
    best = None
    for dx in np.linspace(-6, 6, 7):
        for dy in np.linspace(-6, 6, 7):
            for dyaw in np.radians([-3.0, 0.0, 3.0]):
                for r in (p0.r - 1.0, p0.r, p0.r + 1.0):
                    x = np.array([p0.C0[0] + dx, p0.C0[1] + dy, yaw0 + dyaw, r, r + 1.5])
                    c = sil_cost(x, ss)
                    if best is None or c < best[0]:
                        best = (c, x)
    if best is None or best[0] >= 0.0:
        return None, {"why": "영상에서 핀 윤곽을 찾지 못했다"}
    res = minimize(sil_cost, best[1], args=(ss,), method="Nelder-Mead",
                   options={"xatol": 0.05, "fatol": 0.01, "maxiter": 800, "initial_simplex": None})
    pin = make(res.x)
    rep["silhouette_edge"] = round(-float(res.fun), 1)
    # 칼라 끝(2026-12-10 실물 두 번째에서 고침): 단면 원 위의 경계 세기는 레이저 점·반사에 끌렸다. 대신 축을 따라
    # (1) 윤곽 폭: 칼라는 관보다 굵다(반지름 +3~5mm) → 양쪽 윤곽이 함께 바깥으로 나간 구간이 칼라
    # (2) 축 방향 밝기 변화(핀 폭의 가운데 75%를 가로질러 평균, 부호 그대로): 칼라 끝의 경계는 폭 전체에 고르다
    # 폭 구간의 두 끝을 (2)의 봉우리로 다듬는다
    ss2, edge, wide = _axis_profile(pin, rig, R, t, gray, mask, span)
    pk_run = _longest_run(wide, ss2, 12.0, 35.0)
    if pk_run is not None:
        a, b = pk_run
        pa = _peak_near(edge, ss2, a, -3.0, 1.5)
        pb = _peak_near(edge, ss2, b, -1.5, 3.0)
        pin.seams = [float(ss2[pa]), float(ss2[pb])]
        pin.scores = [round(float(edge[pa]), 1), round(float(edge[pb]), 1)]
        rep["collar_from"] = "outline"
    else:
        from scipy.signal import find_peaks  # noqa: PLC0415, F811

        pk, _ = find_peaks(edge, distance=10)
        pair, sc = None, -1.0
        for i in pk:
            for j in pk:
                if 15.0 <= ss2[j] - ss2[i] <= 35.0 and edge[i] + edge[j] > sc:
                    pair, sc = (i, j), edge[i] + edge[j]
        if pair is None:
            return None, {**rep, "why": "칼라(굵은 구간)도, 칼라 너비로 떨어진 두 경계도 찾지 못했다"}
        pin.seams = [float(ss2[pair[0]]), float(ss2[pair[1]])]
        pin.scores = [round(float(edge[pair[0]]), 1), round(float(edge[pair[1]]), 1)]
        rep["collar_from"] = "edges"
    rep.update(collar_mm=round(pin.seams[1] - pin.seams[0], 1), seam_edge=pin.scores, r_mm=round(pin.r, 2))
    return pin, rep


def _axis_profile(pin: Pin, rig, R, t, gray, mask, span, step=0.5):
    """축을 따라 (s, 축 방향 밝기 변화 |평균|, 칼라처럼 굵은가) — 영상에서"""
    from scipy import ndimage as ndi  # noqa: PLC0415

    g = ndi.gaussian_filter(np.asarray(gray, float), 1.5)
    gx, gy = ndi.sobel(g, 1), ndi.sobel(g, 0)
    H, W = g.shape
    ok = np.ones_like(g, bool) if mask is None else ~mask
    ss = np.arange(span[0], span[1] + 1e-9, step)
    edge, wide = np.zeros(len(ss)), np.zeros(len(ss), bool)
    thr = 1.0 + 0.5 * COLLAR_MM / pin.r  # 반지름이 칼라 높이의 절반 넘게 바깥이면 굵다

    def at(P):
        xi = np.clip(np.round(P[:, 0]).astype(int), 0, W - 1)
        yi = np.clip(np.round(P[:, 1]).astype(int), 0, H - 1)
        return xi, yi, _inside(P, (W, H))

    for i, s in enumerate(ss):
        c, _ = _proj(rig, R, t, (pin.C0 + s * pin.u)[None])
        c2, _ = _proj(rig, R, t, (pin.C0 + (s + 1.0) * pin.u)[None])
        c, c2 = c[0], c2[0]
        d = c2 - c
        if not np.all(np.isfinite(d)) or np.linalg.norm(d) < 1e-6:
            continue
        d /= np.linalg.norm(d)
        n = np.array([-d[1], d[0]])
        rp = [abs(float(np.dot(_proj(rig, R, t, L)[0][0] - c, n))) for L in _silhouette(pin, t, np.array([s]))]
        rp = float(np.mean(rp)) if rp else 0.0
        if rp < 3.0:
            continue
        w = np.linspace(-0.75 * rp, 0.75 * rp, 41)
        xi, yi, k = at(c[None] + w[:, None] * n[None])
        k &= ok[yi, xi]
        if k.sum() > 10:
            edge[i] = abs(float(np.mean(gx[yi[k], xi[k]] * d[0] + gy[yi[k], xi[k]] * d[1])))
        ws = np.linspace(0.8 * rp, 1.45 * rp, 30)
        out = []
        for sg in (-1.0, 1.0):
            xi, yi, k = at(c[None] + sg * ws[:, None] * n[None])
            gn = np.abs(gx[yi, xi] * n[0] + gy[yi, xi] * n[1]) * k
            out.append(ws[int(np.argmax(gn))] / rp)
        wide[i] = min(out) > thr
    return ss, edge, wide


def _longest_run(flag, ss, lo, hi):
    """flag가 이어진 가장 긴 구간(길이 lo~hi mm)의 (시작, 끝) 번호. 한 칸 끊김은 잇는다"""
    f = flag.copy()
    f[1:-1] |= f[:-2] & f[2:]
    best, i = None, 0
    while i < len(f):
        if f[i]:
            j = i
            while j + 1 < len(f) and f[j + 1]:
                j += 1
            L = ss[j] - ss[i]
            if lo <= L + (ss[1] - ss[0]) <= hi and (best is None or L > ss[best[1]] - ss[best[0]]):
                best = (i, j)
            i = j + 1
        else:
            i += 1
    return best


def _peak_near(edge, ss, i, lo, hi):
    """번호 i 둘레(ss[i]+lo ~ ss[i]+hi mm)에서 경계가 가장 센 번호"""
    k = np.where((ss >= ss[i] + lo) & (ss <= ss[i] + hi))[0]
    return int(k[np.argmax(edge[k])]) if len(k) else int(i)


def _ring_facing(pin: Pin, O, s, rad, th):
    """카메라 쪽 반원(th는 카메라를 향한 방향에서 잰 각)"""
    Cs = pin.C0 + s * pin.u
    Op = O - ((O - Cs) @ pin.u) * pin.u
    e1 = Op - Cs
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(pin.u, e1)
    N = np.cos(th)[:, None] * e1 + np.sin(th)[:, None] * e2
    return Cs + rad * N, N


# ── 관절 경로 ──
def _q(x, roll):
    return dict(zip(JOINTS, [float(v) for v in x] + [float(roll)]))


def link_points(rig, A, q):
    import look_pose as LP  # noqa: PLC0415

    L = LP.link_points_mm(rig.arm, q, rig.p)
    return (A[:3, :3] @ L.T).T + A[:3, 3]


def _blocked(pin: Pin, a: np.ndarray, p: np.ndarray, seam_s: float, outside: float) -> bool:
    """a → p 선분이 칼라(반지름 r + COLLAR_MM, 이음선 안쪽)나 관을 가로지르나(끝 1mm는 뺀다)"""
    for f in np.linspace(0.0, 1.0, 60)[:-3]:
        x = a + (p - a) * f
        w = x - pin.C0
        s = w @ pin.u
        rad = np.linalg.norm(w - s * pin.u)
        inside_collar = (s - seam_s) * outside < 0 and abs(s - seam_s) < 40.0
        if rad < pin.r - 0.3 or (inside_collar and rad < pin.r + COLLAR_MM - 0.3):
            return True
    return False


def measure(rig, A, beam, pin, q, p, n):
    o, d = beam_world(rig, A, beam, q)
    w = p - o
    along = float(w @ d)
    perp = float(np.linalg.norm(w - along * d))
    inc = math.degrees(math.acos(max(-1.0, min(1.0, float(-d @ n)))))
    R, t = _camera(rig, A, q)
    uv, zc = _proj(rig, R, t, p[None])
    links = link_points(rig, A, q)
    clear = min([_dist_to_pin(pin, t), _dist_to_pin(pin, o)] + [_dist_to_pin(pin, x) for x in links[-2:]])  # 카메라·레이저 출구·손목 마디 둘
    return {"origin": o, "dir": d, "along": along, "perp": perp, "inc": inc, "px": uv[0], "front": float(zc[0]), "cam": t,
            "link_min": float(min(links[2:, 2].min(), t[2], o[2])), "clear": clear}


def _dist_to_pin(pin: Pin, x):
    w = x - pin.C0
    s = w @ pin.u
    return float(np.linalg.norm(w - s * pin.u)) - pin.r - COLLAR_MM


def _residual(x, rig, A, beam, pin, p, n, roll, standoff, prev, size):
    q = _q(x, roll)
    m = measure(rig, A, beam, pin, q, p, n)
    c = np.array(size, float)
    out = [m["perp"] / 0.2, (m["along"] - standoff) / 8.0, max(0.0, m["inc"] - MAX_INCIDENCE_DEG * 0.75) / 3.0,
           max(0.0, MIN_LINK_MM - m["link_min"]) / 2.0, max(0.0, MIN_CLEAR_MM - m["clear"]) / 2.0]
    # 레이저 점이 영상 안(가장자리 60px 안쪽)에 보이게
    u, v = m["px"]
    out += [max(0.0, 60.0 - u) / 10.0, max(0.0, u - (c[0] - 60.0)) / 10.0, max(0.0, 60.0 - v) / 10.0, max(0.0, v - (c[1] - 60.0)) / 10.0]
    if prev is not None:
        out += list((np.asarray(x) - prev) / 4.0)
    return np.array(out)


def solve_point(rig, A, beam, pin, p, n, roll, standoff, x0, prev=None):
    from scipy.optimize import least_squares  # noqa: PLC0415

    r = least_squares(_residual, x0, bounds=(BOUNDS[:, 0], BOUNDS[:, 1]),
                      args=(rig, A, beam, pin, p, n, roll, standoff, prev, rig.size), x_scale=5.0, max_nfev=300)
    return r.x


def first_point(rig, A, beam, pin, p, n, roll, standoff, x_look):
    """첫 점(이음선 꼭대기)은 여러 곳에서 풀어 본다: 바라보기 자세 + 밑동을 맞춘 몇 자세. 조건을 지키며 바라보기 자세에서 가까운 것"""
    pan = float(x_look[0])
    starts = [x_look] + [np.array([pan + dp, l, e, w]) for dp in (-10.0, 0.0, 10.0) for l, e, w in
                         ((-72.0, 42.0, 92.0), (-90.0, 70.0, 90.0), (-100.0, 85.0, 85.0), (-60.0, 20.0, 92.0))]
    best, best_key = None, None
    for x0 in starts:
        x0 = np.clip(x0, BOUNDS[:, 0], BOUNDS[:, 1])
        x = solve_point(rig, A, beam, pin, p, n, roll, standoff, x0)
        m = measure(rig, A, beam, pin, _q(x, roll), p, n)
        key = (0 if ok_point(m, standoff) else 1, float(np.sum(_residual(x, rig, A, beam, pin, p, n, roll, standoff, None, rig.size) ** 2)),
               float(np.abs(x - x_look).max()))
        if best_key is None or key < best_key:
            best, best_key = x, key
    return best


def ok_point(m, standoff) -> bool:
    return (m["perp"] <= MAX_PERP_MM and abs(m["along"] - standoff) <= 25.0 and m["inc"] <= MAX_INCIDENCE_DEG
            and m["link_min"] >= MIN_LINK_MM and m["clear"] >= MIN_CLEAR_MM and m["front"] > 1.0)


def plan(rig, A, beam, pin: Pin, q_look: dict, seam: int | None = None, standoff: float = STANDOFF_MM) -> dict:
    """칼라 끝 하나의 둘레를 따라가는 관절 경로. seam = 0(칼라 −쪽 끝)·1(+쪽 끝)·None(둘 다 풀어 긴 쪽).
    돌려주는 값: {status, seam, points_mm, normals, joints, px(바라보기 영상), length_mm, ...}"""
    roll = float(q_look["wrist_roll"])
    R, t = _camera(rig, A, q_look)
    results = []
    # 둘 다 풀면 오래 걸린다(점마다 풀이): 영상 경계가 센(잘 보이는) 끝부터, 그것이 짧으면 다른 끝
    order = [seam] if seam is not None else sorted([0, 1], key=lambda k: -(pin.scores[k] if len(pin.scores) > k else 0.0))
    for k in order:
        if results and results[-1]["length_mm"] >= MIN_LENGTH_MM:
            break
        s_edge = pin.seams[k]
        outside = -1.0 if k == 0 else 1.0  # 칼라 바깥(관) 쪽
        s = s_edge + outside * FILLET_MM
        dth = STEP_MM / pin.r
        ths = np.arange(-math.radians(ARC_DEG), math.radians(ARC_DEG) + 1e-9, dth)
        P, N = pin.ring(s, pin.r, ths)
        # 위(th = 0)에서 시작해 양쪽으로 이어 푼다
        i0 = int(np.argmin(np.abs(ths)))
        x_look = np.array([q_look[j] for j in JOINTS[:4]])
        x_mid = first_point(rig, A, beam, pin, P[i0], N[i0], roll, standoff, x_look)
        sol: dict[int, np.ndarray] = {}
        for direction in (1, -1):
            x_prev = x_mid
            i = i0 if direction == 1 else i0 - 1
            while 0 <= i < len(ths):
                x = solve_point(rig, A, beam, pin, P[i], N[i], roll, standoff, x_prev, prev=x_prev)
                m = measure(rig, A, beam, pin, _q(x, roll), P[i], N[i])
                if (not ok_point(m, standoff) or np.max(np.abs(x - x_prev)) > MAX_JUMP_DEG
                        or _blocked(pin, m["origin"], P[i], s_edge, outside) or _blocked(pin, m["cam"], P[i], s_edge, outside)):
                    break
                sol[i] = x
                x_prev = x
                i += direction
        if not sol:
            results.append({"seam": k, "status": "unreachable", "length_mm": 0.0})
            continue
        idx = sorted(sol)
        # 바라보기 영상에서 그 점들이 보이나(경로 그림용)
        uv, zc = _proj(rig, R, t, P[idx])
        J = np.array([sol[i] for i in idx])
        length = float(np.sum(np.linalg.norm(np.diff(P[idx], axis=0), axis=1)))
        ms = [measure(rig, A, beam, pin, _q(sol[i], roll), P[i], N[i]) for i in idx]
        results.append({"seam": k, "status": "ok" if length >= MIN_LENGTH_MM else "unreachable", "s_mm": s, "length_mm": length,
                        "points_mm": P[idx], "normals": N[idx], "th_deg": np.degrees(ths[idx]),
                        "joints": np.c_[J, np.full(len(J), roll)], "px": uv,
                        "standoff_mm": [float(min(m["along"] for m in ms)), float(max(m["along"] for m in ms))],
                        "incidence_deg": float(max(m["inc"] for m in ms)), "clear_mm": float(min(m["clear"] for m in ms)),
                        "link_min_mm": float(min(m["link_min"] for m in ms)), "perp_mm": float(max(m["perp"] for m in ms))})
    best = max(results, key=lambda r: r["length_mm"])
    return best


def order_from(joints: np.ndarray, q_now: dict) -> np.ndarray:
    """경로를 지금 자세에서 가까운 끝부터"""
    x = np.array([q_now[j] for j in JOINTS])
    return joints if np.abs(joints[0] - x).max() <= np.abs(joints[-1] - x).max() else joints[::-1]
