"""Figures for the one-step fixer test (survey step 6).

  ~/env_depth/bin/python fig_fixer.py [view view view]     (reads only; needs matplotlib)

  -> ~/welding-hitl/reality/docs/img/v6/31-fixer-held.jpg, 32-fixer-chase.jpg
"""
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

HOME = Path.home()
sys.path.insert(0, str(HOME / "welding-hitl/reality"))
from devfig import korean_font  # noqa: E402

V6 = HOME / "welding-hitl/reality/docs/img/v6"
S6 = HOME / "welding-hitl/data/chase/s6"
OUT = S6 / "fixer"
INK = "#1d2733"


def img(p, flip=False):
    a = np.asarray(Image.open(p).convert("RGB"))
    return a[::-1, ::-1] if flip else a


def show(ax, a, title, color=INK):
    ax.imshow(a)
    ax.set_title(title, fontsize=9.5, color=color, loc="left")
    ax.axis("off")


def main():
    korean_font()
    res = json.loads((OUT / "results.json").read_text())
    best = res["chosen"]                                   # {"difix": variant name, "fixer": variant name or None}
    methods = [(k, v) for k, v in best.items() if v]
    names = {"difix": "Difix(참조 사진)", "fixer": "Fixer"}
    held = res["held"]
    picks = [a for a in sys.argv[1:]] or res["figure_views"]

    # ---- 31: held views (real | before | after), full frame row + pin crop row for each view
    cols = 1 + 2 * (1 + len(methods))
    nr = 2 * len(picks) + 2                                 # + two pin rows (the pin is outside every far-ring frame)
    fig, axes = plt.subplots(nr, cols, figsize=(3.3 * cols, 2.25 * nr + 0.6))
    for r, v in enumerate(picks):
        row = held[v]
        fl = row["flip"]
        box = row.get("pin_box")

        def crop(a):
            if box is None:
                return np.zeros((10, 10, 3), np.uint8)
            c = a[box[1]:box[3], box[0]:box[2]]
            return c[::-1, ::-1] if fl else c

        real = img(V6 / "held" / f"{v}-real.png")
        show(axes[2 * r, 0], real[::-1, ::-1] if fl else real, f"시점 {v} · 실제 사진" + (" (180° 돌려 보임)" if fl else ""))
        if box is not None:
            x0, y0, x1, y1 = box
            if fl:
                Hh, Ww = real.shape[:2]
                x0, x1, y0, y1 = Ww - x1, Ww - x0, Hh - y1, Hh - y0
            axes[2 * r, 0].add_patch(plt.Rectangle((x0, y0), x1 - x0, y1 - y0, fill=False, ec="#ffcc00", lw=1.2))
        show(axes[2 * r + 1, 0], crop(real), "가장 자세한 곳 200×200(노란 칸) · 실제")
        c = 1
        for src, sname in (("H", "하이브리드(H)"), ("B2", "스플랫(B2)")):
            b = img(V6 / "held" / f"{v}-{src}.png")
            pb = row[f"{src}_before"]
            show(axes[2 * r, c], b[::-1, ::-1] if fl else b, f"{sname} 보정 전 · {pb['psnr']:.2f} dB")
            show(axes[2 * r + 1, c], crop(b), f"보정 전 · 조각 {pb.get('psnr_pincrop') or float('nan'):.2f} dB")
            c += 1
            for m, var in methods:
                key = f"{src}_{var}"
                if key not in row:
                    axes[2 * r, c].axis("off")
                    axes[2 * r + 1, c].axis("off")
                    c += 1
                    continue
                a = img(OUT / "held" / f"{v}-{src}-{var}.png")
                pa = row[key]
                d = pa["psnr"] - pb["psnr"]
                col = "#1a7f37" if d > 0.05 else ("#b42318" if d < -0.05 else INK)
                show(axes[2 * r, c], a[::-1, ::-1] if fl else a, f"{names[m]} 뒤 · {pa['psnr']:.2f} dB ({d:+.2f})", col)
                dc = (pa.get("psnr_pincrop") or np.nan) - (pb.get("psnr_pincrop") or np.nan)
                show(axes[2 * r + 1, c], crop(a), f"{names[m]} 뒤 · 조각 {pa.get('psnr_pincrop') or float('nan'):.2f} dB ({dc:+.2f})",
                     "#1a7f37" if dc > 0.05 else ("#b42318" if dc < -0.05 else INK))
                c += 1
    # pin rows. (1) a clean real near-view photo of the pin through each fixer (should come back unchanged), (2) chase view 0 around the pin (no ground truth)
    C = OUT / "crops"
    r1, r2 = 2 * len(picks), 2 * len(picks) + 1
    for ax in list(axes[r1]) + list(axes[r2]):
        ax.axis("off")
    idn = res.get("identity", {})
    c = 0
    for v in ("009", "008"):
        if v not in idn:
            continue
        show(axes[r1, c], img(C / f"identity-{v}-real.png", True), f"연결핀 실제 사진 · 시점 {v}")
        c += 1
        for m, var in methods:
            if var in idn[v]:
                q = idn[v][var]
                show(axes[r1, c], img(C / f"identity-{v}-{var}.png", True),
                     f"실제 사진 → {m.capitalize()} · {q['psnr_pincrop']:.1f} dB · 선명도 {q['sharp_in']:.0f}→{q['sharp_out']:.0f}")
                c += 1
    c = 0
    cp = res.get("chase_pin", {})
    for src, sname in (("H", "하이브리드(H)"), ("B2", "스플랫(B2)")):
        key = f"{src}-0"
        if key not in cp:
            continue
        show(axes[r2, c], img(C / f"chase-{src}-0-before.png"), f"연결핀 · 따라 보기 0 · {src} 보정 전")
        c += 1
        for m, var in [("difix", res["chosen_chase"]), ("fixer", "fixer")]:
            if var in cp[key]:
                q = cp[key][var]
                show(axes[r2, c], img(C / f"chase-{src}-0-{var}.png"), f"{m.capitalize()} 뒤 · 밀림 {max(abs(q['shift_px'][0]), abs(q['shift_px'][1])):.2f}px · 선명도 {q['sharp_in']:.0f}→{q['sharp_out']:.0f}")
                c += 1
    fig.suptitle("한 걸음 보정기 시험: 배우지 않은 먼 고리 시점(정답 있음). 숫자는 잴 픽셀의 PSNR(밝기 배율 하나 맞춘 뒤), 괄호는 보정 전과의 차이. 맨 아래 두 줄은 연결핀(먼 고리 화면에는 핀이 없다)",
                 fontsize=12, color=INK, x=0.01, ha="left")
    fig.tight_layout(rect=(0, 0, 1, 0.975))
    fig.savefig(V6 / "31-fixer-held.jpg", dpi=110, pil_kwargs={"quality": 88})
    plt.close(fig)

    # ---- 32: chase views (no ground truth): before | after for H and B2
    run = res.get("run-difix", {})
    refs = run.get("refs_chase", {})
    cvar = res["chosen_chase"]                             # variant used for the reference run on chase views
    extra = [("difix-selfref", "Difix(참조 = 자기 자신)")] + ([("fixer", "Fixer")] if best.get("fixer") else [])
    cols = 3 + len(extra)
    rows = [(n, src) for n in range(3) for src in ("H", "B2")]
    fig, axes = plt.subplots(len(rows), cols, figsize=(3.6 * cols, 2.4 * len(rows) + 0.5))
    for r, (n, src) in enumerate(rows):
        rr = refs.get(str(n), {})
        ref = img(S6 / "images" / f"{rr['ref']:03d}.jpg", flip=bool(rr.get("ref_flip")) and cvar.endswith("upright"))
        show(axes[r, 0], ref, f"참조로 준 실제 사진 · 시점 {rr['ref']} (방향 차 {rr['angle_deg']}°)")
        show(axes[r, 1], img(V6 / "chase" / f"{src}-{n}.png"), f"따라 보기 {n} · {'하이브리드(H)' if src == 'H' else '스플랫(B2)'} 보정 전")
        p = OUT / "chase" / f"{src}-{n}-{cvar}.png"
        show(axes[r, 2], img(p), "Difix(참조 사진) 뒤")
        for k, (var, nm) in enumerate(extra):
            p = OUT / "chase" / f"{src}-{n}-{var}.png"
            if p.exists():
                show(axes[r, 3 + k], img(p), nm + " 뒤")
            else:
                axes[r, 3 + k].axis("off")
    fig.suptitle("한 걸음 보정기 시험: 팔 뒤·위 따라 보기 시점(둘러보기가 가지 않은 각도, 정답 없음)", fontsize=12, color=INK, x=0.01, ha="left")
    fig.tight_layout(rect=(0, 0, 1, 0.975))
    fig.savefig(V6 / "32-fixer-chase.jpg", dpi=110, pil_kwargs={"quality": 88})
    plt.close(fig)
    print("saved", V6 / "31-fixer-held.jpg", V6 / "32-fixer-chase.jpg")


if __name__ == "__main__":
    main()
