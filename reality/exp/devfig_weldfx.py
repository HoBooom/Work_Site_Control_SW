"""용접 외란과 지도 복원(ADR 0027)의 개발 기록 그림. 맥에서:

  uv run --project sim --with matplotlib python reality/exp/devfig_weldfx.py reality/docs/img/v9 data/wm/weldfx

입력: weld_fx.py가 낸 bench.json과 둘러보기마다의 strip-<세기>.jpg. 나오는 것:
  01-strip-<scan>-<세기>.jpg  한 시점: 원본(파란 점 = 재는 이음선 둘레) · 외란 짧은 노출 · 긴 노출 · 영상만 보정 · 지도로 복원 · 노출 둘 + 지도 · 지도에서 가져온 몫
  02-levels.png              세기마다 화질(구역 PSNR)과 이음선 찾은 몫, 방법별(둘러보기 셋 · 시점 여덟의 평균)
  03-tradeoff.png            '보통' 세기에서 화질 vs 이음선: 지도 그림만이 가장 곱지만 지금의 경계를 잃는다
  table.json                 그림에 쓴 숫자"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from devfig import GRID, INK, MUTED, korean_font  # noqa: E402

LEVELS = ["약", "중", "강"]
# 방법마다 고정된 색(검사한 범주 팔레트의 1~5번 자리, 순위가 아니라 방법에 붙는다)
SERIES = [
    ("map", "지도로 복원", "#257de0"),
    ("2d", "영상만 보정", "#f47230"),
    ("hdr_map", "노출 둘 + 지도", "#00b894"),
    ("maponly", "지도 그림만", "#f2a600"),
    ("none", "외란 그대로", "#ee7fac"),
]


def avg(rows: list, level: str, method: str, key: str) -> float | None:
    v = [r["levels"][level]["mean"][method].get(key) for r in rows]
    v = [x for x in v if x is not None and np.isfinite(x)]
    return float(np.mean(v)) if v else None


def style(ax, title: str, ylabel: str) -> None:
    ax.set_title(title, loc="left", fontsize=10, color=INK)
    ax.set_ylabel(ylabel, fontsize=8.5, color=MUTED)
    ax.grid(axis="y", color=GRID, lw=0.6)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.spines["left"].set_color(GRID)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=MUTED, labelsize=8)


def fig_levels(rows: list, path: Path) -> dict:
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), dpi=150)
    out = {}
    for ax, (key, title, unit) in zip(axes, (("zone_psnr", "화질: 깨끗한 원본과 닮은 정도", "PSNR (dB)"),
                                             ("seam_found_pct", "이음선 경계가 0.5mm 안에 남은 몫", "%"))):
        for k, lab, col in SERIES:
            ys = [avg(rows, lv, k, key) for lv in LEVELS]
            out.setdefault(k, {})[key] = [None if y is None else round(y, 2) for y in ys]
            ax.plot(range(3), ys, color=col, lw=2, marker="o", ms=6, mec="white", mew=1.5, label=lab)
        ax.set_xticks(range(3), ["약하게", "보통", "세게"])
        ax.set_xlim(-0.25, 2.25)
        style(ax, title, unit)
    h, lab = axes[0].get_legend_handles_labels()
    fig.legend(h, lab, frameon=False, fontsize=8, loc="upper left", bbox_to_anchor=(0.01, 0.93), ncol=5)
    fig.suptitle("세기가 오를수록 영상 하나로는 무너지고, 지도 길잡이는 화질을 23~26dB에 붙잡는다. 경계는 ‘세게’에서 모두 무너진다", x=0.01, ha="left", fontsize=11, color=INK)
    fig.tight_layout(rect=(0, 0, 1, 0.9))
    fig.savefig(path)
    plt.close(fig)
    return out


def fig_tradeoff(rows: list, path: Path, level: str = "중") -> dict:
    fig, ax = plt.subplots(figsize=(6.4, 4.4), dpi=150)
    out = {}
    for k, lab, col in SERIES:
        x, y = avg(rows, level, k, "zone_psnr"), avg(rows, level, k, "seam_found_pct")
        out[k] = [round(x, 2), round(y, 2)]
        ax.scatter([x], [y], s=90, color=col, edgecolor="white", linewidth=2, zorder=3)
        ax.annotate(lab, (x, y), xytext=(8, 4), textcoords="offset points", fontsize=8, color=INK)
    style(ax, f"‘{dict(약='약하게', 중='보통', 강='세게')[level]}’ 외란: 곱게 보이는 것과 경계를 지키는 것", "이음선 경계가 남은 몫 (%)")
    ax.set_xlabel("화질 PSNR (dB)", fontsize=8.5, color=MUTED)
    ax.grid(axis="x", color=GRID, lw=0.6)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    return out


def main():
    out, src = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    korean_font()
    bench = json.loads((src / "bench.json").read_text())
    rows = [r for r in bench["scans"] if not r.get("skipped")]
    table = {"scans": [r["scan"] for r in rows], "views_per_scan": [len(r["held"]) for r in rows],
             "levels": fig_levels(rows, out / "02-levels.png"), "tradeoff_mid": fig_tradeoff(rows, out / "03-tradeoff.png"),
             "per_scan": {r["scan"]: {lv: {k: {m: r["levels"][lv]["mean"][k].get(m) for m in ("zone_psnr", "near_psnr", "seam_found_pct", "seam_mm", "from_map_pct")}
                                          for k, _, _ in SERIES} for lv in LEVELS} for r in rows},
             "seconds": {r["scan"]: r["seconds"] for r in rows}, "train_s": {r["scan"]: r["train_s"] for r in rows}}
    for r in rows:
        for lv in LEVELS:
            f = src / r["scan"] / f"strip-{lv}.jpg"
            if f.exists():
                shutil.copy(f, out / f"01-strip-{r['scan'][-10:]}-{lv}.jpg")
    (out / "table.json").write_text(json.dumps(table, ensure_ascii=False, indent=1))
    print(json.dumps(table["levels"], ensure_ascii=False))


if __name__ == "__main__":
    main()
