"""개발 기록 그림과 표(ADR 0021). 저장해 둔 둘러보기 한 건을 캐시로 다시 돌려, 단계마다 '처리된 영상'과 숫자(JSON)를 낸다.
Spark에서(모델 결과는 data/scans/<scan>/cache에 있어 모델을 다시 돌리지 않는다):

  ~/env_depth/bin/python reality/exp/devfig.py data/scans/<scan_id> reality/docs/img/v3

나오는 것: 01-pipeline.jpg(한 시점이 거치는 여덟 단계), 02-edge.jpg(책상 끝 시점: 식 하나 ↔ 면마다), 03-normal.jpg(가까운 시점: 법선 규칙 ↔ 면 규칙),
04-snap.png(시점마다 작업대에 붙은 몫), 05-map.jpg(작업대 휨과 완성 지도), 06-objects.png(대상 모양과 이름 투표), data.json(표)"""
import argparse
import json
import math
import sys
from pathlib import Path

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import recon_map as RM  # noqa: E402
import world as WD  # noqa: E402

INK, MUTED, BLUE, ORANGE, GRID = "#171a20", "#5c5e62", "#3e6ae1", "#d9730d", "#d0d1d2"


def korean_font() -> None:
    have = {f.name for f in font_manager.fontManager.ttflist}
    for name in ("NanumGothic", "Noto Sans CJK KR", "Noto Sans KR", "NanumBarunGothic", "UnDotum", "Noto Sans CJK JP"):
        if name in have:
            plt.rcParams["font.family"] = name
            break
    plt.rcParams["axes.unicode_minus"] = False


def build(scan: Path):
    a = argparse.Namespace(depth="recon", cache=True, prompts=None, save_dir=str(scan.parent), voxel_mm=4.0, radius_mm=520.0, roma="base")
    WD.log = lambda *x: None
    wb = WD.make_builder(a, WD.BasePlace.load("ship-block", "spider-1"))
    wb.keep_diag, wb.log = True, (lambda *x: None)
    for v in WD.load_scan(scan):
        wb.add(v)
    return wb


class View:
    """한 시점의 재료: 영상, 삼각측량 점, 모델 깊이, 맞춘 결과. 그림은 바로 세워(실물 카메라는 180° 돌아 달렸다) 보여 준다"""

    def __init__(self, wb, sd, scan: Path, rays, seq: int):
        self.g = next(g for g in wb.diag if g["seq"] == seq)
        self.i, self.seq, self.ring = self.g["i"], seq, self.g["ring"]
        self.f = wb.frames[self.i]
        self.flip = bool(self.f.get("flip"))
        self.spx, self.sz = sd["sparse"][self.i]
        self.AT = wb.A @ sd["T"][self.i]
        Ps = (wb.rig.rays(self.spx) * self.sz[:, None]) @ self.AT[:3, :3].T + self.AT[:3, 3]
        self.sh = Ps[:, 2] - wb.S(Ps[:, :2])
        z = np.load(scan / "cache" / f"{seq:03d}.npz", allow_pickle=False)
        self.D = z["D"].astype(np.float32)
        self.N = z["N"].astype(np.float32) / 127.0
        self.wb, self.rays = wb, rays
        self.H, self.W = self.D.shape

    def up(self, img):
        return img[::-1, ::-1] if self.flip else img

    def upx(self, px):
        return np.stack([self.W - 1 - px[:, 0], self.H - 1 - px[:, 1]], 1) if self.flip else px

    def height(self, Z):
        Pi = (self.rays * Z[..., None]) @ self.AT[:3, :3].T + self.AT[:3, 3]
        return Pi[..., 2] - self.wb.S(Pi[..., :2])

    def global_only(self):
        near = self.sz < 1.3 * self.wb.fill_max_mm
        al = RM.align_depth(self.D, self.spx[near], self.sz[near]) if near.sum() >= 200 else None
        return (al or RM.align_depth(self.D, self.spx, self.sz))[0]


def off(ax, title):
    ax.set_title(title, fontsize=11, color=INK, loc="left")
    ax.axis("off")


