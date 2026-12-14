"""개발 기록 그림과 표(ADR 0022: 시점 자세 다듬기, 레이저 줄기, 삼각측량 점으로 만든 모양).
저장해 둔 둘러보기들을 캐시로 '앞(ADR 0021 그대로)'과 '뒤'로 다시 돌려 견준다. Spark에서:

  ~/env_depth/bin/python reality/exp/devfig_pose.py reality/docs/img/v4 data/scans/<scan_id> [<scan_id> …]

첫 둘러보기가 그림의 주인공이다. 나오는 것:
  01-pairs.png    쌍마다 삼각측량한 작업대 높이(밑동 거리별): 관절 자세 ↔ 다듬은 자세, 맞추기에 쓰지 않은 쌍 표시
  02-top.jpg      위에서 본 지도 높이: 앞 ↔ 뒤
  03-pin.png      대상(핀)의 단면: 앞(채운 점) ↔ 뒤(삼각측량 점) ↔ 실제 원기둥, 둘러보기마다
  04-laser.png    레이저 점이 맺힌 자리 ↔ 작업대까지의 깊이(줄기 보정), 시점마다 레이저 깊이 − 자세 깊이
  05-views.jpg    처리된 영상: 시점 셋의 높이 띠(작업대·솟은 곳·작업대 아래)
  06-delta.png    시점마다 고친 양(밑동 각을 따라)
  data.json       표"""
import argparse
import json
import math
import sys
from pathlib import Path

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import recon as RC  # noqa: E402
import recon_map as RM  # noqa: E402
import world as WD  # noqa: E402
from devfig import BLUE, GRID, INK, MUTED, ORANGE, korean_font  # noqa: E402

R_PIN = 21.35  # 연결핀 몸통 반지름(mm). 지름 42.7mm
BANDS = ((100, 250), (250, 350), (350, 450), (450, 560))
GREEN, RED = "#2e8b57", "#c0392b"


def build(scan: Path, before: bool):
    a = argparse.Namespace(depth="recon", cache=True, prompts=None, save_dir=str(scan.parent), voxel_mm=4.0, radius_mm=520.0, roma="base")
    WD.log = lambda *x: None
    wb = WD.make_builder(a, WD.BasePlace.load("ship-block", "spider-1"))
    wb.keep_diag, wb.log = True, (lambda *x: None)
    keep = RM.TRI_SHAPE_MIN
    if before:  # ADR 0021 그대로: 관절 자세, 물체 픽셀을 가리지 않는 휨, 채운 점으로 만든 모양
        wb.refine_views = False
        wb._not_table = lambda: {}
        RM.TRI_SHAPE_MIN = 10 ** 9
    try:
        for v in WD.load_scan(scan):
            wb.add(v)
    finally:
        RM.TRI_SHAPE_MIN = keep
    return wb


def pin_axes(g: dict):
    h = g["h"]
    ys, xs = np.nonzero(h > 15)
    C = np.stack([g["x0"] + (xs + 0.5) * g["cell"], g["y0"] + (ys + 0.5) * g["cell"]], 1)
    c0 = C.mean(0)
    _, v = np.linalg.eigh(np.cov((C - c0).T))
    return c0, v[:, 1], v[:, 0]


def pin_profile(g: dict, half: float = 60.0) -> dict:
    """대상 격자 → 긴 축에 수직인 단면(4mm 칸마다 높이 중앙값), 실제 원기둥과의 차(가로로 옮겨 맞춘 뒤)"""
    c0, ax_l, ax_s = pin_axes(g)
    h = g["h"]
    ya, xa = np.nonzero(h > 0)
    Ca = np.stack([g["x0"] + (xa + 0.5) * g["cell"], g["y0"] + (ya + 0.5) * g["cell"]], 1) - c0
    l, s_, hh = Ca @ ax_l, Ca @ ax_s, h[ya, xa]
    xs = np.arange(-26, 27, 4)
    best = None
    for sh in np.arange(-6, 6.1, 0.5):
        prof = np.array([np.median(hh[(s_ - sh >= x - 2) & (s_ - sh < x + 2) & (np.abs(l) < half)]) if ((s_ - sh >= x - 2) & (s_ - sh < x + 2) & (np.abs(l) < half)).sum() >= 3 else np.nan for x in xs])
        real = np.array([R_PIN + math.sqrt(R_PIN ** 2 - x * x) if abs(x) <= R_PIN else np.nan for x in xs])
        use = np.isfinite(prof) & (np.abs(xs) <= 18)
        if use.sum() < 5:
            continue
        r = float(np.sqrt(np.mean((prof[use] - real[use]) ** 2)))
        if best is None or r < best[0]:
            best = (r, float(sh), prof)
    m = np.abs(l) < half
    return {"rms": round(best[0], 2), "shift": best[1], "x": xs.tolist(), "prof": [None if not np.isfinite(v) else round(float(v), 1) for v in best[2]],
            "ridge": round(float(np.median(hh[m & (np.abs(s_ - best[1]) < 4)])), 1), "top95": round(float(np.percentile(hh, 95)), 1),
            "width": round(float(np.ptp(s_[m])) + g["cell"], 0), "length": round(float(np.ptp(l)) + g["cell"], 0)}


