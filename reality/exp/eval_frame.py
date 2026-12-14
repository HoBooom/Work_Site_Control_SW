"""알루미늄 2020 프레임(ADR 0034) 지도 재기: 둘러보기 지도 점(world.py --replay … --dump)을 실측 치수와 견준다.

  python reality/exp/eval_frame.py data/rebuild/A_78.npz data/rebuild/B_video.npz --out reality/docs/img/v19

실측(sim/docs/rod-frame.md): 기둥 높이(작업대 → 위 가로대 윗면) 302mm, 프로파일 20mm, 앞판 바깥 너비 530mm(위 가로대 길이),
다리 28cm 셋(작업대에 누움 = 윗면 20mm). 기둥 자리(바깥 0 · 120 · 510mm로 어림)는 실측이 없어 지도가 낸다.

재는 것
- 위 가로대: 높이 250mm 넘는 점에 직선(밑동 위에서 본 xy, RANSAC 15mm) → 길이(1~99%), 폭(5~95%), 윗변(높이 분포가 봉우리의 절반으로
  떨어지는 높이 = 위 가로대 윗면 어림. 맨 위 몇 점은 채운 점의 번짐이라 백분위수보다 이것이 낫다)
- 기둥: 가로대 선 ±25mm 안, 높이 60~240mm 점을 선 방향으로 10mm 칸에 세어 봉우리 → 기둥 가운데 자리, 사이 거리
- 다리: 기둥마다 팔 쪽 띠(가로대에서 30~250mm, 높이 5~80mm)의 높이 90% = 다리 윗면
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

TRUTH = {"top_mm": 302.0, "profile_mm": 20.0, "bar_len_mm": 530.0, "leg_top_mm": 20.0}


def bar_line(P: np.ndarray, zmin: float = 250.0, seed: int = 0):
    T = P[P[:, 2] > zmin]
    rng = np.random.default_rng(seed)
    best = None
    for _ in range(3000):
        a, b = T[rng.choice(len(T), 2, replace=False), :2]
        d = b - a
        L = float(np.linalg.norm(d))
        if L < 100:
            continue
        n = np.array([-d[1], d[0]]) / L
        k = int((np.abs((T[:, :2] - a) @ n) < 15).sum())
        if best is None or k > best[0]:
            best = (k, a, d / L, n)
    _, a, u, n = best
    Ti = T[np.abs((T[:, :2] - a) @ n) < 15]
    # 안쪽 점으로 다시 맞춘다(주성분)
    c = Ti[:, :2].mean(0)
    w, V = np.linalg.eigh(np.cov((Ti[:, :2] - c).T))
    u = V[:, 1]
    if u[1] < 0:
        u = -u
    n = np.array([u[1], -u[0]])
    if (-c) @ n > 0:  # n은 팔에서 멀어지는 쪽
        n = -n
    return c, u, n


def half_peak_top(z: np.ndarray, lo: float = 240.0, hi: float = 340.0, step: float = 2.0) -> float:
    h, e = np.histogram(z, bins=np.arange(lo, hi + step, step))
    h = np.convolve(h, np.ones(3) / 3, mode="same")
    k = int(np.argmax(h))
    half = h[k] / 2
    j = k
    while j + 1 < len(h) and h[j + 1] >= half:
        j += 1
    return float(e[j + 1])


def measure(path: Path) -> dict:
    z = np.load(path)
    P = z["P"].astype(float)
    rep = json.loads(str(z["report"]))
    c, u, n = bar_line(P)
    s, t = (P[:, :2] - c) @ u, (P[:, :2] - c) @ n
    bar = (np.abs(t) < 15) & (P[:, 2] > 250)
    sb = s[bar]
    out: dict = {"points": int(len(P)), "views": int(len(z["cams"]))}
    lo, hi = np.percentile(sb, [1, 99])
    out["bar"] = {"center_mm": [round(float(v), 1) for v in c], "dir": [round(float(v), 3) for v in u], "yaw_deg": round(float(np.degrees(np.arctan2(u[1], u[0]))), 1),
                  "len_mm": round(float(hi - lo), 1), "width_mm": round(float(np.ptp(np.percentile(t[bar], [5, 95]))), 1),
                  "top_half_peak_mm": half_peak_top(P[bar, 2]), "z_p50_mm": round(float(np.median(P[bar, 2])), 1),
                  "z_p99_mm": round(float(np.percentile(P[bar, 2], 99)), 1), "dist_from_base_mm": round(float(abs(c @ n)), 1)}
    m = (np.abs(t) < 25) & (P[:, 2] > 60) & (P[:, 2] < 240)
    h, e = np.histogram(s[m], bins=np.arange(lo - 30, hi + 30, 10))
    hs = np.convolve(h, [1, 2, 1], mode="same") / 4
    peaks = [i for i in range(1, len(hs) - 1) if hs[i] >= hs[i - 1] and hs[i] > hs[i + 1] and hs[i] > 0.35 * hs.max()]
    posts = []
    for i in peaks:
        sel = m & (np.abs(s - (e[i] + 5)) < 25)
        posts.append(round(float(np.average(s[sel], weights=None)), 1))
    posts = sorted(set(posts))
    out["posts_s_mm"] = posts
    out["post_gaps_mm"] = [round(b - a, 1) for a, b in zip(posts, posts[1:])]
    legs = []
    for p in posts:
        sel = (np.abs(s - p) < 15) & (t < -30) & (t > -250) & (P[:, 2] > 5) & (P[:, 2] < 80)
        if sel.sum() > 100:
            legs.append({"post_s_mm": p, "top_p90_mm": round(float(np.percentile(P[sel, 2], 90)), 1), "points": int(sel.sum())})
    out["legs"] = legs
    r = rep.get("recalibrated") or {}
    out["calib"] = {"sampson_px": r.get("sampson_px"), "params": r.get("params"), "f_px": r.get("f_px"),
                    "view_refine_px": (rep.get("view_refine") or {}).get("sampson_px_after"), "table": rep.get("table"),
                    "time_offset_ms": (rep.get("time_offset") or {}).get("dt_ms"), "pairs": rep.get("pairs"), "seconds": rep.get("seconds")}
    return out


def figure(paths: list[Path], res: list[dict], out: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.family"] = ["AppleGothic", "NanumGothic", "DejaVu Sans"]
    fig, ax = plt.subplots(2, len(paths), figsize=(7 * len(paths), 11))
    ax = np.atleast_2d(ax).reshape(2, len(paths))
    for k, (p, r) in enumerate(zip(paths, res)):
        z = np.load(p)
        P, C = z["P"], z["C"]
        a = ax[0, k]
        mm = P[:, 2] > 20
        a.scatter(P[~mm, 0], P[~mm, 1], c=C[~mm] / 255.0, s=0.15)
        sc = a.scatter(P[mm, 0], P[mm, 1], c=P[mm, 2], s=0.25, cmap="turbo", vmin=0, vmax=310)
        a.plot(z["cams"][:, 0], z["cams"][:, 1], "k.", ms=2)
        a.plot(0, 0, "r^", ms=9)
        c, u, n = np.array(r["bar"]["center_mm"]), np.array(r["bar"]["dir"]), None
        for s0 in r["posts_s_mm"]:
            q = c + u * s0
            a.plot(q[0], q[1], "wo", mfc="none", ms=12, mew=2)
        a.set_aspect("equal")
        a.set_title(f"{p.stem}: 위에서 (20mm 넘는 점은 높이 색, 흰 원 = 기둥)", fontsize=11)
        plt.colorbar(sc, ax=a, fraction=0.04, label="높이 mm")
        b = ax[1, k]
        s = (P[:, :2] - c) @ u
        nn = np.array([u[1], -u[0]])
        t = (P[:, :2] - c) @ nn
        sel = np.abs(t) < 25
        b.scatter(s[sel], P[sel, 2], c=C[sel] / 255.0, s=0.3)
        b.axhline(302, color="r", lw=1, ls="--")
        b.axhline(282, color="r", lw=0.6, ls=":")
        b.axhline(r["bar"]["top_half_peak_mm"], color="b", lw=1)
        b.set_xlabel("위 가로대를 따라 (mm)")
        b.set_ylabel("높이 (mm)")
        b.set_ylim(-10, 330)
        b.set_title(f"앞판 정면 띠 ±25mm: 실측 윗면 302(빨강) · 지도 {r['bar']['top_half_peak_mm']:.0f}(파랑)", fontsize=11)
    fig.tight_layout()
    fig.savefig(out / "frame-map.png", dpi=80)


def table(paths: list[Path], res: list[dict]) -> None:
    """사람이 읽는 표: 실측 옆에 지도마다 한 줄"""
    rows = [("위 가로대 윗면 mm", TRUTH["top_mm"], lambda r: r["bar"]["top_half_peak_mm"]),
            ("양 끝 기둥 사이 mm", 510.0, lambda r: (r["posts_s_mm"][-1] - r["posts_s_mm"][0]) if len(r["posts_s_mm"]) >= 2 else float("nan")),
            ("가운데 다리 윗면 mm", TRUTH["leg_top_mm"], lambda r: min((g["top_p90_mm"] for g in r["legs"]), default=float("nan"))),
            ("프로파일 폭 mm", TRUTH["profile_mm"], lambda r: r["bar"]["width_mm"]),
            ("위 가로대 길이 mm", TRUTH["bar_len_mm"], lambda r: r["bar"]["len_mm"]),
            ("밑동 → 위 가로대 mm", None, lambda r: r["bar"]["dist_from_base_mm"]),
            ("에피폴라(다듬은 뒤) px", None, lambda r: r["calib"].get("view_refine_px") or float("nan")),
            ("시점 수", None, lambda r: r["views"])]
    names = [p.stem[-28:] for p in paths]
    print(f"{'':24s}{'실측':>8s}" + "".join(f"{n:>30s}" for n in names))
    for label, truth, fn in rows:
        t = f"{truth:8.0f}" if truth is not None else f"{'-':>8s}"
        print(f"{label:24s}{t}" + "".join(f"{fn(r):30.1f}" for r in res))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("dumps", nargs="+")
    ap.add_argument("--out")
    ap.add_argument("--json", action="store_true", help="표 대신 지도마다 JSON 한 줄")
    a = ap.parse_args()
    paths = [Path(p) for p in a.dumps]
    res = [measure(p) for p in paths]
    if a.json:
        for p, r in zip(paths, res):
            print(p.stem, json.dumps(r, ensure_ascii=False))
    else:
        table(paths, res)
    if a.out:
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "frame.json").write_text(json.dumps({"truth": TRUTH, "runs": {p.stem: r for p, r in zip(paths, res)}}, ensure_ascii=False, indent=1))
        figure(paths, res, out)


if __name__ == "__main__":
    main()