def fig_pipeline(v: View, out: Path) -> None:
    g = v.g
    fig, ax = plt.subplots(2, 4, figsize=(20, 7.6))
    ax[0, 0].imshow(v.up(v.f["rgb"]))
    off(ax[0, 0], f"① 팔 카메라 영상 (시점 {v.seq}, {v.ring} 고리)")
    ax[0, 1].imshow(v.up(v.f["rgb"]), alpha=0.45)
    p = v.upx(v.spx[::5])
    sc = ax[0, 1].scatter(p[:, 0], p[:, 1], c=np.clip(v.sh[::5], -30, 60), s=1.2, cmap="turbo", vmin=-30, vmax=60)
    plt.colorbar(sc, ax=ax[0, 1], fraction=0.035, label="높이 mm")
    off(ax[0, 1], f"② 삼각측량 점 {len(v.sz):,}개 (RoMa v2 대응점 + 팔 자세)")
    im = ax[0, 2].imshow(v.up(v.D), cmap="viridis")
    plt.colorbar(im, ax=ax[0, 2], fraction=0.035, label="모델 단위")
    off(ax[0, 2], "③ MoGe-2 한 장 깊이 (길이 단위 없음)")
    Z = np.where(np.isfinite(g["Z"]), g["Z"], np.nan)
    im = ax[0, 3].imshow(v.up(Z), cmap="viridis", vmin=100, vmax=600)
    plt.colorbar(im, ax=ax[0, 3], fraction=0.035, label="mm")
    off(ax[0, 3], f"④ ②에 맞춘 깊이 (남은 오차 {g['fit']['resid_pct']}%)")
    lab = g["lab"].astype(float)
    rng = np.random.default_rng(1)
    lut = rng.uniform(0.25, 1.0, (int(lab.max()) + 2, 3))
    lut[0] = 0
    ax[1, 0].imshow(v.up(lut[g["lab"]]))
    off(ax[1, 0], f"⑤ 조각 {int(lab.max())}개 (깊이·법선이 꺾이는 곳에서 끊는다)")
    ax[1, 1].imshow(v.up(v.f["rgb"]))
    for d in g["dets"]:
        m = v.up(d["mask"])
        ax[1, 1].contour(m, levels=[0.5], colors=[BLUE], linewidths=1.2)
        ys, xs = np.nonzero(m)
        if len(xs):
            t = f"{d['label']} {d['score']:.2f}" + (f"\n2등 {d['alt']} {d['alt_score']:.2f}" if d.get("alt") else "")
            ax[1, 1].text(xs.mean(), ys.min() - 6, t, color="white", fontsize=8, ha="center", va="bottom",
                          bbox={"facecolor": BLUE, "edgecolor": "none", "pad": 1.5, "alpha": 0.85})
    off(ax[1, 1], f"⑥ 글로 찾은 물체 {len(g['dets'])}개와 윤곽 (Grounding DINO → SAM 2.1)")
    h = np.where(g["valid"], g["h"], np.nan)
    im = ax[1, 2].imshow(v.up(h), cmap="turbo", vmin=-30, vmax=60)
    plt.colorbar(im, ax=ax[1, 2], fraction=0.035, label="높이 mm")
    off(ax[1, 2], "⑦ 작업대에서의 높이 (윤곽 안 다시 맞춘 뒤)")
    show = np.where(g["snap"], 0.0, h)
    im = ax[1, 3].imshow(v.up(show), cmap="turbo", vmin=-30, vmax=60)
    ax[1, 3].contour(v.up(g["snap"]), levels=[0.5], colors="white", linewidths=0.5)
    plt.colorbar(im, ax=ax[1, 3], fraction=0.035, label="높이 mm")
    off(ax[1, 3], f"⑧ 작업대로 붙인 뒤 (유효 픽셀의 {g['snap'].sum() / max(1, g['valid'].sum()) * 100:.0f}%를 높이 0으로)")
    plt.tight_layout()
    plt.savefig(out, dpi=60, pil_kwargs={"quality": 82})
    plt.close()


