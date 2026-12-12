"""한 번에 내는 모델(feed-forward)의 가우시안을 시작점으로 썼을 때와 우리 깊이에서 시작했을 때를 같은 시간으로 견준다(ADR 0024의 8번). Spark에서:

  PATH=$HOME/env_depth/bin:/usr/local/cuda/bin:$PATH python reality/exp/chase_ff.py data/scans/<scan_id> --cond ring [--init-npz 모델결과.npz] [--out 결과.json]

--init-npz: 바깥 모델이 낸 가우시안들. 작업대 좌표(m: 밑동 = 원점, z = 위), 배열 means (N,3), scales (N,3), quats (N,4, wxyz), opacities (N,), colors (N,3, 0~1).
            남겨 둘 시점(--cond의 것: data/chase/<이름>/cams.json의 conditions)을 보지 않고 만든 것이어야 한다.
나오는 것: 걸음 0(모델 결과 그대로)·250·500·1000·2000에서 남겨 둔 시점의 화질(배운 시점이 본 자리)과 그때까지 걸린 초. 시작점 셋을 나란히:
  ff     모델 결과에서 시작(늘리기 끔)      dense  우리 깊이에서 촘촘히 시작(늘리기 끔)      map    지도 점에서 시작(지금 방식, 늘리기 켬)"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import splat as SP  # noqa: E402
from devfig_chase import DENSE, conditions  # noqa: E402
from devfig_look import build  # noqa: E402

AT = (250, 500, 1000, 2000)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scan")
    ap.add_argument("--cond", default="ring", choices=("interp", "ring", "sector"))
    ap.add_argument("--init-npz")
    ap.add_argument("--cap", type=int, default=300_000, help="모델 결과가 이보다 많으면 불투명한 것부터 이만큼만 쓴다")
    ap.add_argument("--out")
    a = ap.parse_args()
    wb, _ = build(Path(a.scan))
    look = wb.look
    data = SP.prepare(look["rig"], look["frames"], look["Zs"], look["S"], fill_max_mm=look["fill_max_mm"])
    hold = conditions(look["frames"])[a.cond]
    seen = SP.seen_masks(data, hold)
    P = np.asarray(look["P"], float).copy()
    P[:, 2] += look["S"](P[:, :2])
    C = np.asarray(look["C"])
    res = {"scan": Path(a.scan).name, "cond": a.cond, "held": len([i for i in hold if i in look["Zs"]]), "runs": {}}
    runs = [("dense", dict(DENSE), None), ("map", {}, None)]
    if a.init_npz:
        z = np.load(a.init_npz)
        g0 = {k: np.asarray(z[k], np.float32) for k in ("means", "scales", "quats", "opacities", "colors")}
        g0 = SP.clip_zone(g0)
        if len(g0["means"]) > a.cap:
            keep = np.argsort(-g0["opacities"])[: a.cap]
            g0 = {k: v[keep] for k, v in g0.items()}
        res["ff_count"] = int(len(g0["means"]))
        res["runs"]["ff"] = [{"step": 0, "seconds": 0.0, "count": res["ff_count"], **SP.evaluate(g0, data, hold, near=0.005, seen=seen)}]
        print("ff 그대로", res["runs"]["ff"][0], flush=True)
        runs.insert(0, ("ff", dict(near=0.005, scene_by="depth", densify=False), g0))
    for name, kw, g0 in runs:
        _, rep = SP.train(data, P, C, steps=max(AT), hold=hold, eval_at=AT, eval_seen=seen, init_g=g0, log=lambda *x: None, **kw)
        res["runs"].setdefault(name, []).extend(rep["curve"])
        for c in rep["curve"]:
            print(name, {k: c[k] for k in ("step", "seconds", "count", "held_psnr", "seen_psnr", "seen_ssim", "seen_hole_pct", "held_depth_mm")}, flush=True)
    if a.out:
        Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
