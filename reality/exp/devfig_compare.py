"""월드 모델 접목(ADR 0025)에서 같은 자로 잰 조합 전부를 한 그림으로: 세 에피소드 평균(점)과 범위(선).

  uv run --project sim --with matplotlib python reality/exp/devfig_compare.py reality/docs/img/v8/15-all-compare.png \
      reality/docs/img/v7c/bench.json reality/docs/img/v8b/bench.json reality/docs/img/v8c/bench.json

세 bench.json은 같은 세 에피소드(12-09 먼 고리·높은 줄, 12-08 #6 먼 고리)다. 숫자는 표로도 찍는다(문서에 옮긴다).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from devfig import BLUE, GRID, INK, MUTED, ORANGE, korean_font  # noqa: E402

GREY, PURPLE = "#8a8a8a", "#6a3fc0"
FAMILY = {"기준선": GREY, "지도": BLUE, "지도 그림 고치기": ORANGE, "생성 월드 모델": PURPLE}
# (키, 이름, 갈래)
ROWS = [
    ("map", "둘러보기 지도(스플랫)", "지도"),
    ("artifixer", "ArtiFixer 1.3B", "지도 그림 고치기"),
    ("transfer_blur", "Sim-Transfer 흐림", "지도 그림 고치기"),
    ("transfer_edge", "Sim-Transfer 윤곽", "지도 그림 고치기"),
    ("neoverse_ctx16_prior", "NeoVerse 17장 + 우리 자세", "생성 월드 모델"),
    ("neoverse_ctx16", "NeoVerse 17장", "생성 월드 모델"),
    ("neoverse", "NeoVerse 한 장", "생성 월드 모델"),
    ("cosmos_fw", "Cosmos3-Edge(한 장씩 규약)", "생성 월드 모델"),
    ("cosmos", "Cosmos3-Edge", "생성 월드 모델"),
    ("warp", "깊이로 옮기기(17%만 덮음)", "기준선"),
    ("copy", "첫 장 그대로", "기준선"),
]


def collect(paths: list[str]) -> dict:
    """키 → 지표 → 에피소드별 값"""
    out: dict = {}
    for p in paths:
        for r in json.loads(Path(p).read_text()):
            for ring, ep in r["episodes"].items():
                name = f"{r['scan'][-10:]}/{ring}"
                for k, m in ep["mean"].items():
                    for met in ("sup2_psnr", "sup0_psnr"):
                        if m.get(met) is not None:
                            out.setdefault(k, {}).setdefault(met, {})[name] = m[met]
    return out


def main() -> None:
    path, benches = Path(sys.argv[1]), sys.argv[2:]
    korean_font()
    d = collect(benches)
    rows = [r for r in ROWS if r[0] in d]
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 5.4), dpi=150, sharey=True)
    ceiling = d.get("real320", {})
    for ax, (met, title) in zip(axes, (("sup2_psnr", "셋 넘게 본 책상"), ("sup0_psnr", "둘러보기가 못 본 책상"))):
        for y, (k, lab, fam) in enumerate(rows):
            v = list(d[k][met].values())
            mean = sum(v) / len(v)
            col = FAMILY[fam]
            ax.plot([min(v), max(v)], [y, y], color=col, lw=2.2, alpha=0.45, solid_capstyle="round")
            ax.scatter([mean], [y], s=58, color=col, zorder=3, edgecolor="white", linewidth=1.5)
            ax.text(max(v) + 0.5, y, f"{mean:.1f}", va="center", fontsize=8, color=INK)
        if k := d.get("map", {}).get(met):
            ax.axvline(sum(k.values()) / len(k), color=BLUE, lw=1, ls=(0, (3, 3)), alpha=0.6)
        ax.set_title(title, loc="left", fontsize=10.5, color=INK)
        ax.set_xlim(5, 30)
        ax.set_xlabel("PSNR (dB) · 점 = 세 에피소드 평균, 선 = 범위", fontsize=8, color=MUTED)
        ax.grid(axis="x", color=GRID, lw=0.8)
        ax.set_axisbelow(True)
        for s in ("top", "right", "left"):
            ax.spines[s].set_visible(False)
        ax.tick_params(axis="y", length=0)
    axes[0].set_yticks(range(len(rows)), [r[1] for r in rows], fontsize=8.5)
    axes[0].invert_yaxis()
    handles = [plt.Line2D([], [], marker="o", ls="", color=c, markersize=7, label=f) for f, c in FAMILY.items()]
    fig.legend(handles=handles, loc="lower center", ncol=4, frameon=False, fontsize=8.5)
    ceil = ""
    if ceiling.get("sup2_psnr"):
        v = list(ceiling["sup2_psnr"].values())
        ceil = f" (같은 해상도 실제 영상의 천장 {min(v):.0f}~{max(v):.0f}dB)"
    fig.suptitle("같은 자로 잰 조합 전부: 지도가 본 곳·못 본 곳 모두 가장 높다" + ceil, x=0.01, ha="left", fontsize=11, color=INK)
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    fig.savefig(path)
    plt.close(fig)
    print("| 조합 | 갈래 | 셋 넘게 본 책상 평균 (범위) | 못 본 책상 평균 (범위) |")
    print("| --- | --- | --- | --- |")
    for k, lab, fam in rows:
        cells = []
        for met in ("sup2_psnr", "sup0_psnr"):
            v = list(d[k][met].values())
            cells.append(f"{sum(v) / len(v):.1f} ({min(v):.1f}~{max(v):.1f})")
        print(f"| {lab} | {fam} | {cells[0]} | {cells[1]} |")


if __name__ == "__main__":
    main()
