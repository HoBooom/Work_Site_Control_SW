"""실험 2: 깊이를 어디서 얻느냐(정답·단안 모델 흉내·배율 맞추기)와 자세 오차가 지도 이음선 자리를 얼마나 틀리게 하나.

sim/scan.py로 장면마다 둘러보기를 기록하고, sim/eval_map.py로 조건을 바꿔 같은 기록을 다시 쌓는다.
실제 모델(Depth Anything 3, MapAnything)의 깊이는 Spark에서 만든 뒤 eval_map.py --depth <폴더>로 같은 표에 넣는다.

  uv run --project sim python sim/exp_map_depth.py --seeds 4 --out sim/results/map_depth.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import scan  # noqa: E402
from eval_map import evaluate  # noqa: E402

# 기록 조건: (꼬리표, 서보 σ 도, 핸드-아이 도, mm)
RECORDS = [("clean", 0.0, 0.0, 0.0), ("arm", 0.25, 1.0, 2.0), ("cal", 0.1, 0.5, 1.0)]  # cal: 실험 1이 요구한 만큼 보정한 팔
# 평가 조건: (이름, 깊이, 자세, 배율)
EVALS = [
    ("정답 깊이", "gt", "true", "none"),
    ("단안 흉내(배율 ±15%)", "synth:0.15,0,0", "true", "none"),
    ("단안 흉내 + 레이저 배율", "synth:0.15,0,0", "true", "laser"),
    ("단안 흉내(+휨 3%, 흐림) + 레이저 배율", "synth:0.15,0.03,3", "true", "laser"),
    ("단안 흉내(+휨 3%, 흐림) + 정답 배율(상한)", "synth:0.15,0.03,3", "true", "oracle"),
    ("미터 모델 흉내(배율 ±5%, 휨 3%)", "synth:0.05,0.03,3", "true", "none"),
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=4)
    ap.add_argument("--views", type=int, default=24)
    ap.add_argument("--out", default=str(HERE / "results" / "map_depth.json"))
    a = ap.parse_args()
    rows = []
    for scene in ("pipe", "pin"):
        for seed in range(a.seeds):
            for tag, servo, hd, hm in RECORDS:
                d = scan.record(scene, seed, a.views, servo=servo, handeye=(hd, hm), tag=tag)
                for name, depth, pose, scale in EVALS:
                    for p in ("true", "bel") if tag != "clean" else ("true",):
                        r = evaluate(d, depth, p, scale)
                        r.update(record=tag, eval=name, seed=seed)
                        rows.append(r)
                        print(f"{scene:4s} s{seed} {tag:5s} {p:4s} {name:34s} 이음선 {r.get('seam_median_mm', float('nan')):6.2f}mm", flush=True)
    table = []
    for scene in ("pipe", "pin"):
        for tag, *_ in RECORDS:
            for name, *_ in EVALS:
                for p in ("true", "bel"):
                    rs = [r for r in rows if r["scene"] == scene and r["record"] == tag and r["eval"] == name and r["pose"] == p]
                    if not rs:
                        continue
                    ms = [r["seam_median_mm"] for r in rs if "seam_median_mm" in r]
                    table.append({"scene": scene, "record": tag, "pose": p, "eval": name, "scans": len(rs),
                                  "found": len(ms), "seam_median_mm": float(np.median(ms)) if ms else None,
                                  "seam_worst_mm": float(np.max(ms)) if ms else None})
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"note": "sim/exp_map_depth.py, ADR 0017", "records": RECORDS, "evals": EVALS,
                               "summary": table, "rows": rows}, ensure_ascii=False, indent=1))
    print("저장:", out)


if __name__ == "__main__":
    main()
