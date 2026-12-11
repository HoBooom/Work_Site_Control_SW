"""실험 1·2·3 결과 그림(sim/docs/img/). 시스템 파이썬의 matplotlib로 그린다(sim 가상환경에는 넣지 않는다).

  python3 sim/plot_results.py
"""

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).resolve().parent
OUT = HERE / "docs" / "img"
BLUE, ORANGE, INK, INK2, GRID = "#257de0", "#f47230", "#191919", "#666666", "#e6e6e6"
plt.rcParams.update({"font.family": "AppleGothic", "axes.unicode_minus": False, "font.size": 10,
                     "axes.edgecolor": GRID, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2})


def style(ax):
    ax.grid(axis="y", color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)


def pose_noise():
    r = json.loads((HERE / "results" / "pose_noise.json").read_text())
    T = {(t["condition"], t["scene"]): t for t in r["summary"]}
    panels = [("서보 오차(관절마다 σ, 도)", ["none", "servo 0.1", "servo 0.25", "servo 0.5", "servo 1.0"], ["0", "0.1", "0.25", "0.5", "1.0"]),
              ("핸드-아이 보정 오차(도 / mm)", ["none", "hand-eye 0.5/1", "hand-eye 1/2", "hand-eye 2/4"], ["0", "0.5/1", "1/2", "2/4"])]
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.6), sharey=True)
    for ax, (title, conds, labels) in zip(axes, panels):
        x = range(len(conds))
        for scene, color, name in (("pipe", BLUE, "사각 파이프"), ("pin", ORANGE, "연결핀")):
            y = [T[(c, scene)]["track_mean_mm"] for c in conds]
            ax.plot(x, y, color=color, lw=2, marker="o", ms=5, label=name)
            ax.annotate(name, (len(conds) - 1, y[-1]), xytext=(6, 0), textcoords="offset points", color=INK, va="center", fontsize=9)
        ax.axhline(1.0, color=INK2, lw=1, ls="--")
        ax.text(0, 1.08, "목표 1mm", color=INK2, fontsize=9)
        ax.set_xticks(list(x), labels)
        ax.set_xlabel(title)
        style(ax)
    axes[0].set_ylabel("레이저 추종 오차(mm, 8회 중앙값)")
    axes[0].legend(frameon=False, loc="upper left")
    fig.suptitle("실험 1: 팔 자세 오차 → 추종 오차 (가상 팔, 인식은 정답)", color=INK, fontsize=11)
    fig.tight_layout()
    fig.savefig(OUT / "exp1-pose-noise.png", dpi=160)


def map_depth():
    r = json.loads((HERE / "results" / "map_depth.json").read_text())
    rows = [t for t in r["summary"] if t["record"] == "arm" and t["pose"] == "bel"]
    order = ["정답 깊이", "단안 흉내(배율 ±15%)", "미터 모델 흉내(배율 ±5%, 휨 3%)", "단안 흉내 + 레이저 배율", "단안 흉내(+휨 3%, 흐림) + 레이저 배율"]
    labels = ["깊이 정답(상한)", "단안 깊이\n(배율 ±15%)", "미터 깊이 모델\n(배율 ±5%, 휨 3%)", "단안 깊이\n+ 레이저 배율", "단안 깊이(휨·흐림)\n+ 레이저 배율"]
    fig, ax = plt.subplots(figsize=(9, 3.8))
    w = 0.36
    for k, (scene, color, name) in enumerate((("pipe", BLUE, "사각 파이프"), ("pin", ORANGE, "연결핀"))):
        ys = [next(t["seam_median_mm"] for t in rows if t["scene"] == scene and t["eval"] == e) for e in order]
        xs = [i + (k - 0.5) * w for i in range(len(order))]
        ax.bar(xs, ys, width=w - 0.04, color=color, label=name)
        for x, y in zip(xs, ys):
            ax.text(x, y + 0.2, f"{y:.1f}", ha="center", fontsize=8, color=INK)
    ax.axhline(5.0, color=INK2, lw=1, ls="--")
    ax.text(len(order) - 0.6, 5.25, "판단선 5mm", color=INK2, fontsize=9, ha="right")
    ax.set_xticks(range(len(order)), labels, fontsize=9)
    ax.set_ylabel("지도 이음선 자리 오차(mm, 중앙값)")
    ax.legend(frameon=False)
    style(ax)
    ax.set_title("실험 2: 깊이를 어디서 얻나 → 지도 이음선 오차 (팔 오차 서보 0.25° + 핸드-아이 1°/2mm, 믿는 자세)", color=INK, fontsize=10)
    fig.tight_layout()
    fig.savefig(OUT / "exp2-map-depth.png", dpi=160)


def depth_models():
    path = HERE / "results" / "depth_models.json"
    if not path.exists():
        return
    r = json.loads(path.read_text())
    T = {(t["scene"], t["record"], t["pose"], t["model"], t["scale"]): t for t in r["summary"]}
    bars = [("gt", "none", "깊이 정답\n(상한)"), ("da3-metric", "laser", "DA3 미터\n+ 레이저 배율"),
            ("da3-mono", "laser+plane", "DA3 단안\n+ 레이저·작업판"), ("mapanything-pose", "laser", "MapAnything\n(팔 자세) + 레이저"),
            ("mapanything", "laser+plane", "MapAnything\n+ 레이저·작업판"), ("vote", "-", "깊이 없이\n여러 시점 투표")]
    records = [(rec, title) for rec, title in (("arm", "팔: 서보 0.25° + 핸드-아이 1°/2mm"), ("cal", "보정한 팔: 서보 0.1° + 핸드-아이 0.5°/1mm"))
               if any(k[1] == rec for k in T)]
    fig, axes = plt.subplots(1, len(records), figsize=(6.4 * len(records), 4.0), sharey=True, squeeze=False)
    w = 0.36
    for ax, (rec, title) in zip(axes[0], records):
        for k, (scene, color, name) in enumerate((("pipe", BLUE, "사각 파이프"), ("pin", ORANGE, "연결핀"))):
            xs, ys = [], []
            for i, (model, scale, _) in enumerate(bars):
                t = T.get((scene, rec, "bel", model, scale))
                if t and t["seam_median_mm"] is not None:
                    xs.append(i + (k - 0.5) * w)
                    ys.append(t["seam_median_mm"])
            ax.bar(xs, ys, width=w - 0.04, color=color, label=name)
            for x, y in zip(xs, ys):
                ax.text(x, y + 0.2, f"{y:.1f}", ha="center", fontsize=7.5, color=INK)
        ax.axhline(5.0, color=INK2, lw=1, ls="--")
        ax.text(-0.45, 5.25, "판단선 5mm", color=INK2, fontsize=9, ha="left")
        ax.set_xticks(range(len(bars)), [b[2] for b in bars], fontsize=8)
        ax.set_title(title, color=INK, fontsize=10)
        style(ax)
    axes[0][0].set_ylabel("지도 이음선 자리 오차(mm, 4회 중앙값)")
    axes[0][0].legend(frameon=False, loc="upper left")
    fig.suptitle("실험 3: 실제 깊이 모델(Spark) vs 깊이 없이 투표 → 지도 이음선 오차 (믿는 자세, MuJoCo 그림, 인식은 정답)", color=INK, fontsize=11)
    fig.tight_layout()
    fig.savefig(OUT / "exp3-map-models.png", dpi=160)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    pose_noise()
    map_depth()
    depth_models()
    print("저장:", OUT)