def fig_edge(v: View, out: Path) -> dict:
    g = v.g
    Z0 = v.global_only()
    h0 = np.where(np.isfinite(Z0) & (Z0 < v.wb.fill_max_mm), v.height(Z0), np.nan)
    h1 = np.where(g["valid"] | g["snap"], g["h"], np.nan)
    fig, ax = plt.subplots(1, 4, figsize=(20, 4.0))
    ax[0].imshow(v.up(v.f["rgb"]))
    off(ax[0], f"책상 끝 시점 {v.seq}: 책상(왼쪽)과 그 아래 의자")
    ax[1].imshow(v.up(v.f["rgb"]), alpha=0.4)
    p = v.upx(v.spx[::5])
    sc = ax[1].scatter(p[:, 0], p[:, 1], c=np.clip(v.sh[::5], -80, 80), s=1.2, cmap="coolwarm", vmin=-80, vmax=80)
    plt.colorbar(sc, ax=ax[1], fraction=0.035, label="높이 mm")
    off(ax[1], "삼각측량 점: 책상은 0, 의자는 −300mm")
    for a, h, t in ((ax[2], h0, "화면 전체를 식 하나로 맞춤 (전)"), (ax[3], h1, "깊이가 끊긴 면마다 따로 맞춤 (후)")):
        im = a.imshow(v.up(h), cmap="coolwarm", vmin=-80, vmax=80)
        plt.colorbar(im, ax=a, fraction=0.035, label="높이 mm")
        off(a, t)
    plt.tight_layout()
    plt.savefig(out, dpi=60, pil_kwargs={"quality": 82})
    plt.close()
    u, w = np.clip(v.spx[:, 0].astype(int), 0, v.W - 1), np.clip(v.spx[:, 1].astype(int), 0, v.H - 1)
    desk = np.abs(v.sh) < 8
    return {"seq": v.seq, "desk_anchors": int(desk.sum()),
            "desk_height_before_mm": [round(float(x), 1) for x in np.nanpercentile(h0[w[desk], u[desk]], [10, 50, 90])],
            "desk_height_after_mm": [round(float(x), 1) for x in np.nanpercentile(g["h"][w[desk], u[desk]], [10, 50, 90])],
            "segments": g["fit"].get("segments")}


def old_snap(v: View) -> np.ndarray:
    return RM.flat_on_table(v.g["h"], v.g["ndot"], v.spx, v.sh) & v.g["valid"]


def fig_normal(v: View, out: Path) -> dict:
    g = v.g
    ang = np.degrees(np.arccos(np.clip(g["ndot"], -1, 1)))
    old = old_snap(v)
    fig, ax = plt.subplots(1, 4, figsize=(20, 4.0))
    ax[0].imshow(v.up(v.f["rgb"]))
    off(ax[0], f"가까운 시점 {v.seq}: 거의 다 작업대")
    im = ax[1].imshow(v.up(np.where(g["valid"], ang, np.nan)), cmap="magma", vmin=0, vmax=40)
    plt.colorbar(im, ax=ax[1], fraction=0.035, label="°")
    off(ax[1], f"모델 법선과 작업대 법선의 각 (중앙값 {np.nanmedian(ang[g['valid']]):.0f}°)")
    for a, m, t in ((ax[2], old, "픽셀마다 '법선 15° 안' (전)"), (ax[3], g["snap"], "조각에 면을 맞춰 판정 (후)")):
        a.imshow(v.up(v.f["rgb"]), alpha=0.35)
        a.imshow(v.up(np.where(m, 1.0, np.nan)), cmap="winter", vmin=0, vmax=1, alpha=0.6)
        off(a, f"{t}: {m.sum() / max(1, g['valid'].sum()) * 100:.0f}%가 작업대")
    plt.tight_layout()
    plt.savefig(out, dpi=60, pil_kwargs={"quality": 82})
    plt.close()
    return {"seq": v.seq, "normal_angle_deg": [round(float(x), 1) for x in np.nanpercentile(ang[g["valid"]], [10, 50, 90])],
            "snap_old_pct": round(old.sum() / max(1, g["valid"].sum()) * 100, 1), "snap_new_pct": round(g["snap"].sum() / max(1, g["valid"].sum()) * 100, 1)}


