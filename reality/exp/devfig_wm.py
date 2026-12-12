"""월드 모델 접목(ADR 0025) 개발 기록 그림: wm_bench.py가 낸 bench.json 두 벌을 읽어 그림과 데이터 시트를 만든다(GPU 없이 맥에서 돈다).

  uv run --project sim python reality/exp/devfig_wm.py reality/docs/img/v8 reality/docs/img/v7/bench.json reality/docs/img/v7c/bench.json [data/wm/motion.json] [reality/docs/img/v8b/bench.json]

  01-support-psnr.png  지도 그림의 PSNR을 '그 면을 본 시점 수'로 나눠(못 봄 · 한두 시점 · 셋 넘게): 출처 표시가 틀린 곳을 가리키는가
  02-models.png        에피소드마다 copy · warp · 지도 · Cosmos3-Edge(참 길 · 제자리 · 한 장씩 규약)의 본 책상 PSNR
  03-motion.png        생성 영상과 실제 영상의 걸음마다 화면 이동(px): Cosmos는 움직이지만 방향이 맞지 않는다
  07-fixers.png        Sim-Transfer(흐림·윤곽)와 ArtiFixer 1.3B를 지도와: 셋 넘게 본 책상 · 못 본 책상
  sheet.json           위 그림의 숫자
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

GREY = "#8e8e8e"
PURPLE = "#8a4fd8"


def episodes(bench: list) -> list[tuple[str, dict]]:
    return [(f"{s['scan'][-10:]}·{'먼 고리' if r == 'far' else '높은 줄'}", e) for s in bench for r, e in s["episodes"].items()]


def style(ax, title: str, ylabel: str) -> None:
    ax.set_title(title, color=INK, fontsize=11, loc="left")
    ax.set_ylabel(ylabel, color=MUTED)
    ax.grid(axis="y", color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.tick_params(colors=MUTED)


def fig_support(bench: list, path: Path) -> dict:
    eps = episodes(bench)
    names = [n for n, _ in eps]
    keys = [("sup0", "못 본 곳", GREY), ("sup1", "한두 시점만 본 곳", ORANGE), ("sup2", "세 시점 넘게 본 곳", BLUE)]
    fig, ax = plt.subplots(figsize=(10, 4.2), dpi=150)
    w = 0.26
    out = {}
    for j, (k, lab, col) in enumerate(keys):
        vals = [e["mean"]["map"][f"{k}_psnr"] for _, e in eps]
        pct = [e["mean"]["map"][f"{k}_pct"] for _, e in eps]
        xs = [i + (j - 1) * w for i in range(len(eps))]
        ax.bar(xs, vals, w * 0.92, color=col, label=lab)
        for x, v, p in zip(xs, vals, pct):
            ax.text(x, v + 0.3, f"{v:.1f}", ha="center", fontsize=7.5, color=INK)
            ax.text(x, 1.0, f"{p:.0f}%", ha="center", fontsize=6.5, color="white")
        out[k] = {"psnr": vals, "pct": pct}
    ax.set_xticks(range(len(eps)), names, fontsize=8)
    ax.set_ylim(0, 29)
    ax.legend(frameon=False, fontsize=8, loc="upper right", ncol=3)
    style(ax, "지도 그림의 PSNR을 '그 책상 면을 본 둘러보기 시점 수'로 나눔(뺀 고리, 막대 아래 = 화면 속 몫)", "PSNR (dB)")
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    out["episodes"] = names
    return out


def fig_models(bench: list, path: Path) -> dict:
    eps = episodes(bench)
    names = [n for n, _ in eps]
    rows = [("copy", "첫 장 그대로", GREY), ("warp", "깊이로 옮기기", "#c9ced6"), ("map", "지도(스플랫)", BLUE),
            ("cosmos", "Cosmos3-Edge 참 길", PURPLE), ("cosmos_zero", "Cosmos 제자리", "#c4a8ee"), ("cosmos_fw", "Cosmos 한 장씩 규약", "#5b2aa6"),
            ("real320", "실제 영상 320px(천장)", "#d8dbe0")]
    fig, ax = plt.subplots(figsize=(10, 4.2), dpi=150)
    w = 0.12
    out = {}
    for j, (k, lab, col) in enumerate(rows):
        vals = [e["mean"].get(k, {}).get("seen_psnr") for _, e in eps]
        xs = [i + (j - 3) * w for i in range(len(eps))]
        ax.bar(xs, [v or 0 for v in vals], w * 0.92, color=col, label=lab)
        for x, v in zip(xs, vals):
            if v is not None and k in ("map", "cosmos", "copy"):
                ax.text(x, v + 0.4, f"{v:.1f}", ha="center", fontsize=7, color=INK)
        out[k] = vals
    ax.set_xticks(range(len(eps)), names, fontsize=8)
    ax.set_ylim(0, 44)
    ax.legend(frameon=False, fontsize=7.5, loc="upper left", ncol=4)
    style(ax, "본 책상 PSNR: 생성 모델(Cosmos3-Edge, 학습 없이)은 첫 장을 그대로 낸 것과 같고 지도보다 12~15dB 낮다", "PSNR (dB)")
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    out["episodes"] = names
    return out


def fig_fixers(bench: list, path: Path) -> dict:
    """못 본 곳 채우기·사진처럼 바꾸기(Sim-Transfer 흐림·윤곽, ArtiFixer)를 지도와: 왼쪽 = 셋 넘게 본 책상, 오른쪽 = 못 본 책상"""
    eps = episodes(bench)
    names = [n for n, _ in eps]
    rows = [("copy", "첫 장 그대로", GREY), ("map", "지도(스플랫)", BLUE), ("transfer_blur", "Sim-Transfer 흐림", "#c4a8ee"),
            ("transfer_edge", "Sim-Transfer 윤곽", "#5b2aa6"), ("artifixer", "ArtiFixer 1.3B", ORANGE)]
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), dpi=150, sharey=True)
    out = {}
    for ax, (key, title) in zip(axes, (("sup2_psnr", "셋 넘게 본 책상"), ("sup0_psnr", "둘러보기가 못 본 책상"))):
        w = 0.16
        for j, (k, lab, col) in enumerate(rows):
            vals = [e["mean"].get(k, {}).get(key) for _, e in eps]
            xs = [i + (j - 2) * w for i in range(len(eps))]
            ax.bar(xs, [v or 0 for v in vals], w * 0.92, color=col, label=lab)
            for x, v in zip(xs, vals):
                if v is not None and k != "copy":
                    ax.text(x, v + 0.3, f"{v:.1f}", ha="center", fontsize=6.5, color=INK)
            out.setdefault(k, {})[key] = vals
        ax.set_xticks(range(len(eps)), names, fontsize=7.5)
        style(ax, title, "PSNR (dB)")
    axes[0].set_ylim(0, 34)
    axes[0].legend(frameon=False, fontsize=7.5, loc="upper left", ncol=3)
    fig.suptitle("고치는 모델 둘(학습 없이)은 지도를 넘지 못한다: 본 곳에서도 손해, 못 본 곳은 벽·방을 지어냄", x=0.01, ha="left", fontsize=11, color=INK)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    out["episodes"] = names
    return out


def fig_neoverse(bench: list, path: Path) -> dict:
    """NeoVerse(4D 월드 모델, CVPR 2026): 첫 장 한 장 / 실제 영상 17장 / 17장 + 우리 자세 사전 정보를 지도·ArtiFixer와"""
    eps = episodes(bench)
    names = [n for n, _ in eps]
    rows = [("copy", "첫 장 그대로", GREY), ("map", "지도(스플랫)", BLUE), ("artifixer", "ArtiFixer 1.3B", ORANGE),
            ("neoverse", "NeoVerse 한 장", "#d9c7f5"), ("neoverse_ctx16", "NeoVerse 17장", "#9b72d9"),
            ("neoverse_ctx16_prior", "NeoVerse 17장 + 우리 자세", "#5b2aa6")]
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.3), dpi=150, sharey=True)
    out = {}
    for ax, (key, title) in zip(axes, (("sup2_psnr", "셋 넘게 본 책상"), ("sup0_psnr", "둘러보기가 못 본 책상"))):
        w = 0.135
        for j, (k, lab, col) in enumerate(rows):
            vals = [e["mean"].get(k, {}).get(key) for _, e in eps]
            xs = [i + (j - 2.5) * w for i in range(len(eps))]
            ax.bar(xs, [v or 0 for v in vals], w * 0.92, color=col, label=lab)
            for x, v in zip(xs, vals):
                if v is not None and k != "copy":
                    ax.text(x, v + 0.3, f"{v:.1f}", ha="center", fontsize=6, color=INK)
            out.setdefault(k, {})[key] = vals
        ax.set_xticks(range(len(eps)), names, fontsize=7.5)
        style(ax, title, "PSNR (dB)")
    axes[0].set_ylim(0, 34)
    axes[0].legend(frameon=False, fontsize=7.2, loc="upper left", ncol=3)
    fig.suptitle("NeoVerse: 여러 장을 넣으면 +1~10dB 나아지지만 지도보다 7~10dB 낮다. 한 장이면 팔·사무실을 지어낸다", x=0.01, ha="left", fontsize=11, color=INK)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    out["episodes"] = names
    return out


def fig_motion(motion: dict, path: Path) -> dict:
    rows = [x for x in motion.get("anchored16", []) if x["var"] in ("true", "zero")] + [
        dict(x, var="framewise") for x in motion.get("framewise", []) if x["var"] == "true"]
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.6), dpi=150, sharey=True)
    out = []
    for ax, ep in zip(axes, sorted({x["ep"] for x in rows})):
        real = next(x for x in rows if x["ep"] == ep)["real_dx"]
        ax.plot(range(1, len(real) + 1), real, color=INK, lw=2.2, marker="o", label="실제 영상")
        for x in rows:
            if x["ep"] != ep:
                continue
            col = {"true": PURPLE, "zero": "#c4a8ee", "framewise": "#5b2aa6"}[x["var"]]
            lab = {"true": "Cosmos 참 길", "zero": "Cosmos 제자리", "framewise": "Cosmos 한 장씩 규약"}[x["var"]]
            ax.plot(range(1, len(x["gen_dx"]) + 1), x["gen_dx"], color=col, lw=1.6, marker="s", ms=4, label=lab)
            out.append({"ep": ep, "var": x["var"], "cos": x["cos_mean"], "gen_mag": x["gen_mag"], "real_mag": x["real_mag"]})
        ax.axhline(0, color=GRID, lw=1)
        style(ax, f"{ep}: 걸음(8장)마다 화면 가로 이동", "가로 이동(px, 304px 화면)")
        ax.set_xlabel("걸음", color=MUTED)
    axes[0].legend(frameon=False, fontsize=7.5)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    return {"rows": out}


def main() -> None:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    korean_font()
    base = json.loads(Path(sys.argv[2]).read_text())
    cos = json.loads(Path(sys.argv[3]).read_text())
    sheet = {"support": fig_support(base, out / "01-support-psnr.png"), "models": fig_models(cos, out / "02-models.png")}
    if len(sys.argv) > 4 and Path(sys.argv[4]).exists():
        sheet["motion"] = fig_motion(json.loads(Path(sys.argv[4]).read_text()), out / "03-motion.png")
    if len(sys.argv) > 5 and Path(sys.argv[5]).exists():
        sheet["fixers"] = fig_fixers(json.loads(Path(sys.argv[5]).read_text()), out / "07-fixers.png")
    if len(sys.argv) > 6 and Path(sys.argv[6]).exists():
        sheet["neoverse"] = fig_neoverse(json.loads(Path(sys.argv[6]).read_text()), out / "12-neoverse.png")
    (out / "sheet.json").write_text(json.dumps(sheet, ensure_ascii=False, indent=1))
    print("끝:", out)


if __name__ == "__main__":
    main()
