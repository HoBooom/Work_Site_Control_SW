"""화각 칸 다시 보기(ADR 0028)의 개발 기록 그림. 맥에서(Spark의 결과를 받아 둔 뒤):

  rsync -a hb-dgx:welding-hitl/data/rewatch_eval/ data/rewatch_eval/ --exclude depth.npz
  uv run --project sim --with matplotlib python reality/exp/devfig_rewatch.py reality/docs/img/v10 data/rewatch_eval

입력: eval_rewatch.py가 낸 <scan>/result.json · snaps.json · E.npy · frames/*.jpg. 나오는 것:
  01-view-<scan>.jpg   둘러보기 차례로 몇 장: 원본 영상 | 위에서 본 지도(회색) + 지금 화각 칸(컬러) + 화각 테두리 + 바뀜
  02-timeline.png      둘러보기 셋, 장마다: 판단했나(오차 · 기준), 거짓 경보 면적, 가짜 상자·뺀 물체를 처음 잡은 장
  03-cross.jpg         다른 둘러보기의 지도로 본 마지막 장(진짜 현장 차이 + 거짓 경보)
  table.json           그림에 쓴 숫자"""
from __future__ import annotations

import base64
import io
import json
import sys
from pathlib import Path

import matplotlib
import numpy as np
from PIL import Image

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Polygon  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from devfig import GRID, INK, MUTED, korean_font  # noqa: E402

ADDED, REMOVED, VIEW = "#f59e0b", "#e5484d", "#3e6ae1"
EXT = (-120, 560, -560, 560)  # 밑동 x0, x1, y0, y1


def b64img(s: str) -> np.ndarray:
    return np.array(Image.open(io.BytesIO(base64.b64decode(s))))


def screen(a: np.ndarray) -> np.ndarray:
    """격자 [r(y), c(x)] → 화면 [위 = x 큰 쪽, 왼쪽 = y 큰 쪽]"""
    return np.swapaxes(a, 0, 1)[::-1, ::-1]


def top(ax, E: np.ndarray, grid: dict, body: dict | None, title: str) -> None:
    """위에서 본 지도: 물체 높이를 회색으로, 지금 화각 칸을 컬러로, 바뀜 윤곽. x(앞)를 위로"""
    x0, y0, c = grid["x0"], grid["y0"], grid["cell"]
    H, W = E.shape
    g = np.clip(0.9 - E.astype(float) / 160.0, 0.35, 0.9)
    # 화면 위 = +x(팔 앞), 오른쪽 = −y: 밑동에서 앞을 보는 방향. 격자 [r, c]는 x = x0 + c·칸, y = y0 + r·칸
    ax.imshow(screen(g), cmap="gray", vmin=0, vmax=1, extent=(-(y0 + H * c), -y0, x0, x0 + W * c),
              origin="upper", interpolation="nearest")
    if body and body.get("view"):
        v = body["view"]
        rgb = b64img(v["jpeg"]).astype(float) / 255
        hp = b64img(v["height_png"])
        a = np.dstack([rgb, (hp > 0).astype(float)])
        o, u, vv = v["origin_mm"], v["u_mm"], v["v_mm"]
        xs = (o[0], o[0] + u[0] * v["width"])
        ys = (o[1], o[1] + vv[1] * v["height"])
        # 영상 칸 (r, c): x = o.x + c·u, y = o.y + r·v → 화면(가로 −y, 세로 x)
        ax.imshow(screen(a), extent=(-ys[1], -ys[0], xs[0], xs[1]), origin="upper", interpolation="nearest", zorder=2)
    if body and body.get("footprint_mm"):
        fp = np.array(body["footprint_mm"])
        ax.add_patch(Polygon(np.c_[-fp[:, 1], fp[:, 0]], closed=True, fill=False, ec=VIEW, lw=1.0, alpha=0.8, zorder=3))
    for ch in (body or {}).get("changes", []):
        p = np.array(ch["polygon_mm"])
        col = ADDED if ch["kind"] == "added" else REMOVED
        ax.add_patch(Polygon(np.c_[-p[:, 1], p[:, 0]], closed=True, fill=ch["kind"] == "added", fc=col + "66", ec=col, lw=1.4,
                             ls="-" if ch["kind"] == "added" else "--", zorder=4))
        ax.text(-p[:, 1].mean(), p[:, 0].max() + 8, f"{'새로' if ch['kind'] == 'added' else '없어짐'} {ch['height_mm']:.0f}",
                fontsize=6.5, color=INK, ha="center", zorder=5)
    ax.plot([0], [0], marker="s", color=INK, ms=5, zorder=5)
    ax.set_xlim(-EXT[3], -EXT[2])
    ax.set_ylim(EXT[0], EXT[1])
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_title(title, fontsize=8, color=INK, loc="left")


