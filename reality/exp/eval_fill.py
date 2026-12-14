"""둘러보기 지도(ADR 0020~0022)의 '채우기' 깊이 모델 견주기: MoGe-2(지금) · Depth Pro 2.

지도 만드는 코드는 그대로 두고, 시점마다 저장해 둔 모델 결과(<scan>/cache/NNN.npz)의 깊이 D만 바꾼 둘러보기 폴더를 따로 만들어
같은 코드로 다시 계산한다(대응점·팔 보정·삼각측량·물체 윤곽은 같은 것을 쓴다).

  moge     저장해 둔 그대로(MoGe-2 깊이 + MoGe-2 법선)
  dp2b     Depth Pro 2 B 깊이, 법선은 깊이에서 계산(모델이 법선을 내지 않는다)
  dp2b-n   Depth Pro 2 B 깊이 + MoGe-2 법선(깊이만 바꾼 효과를 따로 본다)

  Spark, 1) 폴더 만들기(Depth Pro 2는 ~/env_dp2):  ~/env_dp2/bin/python reality/exp/eval_fill.py make --variants moge dp2b dp2b-n
         2) 지도 다시 만들고 재기(~/env_depth):    ~/env_depth/bin/python reality/exp/eval_fill.py eval --variants moge dp2b dp2b-n
결과: data/fill_eval/<variant>/<scan>.json(숫자) · <scan>.npz(지도 점·색, 그림용). 그림은 reality/exp/devfig_dp2.py.

재는 것
  held    시점마다 삼각측량 점을 80px 칸의 절반만 써서 깊이를 맞추고, 쓰지 않은 칸의 점에서 앞뒤 오차(mm, %)
  map     맨 책상 부채꼴에서 높이가 ±3mm 안인 점의 몫(devfig_pose.map_stats와 같은 식)
  pin     대상(연결핀, 지름 42.7mm)의 등 높이·단면 RMS(devfig_pose.pin_profile)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
SCANS = ("scan-spider-1-20261208-191601-3", "scan-spider-1-20261209-184019-1")  # 모델 결과를 저장해 둔 둘러보기


def make(a) -> None:
    model = None
    for sid in a.ids:
        src = ROOT / a.scans / sid
        for var in a.variants:
            dst = ROOT / a.out_scans / var / sid
            (dst / "cache").mkdir(parents=True, exist_ok=True)
            for p in sorted(src.glob("*.jpg")):
                q = dst / p.name
                if not q.exists():
                    os.symlink(p, q)
            for n in ("views.jsonl", "matches.npz"):  # matches.npz는 다시 쓰일 수 있어 복사한다
                shutil.copy(src / n, dst / n)
            ms = []
            for p in sorted((src / "cache").glob("*.npz")):
                z = dict(np.load(p, allow_pickle=False))
                if var != "moge":
                    if model is None:
                        import depth as DM  # noqa: PLC0415
                        model = DM.make("depthpro2-b", 50.8)
                    rgb = np.array(Image.open(src / f"{p.stem}.jpg").convert("RGB"))
                    t0 = time.time()
                    d, _K = model(rgb)
                    ms.append((time.time() - t0) * 1000)
                    z["D"] = np.where(d > 0, d, np.nan).astype(np.float16)
                    if var == "dp2b":
                        z["N"] = np.zeros(0, np.int8)
                np.savez_compressed(dst / "cache" / p.name, **z)
            print(sid, var, "시점", len(list((dst / "cache").glob("*.npz"))), f"깊이 장당 {np.median(ms[3:]):.0f}ms" if len(ms) > 3 else "", flush=True)


def held_out(RM, wb, sd, scan: Path) -> dict:
    """삼각측량 점을 80px 칸의 절반으로만 맞추고 나머지 칸의 점으로 잰다(모델의 '모양'이 점 없는 곳까지 맞나)"""
    rng = np.random.default_rng(0)
    rows = []
    for i, f in enumerate(wb.frames):
        p = scan / "cache" / f"{f['seq']:03d}.npz"
        if not p.exists() or i not in sd["sparse"]:
            continue
        D = np.load(p, allow_pickle=False)["D"].astype(np.float32)
        spx, sz = sd["sparse"][i]
        if len(sz) < 400:
            continue
        H, W = D.shape
        cu, cv = (spx[:, 0] // 80).astype(int), (spx[:, 1] // 80).astype(int)
        pick = rng.random((H // 80 + 2, W // 80 + 2)) < 0.5
        fit = pick[cv, cu]
        if fit.sum() < 200 or (~fit).sum() < 100:
            continue
        al = RM.align_depth(D, spx[fit], sz[fit])
        if al is None:
            continue
        Z = al[0].copy()
        RM.align_segments(D, Z, spx[fit], sz[fit], RM.segments(RM.depth_edges(D)))
        u = np.clip(np.round(spx[~fit, 0]).astype(int), 0, W - 1)
        v = np.clip(np.round(spx[~fit, 1]).astype(int), 0, H - 1)
        e = Z[v, u] - sz[~fit]
        ok = np.isfinite(e)
        if ok.sum() < 50:
            continue
        rows.append({"seq": int(f["seq"]), "ring": f.get("ring"), "n": int(ok.sum()), "abs_mm": float(np.median(np.abs(e[ok]))),
                     "p90_mm": float(np.percentile(np.abs(e[ok]), 90)), "abs_pct": float(np.median(np.abs(e[ok]) / sz[~fit][ok]) * 100),
                     "nan_pct": float(100 * (1 - ok.mean()))})

    def agg(rs):
        return {"views": len(rs), "abs_mm": round(float(np.median([r["abs_mm"] for r in rs])), 2), "p90_mm": round(float(np.median([r["p90_mm"] for r in rs])), 1),
                "abs_pct": round(float(np.median([r["abs_pct"] for r in rs])), 2), "worst_view_mm": round(float(np.max([r["abs_mm"] for r in rs])), 1)} if rs else None
    return {"all": agg(rows), **{r: agg([x for x in rows if x["ring"] == r]) for r in ("near", "mid", "far", "high")}, "rows": rows}


def evaluate(a) -> None:
    import devfig_pose as DP  # noqa: PLC0415
    import recon_map as RM  # noqa: PLC0415
    import world as WD  # noqa: PLC0415
    for var in a.variants:
        for sid in a.ids:
            scan = ROOT / a.out_scans / var / sid
            ns = argparse.Namespace(depth="recon", cache=True, prompts=None, save_dir=str(scan.parent), voxel_mm=4.0, radius_mm=520.0, roma="base")
            WD.log = lambda *x: None
            wb = WD.make_builder(ns, WD.BasePlace.load("ship-block", "spider-1"))
            wb.keep_diag, wb.log = True, (lambda *x: None)
            t0 = time.time()
            for v in WD.load_scan(scan):
                wb.add(v)
            sec = time.time() - t0
            P = wb.final["P"]
            tg = next((o for o in wb.final["objects"] if o["kind"] == "target"), None)
            res = {"variant": var, "scan": sid, "seconds": round(sec, 1), "points": int(len(P)), "map": DP.map_stats(P),
                   "objects": len(wb.report["objects"]), "named": [[o["label"], o["height_mm"]] for o in wb.report["objects"] if o["label"]],
                   "unnamed": sum(o["label"] is None for o in wb.report["objects"]), "table_surface": wb.report.get("table_surface"),
                   "snap_pct": round(float(np.mean([g["snap"].sum() / max(1, int(g["valid"].sum())) for g in wb.diag]) * 100), 1),
                   "valid_pct": round(float(np.mean([g["valid"].mean() for g in wb.diag]) * 100), 1)}
            if tg is not None:
                res["pin"] = dict(DP.pin_profile(tg["grid"]), height=round(tg["height"], 1), views=tg["views"], shape_from=tg.get("shape_from"))
            sd = RM.sparse_depths(wb.rig, wb.frames, wb.M)
            res["held"] = held_out(RM, wb, sd, scan)
            out = ROOT / a.out / var
            out.mkdir(parents=True, exist_ok=True)
            (out / f"{sid}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float))
            C = wb.look["C"] if getattr(wb, "look", None) and "C" in wb.look else np.zeros((0, 3), np.uint8)
            objs = [{"kind": o["kind"], "label": o.get("label"), "height": float(o["height"]), "grid": {k: (o["grid"][k].tolist() if hasattr(o["grid"][k], "tolist") else o["grid"][k]) for k in o["grid"]}}
                    for o in wb.final["objects"] if "grid" in o]
            np.savez_compressed(out / f"{sid}.npz", P=P.astype(np.float32), C=np.asarray(C, np.uint8), objects=json.dumps(objs))
            print(var, sid[-10:], json.dumps({k: res[k] for k in ("seconds", "points", "map", "objects", "unnamed", "snap_pct")}, ensure_ascii=False), flush=True)
            print("   핀", json.dumps(res.get("pin", {}), ensure_ascii=False)[:300], flush=True)
            print("   가린 점", json.dumps({k: v for k, v in res["held"].items() if k != "rows"}, ensure_ascii=False), flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["make", "eval"])
    ap.add_argument("--scans", default="data/scans")
    ap.add_argument("--ids", nargs="*", default=list(SCANS))
    ap.add_argument("--variants", nargs="+", default=["moge", "dp2b", "dp2b-n"])
    ap.add_argument("--out-scans", default="data/scans_fill")
    ap.add_argument("--out", default="data/fill_eval")
    a = ap.parse_args()
    (make if a.mode == "make" else evaluate)(a)


if __name__ == "__main__":
    main()