def map_stats(P: np.ndarray) -> dict:
    r, h = np.hypot(P[:, 0], P[:, 1]), P[:, 2]
    ang = np.degrees(np.arctan2(P[:, 1], P[:, 0]))
    out = {}
    for name, m in (("bare_350_520", (ang > -20) & (ang < 15) & (r >= 350) & (r < 520)), ("bare_250_350", (ang > -20) & (ang < 15) & (r >= 250) & (r < 350))):
        m = m & (np.abs(h) < 25)
        out[name] = {"n": int(m.sum()), "in3_pct": round(float((np.abs(h[m]) < 3).mean() * 100), 0), "mean_abs_mm": round(float(np.abs(h[m]).mean()), 1),
                     "p90_mm": round(float(np.percentile(h[m], 90)), 1)}
    return out


def pair_rows(rig, frames, M, T, A):
    """쌍마다 삼각측량 점(작업대 좌표, 휨은 빼지 않는다)"""
    rows = []
    for (i, j), (xa, xb, c) in M.items():
        s = RC.sampson_px(rig, rig.p, T[i], T[j], xa, xb)
        keep = (c >= 0.5) & (np.abs(s) < 2.0)
        if keep.sum() < 20:
            continue
        p3, ok, _, _ = RC.triangulate(rig, T[i], T[j], xa[keep], xb[keep])
        if ok.sum() >= 10:
            rows.append(((i, j), RM.apply(A, p3[ok])))
    return rows


def band_table(rows, hold) -> tuple[list, list]:
    out, pts = [], []
    for a, b in BANDS:
        med, isH, in3, nn, dist = [], [], [], [], []
        for k, P in rows:
            r = np.hypot(P[:, 0], P[:, 1])
            m = (r >= a) & (r < b) & (np.abs(P[:, 2]) < 12)
            if m.sum() < 200:
                continue
            h = P[m, 2]
            med.append(float(np.median(h)))
            isH.append(k in hold)
            in3.append(int((np.abs(h) < 3).sum()))
            nn.append(int(m.sum()))
            dist.append(float(np.median(r[m])))
        med, isH, in3, nn = np.array(med), np.array(isH), np.array(in3), np.array(nn)
        out.append({"band": f"{a}~{b}", "pairs": int(len(med)), "held": int(isH.sum()),
                    "abs_med_used": round(float(np.abs(med[~isH]).mean()), 1), "abs_med_held": round(float(np.abs(med[isH]).mean()), 1),
                    "in3_used": round(float(in3[~isH].sum() / nn[~isH].sum() * 100), 0), "in3_held": round(float(in3[isH].sum() / max(nn[isH].sum(), 1) * 100), 0),
                    "p10_p90": [round(float(v), 1) for v in np.percentile(med, [10, 90])]})
        pts += [(d, m, bool(hh)) for d, m, hh in zip(dist, med, isH)]
    return out, pts


