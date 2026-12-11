"""이음선 인식 학습 자료(ADR 0015): 가상 장면에서 손목 카메라 영상과 이음선 정답 마스크를 만든다.

    MUJOCO_GL=egl python sim/make_seam_data.py --out data/seam --count 8000 --workers 16   # Spark(화면 없음)
    uv run --project sim python sim/make_seam_data.py --out /tmp/seam --count 50 --workers 1   # 맥에서 조금

장면(사각 파이프·연결핀), 작업물 자리, 카메라 자세(이음선 근처를 여러 거리·기울기로), 재질 색·조명을 무작위로 바꾸고
(도메인 무작위화), 일부에는 연기·아크 빛·잡음·흐림을 섞는다. 이음선이 안 보이는 장면도 15% 넣는다.
출력: {out}/shard-XXX.npz (images uint8 N×H×W×3, masks uint8 N×H×W, meta json 줄) 와 {out}/info.json.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import time
from pathlib import Path

import numpy as np

SIZE = (320, 240)  # 학습·추론 입력(w, h). 손목 카메라 640×480을 반으로


def sample(ds, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray, dict]:
    from PIL import Image

    from demo_scene import disturb

    ds.place(rng.uniform(-0.03, 0.03), rng.uniform(-0.03, 0.03), rng.uniform(-25, 25))
    ds.randomize(rng)
    P, _ = ds.seam_gt(arc_only=True)
    negative = rng.random() < 0.15
    for _ in range(6):  # 자세가 안 풀리면 다른 자리로
        if negative:  # 이음선이 화면 밖: 작업물 옆이나 바닥
            c = P.mean(0) + np.array([rng.choice([-1, 1]) * rng.uniform(0.06, 0.1), rng.uniform(-0.08, 0.08), 0.0])
        else:
            c = P[rng.integers(len(P))] + np.append(rng.normal(0, 0.012, 2), 0.0)
        c[2] = max(c[2], 0.0) + 0.003
        dist = rng.uniform(0.09, 0.17)
        tilt = np.array([rng.normal(0, 0.3), rng.normal(0, 0.3), 1.0])
        aim = ds.aim(c, tilt / np.linalg.norm(tilt), dist)
        if aim.miss_mm < 4 and not aim.collision:
            break
    ds.set_pose(aim.q)
    rgb = ds.render()
    depth = ds.render_depth()
    mask = ds.seam_mask(depth, width=6, all_seams=True)
    k = rng.random()
    dist_kw = {}
    if k < 0.45:
        dist_kw = dict(smoke=rng.uniform(0, 0.55) if rng.random() < 0.6 else 0.0,
                       glare=rng.uniform(0, 0.8) if rng.random() < 0.5 else 0.0,
                       noise=rng.uniform(0, 0.04), blur=rng.uniform(0, 1.5) if rng.random() < 0.4 else 0.0)
        rgb = disturb(rgb, rng, **dist_kw)
    img = np.array(Image.fromarray(rgb).resize(SIZE, Image.BILINEAR))
    m = np.array(Image.fromarray(mask * 255).resize(SIZE, Image.BILINEAR)) > 100
    meta = {"scene": ds.name, "dist_mm": round(float(dist) * 1000, 1), "negative": bool(negative or m.sum() == 0),
            **{k: round(float(v), 3) for k, v in dist_kw.items()}}
    return img, m.astype(np.uint8), meta


def worker(args) -> int:
    shard, count, seed, out = args
    from demo_scene import DemoScene

    rng = np.random.default_rng(seed)
    scenes = {n: DemoScene(n) for n in ("scene_pipe", "scene_pin")}
    imgs, masks, metas = [], [], []
    for _ in range(count):
        name = "scene_pipe" if rng.random() < 0.5 else "scene_pin"
        ds = scenes[name]
        if name == "scene_pin":  # 카메라를 어느 쪽 밴드 이음 근처에 둘지
            ds.seam_name = "collar_left" if rng.random() < 0.5 else "collar_right"
            ds._seam_base = ds.s.seams[ds.seam_name]
        img, m, meta = sample(ds, rng)
        imgs.append(img)
        masks.append(m)
        metas.append(meta)
    np.savez_compressed(Path(out) / f"shard-{shard:03d}.npz", images=np.stack(imgs), masks=np.stack(masks),
                        meta=np.array([json.dumps(x) for x in metas]))
    return count


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--count", type=int, default=8000)
    ap.add_argument("--per-shard", type=int, default=250)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    n_shards = math.ceil(a.count / a.per_shard)
    jobs = [(i, min(a.per_shard, a.count - i * a.per_shard), a.seed * 100003 + i, str(out)) for i in range(n_shards)]
    t = time.time()
    if a.workers > 1:
        import multiprocessing as mp

        with mp.get_context("spawn").Pool(a.workers) as pool:
            done = sum(pool.imap_unordered(worker, jobs))
    else:
        done = sum(worker(j) for j in jobs)
    info = {"count": done, "size": list(SIZE), "seed": a.seed, "shards": n_shards, "seconds": round(time.time() - t, 1),
            "scenes": ["scene_pipe", "scene_pin"], "note": "sim/make_seam_data.py, ADR 0015"}
    (out / "info.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    print(json.dumps(info, ensure_ascii=False))


if __name__ == "__main__":
    main()
