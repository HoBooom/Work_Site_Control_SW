"""모델마다 '같은 시점에서 무엇을 그렸나'를 한 장에: 같은 자로 잰 세 줄 그림(02-strip-*.jpg)에서 칸을 잘라 모은다.

  uv run --project sim --with matplotlib python reality/exp/devfig_gallery.py reality/docs/img/v8

읽는 것: img/v7c(Cosmos), img/v8b(Sim-Transfer·ArtiFixer), img/v8c(NeoVerse)의 02-strip-{high,far}.jpg와 bench.json.
줄 그림은 wm_bench.fig_strip이 그린 것(칸마다 검은 테두리, 첫 줄 = 실제, 이어서 --pred 순서)이고 첫 스캔(12-09) 것이다.
낸다: 16-gallery-high.jpg, 17-gallery-far.jpg, 18-gallery-chase.jpg(뒤 위로 올라가는 길: 지도 ↔ NeoVerse,
img/v8c/chase/<scan>/{first,rgb_NNNN,render_NNNN,gen_NNNN}.jpg — Spark data/wm/s1/<scan>/chase/proxy와 data/wm/neo/chase에서 가져온 것)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from devfig import BLUE, INK, MUTED, ORANGE, korean_font  # noqa: E402

GREY, PURPLE, GREEN = "#8a8a8a", "#6a3fc0", "#2e7d32"
IMG = Path(__file__).resolve().parents[1] / "docs" / "img"
# 줄 그림마다 줄 순서(첫 줄 '실제' 다음부터)
ORDER = {
    "v7c": ["copy", "warp", "map", "map320", "real320", "cosmos", "cosmos_zero", "cosmos_fw"],
    "v8b": ["copy", "warp", "map", "map320", "real320", "transfer_blur", "transfer_edge", "artifixer"],
    "v8c": ["copy", "warp", "map", "map320", "real320", "neoverse", "neoverse_ctx16", "neoverse_ctx16_render",
            "neoverse_ctx16_prior", "neoverse_ctx16_prior_render", "artifixer"],
}
# (어느 줄 그림, 키, 이름, 무엇을 짓나, 색)
ROWS = [
    ("v8c", "real", "실제 사진(정답)", "팔 손목 카메라가 그 자리에서 실제로 찍은 것", GREEN),
    ("v8c", "copy", "첫 장 그대로", "기준: 아무것도 하지 않음", GREY),
    ("v8c", "warp", "깊이로 옮기기", "기준: 첫 장을 깊이로 옮김(회색 = 못 덮음)", GREY),
    ("v8c", "map", "둘러보기 지도", "우리 월드: 59장 + 팔 자세로 세운 3D 스플랫(회색 = 지도 구역 밖)", BLUE),
    ("v8b", "artifixer", "ArtiFixer 1.3B", "지도 그림을 생성으로 고치고 빈 곳 채움", ORANGE),
    ("v8b", "transfer_blur", "Sim-Transfer 흐림", "지도 그림의 색·모양 따라 사진처럼", ORANGE),
    ("v8b", "transfer_edge", "Sim-Transfer 윤곽", "지도 그림의 윤곽선만 따라 생성", ORANGE),
    ("v8c", "neoverse_ctx16_prior_render", "NeoVerse 3D(생성 전)", "NeoVerse 월드: 17장 + 우리 자세로 스스로 지은 3D", PURPLE),
    ("v8c", "neoverse_ctx16_prior", "NeoVerse 17장 + 자세", "위 3D를 조건으로 Wan 14B가 생성", PURPLE),
    ("v8c", "neoverse", "NeoVerse 한 장", "첫 장 하나로 3D를 짓고 생성", PURPLE),
    ("v7c", "cosmos", "Cosmos3-Edge", "3D 없이 첫 장 + 카메라 움직임만으로 영상 생성", PURPLE),
    ("v7c", "cosmos_fw", "Cosmos3-Edge(한 장씩)", "움직임을 한 장씩 주는 규약으로 바꾼 것", PURPLE),
]
COLS = [(39, 366), (381, 708), (722, 1050), (1064, 1392)]


def cells(path: Path) -> list[list[np.ndarray]]:
    """줄 그림 → [줄][칸] 그림. 칸 왼쪽 테두리(세로 검은 선)가 이어지는 구간이 한 칸"""
    a = np.asarray(Image.open(path).convert("RGB"))
    g = a.mean(2)
    cols = []
    for x0, x1 in COLS:
        x = next(x for x in (x0, x0 + 1, x0 - 1) if (g[:, x] < 90).mean() > 0.5)
        d = g[:, x] < 90
        runs, s = [], None
        for i, v in enumerate(d):
            if v and s is None:
                s = i
            if not v and s is not None:
                if i - s > 100:
                    runs.append((s, i - 1))
                s = None
        cols.append([a[y0 + 2: y1 - 1, x0 + 2: x1 - 1] for y0, y1 in runs])
    return [[cols[c][r] for c in range(len(cols))] for r in range(len(cols[0]))]


def scores(bench: Path, scan_tail: str, ring: str) -> tuple[dict, list]:
    for r in json.loads(bench.read_text()):
        if r["scan"].endswith(scan_tail) and ring in r["episodes"]:
            ep = r["episodes"][ring]
            st = ep["steps"]
            j = sorted({0, len(st) // 3, 2 * len(st) // 3, len(st) - 1})
            return ep["mean"], [st[k] for k in j]
    return {}, []


def gallery(ring: str, out: Path) -> None:
    strips = {k: cells(IMG / k / f"02-strip-{ring}.jpg") for k in ORDER}
    means = {k: scores(IMG / k / "bench.json", "184019-1", ring) for k in ORDER}
    steps = means["v8c"][1]
    n = len(ROWS)
    fig = plt.figure(figsize=(15, 1.62 * n + 0.9), dpi=110)
    gs = fig.add_gridspec(n, 5, width_ratios=[1.35, 1, 1, 1, 1], hspace=0.06, wspace=0.03,
                          left=0.005, right=0.995, top=1 - 0.75 / (1.62 * n + 0.9), bottom=0.005)
    for r, (src, key, name, what, col) in enumerate(ROWS):
        row = 0 if key == "real" else ORDER[src].index(key) + 1
        lab = fig.add_subplot(gs[r, 0])
        lab.axis("off")
        lab.add_patch(plt.Rectangle((0, 0.08), 0.025, 0.84, color=col, transform=lab.transAxes, clip_on=False))
        lab.text(0.06, 0.70, name, fontsize=11.5, color=INK, weight="bold", transform=lab.transAxes, va="center")
        lab.text(0.06, 0.42, what, fontsize=7.6, color=MUTED, transform=lab.transAxes, va="center", wrap=True)
        m = means[src][0].get(key, {})
        if m:
            lab.text(0.06, 0.15, f"본 책상 {m['sup2_psnr']:.1f}dB · 못 본 책상 {m['sup0_psnr']:.1f}dB", fontsize=8.2,
                     color=col if key != "copy" else INK, transform=lab.transAxes, va="center")
        for c in range(4):
            ax = fig.add_subplot(gs[r, c + 1])
            ax.imshow(strips[src][row][c])
            ax.set_xticks([])
            ax.set_yticks([])
            for s in ax.spines.values():
                s.set_edgecolor(col if key in ("real", "map") else "#cfcfcf")
                s.set_linewidth(2.2 if key in ("real", "map") else 0.8)
            if r == 0 and c < len(steps):
                ax.set_title(f"{steps[c]['n']}걸음 · 밑동 {steps[c]['pan_from_first_deg']:.0f}° 돌린 뒤", fontsize=10, color=INK)
    title = {"high": "높은 줄", "far": "먼 고리"}[ring]
    fig.suptitle(f"같은 자리에서 각 모델이 그린 것 · 12-09 둘러보기 {title}(통째로 빼고 배움, 0걸음 = 문맥)",
                 x=0.005, ha="left", y=0.998, fontsize=12.5, color=INK)
    fig.savefig(out, pil_kwargs={"quality": 86})
    plt.close(fig)


def chase_sheet(out: Path) -> None:
    """뒤 위 길(정답 사진 없음): 0 = 둘러본 자세(실제 사진 있음) → 59 = 팔 뒤 위. 우리 지도 · NeoVerse 3D · NeoVerse 생성"""
    root = IMG / "v8c" / "chase"
    scans = sorted(p.name for p in root.iterdir() if p.is_dir())[::-1]
    idx = [0, 20, 40, 59]
    heads = ["0 · 둘러본 자세(시작)", "20", "40", "59 · 팔 뒤 위(Tesla 화면 시점)"]
    rows = [("first", "실제 사진", "시작 자세에서만 있다(뒤 위는 둘러본 적 없음)", GREEN),
            ("rgb", "둘러보기 지도", "우리 월드: 59장 + 팔 자세로 세운 3D 스플랫", BLUE),
            ("render", "NeoVerse 3D(생성 전)", "NeoVerse 월드: 가까운 실제 17장 + 우리 자세로 지은 3D", PURPLE),
            ("gen", "NeoVerse 생성", "위 3D를 조건으로 Wan 14B가 빈 곳을 채워 생성", PURPLE)]
    n = len(rows) * len(scans)
    fig = plt.figure(figsize=(15, 1.62 * n + 1.3), dpi=110)
    gs = fig.add_gridspec(n, 5, width_ratios=[1.35, 1, 1, 1, 1], hspace=0.06, wspace=0.03,
                          left=0.005, right=0.995, top=1 - 0.75 / (1.62 * n + 1.3), bottom=0.005)
    for b, scan in enumerate(scans):
        for r, (key, name, what, col) in enumerate(rows):
            g = b * len(rows) + r
            lab = fig.add_subplot(gs[g, 0])
            lab.axis("off")
            lab.add_patch(plt.Rectangle((0, 0.08), 0.025, 0.84, color=col, transform=lab.transAxes, clip_on=False))
            lab.text(0.06, 0.70, name, fontsize=11.5, color=INK, weight="bold", transform=lab.transAxes, va="center")
            lab.text(0.06, 0.42, what, fontsize=7.6, color=MUTED, transform=lab.transAxes, va="center")
            if r == 0:
                lab.text(0.06, 0.15, f"둘러보기 {scan[-17:-9]}-{scan[-8:]}", fontsize=8.2, color=INK, transform=lab.transAxes, va="center")
            for c, i in enumerate(idx):
                ax = fig.add_subplot(gs[g, c + 1])
                ax.set_xticks([])
                ax.set_yticks([])
                f = root / scan / ("first.jpg" if key == "first" else f"{key}_{i:04d}.jpg")
                if key == "first" and c > 0:
                    ax.text(0.5, 0.5, "정답 사진 없음", ha="center", va="center", fontsize=9, color=MUTED, transform=ax.transAxes)
                    for s in ax.spines.values():
                        s.set_edgecolor("#e3e3e3")
                elif f.exists():
                    ax.imshow(Image.open(f))
                    for s in ax.spines.values():
                        s.set_edgecolor(col if key in ("first", "rgb") else "#cfcfcf")
                        s.set_linewidth(2.2 if key in ("first", "rgb") else 0.8)
                if g == 0:
                    ax.set_title(heads[c], fontsize=10, color=INK)
    fig.suptitle("Tesla 화면 시점으로 올라가는 길: 우리 지도 ↔ NeoVerse가 지은 3D · 생성(길의 장 번호, 12fps)", x=0.005, ha="left", y=0.998,
                 fontsize=12.5, color=INK)
    fig.savefig(out, pil_kwargs={"quality": 86})
    plt.close(fig)


def main() -> None:
    out = Path(sys.argv[1])
    korean_font()
    gallery("high", out / "16-gallery-high.jpg")
    gallery("far", out / "17-gallery-far.jpg")
    chase_sheet(out / "18-gallery-chase.jpg")
    print("끝:", out)


if __name__ == "__main__":
    main()
