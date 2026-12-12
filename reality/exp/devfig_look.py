"""개발 기록 그림과 표(ADR 0023: 보이는 모습 두 안 견주기. A = 사진 입히기 photo.py, B = 가우시안 스플랫 splat.py).
저장해 둔 실물 둘러보기를 캐시로 다시 돌려, 같은 재료(시점 영상·다듬은 자세·시점마다의 깊이)로 두 안을 만들고 견준다. Spark에서:

  PATH=$HOME/env_depth/bin:/usr/local/cuda/bin:$PATH python reality/exp/devfig_look.py reality/docs/img/v5 data/scans/<scan_id> [<scan_id> …]

견주는 법: 여덟 시점마다 하나(7장)를 빼고 만든 뒤, 뺀 시점을 두 방법으로 다시 그려 실제 영상과 견준다(PSNR, 밝기 배율 하나는 맞춘 뒤).
두 안이 모두 그릴 수 있는 픽셀(A가 본 윗면 ∩ B의 구역 안)에서 같이 잰다. 첫 둘러보기가 그림의 주인공이다. 나오는 것:
  01-photo.jpg    A의 처리된 영상: 사진 지도, 윗면 높이, 칸마다 본 시점 수, 본 곳·메운 곳·못 본 곳
  02-splat.jpg    B의 처리된 영상: 학습 시점 하나의 실제 영상, 픽셀 구분(구역 안·비어야 함·색만), 깊이 정답, 학습 뒤 그린 것과 그 깊이
  03-held.jpg     남겨 둔 시점 셋: 실제 ↔ A ↔ B
  04-curve.png    B의 학습 시간 ↔ 남겨 둔 시점 PSNR(걸음 수 표시)과 A의 점, 시점마다의 PSNR(두 안, 같은 픽셀)
  05-novel.jpg    B를 둘러보기에 없던 자리 넷에서 그린 것(뒤 위·옆·바로 위·낮게)
  data.json       표"""
import argparse
import json
import sys
import time
from pathlib import Path

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from PIL import Image  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import looks as LK  # noqa: E402
import photo as PH  # noqa: E402
import splat as SP  # noqa: E402
import world as WD  # noqa: E402
from devfig import BLUE, GRID, INK, MUTED, ORANGE, korean_font  # noqa: E402

STEPS = 2000
PAD = 96  # B를 원래 영상 자리로 되돌릴 때 넉넉히 넓게 그리는 테두리(px)
CURVE = (250, 500, 1000, 2000, 3000, 4000)


def build(scan: Path):
    a = argparse.Namespace(depth="recon", cache=True, prompts=None, save_dir=str(scan.parent), voxel_mm=4.0, radius_mm=520.0, roma="base")
    WD.log = lambda *x: None
    place = WD.BasePlace.load("ship-block", "spider-1")
    wb = WD.make_builder(a, place)
    wb.keep_look, wb.log = True, (lambda *x: None)
    for v in WD.load_scan(scan):
        wb.add(v)
    return wb, place


def upright(img: np.ndarray, flip: bool) -> np.ndarray:
    return img[::-1, ::-1] if flip else img


def look_at(eye, at, up=(0.0, 0.0, 1.0)) -> np.ndarray:
    eye, at = np.asarray(eye, float), np.asarray(at, float)
    z = (at - eye) / np.linalg.norm(at - eye)
    x = np.cross(z, up)
    x /= np.linalg.norm(x)
    T = np.eye(4)
    T[:3, :3], T[:3, 3] = np.stack([x, np.cross(z, x), z], 1), eye
    return np.linalg.inv(T)


