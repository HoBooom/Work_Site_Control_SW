"""실험 3: 실제 깊이 모델(sim/depth_models.py가 만든 pred/<모델>/)로 지도를 쌓아 이음선 오차를 잰다(ADR 0017).

Spark에서 돈다(numpy·pillow만). 기록 폴더마다 pred/ 아래 모델을 모두 찾아, 배율 맞추기(none·laser·laser+plane·oracle)와 자세(true·bel)를 바꿔 평가한다.
깊이 정답으로 쌓은 값(상한)도 같은 표에 넣는다.

  python sim/exp_depth_models.py data/scans/* --out sim/results/depth_models.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from eval_map import evaluate, evaluate_vote  # noqa: E402


# 기록 이름: (서보 σ 도, 핸드-아이 도, mm). cal = 실험 1이 요구한 만큼 보정한 팔
RECORD_NAMES = {(0.0, 0.0, 0.0): "clean", (0.25, 1.0, 2.0): "arm", (0.1, 0.5, 1.0): "cal"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("scans", nargs="+")
    ap.add_argument("--out", default=str(HERE / "results" / "depth_models.json"))
    a = ap.parse_args()
    rows, infos = [], {}
    for s in a.scans:
        scan = Path(s)
        if not (scan / "meta.json").exists():
            continue
        meta = json.loads((scan / "meta.json").read_text())
        nz = meta["noise"]
        record = RECORD_NAMES.get((nz["servo_deg"], nz["handeye_deg"], nz["handeye_mm"]),
                                  f"servo{nz['servo_deg']}-he{nz['handeye_deg']}/{nz['handeye_mm']}")
        poses = ("true", "bel") if record != "clean" else ("true",)
        conds = [("gt", "none")]
        for d in sorted((scan / "pred").glob("*/")) if (scan / "pred").exists() else []:
            if (d / "info.json").exists():
                infos.setdefault(d.name, []).append(json.loads((d / "info.json").read_text()))
            conds += [(str(d), "none"), (str(d), "laser"), (str(d), "laser+plane"), (str(d), "oracle")]
        for pose in poses:  # 깊이 없이 여러 시점 투표
            r = evaluate_vote(scan, pose)
            r.update(record=record, model="vote")
            rows.append(r)
            print(f"{scan.name:18s} {'vote':18s} {pose:4s} {'-':5s} 이음선 {r.get('seam_median_mm', float('nan')):6.2f}mm", flush=True)
        for depth, scale in conds:
            for pose in poses:
                r = evaluate(scan, depth, pose, scale)
                r.update(record=record, model="gt" if depth == "gt" else Path(depth).name)
                rows.append(r)
                print(f"{scan.name:18s} {r['model']:18s} {pose:4s} {scale:5s} 이음선 {r.get('seam_median_mm', float('nan')):6.2f}mm  "
                      f"깊이 {r.get('depth_metrics', {}).get('abs_mm', float('nan')):6.2f}mm", flush=True)
    table = []
    keys = sorted({(r["scene"], r["record"], r["pose"], r["model"], r["scale"]) for r in rows})
    for scene, record, pose, model, scale in keys:
        rs = [r for r in rows if (r["scene"], r["record"], r["pose"], r["model"], r["scale"]) == (scene, record, pose, model, scale)]
        ms = [r["seam_median_mm"] for r in rs if "seam_median_mm" in r]
        dm = [r["depth_metrics"] for r in rs if "depth_metrics" in r]
        table.append({"scene": scene, "record": record, "pose": pose, "model": model, "scale": scale, "scans": len(rs),
                      "found": len(ms), "seam_median_mm": float(np.median(ms)) if ms else None,
                      "seam_worst_mm": float(np.max(ms)) if ms else None,
                      "depth_abs_mm": float(np.median([m["abs_mm"] for m in dm])) if dm else None,
                      "depth_abs_rel": float(np.median([m["abs_rel"] for m in dm])) if dm else None,
                      "scale_ratio": float(np.median([m["scale_ratio"] for m in dm])) if dm and "scale_ratio" in dm[0] else None,
                      "shape_abs_mm": float(np.median([m["shape_abs_mm"] for m in dm])) if dm and "shape_abs_mm" in dm[0] else None})
    timing = {k: {"ms_per_view": float(np.median([i["ms_per_view"] for i in v])), "peak_gb": max((i.get("peak_gb") or 0) for i in v),
                  "device": v[0].get("device")} for k, v in infos.items()}
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"note": "sim/exp_depth_models.py, ADR 0017", "timing": timing, "summary": table, "rows": rows},
                              ensure_ascii=False, indent=1))
    print("시간:", json.dumps(timing, ensure_ascii=False))
    print("저장:", out)


if __name__ == "__main__":
    main()
