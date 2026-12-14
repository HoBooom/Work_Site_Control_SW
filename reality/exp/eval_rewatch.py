"""화각 칸 다시 보기(ADR 0028) 실물 평가.

실제 둘러보기 영상(관절 자세 그대로, 시점마다 다듬은 자세는 쓰지 않는다 = 실시간과 같다)과 실시간 깊이 모델로
LiveWorld를 돌리되, 지도(map_v2.json의 물체)를 일부러 고쳐 '현장이 바뀐 것'을 만든다.

  same    지도 그대로             → 잡힌 바뀜은 모두 거짓 경보
  remove  지도에서 물체 하나를 뺌  → 실제로 있는 그 물체가 '새로 생김'으로 나와야
  inject  빈 작업대에 가짜 상자    → 그 자리가 '없어짐'으로 나와야(상자 40×40×40mm)

영상 차례는 둘러보기 순서(가까운 → 가운데 → 먼 고리, 밑동 10°씩)이고, 한 장씩 넣으며 바뀜이 쌓이는 것을 본다.
주의: 지도도 같은 영상으로 만들었다. 그래서 same의 거짓 경보는 낙관적이다(다른 둘러보기의 영상으로 잰 것은 --cross).

  Spark: ~/env_depth/bin/python reality/exp/eval_rewatch.py --depth mapanything
  맥(깊이를 받아 둔 뒤): uv run --project sim --with scipy python reality/exp/eval_rewatch.py --depth cache
결과: data/rewatch_eval/<scan>/result.json, 그림 재료(화각 칸 JPEG·높이 PNG·바뀜) snaps/*.json
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import live_world as LW  # noqa: E402

# 20261209-005049-7은 카메라가 멈춰 같은 한 장이 59시점으로 들어간 둘러보기라 뺐다(ADR 0023)
SCANS = ("scan-spider-1-20261208-191601-3", "scan-spider-1-20261209-005931-8", "scan-spider-1-20261209-184019-1")
BOX = (40.0, 40.0, 40.0)  # 가짜 상자 가로·세로·높이 mm


class Ident:
    """밑동 좌표 = 사이트 좌표(평가는 밑동 좌표로만 한다)"""

    R = np.eye(3)
    t = np.zeros(3)

    def to_site(self, P):
        return np.atleast_2d(P).astype(float)

    def to_base(self, P):
        return np.atleast_2d(P).astype(float)


def world_from_map(mp: dict, map_id: str) -> dict:
    """map_v2.json 물체(밑동 좌표 높이 격자) → world 메시지 모양(LW.world_grid가 읽는 것만)"""
    objs = []
    for k, o in enumerate(mp.get("objects") or []):
        item = {"id": f"obj-{k + 1}", "kind": o.get("kind", "object"), "label": o.get("label"),
                "height_mm": float(o.get("height") or 0.0), "footprint_mm": o.get("footprint") or []}
        gr = o.get("grid")
        if gr and gr.get("h"):
            h = np.asarray(gr["h"], float)
            cell = float(gr["cell"])
            item["shape"] = {"origin_mm": [float(gr["x0"]), float(gr["y0"]), 0.0], "u_mm": [cell, 0, 0], "v_mm": [0, cell, 0],
                             "cols": int(h.shape[1]), "rows": int(h.shape[0]), "step_mm": 1.0,
                             "heights": base64.b64encode(np.clip(np.round(h), 0, 255).astype(np.uint8).tobytes()).decode()}
        objs.append(item)
    return {"map_id": map_id, "objects": objs}


def box_obj(cx: float, cy: float, oid: str) -> dict:
    w, d, h = BOX
    fp = [[cx - w / 2, cy - d / 2], [cx + w / 2, cy - d / 2], [cx + w / 2, cy + d / 2], [cx - w / 2, cy + d / 2]]
    return {"id": oid, "kind": "object", "label": "가짜 상자", "height_mm": h, "footprint_mm": fp}


def load_scan(d: Path):
    import recon as RC  # noqa: PLC0415
    views = [json.loads(x) for x in (d / "views.jsonl").read_text().splitlines() if x.strip()]
    mp = json.loads((d / "map_v2.json").read_text())
    rj = mp.get("rig")
    rig = RC.Rig.from_json(rj) if rj and "params" in rj else RC.real_rig(d)
    frames = [v for v in views if v.get("ring") != "home" and v.get("joints_deg") and (d / f"{int(v['seq']):03d}.jpg").exists()]
    return views, mp, rig, frames


def depths_for(d: Path, frames, how: str, fov: float, out: Path) -> dict[int, np.ndarray]:
    """시점마다 실시간 깊이(모델 단위). 한 번 재면 out/depth.npz에 둔다(맥에서 다시 돌릴 때 쓴다)"""
    f = out / "depth.npz"
    if f.exists():
        z = np.load(f)
        got = {int(k[1:]): z[k].astype(np.float32) for k in z.files}
        if all(int(v["seq"]) in got for v in frames):
            return got
    if how == "cache":
        raise SystemExit(f"{f}가 없다: Spark에서 --depth mapanything으로 먼저 잰다")
    import depth as D  # noqa: PLC0415
    model = D.make(how, fov)
    got, ms = {}, []
    for v in frames:
        rgb = np.array(Image.open(d / f"{int(v['seq']):03d}.jpg").convert("RGB"))
        t0 = time.time()
        dd, _K = model(rgb)
        ms.append((time.time() - t0) * 1000.0)
        got[int(v["seq"])] = np.asarray(dd, np.float32)
    if len(ms) > 3:  # 첫 장들은 모델을 데우는 시간이 섞인다
        print(f"  깊이 {how}: 장당 중앙값 {np.median(ms[3:]):.0f}ms (10%~90% {np.percentile(ms[3:], 10):.0f}~{np.percentile(ms[3:], 90):.0f}ms)", flush=True)
        (out / "depth_ms.json").write_text(json.dumps({"model": how, "median_ms": float(np.median(ms[3:])), "p10": float(np.percentile(ms[3:], 10)),
                                                         "p90": float(np.percentile(ms[3:], 90)), "frames": len(ms)}))
    np.savez_compressed(f, **{f"s{k}": v.astype(np.float16) for k, v in got.items()})
    return got


def visible_counts(rig, frames, pts: np.ndarray) -> np.ndarray:
    """점(밑동 mm)마다 몇 시점의 영상 안에 드는가(가림은 따지지 않는다)"""
    n = np.zeros(len(pts), int)
    W, H = rig.size
    for v in frames:
        T = rig.pose(v["joints_deg"])
        Pc = (pts - T[:3, 3]) @ T[:3, :3]
        front = Pc[:, 2] > 30
        uv = rig.project(np.where(front[:, None], Pc, 1.0))
        inside = front & (uv[:, 0] > 20) & (uv[:, 0] < W - 20) & (uv[:, 1] > 20) & (uv[:, 1] < H - 20)
        n += inside
    return n


def edits_for(world: dict, mp: dict, rig, frames, rng) -> list[dict]:
    """빼 볼 물체(대상 + 높이 20mm 넘는 것 둘)와 넣어 볼 빈자리 셋"""
    g = LW.world_grid(world, Ident(), 4.0)
    out = []
    objs = mp.get("objects") or []
    cand = []
    for k, o in enumerate(objs):
        hgt = float(o.get("height") or 0)
        c = np.asarray(o.get("center") or [0, 0], float)
        cells = int((g.obj == k).sum())
        is_t = o.get("kind") == "target"
        # 종이는 지도 쪽 오류(실제로 평평하다)라 빼면 지도가 오히려 맞아진다: 시험감이 아니다
        if "paper" in str(o.get("label") or "") or hgt < 30 or cells < (8 if is_t else 25):
            continue
        if not (60 < c[0] < 480 and np.hypot(*c) < 470):
            continue
        vis = int(visible_counts(rig, frames, np.array([[c[0], c[1], hgt / 2]]))[0])
        if vis < 6:
            continue
        cand.append((o.get("kind") == "target", hgt, k, vis))
    cand.sort(key=lambda t: (not t[0], -t[1]))
    for is_t, hgt, k, vis in cand[:3]:
        out.append({"kind": "remove", "obj": k, "id": f"obj-{k + 1}", "label": objs[k].get("label") or ("대상" if is_t else "이름 없음"),
                    "height_mm": round(hgt, 1), "center": [round(float(x), 1) for x in objs[k]["center"]], "views": vis})
    # 빈 작업대: 둘레 60mm 안에 물체가 없고, 여러 시점이 본 곳
    xs, ys = g.centers()
    from scipy import ndimage  # noqa: PLC0415
    busy = ndimage.binary_dilation(g.E > 3, np.ones((15, 15), bool))
    pick = []
    tries = rng.permutation(np.argwhere(~busy))
    for r, c in tries:
        x, y = float(xs[c]), float(ys[r])
        if not (150 < x < 480 and abs(y) < 320):
            continue
        if any(np.hypot(x - p[0], y - p[1]) < 120 for p in pick):
            continue
        vis = int(visible_counts(rig, frames, np.array([[x, y, 0.0]]))[0])
        if vis < 8:
            continue
        pick.append((x, y, vis))
        if len(pick) == 3:
            break
    for i, (x, y, vis) in enumerate(pick):
        out.append({"kind": "inject", "id": f"fake-{i + 1}", "center": [round(x, 1), round(y, 1)], "views": vis,
                    "height_mm": BOX[2], "label": "가짜 상자"})
    return out


def edit_cells(g: LW.Grid, world: dict, e: dict) -> np.ndarray:
    """그 고침이 바꾼 칸(높이 차가 15mm 넘는 곳)"""
    if e["kind"] == "remove":
        return (g.obj == e["obj"]) & (g.E > 15)
    w2 = dict(world, objects=list(world["objects"]) + [box_obj(*e["center"], e["id"])])
    g2 = LW.world_grid(w2, Ident(), g.cell)
    return (g2.E - g.E) > 15


def run(lw: LW.LiveWorld, world: dict, frames, d: Path, rig, depths, snap_every: int, snaps: list, tag: str):
    """한 조건을 둘러보기 순서로 끝까지. 장마다 바뀜(칸 집합 포함)"""
    lw.map_id = None
    lw.set_world(world)
    per = []
    W, H = rig.size
    for i, v in enumerate(frames):
        seq = int(v["seq"])
        rgb = np.array(Image.open(d / f"{seq:03d}.jpg").convert("RGB"))
        T = rig.pose(v["joints_deg"])
        body = lw.step(rgb, depths[seq], LW.RigCam(rig, rgb.shape[1], rgb.shape[0]), T, int(v.get("ts") or i),
                       pose_source="joints", depth_source="map-anything")
        st = body.get("stats") or {}
        per.append({"seq": seq, "ring": v.get("ring"), "status": body["status"], "seen": (body.get("view") or {}).get("seen", 0),
                    "align_scale": st.get("align_scale"), "align_err_mm": st.get("align_err_mm"), "ms": st.get("ms"),
                    "judged": st.get("judged"), "rise_mm": st.get("rise_mm"), "tiles": st.get("tiles"),
                    "changes": [{"kind": c["kind"], "area": c["area_mm2"], "height": c["height_mm"], "in_view": c["in_view"],
                                 "cells": sorted(c["_cells"])} for c in lw.prev]})
        if snap_every and (i % snap_every == 0 or i == len(frames) - 1):
            snaps.append({"tag": tag, "i": i, "seq": seq, "body": {k: body[k] for k in ("status", "camera", "footprint_mm", "view", "changes", "stats") if k in body}})
    return per


def score(per: list, cells: np.ndarray | None, kind: str | None) -> dict:
    """고친 칸과 겹치는 바뀜 = 맞힘, 안 겹치는 바뀜 = 거짓 경보. 칸은 4mm"""
    E = set(map(tuple, np.argwhere(cells))) if cells is not None else set()
    first_hit, hit_end, fp_area_end, fp_max = None, False, 0.0, 0.0
    loc_err, h_est = None, None
    for i, p in enumerate(per):
        fp = 0.0
        hit = False
        for c in p["changes"]:
            cs = set(map(tuple, c["cells"]))
            ov = len(cs & E)
            if E and c["kind"] == kind and ov >= max(3, 0.2 * min(len(cs), len(E))):
                hit = True
                if i == len(per) - 1:
                    h_est = c["height"]
                    a = np.array(sorted(cs), float).mean(0)
                    b = np.array(sorted(E), float).mean(0)
                    loc_err = float(np.hypot(*(a - b)) * 4.0)
            elif ov == 0:
                fp += c["area"]
        if hit and first_hit is None:
            first_hit = i
        if i == len(per) - 1:
            hit_end, fp_area_end = hit, fp
        fp_max = max(fp_max, fp)
    return {"hit_end": hit_end, "first_hit": first_hit, "fp_area_end_mm2": fp_area_end, "fp_area_max_mm2": fp_max,
            "loc_err_mm": None if loc_err is None else round(loc_err, 1), "height_est_mm": h_est}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scans", default="data/scans")
    ap.add_argument("--ids", nargs="*", default=list(SCANS))
    ap.add_argument("--depth", default="mapanything", help="mapanything(Spark) | depthpro2-s|b|l[-raw](Spark ~/env_dp2) | cache(받아 둔 depth.npz)")
    ap.add_argument("--fov", type=float, default=63.0)
    ap.add_argument("--out", default="data/rewatch_eval")
    ap.add_argument("--snap-every", type=int, default=6)
    ap.add_argument("--cross", action="store_true", help="다른 둘러보기의 지도로 이 영상을 다시 본다(진짜 현장 차이 + 거짓 경보)")
    a = ap.parse_args()
    rng = np.random.default_rng(0)
    allres = {}
    for sid in a.ids:
        d = ROOT / a.scans / sid
        out = ROOT / a.out / sid
        out.mkdir(parents=True, exist_ok=True)
        views, mp, rig, frames = load_scan(d)
        t0 = time.time()
        depths = depths_for(d, frames, a.depth, a.fov, out)
        print(sid, f"시점 {len(frames)} 깊이 {time.time() - t0:.1f}s", flush=True)
        world = world_from_map(mp, sid)
        lw = LW.LiveWorld(Ident())
        g = LW.world_grid(world, Ident(), lw.cfg.cell)
        edits = edits_for(world, mp, rig, frames, rng)
        snaps: list = []
        res = {"scan": sid, "frames": len(frames), "cfg": lw.cfg.__dict__ if hasattr(lw.cfg, "__dict__") else {}, "edits": [], "runs": {}}
        per = run(lw, world, frames, d, rig, depths, a.snap_every, snaps, "same")
        res["runs"]["same"] = {"score": score(per, None, None), "per": per}
        print("  same", res["runs"]["same"]["score"], flush=True)
        for e in edits:
            if e["kind"] == "remove":
                w2 = dict(world, objects=[o for k, o in enumerate(world["objects"]) if k != e["obj"]])
                want = "added"
            else:
                w2 = dict(world, objects=list(world["objects"]) + [box_obj(*e["center"], e["id"])])
                want = "removed"
            cells = edit_cells(g, world, e)
            per = run(lw, w2, frames, d, rig, depths, a.snap_every, snaps, f"{e['kind']}-{e['id']}")
            sc = score(per, cells, want)
            sc["edit_cells"] = int(cells.sum())
            res["edits"].append(e)
            res["runs"][f"{e['kind']}-{e['id']}"] = {"edit": e, "want": want, "score": sc, "per": per,
                                                     "cells": np.argwhere(cells).tolist()}
            print(" ", e["kind"], e["id"], e.get("label"), e["height_mm"], sc, flush=True)
        res["grid"] = {"x0": g.x0, "y0": g.y0, "cell": g.cell, "shape": list(g.E.shape)}
        np.save(out / "E.npy", g.E.astype(np.float16))
        (out / "result.json").write_text(json.dumps(res, ensure_ascii=False))
        (out / "snaps.json").write_text(json.dumps(snaps, ensure_ascii=False))
        allres[sid] = {k: v["score"] for k, v in res["runs"].items()}
    if a.cross and len(a.ids) >= 2:
        # 앞 둘러보기의 지도로 뒤 둘러보기의 영상을 본다
        for wa, fb in zip(a.ids[:-1], a.ids[1:], strict=False):
            _, mpa, _, _ = load_scan(ROOT / a.scans / wa)
            d = ROOT / a.scans / fb
            _, _, rig, frames = load_scan(d)
            depths = depths_for(d, frames, "cache", a.fov, ROOT / a.out / fb)
            lw = LW.LiveWorld(Ident())
            snaps = []
            per = run(lw, world_from_map(mpa, wa), frames, d, rig, depths, a.snap_every, snaps, f"cross-{wa}")
            sc = score(per, None, None)
            print("cross", wa, "→", fb, sc, [(c["kind"], c["area"], c["height"]) for c in per[-1]["changes"]], flush=True)
            (ROOT / a.out / fb / "cross.json").write_text(json.dumps({"world": wa, "score": sc, "per": per, "snaps": snaps}, ensure_ascii=False))
            allres[f"cross {wa}→{fb}"] = sc
    (ROOT / a.out / "summary.json").write_text(json.dumps(allres, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