def one_scan(scan: Path, out: Path | None) -> dict:
    """한 둘러보기에서 두 안을 만들고 견준다. out이 있으면 그림도 남긴다(주인공)"""
    import cv2  # noqa: PLC0415

    wb, place = build(scan)
    look = wb.look
    rig, frames, Zs, S = look["rig"], look["frames"], look["Zs"], look["S"]
    hold = set(range(3, len(frames), LK.HOLD_EVERY))
    row: dict = {"scan": scan.name, "views": len(Zs), "held": sorted(hold)}
    # ── A: 사진 지도 ──
    t = time.time()
    bodyA, ph = LK.make_photo(look, place)
    row["A"] = {"seconds": round(time.time() - t, 1), "message_kB": round(len(json.dumps(bodyA)) / 1000), **ph["stats"]}
    phh = PH.build(rig, frames, Zs, S, ph["Hm"], skip=hold, fill=False)
    # ── B: 스플랫(남겨 둔 시점 없이 배운다) ──
    data = SP.prepare(rig, frames, Zs, S, fill_max_mm=look["fill_max_mm"])
    P = np.asarray(look["P"], float).copy()
    P[:, 2] += S(P[:, :2])
    g, rep = SP.train(data, P, np.asarray(look["C"]), steps=STEPS, hold=hold, log=lambda *a: None)
    g = SP.clip_zone(g)
    ev = SP.evaluate(g, data, hold)
    bodyB = SP.encode(g, place, rep)
    row["B"] = {"seconds": rep["seconds"], "prepare_s": None, "count": rep["count"], "sent": bodyB["count"], "message_MB": round(len(json.dumps(bodyB)) / 1e6, 2),
                "depth_off_mm": ev["held_depth_mm"], "gain_min": rep["gain_min"], "gain_max": rep["gain_max"]}
    # B는 휨을 편 영상으로 배웠다. 원래(휜) 영상 자리로 되돌려 A와 같은 픽셀에서 잰다. 휜 영상의 가장자리는 편 영상의 바깥이라
    # 넉넉히 넓게(PAD) 그린 뒤 되돌린다(안 그러면 가장자리가 검게 비어 PSNR이 13dB로 떨어진다: 처음에 이렇게 틀렸다)
    back = (SP.redistort_map(rig) + PAD).astype(np.float32)
    Kw = data["K"].copy()
    Kw[:2, 2] += PAD
    wide = (data["size"][0] + 2 * PAD, data["size"][1] + 2 * PAD)
    per, strips = [], []
    for k, i in enumerate(data["idx"]):
        if i not in hold:
            continue
        Z, valid, snap, AT = Zs[i]
        real = frames[i]["rgb"]
        imgA, okA = PH.render_view(phh, rig, Z, valid, snap, AT, S, ph["Hm"])
        imgBu, _, _ = SP.render(g, data["viewmat"][k], Kw, wide, bg=(0.16, 0.16, 0.16))
        imgB = cv2.remap(imgBu, back[..., 0], back[..., 1], cv2.INTER_LINEAR)
        okB = data["cls_raw"][k] == SP.IN
        both = okA & okB
        r = {"view": i, "ring": frames[i]["ring"], "A_cover_pct": round(100 * float(okA.mean()), 1), "B_cover_pct": round(100 * float(okB.mean()), 1),
             "both_pct": round(100 * float(both.mean()), 1)}
        if both.sum() > 2000:
            r["A"], r["B"] = round(SP.psnr_gain(imgA, real, both), 2), round(SP.psnr_gain(imgB, real, both), 2)
        if okB.sum() > 2000:
            r["B_own"] = round(SP.psnr_gain(imgB, real, okB), 2)
        per.append(r)
        if out is not None and "A" in r:
            fl = frames[i].get("flip")
            a = np.where(okA[..., None], imgA, 40)
            strips.append((r, upright(real, fl), upright(a, fl), upright(imgB, fl)))
    row["per_view"] = per
    ok = [r for r in per if "A" in r]
    row["A"]["held_psnr"] = round(float(np.mean([r["A"] for r in ok])), 2)
    row["B"]["held_psnr"] = round(float(np.mean([r["B"] for r in ok])), 2)
    row["B"]["held_psnr_own"] = round(float(np.mean([r["B_own"] for r in per if "B_own" in r])), 2)
    row["A"]["held_cover_pct"] = round(float(np.mean([r["A_cover_pct"] for r in per])), 1)
    row["B"]["held_cover_pct"] = round(float(np.mean([r["B_cover_pct"] for r in per])), 1)
    if out is None:
        return row
    # ── 그림(주인공 둘러보기만) ──
    _, repc = SP.train(data, P, np.asarray(look["C"]), steps=max(CURVE), hold=hold, eval_at=CURVE, log=lambda *a: None)
    row["curve"] = repc["curve"]
    fig_photo(ph, out / "01-photo.jpg")
    # 그림 2의 시점: 배운 시점 가운데 구역 안·비어야 함이 함께 보이는 것(구역 안 픽셀이 60%에 가장 가까운 가운데 고리 시점)
    k0 = min((k for k, i in enumerate(data["idx"]) if i not in hold and frames[i]["ring"] == "mid"),
             key=lambda k: abs(float((data["cls"][k] == SP.IN).mean()) - 0.6))
    fig_splat(g, data, k0, frames[data["idx"][k0]].get("flip"), out / "02-splat.jpg")
    fig_held(strips, out / "03-held.jpg")
    fig_curve(row, out / "04-curve.png")
    fig_novel(g, out / "05-novel.jpg")
    (out / "scene.splat").write_bytes(SP.pack(SP.to_site(g, place), unit=1000.0))
    Image.fromarray(np.dstack([ph["rgb"], ph["alpha"]])).save(out / "photo.png")
    return row


