"""개발 기록 그림과 표(ADR 0032: 둘러보기를 서지 않고 지나며 찍기). 맥에서:

  uv run --project sim --with scipy --with matplotlib python reality/exp/devfig_sweep.py reality/docs/img/v15

나오는 것:
  01-blur.jpg     실물 영상 한 장에 입힌 번짐: 노출 0 · 10 · 20 · 33ms(밑동 15°/s). reality/exp/sweep_blur.py가 만든 사본(data/sweep/blur/)
  02-offset.png   영상 ↔ 관절 각 시각 차이 풀기: dt마다의 에피폴라 오차(가상 팔, 관절 각을 60·120ms 늦게 읽었을 때)
  03-time.png     둘러보기 시간: 서서 찍기 ↔ 지나며 찍기(실물 59곳 139초에서 맞춘 어림) + 가상 팔 연동(실물 빠르기 흉내)
  data.json       표

재료: reality/exp/eval_sweep.py(data/sweep/eval.json), Spark의 번짐 다시 계산(data/sweep/blur.json), 가상 팔 시각표(data/retarget/sim-sweep.jsonl·sim-stop.jsonl)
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
sys.path.insert(0, str(ROOT / "tools" / "arm-bridge"))
import arm_scan as S  # noqa: E402
import eval_retarget as ER  # noqa: E402
from devfig import GRID, INK, MUTED, korean_font  # noqa: E402
from devfig_retarget import COLORS, STAGES, stages  # noqa: E402
from devfig_weld import pil_font  # noqa: E402

REAL_STOP_S = 138.7  # 실물 2026-12-10 scan-spider-1-20261210-175355-1(59곳, 서서 찍기)의 첫 시점 → 끝 시점


def blur_sheet(out: Path) -> dict:
    d = ROOT / "data/sweep/blur"
    caps, ims = [], []
    for n in ("e0", "e10", "e20", "e33", "r33e20"):
        p = d / f"{n}.jpg"
        if not p.exists():
            if n.startswith("r"):
                continue
            return {}
        info = json.loads((d / f"{n}.json").read_text()) if (d / f"{n}.json").exists() else {}
        im = Image.open(p).convert("RGB")
        w, h = im.size
        ims.append(im.crop((w // 2 - 200, h // 2 - 150, w // 2 + 200, h // 2 + 150)).resize((480, 360), Image.LANCZOS))
        px, e = info.get("blur_px_center_median", "?"), info.get("exposure_ms", 0)
        caps.append("서서 찍음(원본)" if n == "e0" else f"노출 {e:.0f}ms · 가운데 {px}px 번짐" if n.startswith("e")
                    else f"줄 단위 셔터 {info.get('rolling_ms', 0):.0f}ms + 노출 {e:.0f}ms")
    k = len(ims)
    sheet = Image.new("RGB", (490 * k - 10, 360 + 30), (255, 255, 255))
    ds = ImageDraw.Draw(sheet)
    for i, (im, cap) in enumerate(zip(ims, caps)):
        sheet.paste(im, (i * 490, 30))
        ds.text((i * 490 + 4, 5), cap, fill=INK, font=pil_font(16))
    sheet.save(out / "01-blur.jpg", quality=92)
    return {"crop": "가운데 400×300px을 1.2배", "panels": caps}


def offset_curves(out: Path) -> dict:
    """가상 팔로 dt마다의 에피폴라 오차를 다시 잰다(지나며 찍기 15°/s)"""
    import eval_sweep as ES
    import recon as RC
    import recon_map as RM

    korean_font()
    fig, ax = plt.subplots(figsize=(7.6, 3.6))
    res = {}
    for lag, col in ((60.0, COLORS[2]), (120.0, COLORS[5])):
        views, place, _ = ES.sim_scan("around", "sweep", 15.0, lag_ms=lag)
        wb = RM.ReconWorld(place, RM.SimMatcher(), mono=RM.SimDepth(), log=lambda *a: None, background=False)
        wb.time_fix = False
        for v in views[:-1]:   # 끝내지 않고 대응점만 모은다
            wb.add(v)
        dt, rep = RC.time_offset(wb.rig, wb.frames, wb.M, curve=True)
        xs, ys = zip(*rep["curve"])
        ax.plot(xs, ys, color=col, lw=2, label=f"관절 각을 {lag:.0f}ms 늦게 읽음: 풀린 값 {dt:+.0f}ms")
        ax.scatter([dt], [rep["px_after"]], color=col, s=40, zorder=3)
        res[f"lag{int(lag)}"] = {k: rep[k] for k in ("dt_ms", "px_before", "px_after", "pairs", "moving_views", "shift_deg")}
    ax.axvline(0, color=MUTED, lw=1, ls=":")
    ax.set_xlabel("시각 차이 dt(ms): 관절 각 = 읽은 값 + 빠르기 × dt")
    ax.set_ylabel("에피폴라 오차 중앙값(px)")
    ax.grid(color=GRID, lw=0.6)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.legend(frameon=False, fontsize=9, loc="upper center")
    fig.tight_layout()
    fig.savefig(out / "02-offset.png", dpi=150)
    plt.close(fig)
    return res


def time_chart(out: Path) -> dict:
    korean_font()
    q0 = [0.0, -42.5, 40.2, 92.0, 0.0]
    rows, data = [], {}
    for name, preset, motion, v in (("세 줄 57곳 · 서서 찍기(지금)", "around", "stop", None), ("세 줄 57곳 · 지나며 15°/s", "around", "sweep", 15.0),
                                    ("세 줄 57곳 · 지나며 26°/s", "around", "sweep", 26.4), ("두 줄 20곳 · 서서 찍기(refind)", "refind", "stop", None),
                                    ("두 줄 20곳 · 지나며 15°/s", "refind", "sweep", 15.0), ("두 줄 20곳 · 지나며 26°/s", "refind", "sweep", 26.4)):
        st = S.plan(q0, preset)
        t = S.estimate_s(st, motion, v or S.SWEEP_DEG_S)
        rows.append((name, t))
        data[name] = round(t, 1)
    fig, ax = plt.subplots(figsize=(8.4, 3.4))
    ys = list(range(len(rows)))[::-1]
    ax.barh(ys, [t for _, t in rows], color=[COLORS[1] if "서서" in n else COLORS[2] for n, _ in rows], height=0.62)
    for y, (n, t) in zip(ys, rows):
        ax.text(t - 1.5, y, f"{t:.0f}초", va="center", ha="right", fontsize=10, color="white")
    ax.axvline(REAL_STOP_S, color=COLORS[0], lw=1.2, ls="--")
    ax.text(REAL_STOP_S - 1.5, ys[1] + 0.05, f"실물에서 잰 값 {REAL_STOP_S:.0f}초", color=COLORS[0], fontsize=9, ha="right", va="center")
    ax.set_yticks(ys)
    ax.set_yticklabels([n for n, _ in rows], fontsize=10)
    ax.set_xlabel("둘러보기 시간(초, 어림: 서는 곳 1.55초 · 옮겨 가기 26°/s · 지나는 줄은 사다리꼴 빠르기)")
    ax.set_xlim(0, 160)
    ax.grid(axis="x", color=GRID, lw=0.6)
    ax.set_axisbelow(True)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    fig.tight_layout()
    fig.savefig(out / "03-time.png", dpi=150)
    plt.close(fig)
    return data


# 가상 팔이 작업물을 옮긴 때(sim/bridge.py 로그의 '대상을 옮겼다 t='). 사라짐 확정은 여기서부터 잰다:
# world/target.lost_ts는 이 실행 때 가장자리 칸의 옛 시각을 냈다(서서 찍은 실행에서 40초 전. 그 뒤 가운데 값으로 고쳤다)
MOVE_T = {"sweep": 1796903692.116, "stop": 1796903929.203}


def chains() -> dict:
    out = {}
    for name, f in (("sweep", "sim-sweep.jsonl"), ("stop", "sim-stop.jsonl")):
        p = ROOT / "data/retarget" / f
        if not p.exists():
            continue
        ev = [e for e in ER.summary(p)["events"] if e.get("total_to_proposal_s")]
        if not ev:
            continue
        rows = [json.loads(x) for x in p.read_text().splitlines() if x.strip()]
        lost = next(r for r in rows if r["topic"] == "world/target" and r.get("status") == "lost" and not r.get("retain"))
        st = stages(ev[-1])
        st["confirm"] = lost["t"] - MOVE_T[name]
        st = {k: round(v, 1) for k, v in st.items()}
        to_look = st["confirm"] + st["start"] + st["scan"] + st["map"] + st["look"]
        out[name] = {**st, "to_look_s": round(to_look, 1), "to_proposal_s": round(to_look + st["weld"], 1)}
    return out


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "reality/docs/img/v15")
    out.mkdir(parents=True, exist_ok=True)
    data: dict = {"stages": dict(STAGES)}
    data["blur_sheet"] = blur_sheet(out)
    data["time_offset"] = offset_curves(out)
    data["scan_time_estimate_s"] = time_chart(out)
    data["sim_chain_real_pace"] = chains()
    for k, f in (("sim_eval", "data/sweep/eval.json"), ("real_blur", "data/sweep/blur.json")):
        if (ROOT / f).exists():
            data[k] = json.loads((ROOT / f).read_text())
    (out / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=1))
    print("그림:", sorted(p.name for p in out.iterdir()))


if __name__ == "__main__":
    main()