def fig_views(res: dict, snaps: list, E: np.ndarray, frames_dir: Path, tag: str, path: Path) -> list:
    rows = [s for s in snaps if s["tag"] == tag]
    pick = rows[:: max(1, len(rows) // 4)][:4] if len(rows) > 4 else rows
    fig, axs = plt.subplots(2, len(pick), figsize=(3.2 * len(pick), 6.4), dpi=140)
    axs = np.atleast_2d(axs).reshape(2, -1)
    out = []
    for k, s in enumerate(pick):
        f = frames_dir / f"{s['seq']:03d}.jpg"
        if f.exists():
            axs[0, k].imshow(Image.open(f))
        axs[0, k].set_axis_off()
        st = s["body"].get("stats") or {}
        judged = "판단" if st.get("judged") else "판단 쉼"
        axs[0, k].set_title(f"{k + 1}) 시점 {s['seq']} · {judged} · 오차 {st.get('align_err_mm', '—')}mm", fontsize=8, loc="left", color=INK)
        top(axs[1, k], E, res["grid"], s["body"], f"칸 {(s['body'].get('view') or {}).get('seen', 0)} · 바뀜 {len(s['body'].get('changes', []))}")
        out.append({"seq": s["seq"], "judged": st.get("judged"), "err": st.get("align_err_mm"), "rise": st.get("rise_mm"),
                    "changes": [(c["kind"], c["height_mm"], c["area_mm2"]) for c in s["body"].get("changes", [])]})
    fig.suptitle(f"{res['scan'][-17:]} · {tag}: 위 = 손목 카메라 원본, 아래 = 위에서 본 지도(회색) 위에 지금 화각 칸(컬러)·화각 테두리(파랑)·바뀜",
                 x=0.01, ha="left", fontsize=9.5, color=INK)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(path, pil_kwargs={"quality": 88})
    plt.close(fig)
    return out


def fig_timeline(all_res: list, path: Path) -> dict:
    fig, axs = plt.subplots(len(all_res), 1, figsize=(9.5, 2.6 * len(all_res)), dpi=140, sharex=True)
    axs = np.atleast_1d(axs)
    table = {}
    for ax, res in zip(axs, all_res, strict=False):
        per = res["runs"]["same"]["per"]
        n = len(per)
        x = np.arange(n)
        fp = [sum(c["area"] for c in p["changes"]) / 1000 for p in per]
        err = [p["align_err_mm"] if p["align_err_mm"] is not None else np.nan for p in per]
        judged = np.array([bool(p.get("judged")) for p in per])
        ax.bar(x[~judged], [max(fp) * 1.05 + 0.5] * int((~judged).sum()), width=1.0, color=GRID, alpha=0.5, label="판단 쉼(깊이 오차 큼·no_depth)")
        ax.plot(x, fp, color=REMOVED, lw=2, label="지도 그대로일 때 잡힌 바뀜(천 mm², 거짓 경보)")
        hits = []
        for k, r in res["runs"].items():
            if k == "same":
                continue
            fh = r["score"]["first_hit"]
            col = REMOVED if r["want"] == "removed" else ADDED
            if fh is not None and r["score"]["hit_end"]:
                ax.axvline(fh, color=col, lw=1.2, alpha=0.8)
                ax.text(fh + 0.3, max(fp) * 0.9 + 0.3, ("상자" if r["want"] == "removed" else "물체"), fontsize=6.5, color=col, rotation=90, va="top")
            hits.append({"run": k, **{kk: r["score"][kk] for kk in ("hit_end", "first_hit", "loc_err_mm", "height_est_mm", "fp_area_end_mm2")}})
        rings = [p["ring"] for p in per]
        for i in range(1, n):
            if rings[i] != rings[i - 1]:
                ax.axvline(i - 0.5, color=INK, lw=0.6, ls="--", alpha=0.5)
                ax.text(i, -0.12, rings[i], transform=ax.get_xaxis_transform(), fontsize=6.5, color=MUTED)
        ax.set_title(res["scan"][-17:], fontsize=9, loc="left", color=INK)
        ax.set_ylabel("천 mm²", fontsize=7.5, color=MUTED)
        ax.tick_params(labelsize=7)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
        table[res["scan"]] = {"frames": n, "judged_share": round(float(judged.mean()), 2), "fp_end_mm2": fp[-1] * 1000,
                              "err_median_mm": float(np.nanmedian(err)), "runs": hits}
    h1, l1 = axs[0].get_legend_handles_labels()
    fig.legend(h1, l1, frameon=False, fontsize=7.5, loc="upper left", bbox_to_anchor=(0.01, 0.965), ncol=2)
    axs[-1].set_xlabel("둘러보기 차례(장)", fontsize=8, color=MUTED)
    fig.suptitle("장마다: 회색 = 판단을 쉰 장, 빨간 선 = 거짓 경보 면적, 세로선 = 가짜 상자(빨강)·뺀 물체(주황)를 처음 잡은 장",
                 x=0.01, ha="left", y=0.995, fontsize=9.5, color=INK)
    fig.tight_layout(rect=(0, 0, 1, 0.92))
    fig.savefig(path)
    plt.close(fig)
    return table


def main():
    out = Path(sys.argv[1])
    src = Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    korean_font()
    table = {"views": {}, "cross": {}}
    all_res = []
    for d in sorted(p for p in src.iterdir() if (p / "result.json").exists()):
        res = json.loads((d / "result.json").read_text())
        snaps = json.loads((d / "snaps.json").read_text())
        E = np.load(d / "E.npy").astype(float)
        all_res.append(res)
        inj = next((k for k in res["runs"] if k.startswith("inject")), "same")
        table["views"][res["scan"]] = fig_views(res, snaps, E, d / "frames", inj, out / f"01-view-{res['scan'][-10:]}.jpg")
        if (d / "cross.json").exists():
            cr = json.loads((d / "cross.json").read_text())
            last = cr["snaps"][-1] if cr["snaps"] else None
            fig, axs = plt.subplots(1, 2, figsize=(7.2, 4.0), dpi=140)
            f = d / "frames" / f"{last['seq']:03d}.jpg" if last else None
            if f and f.exists():
                axs[0].imshow(Image.open(f))
            axs[0].set_axis_off()
            axs[0].set_title(f"{res['scan'][-17:]} 마지막 장", fontsize=8, loc="left")
            top(axs[1], E, res["grid"], dict(last["body"], view=None) if last else None, f"지도 = {cr['world'][-17:]}")
            fig.tight_layout()
            fig.savefig(out / f"03-cross-{res['scan'][-10:]}.jpg", pil_kwargs={"quality": 88})
            plt.close(fig)
            table["cross"][res["scan"]] = {"world": cr["world"], "score": cr["score"],
                                           "changes": [(c["kind"], c["area"], c["height"]) for c in cr["per"][-1]["changes"]]}
    table["timeline"] = fig_timeline(all_res, out / "02-timeline.png")
    (out / "table.json").write_text(json.dumps(table, ensure_ascii=False, indent=1))
    print(json.dumps(table["timeline"], ensure_ascii=False, indent=1)[:3000])


if __name__ == "__main__":
    main()
