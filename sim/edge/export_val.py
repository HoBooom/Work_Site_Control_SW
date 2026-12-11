"""MIC 측정(bench_trt.py)용 자료를 떼어 낸다(ADR 0015). Spark에서 학습 자료가 있는 곳에서 돈다.

    ~/env_isaaclab/bin/python sim/edge/export_val.py --data data/seam --out data/seam_bench.npz --calib 200 --eval 400

앞 --calib장은 학습 쪽에서(INT8 보정용), 뒤 --eval장은 train_seam.py가 떼어 둔 검증 쪽에서 고른다(같은 seed로 같은 분할).
그래서 MIC에서 잰 정확도는 학습에 쓰지 않은 영상의 값이다. bench_trt.py --calib 값을 같게 준다.
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from train_seam import load  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--calib", type=int, default=200)
    ap.add_argument("--eval", type=int, default=400)
    ap.add_argument("--seed", type=int, default=0, help="train_seam.py와 같은 seed")
    a = ap.parse_args()
    X, Y, metas = load(Path(a.data))
    idx = np.random.default_rng(a.seed).permutation(len(X))
    n_val = max(1, len(X) // 10)
    val, train = idx[:n_val], idx[n_val:]
    pick = np.concatenate([train[:a.calib], val[:a.eval]])
    np.savez_compressed(a.out, images=X[pick], masks=(Y[pick] > 0).astype(np.uint8),
                        meta=np.array([json.dumps(metas[i]) for i in pick]))
    print(f"저장: {a.out} (보정 {a.calib}, 평가 {min(a.eval, len(val))})")


if __name__ == "__main__":
    main()