def fig_snap(rows: list[dict], out: Path) -> None:
    fig, ax = plt.subplots(figsize=(11, 3.6))
    x = [r["seq"] for r in rows]
    ax.plot(x, [r["snap_old_pct"] for r in rows], color=MUTED, lw=2, label="전: 픽셀마다 법선 15°")
    ax.plot(x, [r["snap_new_pct"] for r in rows], color=BLUE, lw=2, label="후: 면마다 맞추고 조각의 면으로 판정")
    for ring, c in (("near", "#f4f4f4"), ("mid", "#ffffff"), ("far", "#f4f4f4")):
        xs = [r["seq"] for r in rows if r["ring"] == ring]
        if xs:
            ax.axvspan(min(xs) - 0.5, max(xs) + 0.5, color=c, zorder=0)
            ax.text((min(xs) + max(xs)) / 2, 101, {"near": "가까운 고리", "mid": "가운데 고리", "far": "먼 고리"}[ring], ha="center", va="bottom", fontsize=9, color=MUTED)
    ax.set_ylim(0, 100)
    ax.set_xlabel("시점 번호 (밑동 −90° → +90°를 고리마다)", color=MUTED)
    ax.set_ylabel("채운 픽셀 가운데 작업대로 붙은 몫 %", color=MUTED)
    ax.grid(axis="y", color=GRID, lw=0.6)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=2, fontsize=9)
    plt.tight_layout()
    plt.savefig(out, dpi=110, bbox_inches="tight")
    plt.close()


def fig_map(wb, out: Path) -> None:
    P = wb.final["P"]
    S = wb.S
    fig, ax = plt.subplots(1, 2, figsize=(13, 6.2))
    gh, gw = S.g.shape
    ext = [S.x0, S.x0 + gw * S.cell, S.y0, S.y0 + gh * S.cell]
    occ = np.zeros((gh, gw), bool)  # 지도 점이 있는 칸(과 그 이웃)만 보여 준다: 점이 없는 곳의 면은 바깥으로 뻗은 값이다
    ci = np.clip(((P[:, 0] - S.x0) / S.cell).astype(int), 0, gw - 1)
    ri = np.clip(((P[:, 1] - S.y0) / S.cell).astype(int), 0, gh - 1)
    occ[ri, ci] = True
    occ[1:] |= occ[:-1].copy()
    occ[:-1] |= occ[1:].copy()
    occ[:, 1:] |= occ[:, :-1].copy()
    occ[:, :-1] |= occ[:, 1:].copy()
    im = ax[0].imshow(np.where(occ, S.g, np.nan), origin="lower", extent=ext, cmap="coolwarm", vmin=-10, vmax=10)
    plt.colorbar(im, ax=ax[0], fraction=0.04, label="mm")
    ax[0].set_title("작업대 면의 느린 휨 (삼각측량으로 잰 것, 지도에서 뺀다)", fontsize=11, loc="left")
    h = P[:, 2]
    col = np.full(len(P), 0.0)
    order = np.argsort(h)
    sc = ax[1].scatter(P[order, 0], P[order, 1], c=np.clip(h[order], -15, 50), s=0.5, cmap="turbo", vmin=-15, vmax=50)
    plt.colorbar(sc, ax=ax[1], fraction=0.04, label="높이 mm")
    del col
    for r, ls in ((380, ":"), (540, "--")):
        t = np.linspace(0, 2 * math.pi, 200)
        ax[1].plot(r * np.cos(t), r * np.sin(t), ls, color=MUTED, lw=1)
    ax[1].set_title("완성 지도 (위에서). 점선 380mm부터 안개, 파선 540mm에서 사라짐", fontsize=11, loc="left")
    for a in ax:
        a.set_aspect("equal")
        a.set_xlabel("x mm (밑동 좌표)")
        a.set_ylabel("y mm")
        a.set_xlim(-560, 560)
        a.set_ylim(-560, 560)
    plt.tight_layout()
    plt.savefig(out, dpi=70, pil_kwargs={"quality": 85})
    plt.close()