def fig_pairs(out: Path, pts0, pts1) -> None:
    fig, ax = plt.subplots(1, 2, figsize=(11, 3.9), sharey=True)
    for a, pts, title in ((ax[0], pts0, "관절 자세 그대로(앞)"), (ax[1], pts1, "시점 자세를 다듬은 뒤")):
        d, m, hh = np.array([p[0] for p in pts]), np.array([p[1] for p in pts]), np.array([p[2] for p in pts])
        a.axhspan(-3, 3, color=GRID, alpha=0.35, lw=0)
        a.scatter(d[~hh], m[~hh], s=9, color=BLUE, alpha=0.6, linewidths=0, label="맞추기에 쓴 쌍")
        a.scatter(d[hh], m[hh], s=16, facecolors="none", edgecolors=ORANGE, linewidths=1.0, label="쓰지 않은 쌍(검증)")
        a.axhline(0, color=MUTED, lw=0.6)
        a.set_title(title, fontsize=11, color=INK, loc="left")
        a.set_xlabel("밑동에서의 거리 (mm)")
        a.set_ylim(-12, 12)
        a.grid(axis="y", color=GRID, lw=0.5)
        for sp in ("top", "right"):
            a.spines[sp].set_visible(False)
    ax[0].set_ylabel("그 쌍이 본 작업대 높이의 중앙값 (mm)")
    ax[1].legend(frameon=False, fontsize=9, loc="upper left")
    fig.suptitle("쌍마다 삼각측량한 작업대가 얼마나 떠 있나 (회색 띠 = ±3mm)", fontsize=12, color=INK, x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(out, dpi=110)
    plt.close(fig)


def fig_top(out: Path, P0, P1) -> None:
    fig, ax = plt.subplots(1, 2, figsize=(12, 4.6))
    for a, P, title in ((ax[0], P0, "앞: 관절 자세 + 휨 보정"), (ax[1], P1, "뒤: 다듬은 자세")):
        sc = a.scatter(P[:, 1], P[:, 0], c=np.clip(P[:, 2], -20, 20), s=1.4, cmap="RdBu_r", vmin=-20, vmax=20, linewidths=0)
        t = np.linspace(-math.pi / 2, math.pi / 2, 200)
        for r in (250, 350, 450, 520):
            a.plot(r * np.sin(t), r * np.cos(t), color="#888", lw=0.5)
            a.text(r * math.sin(1.25), r * math.cos(1.25), f"{r}", fontsize=7, color=MUTED)
        ta = np.radians(np.linspace(-20, 15, 30))
        a.plot(np.r_[350 * np.sin(ta), 520 * np.sin(ta[::-1]), 350 * np.sin(ta[0])], np.r_[350 * np.cos(ta), 520 * np.cos(ta[::-1]), 350 * np.cos(ta[0])], color=INK, lw=1.0, ls="--")
        a.set_aspect("equal")
        a.set_xlim(540, -540)
        a.set_ylim(-60, 540)
        a.set_title(title, fontsize=11, color=INK, loc="left")
        a.set_xlabel("밑동 좌표 y (mm)")
        a.set_ylabel("밑동 좌표 x: 팔 앞쪽 (mm)")
    fig.colorbar(sc, ax=ax, shrink=0.7, label="작업대에서의 높이 mm (±20에서 자름)")
    fig.suptitle("위에서 본 지도 높이. 점선 = 맨 책상 부채꼴(재는 곳)", fontsize=12, color=INK, x=0.01, ha="left")
    fig.savefig(out, dpi=95, bbox_inches="tight")
    plt.close(fig)


def fig_pin(out: Path, profs: list) -> None:
    fig, ax = plt.subplots(1, len(profs), figsize=(3.3 * len(profs), 3.3), sharey=True)
    ax = np.atleast_1d(ax)
    t = np.linspace(-R_PIN, R_PIN, 200)
    for a, (name, p0, p1) in zip(ax, profs):
        a.plot(t, R_PIN + np.sqrt(R_PIN ** 2 - t ** 2), color=INK, lw=1.2, label="실제 원기둥(지름 42.7mm)")
        for p, col, lab in ((p0, ORANGE, "앞: 채운 점"), (p1, BLUE, "뒤: 삼각측량 점")):
            x = np.array(p["x"], float) + p["shift"]
            y = np.array([np.nan if v is None else v for v in p["prof"]], float)
            a.plot(x, y, color=col, lw=2, marker="o", ms=4, label=f"{lab}")
        a.set_title(f"{name}  RMS {p0['rms']:.1f} → {p1['rms']:.1f}mm", fontsize=10, color=INK, loc="left")
        a.set_xlabel("핀의 긴 축에서 가로로 (mm)")
        a.set_ylim(10, 50)
        a.set_xlim(-30, 30)
        a.grid(color=GRID, lw=0.5)
        for sp in ("top", "right"):
            a.spines[sp].set_visible(False)
    ax[0].set_ylabel("높이 (mm)")
    ax[0].legend(frameon=False, fontsize=8, loc="lower center")
    fig.suptitle("대상(연결핀)의 단면: 지도에 실린 높이 격자를 긴 축에 수직으로 자른 것", fontsize=12, color=INK, x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(out, dpi=110)
    plt.close(fig)


def laser_data(wb, T) -> dict | None:
    """레이저 점: 맺힌 자리, 지금 자세로 작업대와 만나는 깊이, 줄기 보정, 시점마다 차"""
    rig, frames = wb.rig, wb.frames
    nt = wb._not_table() if wb.pre else {}
    f = rig.f()
    A = wb.A
    rows = []
    for i, fr in enumerate(frames):
        lp = fr.get("laser_px")
        if not lp:
            continue
        AT = A @ T[i]
        ray = rig.rays(np.array([lp], float))[0]
        d = AT[:3, :3] @ ray
        if d[2] > -1e-3:
            continue
        z = -AT[2, 3] / d[2]
        rows.append((fr["seq"], fr["ring"], ray[0], ray[1], z, lp[0], lp[1]))
    R = np.array([r[2:5] for r in rows], float)
    cand = (R[:, 2] > 30) & (R[:, 2] < 450)
    fb = RC.fit_beam(R[cand, :2], R[cand, 2], f)
    if fb is None:
        return None
    beam, _ = fb
    zl = RC.beam_depth(R[:, :2], beam)
    use = cand & (np.abs(zl - R[:, 2]) < 8.0)
    res_px = np.linalg.norm(R[:, :2] - (beam[0] + beam[1] / R[:, 2:3]), axis=1) * f
    return {"seq": [r[0] for r in rows], "ring": [r[1] for r in rows], "u": [r[5] for r in rows], "v": [r[6] for r in rows],
            "z_pose": R[:, 2].round(1).tolist(), "z_laser": zl.round(1).tolist(), "use": use.tolist(), "res_px": res_px.round(2).tolist(),
            "baseline_mm": round(float(np.linalg.norm(beam[1])), 1), "b_mm": [round(float(v), 1) for v in beam[1]],
            "x_inf_px": [round(float(beam[0][0] * f + rig.size[0] / 2), 1), round(float(beam[0][1] * f + rig.size[1] / 2), 1)], "f_px": round(f, 1)}


def fig_laser(out: Path, L0: dict, L1: dict) -> None:
    fig, ax = plt.subplots(1, 3, figsize=(13, 3.8))
    use = np.array(L1["use"])
    z, u, v = np.array(L1["z_pose"]), np.array(L1["u"]), np.array(L1["v"])
    zz = np.linspace(180, 340, 50)
    f = L1["f_px"]
    for a, y, k, name in ((ax[0], u, 0, "가로 u"), (ax[1], v, 1, "세로 v")):
        a.scatter(1000.0 / z[use], y[use], s=22, color=BLUE, linewidths=0, label="점이 작업대 위인 시점")
        if (~use).any():
            a.scatter(1000.0 / z[~use], y[~use], s=26, facecolors="none", edgecolors=MUTED, label="뺀 시점(먼 고리·물체 위)")
        a.plot(1000.0 / zz, L1["x_inf_px"][k] + L1["b_mm"][k] * f / zz, color=INK, lw=1.0, label="맞춘 줄기")
        a.set_xlabel("1000 ÷ 작업대까지의 깊이 (1/m)")
        a.set_ylabel(f"레이저 점의 {name} (px)")
        a.set_xlim(2.8, 5.4)
        a.grid(color=GRID, lw=0.5)
        for sp in ("top", "right"):
            a.spines[sp].set_visible(False)
    lim = (np.array(L1["z_pose"]) < 450)
    ax[0].set_ylim(u[lim].min() - 6, u[lim].max() + 6)
    ax[1].set_ylim(v[lim].min() - 3, v[lim].max() + 3)
    ax[0].legend(frameon=False, fontsize=8, loc="upper left")
    ax[0].set_title(f"줄기 간격 {L1['baseline_mm']}mm, 잔차 중앙 {np.median(np.array(L1['res_px'])[use]):.2f}px", fontsize=10, color=INK, loc="left")
    a = ax[2]
    for L, col, lab, off in ((L0, ORANGE, "관절 자세", -0.18), (L1, BLUE, "다듬은 자세", 0.18)):
        us = np.array(L["use"])
        gap = (np.array(L["z_laser"]) - np.array(L["z_pose"]))[us]
        seq = np.array(L["seq"])[us]
        a.bar(np.arange(len(seq)) + off, gap, width=0.34, color=col, label=f"{lab} (|차| 중앙 {np.median(np.abs(gap)):.1f}mm)")
        a.set_xticks(np.arange(len(seq)))
        a.set_xticklabels([str(s) for s in seq], fontsize=7)
    a.axhline(0, color=MUTED, lw=0.6)
    a.set_xlabel("시점 번호")
    a.set_ylabel("레이저 깊이 − 자세 깊이 (mm)")
    a.set_title("시점마다 '작업대까지의 거리'가 얼마나 다른가", fontsize=10, color=INK, loc="left")
    a.legend(frameon=False, fontsize=8)
    a.grid(axis="y", color=GRID, lw=0.5)
    for sp in ("top", "right"):
        a.spines[sp].set_visible(False)
    fig.tight_layout()
    fig.savefig(out, dpi=110)
    plt.close(fig)


def fig_views(out: Path, wb, seqs) -> None:
    from PIL import Image, ImageDraw
    tiles = []
    for d in wb.diag:
        if d["seq"] not in seqs:
            continue
        f = wb.frames[d["i"]]
        rgb, h, v = f["rgb"].astype(float), d["h"], d["valid"]
        ov = rgb * 0.55
        for m, col in ((v & (h < -5), (40, 90, 255)), (v & (h > 5) & (h < 25), (255, 140, 60)), (v & (h >= 25), (200, 0, 0))):
            ov[m] = 0.4 * ov[m] + 0.6 * np.array(col)
        tb = v & d["snap"]
        ov[tb] = 0.6 * ov[tb] + 0.4 * np.array((60, 220, 90))
        if f.get("flip"):
            ov, rgb = ov[::-1, ::-1], rgb[::-1, ::-1]
        a = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)).resize((480, 300))
        b = Image.fromarray(np.clip(ov, 0, 255).astype(np.uint8)).resize((480, 300))
        ImageDraw.Draw(a).text((6, 4), f"#{d['seq']} {d['ring']}", fill=(255, 255, 0))
        t = Image.new("RGB", (960, 300))
        t.paste(a, (0, 0))
        t.paste(b, (480, 0))
        tiles.append(t)
    sheet = Image.new("RGB", (960, 300 * len(tiles)))
    for k, t in enumerate(tiles):
        sheet.paste(t, (0, 300 * k))
    sheet.save(out, quality=82)


