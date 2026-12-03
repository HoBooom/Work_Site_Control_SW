"""데모 범위 안의 작업물 자리 여러 곳에서 이음선 자세(역기구학 선생의 정답)를 미리 풀어 한 파일로 모은다.

    ~/env_isaaclab/bin/python sim/ik_library.py --task pipe --n 2000
    ~/env_isaaclab/bin/python sim/ik_library.py --task pin  --n 2000

Isaac Lab에서 학생 데이터를 모을 때, 환경을 초기화할 때마다 이 모음에서 한 자리를 골라 작업물을 놓고
그 자리의 자세 열을 정답으로 쓴다(Isaac 안에서 매번 풀면 느리다). 관절은 한계에서 15° 안쪽.
- pipe: sim/place_pipe.py 결과. x 220~300mm, y ±60mm, 돌린 각 ±30°. 윗면 이음선 50mm를 1mm 간격 51점.
- pin:  sim/place_pin.py 결과. x 220~300mm, y ±40mm, 돌린 각 -20~0°. 밴드 오른쪽 이음 호 -48°~+12°를 2° 간격 31점.
결과: sim/out/ik_plans_<task>.npz  (place: (N,3) x,y,yaw_deg / q: (N,점,5) 라디안, weldsim.JOINTS 순서)
"""

from __future__ import annotations

import argparse
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import weldsim  # noqa: E402

RANGES = {
    "pipe": {"x": (0.22, 0.30), "y": (-0.06, 0.06), "yaw": (-30.0, 30.0)},
    "pin": {"x": (0.22, 0.30), "y": (-0.04, 0.04), "yaw": (-20.0, 0.0)},
}
PIN_ARC = (-48, 12)
MARGIN_DEG = 15.0


def solve(job):
    task, (x, y, yaw) = job
    weldsim.LIMIT_MARGIN = np.radians(MARGIN_DEG)
    if task == "pipe":
        from place_pipe import load_scene
        scene, seams = load_scene(x, y, yaw)
        pts, max_jump = seams["butt_top"], 10.0
    else:
        import place_pin
        scene, seams = place_pin.load_scene(x, y, yaw)
        pts, max_jump = place_pin.arc_points(seams, *PIN_ARC, step=2), place_pin.MAX_JUMP
    aims, jump = weldsim.seam_ik(scene, pts, 0.06)
    if not aims or not all(a.ok and a.spot_visible for a in aims) or jump > max_jump:
        return None
    return np.array([a.q for a in aims])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", choices=list(RANGES), default="pipe")
    ap.add_argument("--n", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    rng = np.random.default_rng(a.seed)
    places = np.stack([rng.uniform(*RANGES[a.task][k], a.n) for k in ("x", "y", "yaw")], 1)
    with ProcessPoolExecutor(max_workers=min(18, os.cpu_count() or 4)) as ex:
        plans = list(ex.map(solve, [(a.task, tuple(p)) for p in places], chunksize=4))
    keep = [i for i, p in enumerate(plans) if p is not None]
    out = HERE / "out" / f"ik_plans_{a.task}.npz"
    extra = {"arc_deg": np.array(PIN_ARC)} if a.task == "pin" else {}
    np.savez_compressed(out, place=places[keep], q=np.stack([plans[i] for i in keep]).astype(np.float32),
                        margin_deg=MARGIN_DEG, **extra)
    print(f"풀림 {len(keep)}/{a.n} → {out}")


if __name__ == "__main__":
    main()