def fig_objects(wb, out: Path) -> dict:
    objs = wb.final["objects"]
    pin = next((o for o in objs if o["kind"] == "target" and o.get("grid")), None)
    named = [o for o in objs if o.get("votes")]
    fig, ax = plt.subplots(1, 3, figsize=(17, 4.4), gridspec_kw={"width_ratios": [1.5, 1, 1.5]})
    info: dict = {}
    if pin is not None:
        g = pin["grid"]
        hh = np.where(g["h"] > 0, g["h"], np.nan)
        if hh.shape[0] > hh.shape[1]:
            hh = hh.T
        im = ax[0].imshow(hh, origin="lower", cmap="turbo", vmin=0, vmax=50, extent=[0, hh.shape[1] * g["cell"], 0, hh.shape[0] * g["cell"]])
        plt.colorbar(im, ax=ax[0], fraction=0.03, label="높이 mm")
        ax[0].set_title(f"대상(연결핀)의 높이 격자: {hh.shape[1]}×{hh.shape[0]}칸, 칸 {g['cell']:.0f}mm", fontsize=11, loc="left")
        ax[0].set_xlabel("길이 방향 mm")
        ax[0].set_ylabel("폭 방향 mm")
        n = hh.shape[1]
        prof = np.nanmedian(hh[:, int(n * 0.2):int(n * 0.8)], axis=1)
        y = (np.arange(len(prof)) + 0.5) * g["cell"]
        c = float(np.nansum(y * np.nan_to_num(prof)) / max(1e-9, np.nansum(np.nan_to_num(prof))))
        ax[1].plot(y - c, prof, color=BLUE, lw=2, marker="o", ms=4, label="지도")
        t = np.linspace(-21.35, 21.35, 80)
        ax[1].plot(t, 21.35 + np.sqrt(np.maximum(0, 21.35 ** 2 - t ** 2)), color=MUTED, lw=2, label="실제 몸통 (지름 42.7mm)")
        ax[1].set_title("가로로 자른 모양", fontsize=11, loc="left")
        ax[1].set_xlabel("가운데에서 mm")
        ax[1].set_ylabel("높이 mm")
        ax[1].set_ylim(0, 55)
        ax[1].grid(color=GRID, lw=0.6)
        ax[1].legend(frameon=False, fontsize=9, loc="lower center")
        for s in ("top", "right"):
            ax[1].spines[s].set_visible(False)
        wide = np.nan_to_num(prof) > 20
        info = {"cells": [int(hh.shape[1]), int(hh.shape[0])], "length_mm": round(float((np.nan_to_num(np.nanmax(hh, axis=0)) > 20).sum() * g["cell"]), 0),
                "width_at_half_mm": round(float(wide.sum() * g["cell"]), 0), "top_profile_mm": [round(float(x), 1) for x in np.nan_to_num(prof)],
                "height_mm": round(float(pin["height"]), 1)}
    names = [f"{'대상' if o['kind'] == 'target' else o['label']} ({o['views']}시점)" for o in named]
    left = np.zeros(len(named))
    palette = [BLUE, "#8e8e8e", "#c9c9c9", "#e2e2e2"]
    for k in range(3):
        vals, labs = [], []
        for o in named:
            vs = sorted(o["votes"].items(), key=lambda kv: -kv[1])
            tot = sum(o["votes"].values())
            vals.append(vs[k][1] / tot * 100 if k < len(vs) else 0.0)
            labs.append(vs[k][0] if k < len(vs) else "")
        ax[2].barh(names, vals, left=left, color=palette[k], edgecolor="white", linewidth=2, height=0.62)
        for i, (x, lb) in enumerate(zip(vals, labs)):
            if x > 9:
                ax[2].text(left[i] + x / 2, i, f"{lb} {x:.0f}%", ha="center", va="center", fontsize=8, color="white" if k == 0 else INK)
        left += np.array(vals)
    ax[2].axvline(55, color=ORANGE, lw=1.2, ls="--")
    ax[2].text(55, len(named) - 0.45, "이름을 붙이는 문턱 55%", color=ORANGE, fontsize=8, ha="center", va="bottom")
    ax[2].set_xlim(0, 100)
    ax[2].invert_yaxis()
    ax[2].set_title("물체마다 시점들의 이름 투표 (1·2·3등의 몫)", fontsize=11, loc="left")
    ax[2].set_xlabel("점수 몫 %")
    for s in ("top", "right"):
        ax[2].spines[s].set_visible(False)
    plt.tight_layout()
    plt.savefig(out, dpi=90)
    plt.close()
    return info


