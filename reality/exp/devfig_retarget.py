"""개발 기록 그림과 표(ADR 0031: 대상이 사라지면 스스로 다시 둘러보고 다시 세팅). 맥에서:

  uv run --project sim --with matplotlib python reality/exp/devfig_retarget.py reality/docs/img/v14

나오는 것:
  01-frames.jpg   실물 세 장: 옮기기 전 바라보기 영상 · 사람이 핀을 옮긴 뒤(같은 자세) · 다시 둘러본 뒤의 바라보기 영상
  02-chain.png    사라짐 → 다시 제안까지 단계별 시간(실물 59곳 · 가상 팔 59곳 · 가상 팔 20곳)
  03-rescan.png   짧게 다시 둘러보기: 실물 59장에서 줄을 덜어 다시 계산했을 때 대상 자리·이음선이 얼마나 달라지나
  data.json       표

시간은 reality/exp/eval_retarget.py가 남긴 시각표(data/retarget/*.jsonl)와 실물 기록(서버·브리지·Spark 로그)에서 왔다.
대상 판단 표는 reality/exp/eval_target.py(data/retarget/target_eval.json), 줄 덜어 보기는 Spark에서 world.py --replay로 낸 값이다.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import eval_retarget as ER  # noqa: E402
from devfig import BLUE, GRID, INK, MUTED, ORANGE, korean_font  # noqa: E402
from devfig_weld import pil_font  # noqa: E402

STAGES = [("confirm", "사라짐 확정"), ("start", "팔 출발"), ("scan", "둘러보기"), ("map", "지도"), ("look", "바라보기"), ("weld", "이음선 경로·제안")]
COLORS = ["#b3261e", "#8a8f98", "#2563eb", "#0f9d8a", "#7c3aed", "#e8710a"]

# 실물 2026-12-10 18:53~18:57(사람이 핀을 옮김, 실시간 Depth Pro 2 B, 둘러보기 59곳). 서버·브리지·Spark 로그의 시각
REAL = {"confirm": 0.4, "start": 4.0, "scan": 140.0, "map": 20.0, "look": 7.0, "weld": 19.0}
# 짧게 다시 둘러보기: 실물 59장(scan-spider-1-20261210-175355-1)에서 줄을 덜어 다시 계산(Spark world.py --replay --cache)
RESCAN = [
    # 이름, 시점 수, 대상 자리 차(mm), 바라보기 관절 차(°), 이음선 두 끝 차(mm) 또는 None, 물체 수, 까닭
    ("세 줄 10°마다(지금, 59장)", 57, 0.0, 0.0, 0.0, 9, ""),
    ("세 줄 20°마다", 30, 1.0, 0.22, 1.2, 9, ""),
    ("가까운·가운데 줄 10°마다", 38, 1.6, 0.41, 1.3, 11, ""),
    ("가까운·가운데 줄 20°마다 (refind)", 20, 0.5, 0.08, 0.6, 8, ""),
    ("가까운·먼 줄 20°마다", 20, 8.2, 2.17, None, 7, "레이저 줄기 못 맞춤"),
    ("가운데·먼 줄 20°마다", 20, 21.5, 5.64, None, 10, "레이저 줄기 못 맞춤"),
    ("가까운 줄만 10°마다", 19, 10.2, 2.66, None, 5, "레이저 줄기 못 맞춤"),
    ("가까운 줄만 20°마다", 10, 13.0, 3.32, None, 2, "레이저 줄기 못 맞춤"),
]


def stages(ev: dict) -> dict:
    return {"confirm": ev["confirm_s"] + ev["publish_s"], "start": ev["server_s"] + ev["scan_start_s"], "scan": ev["scan_s"], "map": ev["map_s"],
            "look": ev["look_calc_s"] + ev["look_send_s"] + ev["look_move_s"], "weld": ev["weld_s"] + ev["propose_s"]}


def frames(out: Path) -> None:
    d = ROOT / "data/retarget/tl"
    caps = [("tl_present_look.jpg", "옮기기 전: 바라보기 자세에서 본 연결핀"), ("tl_moved_a.jpg", "사람이 핀을 옮긴 뒤(팔은 그대로)"),
            ("tl_new_look.jpg", "스스로 다시 둘러본 뒤: 옮긴 핀을 다시 가운데에")]
    ims = [Image.open(d / f).convert("RGB").resize((480, 300)) for f, _ in caps]
    sheet = Image.new("RGB", (480 * 3 + 20, 300 + 30), (255, 255, 255))
    ds = ImageDraw.Draw(sheet)
    for i, (im, (_, cap)) in enumerate(zip(ims, caps)):
        sheet.paste(im, (i * 490, 30))
        ds.text((i * 490 + 4, 5), cap, fill=INK, font=pil_font(16))
    sheet.save(out / "01-frames.jpg", quality=90)


def chain(rows: list[tuple[str, dict]], out: Path) -> None:
    korean_font()
    fig, ax = plt.subplots(figsize=(9.6, 0.75 * len(rows) + 1.5))
    for y, (name, st) in enumerate(rows):
        x = 0.0
        for (k, _), col in zip(STAGES, COLORS):
            ax.barh(y, st[k], left=x, color=col, height=0.55, edgecolor="white", linewidth=1.5)
            if st[k] >= 6:
                ax.text(x + st[k] / 2, y, f"{st[k]:.0f}", ha="center", va="center", color="white", fontsize=9)
            x += st[k]
        ax.text(x + 2, y, f"{x:.0f}초", va="center", color=INK, fontsize=10)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([n for n, _ in rows], fontsize=10)
    ax.invert_yaxis()
    ax.set_xlabel("대상이 사라진 때부터(초)")
    ax.set_xlim(0, max(sum(st.values()) for _, st in rows) * 1.12)
    ax.grid(axis="x", color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.legend([plt.Rectangle((0, 0), 1, 1, color=c) for c in COLORS], [n for _, n in STAGES], ncol=6, frameon=False, fontsize=9,
              loc="upper center", bbox_to_anchor=(0.5, -0.32 / (0.75 * len(rows) + 1.5) * 4))
    fig.tight_layout()
    fig.savefig(out / "02-chain.png", dpi=150)
    plt.close(fig)


def rescan(out: Path) -> None:
    korean_font()
    fig, ax = plt.subplots(figsize=(9.6, 4.2))
    names = [r[0] for r in RESCAN]
    ys = range(len(RESCAN))
    ax.barh([y - 0.18 for y in ys], [r[2] for r in RESCAN], height=0.34, color=BLUE_HEX, label="대상 자리 차(mm)")
    ax.barh([y + 0.18 for y in ys], [r[4] if r[4] is not None else 0 for r in RESCAN], height=0.34, color=ORANGE_HEX, label="이음선 두 끝 차(mm)")
    for y, r in zip(ys, RESCAN):
        ax.text(max(r[2], r[4] or 0) + 0.4, y, f"{r[1]}장" + (f" · {r[6]}" if r[6] else ""), va="center", fontsize=9, color=INK_HEX if not r[6] else "#b3261e")
    ax.set_yticks(list(ys))
    ax.set_yticklabels(names, fontsize=9)
    ax.invert_yaxis()
    ax.set_xlabel("세 줄 59장으로 만든 지도와의 차(mm)")
    ax.grid(axis="x", color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.legend(frameon=False, fontsize=9, loc="upper right")
    fig.tight_layout()
    fig.savefig(out / "03-rescan.png", dpi=150)
    plt.close(fig)


def _hex(c) -> str:
    return c if isinstance(c, str) else "#%02x%02x%02x" % tuple(int(v) for v in c[:3])


BLUE_HEX, ORANGE_HEX, INK_HEX = _hex(BLUE), _hex(ORANGE), _hex(INK)


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "reality/docs/img/v14")
    out.mkdir(parents=True, exist_ok=True)
    rows = [("실물 · 59곳(잰 값)", REAL)]
    data = {"real_around": REAL, "rescan_subsets": [dict(zip(("name", "views", "target_mm", "look_deg", "seam_mm", "objects", "note"), r)) for r in RESCAN]}
    for name, f in (("가상 팔 · 59곳", "sim-2.jsonl"), ("가상 팔 · 20곳(refind)", "sim-3.jsonl")):
        p = ROOT / "data/retarget" / f
        if not p.exists():
            continue
        ev = ER.summary(p)["events"]
        if ev:
            st = stages(ev[-1])
            rows.append((name, st))
            data[f] = {**st, "total_to_look_s": ev[-1]["total_to_look_s"], "total_to_proposal_s": ev[-1]["total_to_proposal_s"]}
    te = ROOT / "data/retarget/target_eval.json"
    if te.exists():
        data["target_eval"] = json.loads(te.read_text())
    frames(out)
    chain(rows, out)
    rescan(out)
    (out / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=1))
    print("그림:", sorted(p.name for p in out.iterdir()))


if __name__ == "__main__":
    main()