def fig_photo(ph: dict, out: Path) -> None:
    fig, ax = plt.subplots(1, 4, figsize=(15, 6.4))
    ext = (ph["y0"], ph["y0"] + ph["rgb"].shape[0] * ph["res"], ph["x0"] + ph["rgb"].shape[1] * ph["res"], ph["x0"])
    show = lambda a: np.transpose(a, (1, 0, 2) if a.ndim == 3 else (1, 0))[::-1]  # noqa: E731  x를 위로, y를 오른쪽으로
    rgb = np.where(ph["alpha"][..., None] > 0, ph["rgb"], 235)
    ax[0].imshow(show(rgb), extent=ext)
    ax[0].set_title("사진 지도(위에서 본 한 장)", fontsize=11, color=INK)
    m = ax[1].imshow(show(ph["Hm"]), extent=ext, cmap="viridis", vmin=0, vmax=80)
    ax[1].set_title("윗면 높이(mm): 책상 0, 물체는 높이 격자", fontsize=11, color=INK)
    fig.colorbar(m, ax=ax[1], shrink=0.6, pad=0.02)
    m = ax[2].imshow(show(ph["views"].astype(float)), extent=ext, cmap="magma", vmin=0, vmax=25)
    ax[2].set_title("칸마다 본 시점 수", fontsize=11, color=INK)
    fig.colorbar(m, ax=ax[2], shrink=0.6, pad=0.02)
    kind = np.full(ph["alpha"].shape + (3,), 235, np.uint8)
    kind[ph["alpha"] > 0] = (62, 106, 225)
    kind[ph["filled"]] = (217, 115, 13)
    ax[3].imshow(show(kind), extent=ext)
    ax[3].set_title("파랑 = 실제로 본 칸, 주황 = 메운 칸, 회색 = 못 본 칸", fontsize=11, color=INK)
    for a in ax:
        a.set_xlabel("y (mm)", color=MUTED)
        a.set_ylabel("x: 팔 앞쪽 (mm)", color=MUTED)
        a.tick_params(colors=MUTED, labelsize=8)
    fig.tight_layout()
    fig.savefig(out, dpi=100)
    plt.close(fig)


def fig_splat(g: dict, data: dict, k: int, flip: bool, out: Path) -> None:
    img, d, al = SP.render(g, data["viewmat"][k], data["K"], data["size"], bg=(0.16, 0.16, 0.16))
    cls = data["cls"][k]
    cc = np.zeros(cls.shape + (3,), np.uint8)
    for v, col in ((SP.IN, (62, 106, 225)), (SP.EMPTY, (60, 60, 60)), (SP.RGB_ONLY, (217, 115, 13)), (0, (200, 40, 40))):
        cc[cls == v] = col
    dep = np.where(data["depth"][k] > 0, data["depth"][k] * 1000.0, np.nan)
    fig, ax = plt.subplots(1, 5, figsize=(19, 3.0))
    ax[0].imshow(upright(data["rgb"][k], flip))
    ax[0].set_title("실제 영상(휨을 편 것)", fontsize=10)
    ax[1].imshow(upright(cc, flip))
    ax[1].set_title("픽셀 구분: 파랑 구역 안 · 짙은 회색 비어야 함\n주황 색만 · 빨강 레이저 둘레(뺌)", fontsize=9)
    ax[2].imshow(upright(dep, flip), cmap="turbo", vmin=120, vmax=450)
    ax[2].set_title("깊이 정답(mm): 삼각측량에 맞춘 깊이", fontsize=10)
    ax[3].imshow(upright(img, flip))
    ax[3].set_title("학습 뒤 그린 것", fontsize=10)
    ax[4].imshow(upright(np.where(al > 0.5, d * 1000.0, np.nan), flip), cmap="turbo", vmin=120, vmax=450)
    ax[4].set_title("그린 깊이(mm)", fontsize=10)
    for a in ax:
        a.axis("off")
    fig.tight_layout()
    fig.savefig(out, dpi=100)
    plt.close(fig)


def fig_held(strips: list, out: Path) -> None:
    pick = [s for s in strips if s[0]["both_pct"] > 30][:3] or strips[:3]
    fig, ax = plt.subplots(len(pick), 3, figsize=(13.5, 2.95 * len(pick)), squeeze=False)
    for r, (info, real, a, b) in enumerate(pick):
        for c, (im, name) in enumerate(((real, f"실제 영상 · 시점 {info['view']}({info['ring']})"), (a, f"A 사진 입히기 · {info['A']} dB (그린 픽셀 {info['A_cover_pct']}%)"),
                                         (b, f"B 스플랫 · {info['B']} dB (구역 안 {info['B_cover_pct']}%)"))):
            ax[r, c].imshow(im)
            ax[r, c].set_title(name, fontsize=10, color=INK)
            ax[r, c].axis("off")
    fig.tight_layout()
    fig.savefig(out, dpi=100)
    plt.close(fig)


