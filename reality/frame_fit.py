"""둘러보기 지도 점에서 알루미늄 2020 프레임(ADR 0034)을 각재로 찾는다(ADR 0037).

프레임은 '세운 앞판(위 가로대 + 아래 가로대 + 기둥 여럿) + 기둥마다 팔 쪽으로 작업대에 누운 다리'다(sim/docs/rod-frame.md).
높이 격자(한 칸에 높이 하나)로는 기둥 사이 창과 위 가로대를 그릴 수 없어, 지도 점에 이 뼈대를 맞춰 각재(가운데 선 두 끝 + 굵기)로 낸다.

  fit(P) → {"bars": [...], "joints": [...], "fit": {...}} 또는 None(프레임이 없다)

P는 작업대 좌표(mm, 밑동이 원점, 작업대 윗면 z = 0). 맞추는 순서:
  1. 위 가로대: 높이 200mm 넘는 점의 xy에 직선(RANSAC 15mm → 주성분). 윗면 높이 = 높이 분포가 봉우리의 절반으로 떨어지는 곳
  2. 기둥: 가로대 선 ±25mm, 높이 60mm ~ 윗면 − 50mm인 점을 선 방향 10mm 칸에 세어 봉우리
  3. 가로대 두 끝 = 바깥 기둥의 바깥 면(채운 점이 끝에서 번져 점의 끝은 20~30mm 길게 나온다)
  4. 아래 가로대: 같은 선, 작업대 위(높이 0 ~ 굵기)
  5. 다리: 기둥마다 팔 쪽 띠(높이 5 ~ 굵기 + 15mm)의 점이 이어진 끝까지
  6. 마디: 기둥 ↔ 위 가로대(위 마디), 기둥 ↔ 아래 가로대 ↔ 다리(아래 마디)
앞판의 깊이 자리는 보이는 면(팔 쪽 면)에서 굵기의 절반 안쪽으로 둔다.
"""
from __future__ import annotations

import numpy as np

PROFILE_MM = 20.0
MIN_TALL = 400          # 높이 200mm 넘는 점이 이만큼은 있어야 프레임으로 본다
MIN_BAR_MM = 150.0      # 위 가로대로 볼 가장 짧은 길이
LEG_MAX_MM = 285.0      # 다리 실측 280mm(sim/docs/rod-frame.md)


def _half_peak_top(z: np.ndarray, step: float = 2.0) -> float:
    lo = float(np.percentile(z, 50))
    h, e = np.histogram(z, bins=np.arange(lo, float(z.max()) + 2 * step, step))
    if len(h) < 3:
        return float(z.max())
    h = np.convolve(h, np.ones(3) / 3, mode="same")
    k = int(np.argmax(h))
    j = k
    while j + 1 < len(h) and h[j + 1] >= h[k] / 2:
        j += 1
    return float(e[j + 1])


def _line(xy: np.ndarray, tol: float = 15.0, seed: int = 0):
    rng = np.random.default_rng(seed)
    best = None
    for _ in range(2000):
        a, b = xy[rng.choice(len(xy), 2, replace=False)]
        d = b - a
        L = float(np.linalg.norm(d))
        if L < 100:
            continue
        n = np.array([-d[1], d[0]]) / L
        k = int((np.abs((xy - a) @ n) < tol).sum())
        if best is None or k > best[0]:
            best = (k, a, n)
    if best is None:
        return None
    _, a, n = best
    inl = np.abs((xy - a) @ n) < tol
    c = xy[inl].mean(0)
    _, V = np.linalg.eigh(np.cov((xy[inl] - c).T))
    u = V[:, 1]
    n = np.array([u[1], -u[0]])
    if (-c) @ n > 0:  # n은 팔(원점)에서 멀어지는 쪽
        n = -n
    u = np.array([-n[1], n[0]])
    return c, u, n, float(inl.mean())


def _peaks(s: np.ndarray, lo: float, hi: float, step: float = 10.0, rel: float = 0.35, merge: float = 45.0) -> list[float]:
    h, e = np.histogram(s, bins=np.arange(lo - 40, hi + 40 + step, step))
    hs = np.convolve(h, [1, 2, 1], mode="same") / 4
    if hs.max() <= 0:
        return []
    out: list[tuple[float, float]] = []
    for i in range(1, len(hs) - 1):
        if hs[i] >= hs[i - 1] and hs[i] > hs[i + 1] and hs[i] > rel * hs.max():
            sel = np.abs(s - (e[i] + step / 2)) < 20
            p = float(np.median(s[sel])) if sel.any() else float(e[i] + step / 2)
            if out and p - out[-1][0] < merge:  # 한 기둥이 두 봉우리로 갈라진 것
                if hs[i] > out[-1][1]:
                    out[-1] = (p, float(hs[i]))
            else:
                out.append((p, float(hs[i])))
    return [p for p, _ in out]


