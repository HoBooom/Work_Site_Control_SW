"""개발 기록 그림과 표(ADR 0030: 지도로 낸 이음선 경로를 실물 팔이 레이저로 따라가기). 맥에서:

  uv run --project sim --with scipy --with matplotlib python reality/exp/devfig_weld.py reality/docs/img/v13 \\
      data/robot/weld-traces/<기록> data/scans/<둘러보기> [--sim data/scans/<가상 팔 둘러보기>]

나오는 것:
  01-look-plan.jpg   바라보기 한 장의 처리: 레이저 점 가림 → 원기둥 윤곽 → 칼라(굵은 구간) 두 끝 → 고른 끝의 레이저 경로
  02-profile.png     축을 따라 잰 두 신호(윤곽 폭이 굵은가, 축 방향 밝기 변화)와 고른 칼라 끝
  03-trace.jpg       따라가는 동안 다섯 장(점 0·6·11·16·22): 손목 카메라가 본 레이저 점
  04-crops.jpg       점 둘레 확대: 모델의 이음선(초록)·겨눈 자리(분홍)·찍힌 점(하늘)·영상의 진짜 칼라 끝(노랑)
  05-errors.png      점마다 오차(mm): 모델 이음선까지 ↔ 영상의 진짜 칼라 끝까지, 바라보기 영상에서 잰 경로 오차
  06-joints.png      점마다 시킨 관절 각 − 읽은 관절 각(°)
  07-sim.jpg         (--sim) 가상 팔 바라보기 한 장의 같은 처리
  data.json          표"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import eval_weld as EW  # noqa: E402
import recon as RC  # noqa: E402
import weld_path as WP  # noqa: E402
from devfig import BLUE, GRID, INK, MUTED, ORANGE, korean_font  # noqa: E402

GREEN, PINK, CYAN, YELLOW = (40, 230, 60), (255, 60, 220), (60, 200, 255), (255, 220, 40)


def pil_font(size):
    from PIL import ImageFont  # noqa: PLC0415

    for f in ("/System/Library/Fonts/AppleSDGothicNeo.ttc", "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
              "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"):
        if Path(f).exists():
            return ImageFont.truetype(f, size)
    return ImageFont.load_default()


def load_scan(scan: Path):
    m = json.loads((scan / "map_v2.json").read_text())
    rig = RC.Rig.from_json(m["rig"])
    A = np.load(scan / "map_v2.npz")["A"] if (scan / "map_v2.npz").exists() else np.eye(4)
    views = [json.loads(ln) for ln in (scan / "views.jsonl").read_text().splitlines() if ln.strip()]
    tgt = next(o for o in m["objects"] if o["kind"] == "target")
    lv = json.loads((scan / "look.json").read_text())
    return rig, A, views, tgt, lv


def draw_ring(d, rig, R, t, pin, s, col, width=2, span=1.45):
    P, _ = WP._ring_facing(pin, t, s, pin.r, np.linspace(-span, span, 60))
    uv, z = WP._proj(rig, R, t, P)
    d.line([tuple(p) for p in uv[z > 0]], fill=col, width=width)


def look_figure(scan: Path, out: Path, seam: int | None = None, title_note=""):
    """바라보기 한 장의 처리 네 칸 + 축 신호. (pin, plan, 표)"""
    rig, A, views, tgt, lv = load_scan(scan)
    q = lv["joints_deg"]
    im = Image.open(scan / "look.jpg").convert("RGB")
    rgb = np.asarray(im)
    gray = np.asarray(im.convert("L"), float)
    mask = WP.laser_mask(rgb, lv.get("laser_px"))
    beam = WP.beam_from_views(rig, A, views)
    pin, rep = WP.fit_pin(rig, A, tgt, gray, q, mask=mask)
    R, t = WP._camera(rig, A, q)
    r = WP.plan(rig, A, beam, pin, q, seam=seam)
    panels = []
    a = im.copy()
    ov = Image.new("RGB", a.size, (255, 0, 0))
    a = Image.composite(ov, a, Image.fromarray((mask * 110).astype(np.uint8)))
    panels.append((a, "1 레이저 점 둘레를 가린다"))
    b = im.copy()
    db = ImageDraw.Draw(b)
    for L in WP._silhouette(pin, t, np.linspace(-60, 60, 80)):
        uv, z = WP._proj(rig, R, t, L)
        db.line([tuple(p) for p in uv[z > 0]], fill=CYAN, width=2)
    panels.append((b, f"2 원기둥 윤곽(반지름 {pin.r:.1f}mm)"))
    c = im.copy()
    dc = ImageDraw.Draw(c)
    for s in pin.seams:
        draw_ring(dc, rig, R, t, pin, s, GREEN, 3)
    panels.append((c, f"3 칼라 두 끝(너비 {pin.seams[1] - pin.seams[0]:.0f}mm, {rep.get('collar_from')})"))
    e = im.copy()
    de = ImageDraw.Draw(e)
    if r.get("px") is not None and len(r["px"]):
        de.line([tuple(p) for p in r["px"]], fill=PINK, width=4)
    panels.append((e, f"4 레이저 경로 {r['length_mm']:.0f}mm · {r['standoff_mm'][0]:.0f}~{r['standoff_mm'][1]:.0f}mm 거리" if r["status"] == "ok" else f"4 {r['status']}"))
    W, H = 480, 300
    sheet = Image.new("RGB", (W * 2, (H + 26) * 2), (255, 255, 255))
    ds = ImageDraw.Draw(sheet)
    font = pil_font(18)
    for i, (p, cap) in enumerate(panels):
        x, y = (i % 2) * W, (i // 2) * (H + 26)
        sheet.paste(p.resize((W, H)), (x, y + 26))
        ds.text((x + 6, y + 3), cap + (title_note if i == 0 else ""), fill=INK, font=font)
    sheet.save(out, quality=92)
    ss, edge, wide = WP._axis_profile(pin, rig, R, t, gray, mask, (-60.0, 60.0))
    return pin, rep, r, (ss, edge, wide), beam


def profile_figure(prof, pin, out: Path):
    ss, edge, wide = prof
    korean_font()
    fig, ax = plt.subplots(figsize=(8, 3.2), dpi=150)
    ax.fill_between(ss, 0, edge.max() * 1.05, where=wide, color=BLUE, alpha=0.12, lw=0, label="윤곽이 굵다(칼라)")
    ax.plot(ss, edge, color=INK, lw=1.4, label="축 방향 밝기 변화")
    for s in pin.seams:
        ax.axvline(s, color=ORANGE, lw=2)
    ax.text(pin.seams[0], edge.max() * 1.07, f"{pin.seams[0]:+.1f}", color=ORANGE, ha="center", fontsize=9)
    ax.text(pin.seams[1], edge.max() * 1.07, f"{pin.seams[1]:+.1f}", color=ORANGE, ha="center", fontsize=9)
    ax.set_xlabel("핀 축 위치 s (mm)")
    ax.set_ylabel("경계 세기")
    ax.grid(color=GRID, lw=0.6)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(loc="upper left", frameon=False, fontsize=9)
    fig.tight_layout()
    fig.savefig(out)
    plt.close(fig)


def trace_figures(trace: Path, scan: Path, outdir: Path, ev: dict):
    rig, A, _, _, _ = load_scan(scan)
    w = json.loads((trace / "world-weld.json").read_text())
    pj = w["pin"]
    pin = WP.Pin(pj["c0_mm"], pj["axis"], pj["r_mm"], list(pj["seams_s_mm"]))
    k_seam = 0 if w.get("seam") == "minus" else 1
    rows = {p["k"]: p for p in ev["rows"]}
    raw = [json.loads(ln) for ln in (trace / "trace.jsonl").read_text().splitlines() if ln.strip()]
    n = len(raw)
    pick = sorted({0, n // 4, n // 2, (3 * n) // 4, n - 1})
    strip = Image.new("RGB", (320 * len(pick), 226), (255, 255, 255))
    ds = ImageDraw.Draw(strip)
    font = pil_font(16)
    for i, k in enumerate(pick):
        strip.paste(Image.open(trace / ("%03d.jpg" % k)).convert("RGB").resize((320, 200)), (320 * i, 26))
        ds.text((320 * i + 6, 4), f"점 {k}/{n - 1}", fill=INK, font=font)
    strip.save(outdir / "03-trace.jpg", quality=92)
    tiles = []
    for k in pick:
        r = raw[k]
        q = dict(zip(WP.JOINTS, r["read"]))
        R, t = WP._camera(rig, A, q)
        im = Image.open(trace / ("%03d.jpg" % k)).convert("RGB")
        d = ImageDraw.Draw(im)
        draw_ring(d, rig, R, t, pin, pin.seams[k_seam], GREEN, 1)
        draw_ring(d, rig, R, t, pin, ev["aim_s_mm"], PINK, 1)
        lp = r.get("laser_px")
        p = rows.get(k, {})
        ok_dot = lp is not None and p.get("pred_err_px", 99) < 40
        if ok_dot:
            d.ellipse([lp[0] - 9, lp[1] - 9, lp[0] + 9, lp[1] + 9], outline=CYAN, width=2)
            X = EW.ray_cylinder(t, R @ rig.rays(np.array([lp], float))[0], pin)
            if X is not None and "edge_px" in p:
                a, _ = WP._proj(rig, R, t, np.array([X, X + (1.0 if k_seam == 0 else -1.0) * pin.u]))
                dd = (a[1] - a[0]) / np.linalg.norm(a[1] - a[0])
                nn = np.array([-dd[1], dd[0]])
                e0 = np.asarray(lp) + p["edge_px"] * dd
                d.line([tuple(e0 - 30 * nn), tuple(e0 + 30 * nn)], fill=YELLOW, width=2)
        c = np.asarray(lp if ok_dot else rows.get(k, {}).get("pred_px", [640, 370]), float)
        tile = im.crop((int(c[0] - 90), int(c[1] - 60), int(c[0] + 90), int(c[1] + 60))).resize((270, 180), Image.LANCZOS)
        cap = f"점 {k}: 진짜 끝 {p['err_edge_mm']:+.1f}mm" if ok_dot and "err_edge_mm" in p else f"점 {k}: 점 찾기 실패(번짐)"
        tiles.append((tile, cap))
    sheet = Image.new("RGB", (270 * len(tiles), 206), (255, 255, 255))
    ds = ImageDraw.Draw(sheet)
    for i, (tl, cap) in enumerate(tiles):
        sheet.paste(tl, (270 * i, 26))
        ds.text((270 * i + 6, 4), cap, fill=INK, font=pil_font(15))
    sheet.save(outdir / "04-crops.jpg", quality=92)


def good_rows(ev):
    """레이저 점 찾기가 맞은 점(예측과 40px 안)이고 경계가 뚜렷한(대비 4배 넘게) 점"""
    return [p for p in ev["rows"] if p.get("pred_err_px", 99) < 40 and "err_edge_mm" in p and p.get("edge_contrast", 0) >= 4.0]


def error_figure(ev, look_err, out: Path):
    korean_font()
    rows = [p for p in ev["rows"] if p.get("pred_err_px", 99) < 40]
    good = {p["k"] for p in good_rows(ev)}
    k = np.array([p["k"] for p in rows])
    seam = np.array([p.get("err_seam_mm", np.nan) for p in rows])
    edge = np.array([p.get("err_edge_mm", np.nan) for p in rows])
    fig, ax = plt.subplots(figsize=(8, 3.4), dpi=150)
    ax.axhspan(-1, 1, color=GRID, alpha=0.6, lw=0)
    ax.axhline(WP.FILLET_MM, color=MUTED, lw=1, ls="--")
    ax.text(k.max() + 0.4, WP.FILLET_MM, "겨눈 자리(+0.8)", color=MUTED, fontsize=8, va="center")
    ax.plot(k, seam, color=BLUE, lw=2, marker="o", ms=4, label="모델의 이음선까지")
    m = np.array([kk in good for kk in k])
    ax.plot(k[m], edge[m], color=ORANGE, lw=2, marker="o", ms=4, label="영상의 진짜 칼라 끝까지")
    ax.plot(k[~m], edge[~m], ls="none", marker="x", color=ORANGE, ms=6, label="경계가 흐린 점(번짐)")
    if look_err is not None:
        ax.axhline(look_err, color=INK, lw=1, ls=":")
        ax.text(k.max() + 0.4, look_err, f"바라보기 영상의 경로({look_err:+.1f})", color=INK, fontsize=8, va="center")
    ax.set_xlabel("경로 점")
    ax.set_ylabel("축 방향 오차 (mm, + = 관 쪽)")
    ax.grid(color=GRID, lw=0.6)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(loc="upper left", frameon=False, fontsize=9)
    ax.set_xlim(-0.5, k.max() + 6)
    fig.tight_layout()
    fig.savefig(out)
    plt.close(fig)


def joint_figure(ev, out: Path):
    korean_font()
    J = np.array([p["joint_err_deg"] for p in ev["rows"]])
    k = np.array([p["k"] for p in ev["rows"]])
    fig, ax = plt.subplots(figsize=(8, 3.0), dpi=150)
    for j, (name, col) in enumerate(zip(("밑동", "어깨", "팔꿈치", "손목"), (MUTED, BLUE, ORANGE, INK))):
        ax.plot(k, J[:, j], color=col, lw=1.6, marker="o", ms=3, label=name)
    ax.axhspan(-0.26, 0.26, color=GRID, alpha=0.6, lw=0)
    ax.text(k.max() + 0.4, 0.0, "눈금 3", color=MUTED, fontsize=8, va="center")
    ax.set_xlabel("경로 점")
    ax.set_ylabel("읽은 각 − 시킨 각 (°)")
    ax.grid(color=GRID, lw=0.6)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(loc="upper left", frameon=False, fontsize=9, ncol=4)
    fig.tight_layout()
    fig.savefig(out)
    plt.close(fig)


def look_path_error(trace: Path, scan: Path):
    """바라보기 영상에서: 낸 경로(path_px) → 진짜 칼라 끝까지 축 방향 거리(mm) 가운데값"""
    rig, A, _, _, lv = load_scan(scan)
    w = json.loads((trace / "world-weld.json").read_text())
    pj = w["pin"]
    pin = WP.Pin(pj["c0_mm"], pj["axis"], pj["r_mm"], list(pj["seams_s_mm"]))
    R, t = WP._camera(rig, A, lv["joints_deg"])
    gray = np.asarray(Image.open(scan / "look.jpg").convert("L"), float)
    toward = 1.0 if w.get("seam") == "minus" else -1.0
    out = []
    for p in w["path_px"][::2]:
        X = EW.ray_cylinder(t, R @ rig.rays(np.array([p], float))[0], pin)
        if X is not None:
            e = EW.edge_offset(rig, R, t, pin, X, gray, p, toward=toward, strip=(6.0, 18.0), reach=(-12.0, 30.0))
            if e is not None:
                out.append(e["err_edge_mm"])
    return (round(float(np.median(out)), 2), [round(float(v), 2) for v in out]) if out else (None, [])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("outdir")
    ap.add_argument("trace")
    ap.add_argument("scan")
    ap.add_argument("--sim")
    a = ap.parse_args(argv)
    out, trace, scan = Path(a.outdir), Path(a.trace), Path(a.scan)
    out.mkdir(parents=True, exist_ok=True)
    w = json.loads((trace / "world-weld.json").read_text())
    pin, rep, plan, prof, beam = look_figure(scan, out / "01-look-plan.jpg", seam=0 if w.get("seam") == "minus" else 1)
    profile_figure(prof, pin, out / "02-profile.png")
    ev = EW.evaluate(trace, scan)
    trace_figures(trace, scan, out, ev)
    look_med, look_all = look_path_error(trace, scan)
    error_figure(ev, look_med, out / "05-errors.png")
    joint_figure(ev, out / "06-joints.png")
    good = good_rows(ev)
    data = {"trace": trace.name, "scan": scan.name, "plan_id": w.get("plan_id"),
            "beam": {"b_mm": np.round(beam["b_mm"], 2).tolist(), "x_inf": np.round(beam["x_inf"], 4).tolist(), "views": beam["views"], "res_px": round(beam["res_px"], 2)},
            "pin": pin.to_json(), "fit": rep,
            "plan": {k: (np.round(v, 1).tolist() if isinstance(v, (list, np.ndarray)) else v) for k, v in plan.items()
                     if k in ("status", "seam", "length_mm", "standoff_mm", "incidence_deg", "clear_mm", "link_min_mm", "perp_mm")},
            "look_path_to_edge_mm": {"median": look_med, "all": look_all},
            "trace": {k: ev[k] for k in ("points", "laser_found", "seam_s_mm", "aim_s_mm", "err_seam_mm", "err_aim_mm", "err_edge_mm", "pred_err_px", "joint_err_deg", "theta_deg")},
            "trace_good_points": {"n": len(good), "err_edge_mm_median": round(float(np.median([p["err_edge_mm"] for p in good])), 2) if good else None,
                                  "err_edge_mm_range": [round(min(p["err_edge_mm"] for p in good), 2), round(max(p["err_edge_mm"] for p in good), 2)] if good else None,
                                  "err_seam_mm_median": round(float(np.median([p["err_seam_mm"] for p in good])), 2) if good else None},
            "rows": ev["rows"]}
    if a.sim:
        spin, srep, splan, _, _ = look_figure(Path(a.sim), out / "07-sim.jpg", title_note=" · 가상 팔")
        data["sim"] = {"pin": spin.to_json(), "fit": srep, "plan": {k: splan[k] for k in ("status", "seam", "length_mm") if k in splan}}
    (out / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=1, default=float))
    print(json.dumps({k: v for k, v in data.items() if k != "rows"}, ensure_ascii=False, indent=1, default=float))


if __name__ == "__main__":
    main()
