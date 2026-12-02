"""가상 팔이 이음선의 한 점을 겨눈 모습을 그림으로 남긴다(전경, 옆모습, 손목 카메라).

    uv run --project sim python sim/render.py scene_pin collar_left --at 0     # 원 위쪽(0°)
    uv run --project sim python sim/render.py scene_pipe butt_top --at 0.5     # 직선의 가운데

그림과 자세(관절 각, 레이저·카메라 자세, *-pose.json)는 sim/out/ 에 쓴다.
화면이 없는 기계(Spark를 ssh로)에서는 앞에 MUJOCO_GL=egl 을 붙인다.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from PIL import Image

from weldsim import JOINTS, Scene, best_aim

OUT = Path(__file__).resolve().parent / "out"


def pick(seam: list, at: float) -> dict:
    key = "deg" if "deg" in seam[0] else "s"
    return min(seam, key=lambda pt: abs(pt[key] - at))


def add_beam(renderer: mujoco.Renderer, start, end) -> None:
    scn = renderer.scene
    if scn.ngeom >= scn.maxgeom:
        return
    geom = scn.geoms[scn.ngeom]
    mujoco.mjv_initGeom(geom, mujoco.mjtGeom.mjGEOM_CAPSULE, np.zeros(3), np.zeros(3), np.zeros(9),
                        np.array([1.0, 0.1, 0.1, 0.55], dtype=np.float32))
    mujoco.mjv_connector(geom, mujoco.mjtGeom.mjGEOM_CAPSULE, 0.0006, np.asarray(start), np.asarray(end))
    scn.ngeom += 1


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("scene")
    ap.add_argument("seam")
    ap.add_argument("--at", type=float, default=0.0, help="원은 각도(도, 위쪽이 0), 직선은 0~1")
    ap.add_argument("--standoff", type=float, default=60.0, help="레이저 끝과 표면 사이 거리(mm)")
    args = ap.parse_args()

    scene = Scene.load(args.scene)
    pt = pick(scene.seams[args.seam], args.at)
    aim = best_aim(scene, pt["p"], pt["n"], args.standoff / 1000)
    scene.set_pose(aim.q)
    origin, _ = scene.laser()
    hit, _, geom = scene.laser_hit()
    scene.place_spot()
    print(f"관절(도) {np.degrees(aim.q).round(1).tolist()}  빗나감 {aim.miss_mm:.2f} mm  입사각 {aim.incidence_deg:.1f}°  "
          f"거리 {aim.standoff_mm:.0f} mm  한계 여유 {aim.limit_margin_deg:.0f}°  가림 {aim.blocked}  충돌 {aim.collision}  "
          f"카메라에 점 보임 {aim.spot_visible}  맞은 곳 {geom}")

    OUT.mkdir(exist_ok=True)
    tag = f"{args.scene}-{args.seam}-{args.at:g}"
    # 다른 도구(Isaac Sim, sim/isaac/wrist_shot.py)가 같은 자세를 쓰고 대조할 수 있게 남긴다. 세계 좌표, m
    m, d = scene.model, scene.data
    cam_id, laser_dir = m.camera("wrist_cam").id, scene.laser()[1]
    pose = {"scene": args.scene, "seam": args.seam, "at": args.at,
            "joints": dict(zip(JOINTS, np.degrees(aim.q).tolist())),
            "laser": {"pos": origin.tolist(), "dir": laser_dir.tolist()},
            "hit": None if hit is None else hit.tolist(),
            "wrist_cam": {"pos": d.cam_xpos[cam_id].tolist(),
                          "axes": d.cam_xmat[cam_id].reshape(3, 3).T.tolist()}}
    (OUT / f"{tag}-pose.json").write_text(json.dumps(pose, indent=1), encoding="utf-8")
    print(OUT / f"{tag}-pose.json")
    cam_size = tuple(int(v) for v in scene.model.cam_resolution[scene.model.camera("wrist_cam").id])
    for name, (w, h), beam in (("overview", (960, 720), True), ("side", (960, 720), True),
                               ("wrist_cam", cam_size, False)):
        with mujoco.Renderer(scene.model, height=h, width=w) as renderer:
            renderer.update_scene(scene.data, camera=name)
            if beam and hit is not None:
                add_beam(renderer, origin, hit)
            path = OUT / f"{tag}-{name}.png"
            Image.fromarray(renderer.render()).save(path)
            print(path)


if __name__ == "__main__":
    main()
