"""지도 점에서 프레임 각재 찾기(reality/frame_fit.py, ADR 0037)"""
import numpy as np

import frame_fit as FF


def _bar(a, b, n, rng, w=20.0):
    a, b = np.asarray(a, float), np.asarray(b, float)
    t = rng.random((n, 1))
    return a + (b - a) * t + rng.uniform(-w / 2, w / 2, (n, 3))


def _frame_points(yaw_deg=15.0, dist=320.0, top=302.0, posts=(10.0, 400.0, 520.0), seed=0):
    """앞판(위·아래 가로대 + 기둥 셋) + 다리 셋 + 작업대. 앞판은 밑동에서 dist 앞, yaw만큼 돌았다"""
    rng = np.random.default_rng(seed)
    c, s = np.cos(np.radians(yaw_deg)), np.sin(np.radians(yaw_deg))
    n, u = np.array([c, s]), np.array([-s, c])
    o = n * dist - u * 265.0

    def at(sv, tv, z):
        return [*(o + u * sv + n * tv), z]

    L = posts[-1] + 10.0
    parts = [_bar(at(0, 0, top - 10), at(L, 0, top - 10), 4000, rng), _bar(at(0, 0, 10), at(L, 0, 10), 2500, rng)]
    for p in posts:
        parts.append(_bar(at(p, 0, 20), at(p, 0, top - 20), 2500, rng))
        parts.append(_bar(at(p, -10, 10), at(p, -290, 10), 1500, rng))
    desk = np.c_[rng.uniform(-100, 520, (20000, 2)), rng.normal(0, 0.8, 20000)]
    return np.concatenate(parts + [desk]), dict(n=n, u=u, o=o, L=L, top=top, posts=posts)


def test_fit_recovers_bars_posts_and_legs():
    P, g = _frame_points()
    f = FF.fit(P)
    assert f is not None
    fit = f["fit"]
    assert abs(fit["top_mm"] - g["top"]) < 6
    assert abs(fit["bar_len_mm"] - g["L"]) < 12
    assert len(fit["posts_s_mm"]) == 3
    gaps = np.diff(fit["posts_s_mm"])
    assert abs(gaps[0] - 390) < 12 and abs(gaps[1] - 120) < 12
    kinds = [b["kind"] for b in f["bars"]]
    assert kinds.count("top") == 1 and kinds.count("bottom") == 1 and kinds.count("post") == 3 and kinds.count("leg") == 3
    assert abs(fit["dist_from_base_mm"] - 320) < 12
    legs = [b for b in f["bars"] if b["kind"] == "leg"]
    for b in legs:  # 다리는 작업대 위에 누워 팔 쪽으로 간다
        assert b["a_mm"][2] == 10.0 and np.linalg.norm(np.array(b["b_mm"])[:2]) < np.linalg.norm(np.array(b["a_mm"])[:2])
        assert 200 < np.linalg.norm(np.array(b["a_mm"]) - np.array(b["b_mm"])) <= FF.LEG_MAX_MM
    assert len(f["joints"]) == 6 and {j["kind"] for j in f["joints"]} == {"top", "bottom"}


def test_no_frame_on_a_flat_desk_with_small_objects():
    rng = np.random.default_rng(1)
    desk = np.c_[rng.uniform(-100, 520, (20000, 2)), rng.normal(0, 0.8, 20000)]
    pin = np.c_[rng.normal([300, 50], 15, (3000, 2)), rng.uniform(0, 45, 3000)]
    assert FF.fit(np.concatenate([desk, pin])) is None


def test_on_frame_drops_lumps_along_bars_only():
    P, _ = _frame_points()
    f = FF.fit(P)
    top = next(b for b in f["bars"] if b["kind"] == "top")
    mid = (np.array(top["a_mm"]) + np.array(top["b_mm"])) / 2
    assert FF.on_frame(f, mid[:2] + 10, 280.0)       # 앞판을 물체로 잡은 덩어리
    assert FF.on_frame(f, mid[:2] + 60, 180.0)       # 높은 덩어리는 조금 떨어져도
    assert not FF.on_frame(f, mid[:2] + 60, 40.0)    # 낮은 물체는 그대로
    assert not FF.on_frame(f, [150.0, -350.0], 60.0)