def fig_curve(row: dict, out: Path) -> None:
    fig, ax = plt.subplots(1, 2, figsize=(12.5, 4.2))
    c = row["curve"]
    ax[0].plot([p["seconds"] for p in c], [p["held_psnr"] for p in c], "-o", color=BLUE, lw=2, ms=6, label="B 스플랫(걸음 수)")
    for p in c:
        ax[0].annotate(str(p["step"]), (p["seconds"], p["held_psnr"]), textcoords="offset points", xytext=(4, -13), fontsize=8, color=MUTED)
    # A는 왼쪽 그림에 점으로 찍지 않는다: 재는 픽셀이 달라(B는 구역 안 전체, A는 윗면만) 같은 축에 놓으면 틀리게 읽힌다. 걸린 시간만 선으로 보인다
    ax[0].axvline(row["A"]["seconds"], color=ORANGE, lw=1.5, ls="--")
    ax[0].annotate(f"A 사진 입히기는 {row['A']['seconds']}초에 끝난다", (row["A"]["seconds"], c[-1]["held_psnr"]), textcoords="offset points",
                   xytext=(8, -2), fontsize=9, color=INK)
    ax[0].set_xlabel("지도가 나온 뒤 걸린 시간(초)", color=MUTED)
    ax[0].set_ylabel("남겨 둔 시점 PSNR (dB)", color=MUTED)
    ax[0].set_title("B: 배우는 시간 ↔ 품질(구역 안 픽셀 전체, 숫자는 걸음 수)", fontsize=10, color=INK)
    ax[0].set_xlim(0, None)
    per = [r for r in row["per_view"] if "A" in r]
    xs = np.arange(len(per))
    ax[1].plot(xs - 0.08, [r["A"] for r in per], "s", color=ORANGE, ms=8, label="A 사진 입히기")
    ax[1].plot(xs + 0.08, [r["B"] for r in per], "o", color=BLUE, ms=8, label="B 스플랫")
    ax[1].set_xticks(xs)
    ax[1].set_xticklabels([f"{r['view']}\n{r['ring']}" for r in per], fontsize=8)
    ax[1].set_xlabel("남겨 둔 시점(번호, 고리)", color=MUTED)
    ax[1].set_ylabel("PSNR (dB), 두 안이 모두 그린 픽셀에서", color=MUTED)
    ax[1].set_title("시점마다(같은 픽셀)", fontsize=10, color=INK)
    ax[1].legend(frameon=False, fontsize=9)
    for a in ax:
        a.grid(color=GRID, lw=0.6)
        a.tick_params(colors=MUTED)
        for s in ("top", "right"):
            a.spines[s].set_visible(False)
    fig.tight_layout()
    fig.savefig(out, dpi=110)
    plt.close(fig)


def fig_novel(g: dict, out: Path) -> None:
    W, H = 960, 600
    K = np.array([[700.0, 0, W / 2], [0, 700.0, H / 2], [0, 0, 1]])
    views = (("뒤 위에서(둘러본 쪽과 비슷)", (-0.25, 0.0, 0.42), (0.30, 0.0, 0.0), (0, 0, 1)), ("옆에서", (0.25, -0.55, 0.30), (0.25, 0.0, 0.02), (0, 0, 1)),
             ("바로 위에서(둘러보기에 없던 각도)", (0.25, 0.0, 0.9), (0.25, 0.001, 0.0), (1, 0, 0)), ("낮게(둘러보기에 없던 각도)", (0.02, 0.18, 0.10), (0.30, -0.02, 0.02), (0, 0, 1)))
    fig, ax = plt.subplots(1, 4, figsize=(19, 3.4))
    for a, (name, eye, at, up) in zip(ax, views):
        img, _, _ = SP.render(g, look_at(eye, at, up), K, (W, H), bg=(0.86, 0.87, 0.89))
        a.imshow(img)
        a.set_title(name, fontsize=10, color=INK)
        a.axis("off")
    fig.tight_layout()
    fig.savefig(out, dpi=100)
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("scans", nargs="+")
    a = ap.parse_args()
    korean_font()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if a.scans == ["redraw"]:  # 표(data.json)에서 그림 04만 다시 그린다(모델 없이)
        fig_curve(json.loads((out / "data.json").read_text())["scans"][0], out / "04-curve.png")
        return
    rows = []
    for k, s in enumerate(a.scans):
        rows.append(one_scan(Path(s), out if k == 0 else None))
        print(json.dumps({k2: v for k2, v in rows[-1].items() if k2 not in ("per_view", "curve")}, ensure_ascii=False), flush=True)
    (out / "data.json").write_text(json.dumps({"steps": STEPS, "scans": rows}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