def fig_delta(out: Path, frames, D) -> None:
    rings = np.array([f["ring"] for f in frames])
    pan = np.array([f["joints_deg"]["shoulder_pan"] for f in frames])
    fig, ax = plt.subplots(1, 2, figsize=(11, 3.5))
    for r, col in (("near", BLUE), ("mid", ORANGE), ("far", GREEN)):
        m = rings == r
        o = np.argsort(pan[m])
        ax[0].plot(pan[m][o], np.linalg.norm(D[m, :3], axis=1)[o], color=col, lw=1.6, marker="o", ms=3, label={"near": "가까운 고리", "mid": "가운데 고리", "far": "먼 고리"}[r])
        ax[1].plot(pan[m][o], np.linalg.norm(D[m, 3:], axis=1)[o], color=col, lw=1.6, marker="o", ms=3)
    ax[0].set_ylabel("고친 회전 (도)")
    ax[1].set_ylabel("고친 자리 (mm)")
    for a in ax:
        a.set_xlabel("밑동 각 (도)")
        a.grid(color=GRID, lw=0.5)
        a.set_ylim(0)
        for sp in ("top", "right"):
            a.spines[sp].set_visible(False)
    ax[0].legend(frameon=False, fontsize=9)
    fig.suptitle("시점마다 고친 양: 관절 자세에서 얼마나 벗어나 있었나", fontsize=12, color=INK, x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(out, dpi=110)
    plt.close(fig)


def main() -> None:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    scans = [Path(s) for s in sys.argv[2:]]
    korean_font()
    data: dict = {"scans": {}}
    profs = []
    main_wb = None
    for n, scan in enumerate(scans):
        name = f"둘러보기 {scan.name.split('-')[-1]}"
        w0 = build(scan, before=True)
        t0 = next(o for o in w0.final["objects"] if o["kind"] == "target")
        p0, s0, P0, rep0 = pin_profile(t0["grid"]), map_stats(w0.final["P"]), w0.final["P"].copy(), w0.report
        A0, T0 = w0.A.copy(), [w0.rig.pose(f["joints_deg"]) for f in w0.frames]
        L0 = laser_data(w0, T0) if n == 0 else None
        del w0
        w1 = build(scan, before=False)  # 뒤를 나중에 돌린다: 둘러보기 폴더의 map_v2가 새 결과로 남는다
        t1 = next(o for o in w1.final["objects"] if o["kind"] == "target")
        p1, s1 = pin_profile(t1["grid"]), map_stats(w1.final["P"])
        profs.append((name, p0, p1))
        rv = w1.report.get("view_refine", {})
        data["scans"][scan.name] = {
            "before": {"pin": p0, "pin_height": round(t0["height"], 1), "map": s0, "seconds": rep0["seconds"], "unnamed": sum(o["label"] is None for o in rep0["objects"]),
                       "table_surface": rep0["table_surface"]},
            "after": {"pin": p1, "pin_height": round(t1["height"], 1), "pin_views": t1["views"], "shape_from": t1.get("shape_from"), "tri_points": t1.get("tri_points"),
                      "map": s1, "seconds": w1.report["seconds"], "unnamed": sum(o["label"] is None for o in w1.report["objects"]),
                      "table_surface": w1.report["table_surface"], "view_refine": rv,
                      "named": [[o["label"], o["height_mm"], o.get("shape_from")] for o in w1.report["objects"] if o["label"]]}}
        print(name, "핀 등", p0["ridge"], "→", p1["ridge"], " RMS", p0["rms"], "→", p1["rms"], " 맨 책상 ±3mm", s0["bare_350_520"]["in3_pct"], "→", s1["bare_350_520"]["in3_pct"], flush=True)
        if n == 0:
            main_wb = w1
            fig_top(out / "02-top.jpg", P0, w1.final["P"])
            rig, frames, M = w1.rig, w1.frames, w1.M
            nt = w1._not_table() if w1.pre else {}
            # 쓰지 않은 쌍으로 검증: 쌍의 1/4을 빼고 다듬은 뒤, 뺀 쌍의 작업대 높이를 잰다
            keys = sorted(M)
            rng = np.random.default_rng(0)
            hold = {keys[k] for k in rng.choice(len(keys), len(keys) // 4, replace=False)}
            nt2 = {d["i"]: np.any([det["mask"] for det in d["dets"] if det["label"] not in RM.FLAT_LABELS] or [np.zeros(rig.size[::-1], bool)], axis=0) for d in w1.diag}
            Th, rh = RC.refine_views(rig, frames, M, not_table=nt2, hold=hold, log=lambda *a: None)
            Ah, _ = RM.table_frame(np.concatenate([P for _, P in pair_rows(rig, frames, M, Th, np.eye(4))]), 520.0)
            b0, pts0 = band_table(pair_rows(rig, frames, M, T0, A0), hold)
            b1, pts1 = band_table(pair_rows(rig, frames, M, Th, Ah), hold)
            fig_pairs(out / "01-pairs.png", pts0, pts1)
            data["holdout"] = {"pairs": len(keys), "held": len(hold), "before": b0, "after": b1, "report": rh}
            # 레이저와 고친 양은 모든 쌍을 써서
            Tf, rf = RC.refine_views(rig, frames, M, not_table=nt2, log=lambda *a: None)
            L1 = laser_data(w1, Tf)
            if L0 and L1:
                fig_laser(out / "04-laser.png", L0, L1)
                data["laser"] = {"before": L0, "after": L1}
            from scipy.spatial.transform import Rotation as Rot
            D = []
            for f, Tn in zip(frames, Tf):
                d = np.linalg.inv(rig.pose(f["joints_deg"])) @ Tn
                D.append(np.r_[np.degrees(Rot.from_matrix(d[:3, :3]).as_rotvec()), d[:3, 3]])
            D = np.array(D)
            fig_delta(out / "06-delta.png", frames, D)
            rings = np.array([f["ring"] for f in frames])
            data["delta"] = {r: {"mean": np.round(D[rings == r].mean(0), 2).tolist(), "std": np.round(D[rings == r].std(0), 2).tolist(),
                                 "rot_deg_median": round(float(np.median(np.linalg.norm(D[rings == r, :3], axis=1))), 2),
                                 "shift_mm_median": round(float(np.median(np.linalg.norm(D[rings == r, 3:], axis=1))), 1)} for r in ("near", "mid", "far")}
            fig_views(out / "05-views.jpg", w1, (12, 36, 38))
    fig_pin(out / "03-pin.png", profs)
    (out / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=1))
    print("그림·표:", out)


if __name__ == "__main__":
    main()