def holdout(wb, sd, scan: Path, rays) -> dict:
    """윤곽 안 다시 맞추기 실험: 윤곽 안 삼각측량 점의 반으로 맞추고 나머지 반으로 앞뒤 오차를 잰다"""
    rows = []
    for g in wb.diag:
        v = View(wb, sd, scan, rays, g["seq"])
        Z = v.global_only().copy()
        edges = RM.depth_edges(v.D)
        RM.align_segments(v.D, Z, v.spx, v.sz, RM.segments(edges))
        for d in g["dets"]:
            r = RM.refine_in_mask(Z.copy(), d["mask"], v.spx, v.sz, holdout=True)
            if r and "held_before_pct" in r:
                u, w = np.clip(v.spx[:, 0].astype(int), 0, v.W - 1), np.clip(v.spx[:, 1].astype(int), 0, v.H - 1)
                zin = float(np.median(v.sz[d["mask"][w, u]]))
                rows.append({"label": d["label"], "n": r["n"], "before": r["held_before_pct"], "after": r["held_after_pct"], "corr": r["corr_pct"], "z_mm": zin})
    by: dict = {}
    for r in rows:
        by.setdefault(r["label"], []).append(r)

    def agg(rs):
        return {"masks": len(rs), "before_pct": round(float(np.median([r["before"] for r in rs])), 2), "after_pct": round(float(np.median([r["after"] for r in rs])), 2),
                "before_mm": round(float(np.median([r["before"] * r["z_mm"] / 100 for r in rs])), 1), "after_mm": round(float(np.median([r["after"] * r["z_mm"] / 100 for r in rs])), 1),
                "worse": int(sum(r["after"] > r["before"] + 0.2 for r in rs))}
    big = [r for r in rows if abs(r["corr"]) >= 2.0]
    return {"all": agg(rows) if rows else None, "corrected_2pct_or_more": agg(big) if big else None,
            "by_label": {k: agg(v) for k, v in sorted(by.items(), key=lambda kv: -len(kv[1]))}}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("scan")
    ap.add_argument("out")
    ap.add_argument("--mid", type=int, default=30)
    ap.add_argument("--edge", type=int, default=15)
    ap.add_argument("--near", type=int, default=4)
    a = ap.parse_args()
    korean_font()
    scan, out = Path(a.scan), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    wb = build(scan)
    sd = RM.sparse_depths(wb.rig, wb.frames, wb.M)
    W, H = wb.rig.size
    vs, us = np.mgrid[0:H, 0:W]
    rays = wb.rig.rays(np.stack([us.ravel(), vs.ravel()], 1).astype(float)).reshape(H, W, 3)
    data: dict = {"scan": scan.name, "report": wb.report}
    fig_pipeline(View(wb, sd, scan, rays, a.mid), out / "01-pipeline.jpg")
    data["edge"] = fig_edge(View(wb, sd, scan, rays, a.edge), out / "02-edge.jpg")
    data["normal"] = fig_normal(View(wb, sd, scan, rays, a.near), out / "03-normal.jpg")
    rows = []
    for g in wb.diag:
        v = View(wb, sd, scan, rays, g["seq"])
        val = max(1, int(g["valid"].sum()))
        ang = np.degrees(np.arccos(np.clip(g["ndot"][g["valid"]], -1, 1)))
        rows.append({"seq": g["seq"], "ring": g["ring"], "valid_pct": round(float(g["valid"].mean()) * 100, 0),
                     "snap_old_pct": round(old_snap(v).sum() / val * 100, 1), "snap_new_pct": round(g["snap"].sum() / val * 100, 1),
                     "normal_deg": round(float(np.nanmedian(ang)), 1) if len(ang) else None, "resid_pct": g["fit"]["resid_pct"],
                     "seg_shift_pct": [s["shift_pct"] for s in g["fit"].get("segments", [])], "table": [s["as"] for s in g["segments"]]})
    data["views"] = rows
    fig_snap(rows, out / "04-snap.png")
    fig_map(wb, out / "05-map.jpg")
    data["pin"] = fig_objects(wb, out / "06-objects.png")
    data["holdout"] = holdout(wb, sd, scan, rays)
    (out / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=1, default=float))
    print(json.dumps({k: data[k] for k in ("edge", "normal", "pin", "holdout")}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
