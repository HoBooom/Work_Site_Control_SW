"""실시간 깊이 모델 견주기(MapAnything · Depth Pro 2)의 개발 기록 그림. 맥에서(Spark의 결과를 받아 둔 뒤):

  uv run --project sim --with matplotlib --with scipy python reality/exp/devfig_dp2.py reality/docs/img/v12

입력: eval_rewatch.py가 모델마다 낸 data/rewatch_eval{,_dp2s,_dp2s_raw,_dp2b}/<scan>/result.json(+ 한 둘러보기의 depth.npz),
      depth_jitter.py가 낸 data/rewatch_eval_dp2s/jitter.json · jitter_clean.json. 나오는 것:
  01-depth.jpg     같은 영상 넷: 원본 | MapAnything | Depth Pro 2 S | Depth Pro 2 B (가까움 밝게, 장마다 중앙값으로 나눔)
  02-numbers.png   둘러보기 셋 × 모델 넷: 맞춘 뒤 높이 오차, 판단한 장, 거짓 경보, 그리고 장당 시간·멈춘 카메라의 흔들림
  03-live.png      실시간 서비스를 바꿔 잰 것(팔은 핀을 바라보는 자세로 멈춤): 지금 화각의 높이 칸과 거짓 '새로 생김', 숫자 넷
  04-map.jpg       지도 채우기 모델을 바꿔 다시 만든 지도(위에서 본 높이)와 숫자(eval_fill.py)
  05-live-newmap.png · 06-map-newscan.jpg   오늘 새로 둘러본 지도(실물)에서 같은 비교
  table.json       그림에 쓴 숫자"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib
import numpy as np
from PIL import Image

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from devfig import GRID, INK, MUTED, korean_font  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
MODELS = (("mapanything", "data/rewatch_eval", "MapAnything(지금)", "#8a8d91"),
          ("depthpro2-s-raw", "data/rewatch_eval_dp2s_raw", "Depth Pro 2 S · 뒤집힌 채", "#9db7f0"),
          ("depthpro2-s", "data/rewatch_eval_dp2s", "Depth Pro 2 S", "#3e6ae1"),
          ("depthpro2-b", "data/rewatch_eval_dp2b", "Depth Pro 2 B", "#1b3a8a"))
SCAN = "scan-spider-1-20261209-184019-1"
SEQS = (6, 16, 26, 46)


def table() -> dict:
    out = {}
    for key, d, _name, _c in MODELS:
        rows = []
        for p in sorted((ROOT / d).glob("scan-*/result.json")):
            r = json.loads(p.read_text())
            per = r["runs"]["same"]["per"]
            err = [x["align_err_mm"] for x in per if x["align_err_mm"] is not None]
            sc = [x["align_scale"] for x in per if x["align_scale"] is not None]
            inj = [v["score"] for k, v in r["runs"].items() if k.startswith("inject")]
            rem = [v["score"] for k, v in r["runs"].items() if k.startswith("remove")]
            rows.append({"scan": p.parent.name[-17:], "frames": len(per),
                         "ok_pct": round(100 * np.mean([x["status"] == "ok" for x in per]), 1),
                         "judged_pct": round(100 * np.mean([bool(x["judged"]) for x in per]), 1),
                         "err_med_mm": round(float(np.median(err)), 1), "err_p75_mm": round(float(np.percentile(err, 75)), 1),
                         "scale_med": round(float(np.median(sc)), 1),
                         "inject_hit": int(sum(s["hit_end"] for s in inj)), "inject_n": len(inj),
                         "inject_loc_mm": [s["loc_err_mm"] for s in inj],
                         "remove_hit": int(sum(s["hit_end"] for s in rem)), "remove_n": len(rem),
                         "false_alarm_mm2": r["runs"]["same"]["score"]["fp_area_end_mm2"]})
        s = ROOT / d / "summary.json"
        cross = [v["fp_area_end_mm2"] for k, v in json.loads(s.read_text()).items() if k.startswith("cross")] if s.exists() else []
        out[key] = {"scans": rows, "cross_false_alarm_mm2": cross}
    j = {}
    for f in ("jitter.json", "jitter_clean.json"):
        p = ROOT / "data/rewatch_eval_dp2s" / f
        if p.exists():
            j.update(json.loads(p.read_text()))
    out["jitter"] = j
    return out


def fig_depth(out: Path) -> None:
    fig, axs = plt.subplots(len(SEQS), 4, figsize=(15, 2.45 * len(SEQS)))
    Z = {k: np.load(ROOT / d / SCAN / "depth.npz") for k, d, _n, _c in MODELS if k != "depthpro2-s-raw"}
    R = {k: {x["seq"]: x for x in json.loads((ROOT / d / SCAN / "result.json").read_text())["runs"]["same"]["per"]}
         for k, d, _n, _c in MODELS}
    for i, seq in enumerate(SEQS):
        rgb = np.array(Image.open(ROOT / "data/scans" / SCAN / f"{seq:03d}.jpg").convert("RGB"))
        axs[i, 0].imshow(rgb)
        axs[i, 0].set_title(f"영상 {seq:03d} ({R['mapanything'][seq]['ring']})", fontsize=10, color=INK, loc="left")
        for j, (k, _d, name, _c) in enumerate([m for m in MODELS if m[0] != "depthpro2-s-raw"], start=1):
            d = Z[k][f"s{seq}"].astype(np.float32)
            ok = d > 0
            v = np.where(ok, np.median(d[ok]) / np.maximum(d, 1e-6), np.nan)  # 가까울수록 큰 값
            axs[i, j].imshow(v, cmap="magma", vmin=0.4, vmax=2.2)
            x = R[k][seq]
            e = "맞추지 못함" if x["status"] != "ok" else f"높이 오차 {x['align_err_mm']:.1f}mm · {'판단함' if x['judged'] else '판단 쉼'}"
            axs[i, j].set_title(f"{name} · {e}", fontsize=10, color=INK, loc="left")
    for a in axs.ravel():
        a.set_xticks([]), a.set_yticks([])
    fig.tight_layout()
    fig.savefig(out / "01-depth.jpg", dpi=110, pil_kwargs={"quality": 86})
    plt.close(fig)


def fig_numbers(t: dict, out: Path) -> None:
    fig, axs = plt.subplots(1, 5, figsize=(17, 3.9))
    names = [m[2] for m in MODELS]
    cols = [m[3] for m in MODELS]
    w = 0.2
    panels = (("err_med_mm", "맞춘 뒤 높이 오차 중앙값 (mm) · 낮을수록 좋다", "{:.1f}"), ("judged_pct", "바뀜을 판단한 장 (%) · 높을수록 좋다", "{:.0f}"),
              ("false_alarm_mm2", "지도 그대로일 때 거짓 경보 (cm$^2$) · 낮을수록 좋다", "{:.0f}"))
    for ax, (key, title, fmt) in zip(axs[:3], panels, strict=False):
        for m, (k, _d, _n, c) in enumerate(MODELS):
            v = [r[key] / (100.0 if key == "false_alarm_mm2" else 1.0) for r in t[k]["scans"]]
            b = ax.bar(np.arange(len(v)) + (m - 1.5) * w, v, w * 0.92, color=c)
            for rect, val in zip(b, v, strict=False):
                ax.text(rect.get_x() + rect.get_width() / 2, rect.get_height(), fmt.format(val), ha="center", va="bottom", fontsize=7, color=MUTED)
        ax.set_xticks(range(3), ["둘러보기 1", "둘러보기 2", "둘러보기 3"], fontsize=9)
        ax.set_title(title, fontsize=10, color=INK, loc="left")
    j = t["jitter"]
    keys = ("mapanything", "depthpro2-s", "depthpro2-b")
    lab = ["MapAnything", "DP2 S", "DP2 B"]
    cj = [cols[0], cols[2], cols[3]]
    b = axs[3].bar(range(3), [j[k]["ms"] for k in keys], 0.6, color=cj)
    for rect, k in zip(b, keys, strict=False):
        axs[3].text(rect.get_x() + rect.get_width() / 2, rect.get_height(), f"{j[k]['ms']:.0f}", ha="center", va="bottom", fontsize=9, color=INK)
    axs[3].set_xticks(range(3), lab, fontsize=9)
    axs[3].set_title("깊이 한 장 시간 (ms, Spark) · 낮을수록 좋다", fontsize=10, color=INK, loc="left")
    x = np.arange(3)
    b1 = axs[4].bar(x - 0.2, [j[k]["scale_cv_pct"] for k in keys], 0.38, color=cj)
    b2 = axs[4].bar(x + 0.2, [j[k]["pixel_cv_pct"] for k in keys], 0.38, color=cj, alpha=0.45)
    for bb, kk in ((b1, "scale_cv_pct"), (b2, "pixel_cv_pct")):
        for rect, k in zip(bb, keys, strict=False):
            axs[4].text(rect.get_x() + rect.get_width() / 2, rect.get_height(), f"{j[k][kk]:.1f}", ha="center", va="bottom", fontsize=8, color=MUTED)
    axs[4].set_xticks(range(3), lab, fontsize=9)
    axs[4].set_title("멈춘 카메라 57장의 흔들림 (%)\n진한 막대 통째 배율 · 옅은 막대 픽셀마다", fontsize=10, color=INK, loc="left")
    for ax in axs:
        ax.spines[["top", "right"]].set_visible(False)
        ax.spines[["left", "bottom"]].set_color(GRID)
        ax.tick_params(colors=MUTED, labelsize=8)
        ax.yaxis.grid(True, color=GRID, lw=0.5)
        ax.set_axisbelow(True)
    fig.legend([plt.Rectangle((0, 0), 1, 1, color=c) for c in cols], names, loc="lower center", ncol=4, frameon=False, fontsize=9)
    fig.tight_layout(rect=(0, 0.07, 1, 1))
    fig.savefig(out / "02-numbers.png", dpi=120)
    plt.close(fig)


def _b64(sx: str) -> np.ndarray:
    import base64
    import io
    return np.array(Image.open(io.BytesIO(base64.b64decode(sx))))


LIVE = (("ma", "MapAnything(지금)", "#8a8d91"), ("dp2b", "Depth Pro 2 B · 초당 3장 상한", "#3e6ae1"), ("dp2b_r10", "Depth Pro 2 B · 상한 풂", "#1b3a8a"))


def fig_live(out: Path, LIVE=LIVE, name: str = "03-live.png", shown=(0, 2)) -> dict:
    d = ROOT / "data/dp2_live"
    T = {k: json.loads((d / f"live_{k}.json").read_text()) for k, _n, _c in LIVE}
    fig = plt.figure(figsize=(15, 9))
    gs = fig.add_gridspec(2, 12, height_ratios=[1.15, 1])
    ax = fig.add_subplot(gs[0, 0:4])
    ax.imshow(np.array(Image.open(d / f"live_{LIVE[0][0]}.jpg").convert("RGB"))[::-1, ::-1])
    ax.set_title("실제 영상(바로 세움) · 팔은 핀을 바라보고 멈춤", fontsize=10, color=INK, loc="left")
    ax.set_anchor("C")
    ax.set_xticks([]), ax.set_yticks([])
    for j, (k, mname, _c) in enumerate([LIVE[i] for i in shown], start=1):
        b = json.loads((d / f"live_{k}_last.json").read_text())
        v = b["view"]
        hp = _b64(v["height_png"]).astype(float)
        hh = np.where(hp > 0, (hp - 1) * v["h_step_mm"], np.nan)
        ax = fig.add_subplot(gs[0, 4 * j:4 * j + 4])
        o = v["origin_mm"]
        ext = (o[0], o[0] + v["u_mm"][0] * v["width"], o[1] + v["v_mm"][1] * v["height"], o[1])
        im = ax.imshow(hh, cmap="viridis", vmin=0, vmax=60, extent=ext)
        for c in b["changes"]:
            pg = np.array(c["polygon_mm"])
            ax.plot(np.r_[pg[:, 0], pg[0, 0]], np.r_[pg[:, 1], pg[0, 1]], color="#f59e0b" if c["kind"] == "added" else "#e5484d", lw=1.6)
        ax.set_title(f"{mname.split(' · ')[0]}\n지금 화각의 높이(mm) · 주황 테두리 = 거짓 '새로 생김'", fontsize=10, color=INK, loc="left")
        ax.set_xticks([]), ax.set_yticks([])
        fig.colorbar(im, ax=ax, fraction=0.04, pad=0.02)
    panels = (("map_fps", None, "초당 장면 수(카메라는 3.9장)", "{:.1f}"), ("latency_ms_med", None, "지연 중앙값 (ms)", "{:.0f}"),
              ("rewatch", "align_err_mm_med", "지도에 맞춘 뒤 높이 오차 (mm)", "{:.1f}"), ("rewatch", "added_area_mm2_med", "거짓 '새로 생김' (cm$^2$)", "{:.0f}"))
    for j, (k1, k2, title, fmt) in enumerate(panels):
        ax = fig.add_subplot(gs[1, 3 * j:3 * j + 3])
        v = [T[k][k1] if k2 is None else T[k][k1][k2] for k, _n, _c in LIVE]
        if k2 == "added_area_mm2_med":
            v = [x / 100 for x in v]
        b = ax.bar(range(len(v)), v, 0.62, color=[c for _k, _n, c in LIVE])
        for rect, val in zip(b, v, strict=False):
            ax.text(rect.get_x() + rect.get_width() / 2, rect.get_height(), fmt.format(val), ha="center", va="bottom", fontsize=9, color=INK)
        ax.set_xticks([])
        ax.set_title(title, fontsize=9.5, color=INK, loc="left")
        ax.spines[["top", "right"]].set_visible(False)
        ax.spines[["left", "bottom"]].set_color(GRID)
        ax.tick_params(colors=MUTED, labelsize=8)
        ax.yaxis.grid(True, color=GRID, lw=0.5)
        ax.set_axisbelow(True)
    fig.legend([plt.Rectangle((0, 0), 1, 1, color=c) for _k, _n, c in LIVE], [n for _k, n, _c in LIVE], loc="lower right", ncol=3, frameon=False, fontsize=9)
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    fig.savefig(out / name, dpi=115)
    plt.close(fig)
    return {k: {kk: vv for kk, vv in T[k].items() if kk in ("map_fps", "camera_fps", "latency_ms_med", "latency_ms_p90", "rewatch", "arm")} for k, _n, _c in LIVE}


FILL = (("moge", "MoGe-2(지금)", "#8a8d91"), ("dp2b-n", "Depth Pro 2 B 깊이 + MoGe-2 법선", "#3e6ae1"), ("dp2b", "Depth Pro 2 B만(법선은 깊이에서)", "#1b3a8a"))


def fig_map(out: Path, fname: str = "04-map.jpg", only: tuple | None = None, skip: tuple = ("scan-spider-1-20261210-165420-2",)) -> dict:
    d = ROOT / "data/fill_eval"
    sids = sorted(p.stem for p in (d / "moge").glob("*.json") if (only is None and p.stem not in skip) or (only and p.stem in only))
    R = {k: {s_: json.loads((d / k / f"{s_}.json").read_text()) for s_ in sids} for k, _n, _c in FILL}
    sid = sids[-1]
    fig = plt.figure(figsize=(15, 9.5))
    gs = fig.add_gridspec(2, 3, height_ratios=[1.2, 1])
    for j, (k, name, _c) in enumerate(FILL):
        P = np.load(d / k / f"{sid}.npz")["P"]
        ax = fig.add_subplot(gs[0, j])
        m = np.abs(P[:, 2]) < 60
        sc = ax.scatter(-P[m, 1], P[m, 0], c=np.clip(P[m, 2], -12, 12), s=0.25, cmap="RdBu_r", vmin=-12, vmax=12, linewidths=0)
        for r0, r1 in ((250, 350), (350, 520)):
            t = np.radians(np.linspace(-20, 15, 30))
            for r in (r0, r1):
                ax.plot(-r * np.sin(t), r * np.cos(t), color=INK, lw=0.6)
        ax.set_aspect("equal")
        ax.set_xlim(-430, 430), ax.set_ylim(-60, 560)
        ax.set_xticks([]), ax.set_yticks([])
        mp = R[k][sid]["map"]
        ax.set_title(f"{name}\n맨 책상 ±3mm 안: 가까운 띠 {mp['bare_250_350']['in3_pct']:.0f}% · 먼 띠 {mp['bare_350_520']['in3_pct']:.0f}%", fontsize=9.5, color=INK, loc="left")
        fig.colorbar(sc, ax=ax, fraction=0.035, pad=0.02, label="높이 (mm)" if j == 2 else None)
    panels = ((lambda r: r["held"]["all"]["abs_mm"], "가린 삼각측량 점의 앞뒤 오차 (mm)\n낮을수록 좋다", "{:.1f}"),
              (lambda r: r["map"]["bare_250_350"]["in3_pct"], "맨 책상 250~350mm, ±3mm 안 (%)\n높을수록 좋다", "{:.0f}"),
              (lambda r: r["map"]["bare_350_520"]["in3_pct"], "맨 책상 350~520mm, ±3mm 안 (%)\n높을수록 좋다", "{:.0f}"))
    for j, (fn, title, fmt) in enumerate(panels):
        ax = fig.add_subplot(gs[1, j])
        for m_, (k, _n, c) in enumerate(FILL):
            v = [fn(R[k][s_]) for s_ in sids]
            b = ax.bar(np.arange(len(v)) + (m_ - 1) * 0.27, v, 0.25, color=c)
            for rect, val in zip(b, v, strict=False):
                ax.text(rect.get_x() + rect.get_width() / 2, rect.get_height(), fmt.format(val), ha="center", va="bottom", fontsize=8, color=MUTED)
        ax.set_xticks(range(len(sids)), [f"둘러보기 {i + 1}" if only is None else "오늘 둘러보기" for i in range(len(sids))], fontsize=9)
        ax.set_title(title, fontsize=9.5, color=INK, loc="left")
        ax.spines[["top", "right"]].set_visible(False)
        ax.spines[["left", "bottom"]].set_color(GRID)
        ax.tick_params(colors=MUTED, labelsize=8)
        ax.yaxis.grid(True, color=GRID, lw=0.5)
        ax.set_axisbelow(True)
    fig.legend([plt.Rectangle((0, 0), 1, 1, color=c) for _k, _n, c in FILL], [n for _k, n, _c in FILL], loc="lower right", ncol=3, frameon=False, fontsize=9)
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    fig.savefig(out / fname, dpi=120, pil_kwargs={"quality": 88})
    plt.close(fig)
    return {k: {s_: {kk: vv for kk, vv in R[k][s_].items() if kk != "held"} | {"held": {kk: vv for kk, vv in R[k][s_]["held"].items() if kk != "rows"}} for s_ in sids} for k, _n, _c in FILL}


def main() -> None:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    korean_font()
    t = table()
    fig_depth(out)
    fig_numbers(t, out)
    if (ROOT / "data/dp2_live/live_dp2b_r10.json").exists():
        t["live"] = fig_live(out)
    if (ROOT / "data/dp2_live/live_ma_new.json").exists():
        t["live_new_map"] = fig_live(out, (("ma_new", "MapAnything", "#8a8d91"), ("dp2b_new2", "Depth Pro 2 B", "#1b3a8a")), "05-live-newmap.png", (0, 1))
        t["scan_run"] = json.loads((ROOT / "data/dp2_live/scan_sum.json").read_text())
    if (ROOT / "data/fill_eval/moge").exists():
        t["fill"] = fig_map(out)
        if (ROOT / "data/fill_eval/moge/scan-spider-1-20261210-165420-2.json").exists():
            t["fill_new_scan"] = fig_map(out, "06-map-newscan.jpg", only=("scan-spider-1-20261210-165420-2",))
        t["fill_ms_per_view"] = {"moge2": 225, "depthpro2-b": 51}
    (out / "table.json").write_text(json.dumps(t, ensure_ascii=False, indent=1, default=float))
    for k, _d, name, _c in MODELS:
        print(name, json.dumps(t[k], ensure_ascii=False))
    print("jitter", json.dumps(t["jitter"], ensure_ascii=False))


if __name__ == "__main__":
    main()