def fit(P: np.ndarray, profile: float = PROFILE_MM) -> dict | None:
    P = np.asarray(P, float)
    tall = P[P[:, 2] > 200.0]
    if len(tall) < MIN_TALL:
        return None
    ln = _line(tall[tall[:, 2] > np.percentile(tall[:, 2], 40)][:, :2])
    if ln is None:
        return None
    c, u, n, share = ln
    s, t = (P[:, :2] - c) @ u, (P[:, :2] - c) @ n
    on = np.abs(t) < 15
    bar = on & (P[:, 2] > 200.0)
    if bar.sum() < MIN_TALL // 2:
        return None
    top = _half_peak_top(P[bar, 2])
    band = on & (P[:, 2] > top - 2 * profile)
    lo, hi = (float(v) for v in np.percentile(s[band], [1, 99]))
    if hi - lo < MIN_BAR_MM:
        return None
    # 보이는 면(팔 쪽)에서 굵기의 절반 안쪽이 가운데 선이다
    face = float(np.percentile(t[band], 20))
    t0 = face + profile / 2
    post_zone = (np.abs(t - t0) < 25) & (P[:, 2] > 60.0) & (P[:, 2] < top - 50.0)
    posts = _peaks(s[post_zone], lo, hi)
    if len(posts) < 2:
        return None
    s0, s1 = posts[0] - profile / 2, posts[-1] + profile / 2  # 바깥 기둥의 바깥 면

    def at(sv: float, tv: float, z: float) -> list[float]:
        q = c + u * sv + n * tv
        return [round(float(q[0]), 1), round(float(q[1]), 1), round(float(z), 1)]

    bars = [{"id": "top", "kind": "top", "a_mm": at(s0, t0, top - profile / 2), "b_mm": at(s1, t0, top - profile / 2)},
            {"id": "bottom", "kind": "bottom", "a_mm": at(s0, t0, profile / 2), "b_mm": at(s1, t0, profile / 2)}]
    joints, legs_seen = [], []
    low = (P[:, 2] > 5.0) & (P[:, 2] < profile + 15.0)
    for k, sp in enumerate(posts):
        name = chr(ord("A") + k)
        bars.append({"id": f"post-{name}", "kind": "post", "a_mm": at(sp, t0, profile), "b_mm": at(sp, t0, top - profile)})
        joints.append({"id": f"{name}-top", "kind": "top", "at_mm": at(sp, t0, top - profile)})
        # 다리: 기둥 밑에서 팔 쪽으로. 점이 30mm 넘게 끊기기 전까지를 다리로 본다
        strip = low & (np.abs(s - sp) < 15) & (t < t0 - profile / 2) & (t > t0 - 320.0)
        end, n_leg = None, int(strip.sum())
        if n_leg >= 60:
            d = np.sort(t0 - profile / 2 - t[strip])  # 앞판 면에서 팔 쪽으로 잰 거리
            cut = np.nonzero(np.diff(d) > 30.0)[0]
            reach = float(d[cut[0]] if len(cut) else d[-1])
            if reach > 40.0:
                reach = min(reach, LEG_MAX_MM)  # 다리 띠에는 작업대의 다른 물건도 든다: 실측 길이(280mm)보다 길게 보지 않는다
                end = reach
                sl = float(np.median(s[strip]))
                bars.append({"id": f"leg-{name}", "kind": "leg", "a_mm": at(sl, t0 - profile / 2, profile / 2),
                             "b_mm": at(sl, t0 - profile / 2 - reach, profile / 2)})
        legs_seen.append(None if end is None else round(end, 1))
        joints.append({"id": f"{name}-bottom", "kind": "bottom", "at_mm": at(sp, t0, profile), "leg": end is not None})
    return {"profile_mm": profile, "bars": bars, "joints": joints,
            "fit": {"top_mm": round(top, 1), "bar_len_mm": round(s1 - s0, 1), "posts_s_mm": [round(p - s0, 1) for p in posts],
                    "legs_seen_mm": legs_seen, "yaw_deg": round(float(np.degrees(np.arctan2(u[1], u[0]))), 1),
                    "dist_from_base_mm": round(float(abs((c + n * t0) @ n)), 1), "line_share": round(share, 3),
                    "bar_points": int(band.sum()), "tall_points": int(len(tall))}}


def seg_dist_xy(p: np.ndarray, a: np.ndarray, b: np.ndarray) -> float:
    """점 p(xy)에서 선분 a-b(xy)까지 거리"""
    a, b, p = np.asarray(a, float)[:2], np.asarray(b, float)[:2], np.asarray(p, float)[:2]
    d = b - a
    L2 = float(d @ d)
    k = 0.0 if L2 < 1e-9 else float(np.clip((p - a) @ d / L2, 0.0, 1.0))
    return float(np.linalg.norm(p - (a + k * d)))


def on_frame(frame: dict, center_xy, height_mm: float, near: float = 40.0) -> bool:
    """물체(가운데 xy, 높이)가 프레임 각재를 물체로 잘못 잡은 것인가. 각재 선에서 near 안이거나, 높은 덩어리(100mm 넘음)가 그 두 배 안"""
    d = min(seg_dist_xy(center_xy, b["a_mm"], b["b_mm"]) for b in frame["bars"])
    return d < near or (height_mm > 100.0 and d < 2 * near)
