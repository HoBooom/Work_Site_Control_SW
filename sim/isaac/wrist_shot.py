"""변환한 장면(USD)에서 팔을 MuJoCo와 같은 자세로 놓고, 손목 카메라 영상 한 장을 Isaac Sim으로 찍는다.

물리를 돌리지 않고 관절 각을 바로 넣는다(변환 결과의 관절은 모두 "자식 몸체의 z축, 자식 원점"이라
각 몸체에 z축 회전 하나를 더하면 된다). 넣은 뒤 레이저·카메라 자세를 MuJoCo 값과 대조해서,
관절 0이 아닌 자세에서도 두 모델이 같은지 확인한다.

Spark에서(저장소 루트):

    MUJOCO_GL=egl uv run --project sim python sim/render.py scene_pipe butt_top --at 0.5   # 자세 *-pose.json
    source ~/env_isaaclab/bin/activate
    mujoco_usd_converter sim/model/scene_pipe.xml sim/out/usd_scene_pipe
    LD_PRELOAD=/lib/aarch64-linux-gnu/libgomp.so.1 python sim/isaac/wrist_shot.py sim/out/scene_pipe-butt_top-0.5-pose.json

결과: sim/out/usd_<장면>/<장면>_shot.usda(자세·카메라·조명을 얹은 파일), sim/out/<태그>-isaac_wrist_cam.png
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]


def author(pose: dict, usd_dir: Path, frames: dict) -> tuple[Path, str, bool]:
    """자세·카메라·조명을 얹은 파일을 만들고 MuJoCo와 대조한다. (파일, 카메라 경로, 대조 결과)."""
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from add_camera import compare, find

    source = usd_dir / f"{pose['scene']}.usda"
    if not source.exists():
        raise SystemExit(f"변환 결과가 없다: {source} (mujoco_usd_converter sim/model/{pose['scene']}.xml {usd_dir})")
    asset = Usd.Stage.Open(str(source))
    root = asset.GetDefaultPrim()
    metres = UsdGeom.GetStageMetersPerUnit(asset)

    out = usd_dir / f"{pose['scene']}_shot.usda"
    stage = Usd.Stage.CreateNew(str(out)) if not out.exists() else Usd.Stage.Open(str(out))
    stage.GetRootLayer().Clear()
    UsdGeom.SetStageUpAxis(stage, UsdGeom.GetStageUpAxis(asset))
    UsdGeom.SetStageMetersPerUnit(stage, metres)
    top = stage.DefinePrim(root.GetPath(), root.GetTypeName())
    top.GetReferences().AddReference(f"./{source.name}")
    stage.SetDefaultPrim(top)
    # 변환 결과가 같이 만드는 물리 장면(/PhysicsScene)도 가져온다
    if asset.GetPrimAtPath("/PhysicsScene"):
        stage.DefinePrim("/PhysicsScene").GetReferences().AddReference(f"./{source.name}", Sdf.Path("/PhysicsScene"))

    # 관절 각: 관절 prim의 body1(자식 몸체)에 z축 회전을 더한다
    for prim in list(stage.Traverse()):
        if prim.GetTypeName() != "PhysicsRevoluteJoint" or prim.GetName() not in pose["joints"]:
            continue
        axis = prim.GetAttribute("physics:axis").Get()
        local1 = prim.GetAttribute("physics:localPos1").Get()
        rot1 = prim.GetAttribute("physics:localRot1").Get()
        if axis != "Z" or Gf.Vec3f(local1).GetLength() > 1e-9 or abs(rot1.GetReal() - 1) > 1e-6:
            raise SystemExit(f"{prim.GetPath()}: 관절 축이 자식 몸체의 z축·원점이 아니다. 이 스크립트의 가정이 깨졌다")
        child = stage.GetPrimAtPath(prim.GetRelationship("physics:body1").GetTargets()[0])
        UsdGeom.Xformable(child).AddRotateZOp(UsdGeom.XformOp.PrecisionDouble, "joint").Set(pose["joints"][prim.GetName()])

    head, laser = find(stage, "tool_head", "Xform"), find(stage, "laser")
    local = frames["wrist_cam_local"]
    cam = UsdGeom.Camera.Define(stage, head.GetPath().AppendChild("wrist_cam"))
    xf = UsdGeom.Xformable(cam.GetPrim())
    xf.AddTranslateOp().Set(Gf.Vec3d(*[v / metres for v in local["pos"]]))
    w, x, y, z = local["quat_wxyz"]
    xf.AddOrientOp(UsdGeom.XformOp.PrecisionDouble).Set(Gf.Quatd(w, Gf.Vec3d(x, y, z)))
    width, height = local["resolution"]
    focal = 18.0
    v_ap = 2 * focal * math.tan(math.radians(local["fovy_deg"]) / 2)
    cam.CreateFocalLengthAttr(focal)
    cam.CreateVerticalApertureAttr(v_ap)
    cam.CreateHorizontalApertureAttr(v_ap * width / height)
    cam.CreateClippingRangeAttr(Gf.Vec2f(0.005 / metres, 5.0 / metres))

    # 레이저 점(MuJoCo의 mocap 몸체)을 맞은 곳에 둔다
    spot = find(stage, "laser_spot", "Xform")
    if spot is not None and pose["hit"] is not None:
        spot.GetAttribute("xformOp:translate").Set(Gf.Vec3d(*[v / metres for v in pose["hit"]]))

    # 조명: 변환 도구는 조명을 옮기지 않는다. MuJoCo 장면과 비슷하게 하늘빛 + 비스듬한 빛 하나
    UsdLux.DomeLight.Define(stage, "/Lights/sky").CreateIntensityAttr(800.0)
    sun = UsdLux.DistantLight.Define(stage, "/Lights/key")
    sun.CreateIntensityAttr(2500.0)
    sun.CreateAngleAttr(1.0)
    UsdGeom.Xformable(sun.GetPrim()).AddRotateXYZOp().Set(Gf.Vec3f(24.0, 0.0, 0.0))
    stage.GetRootLayer().Save()

    def world(prim):
        m = UsdGeom.Xformable(prim).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
        rot = m.ExtractRotationMatrix().GetOrthonormalized()
        return [v * metres for v in m.ExtractTranslation()], [[rot[i][j] for j in range(3)] for i in range(3)]

    print(f"관절(도) {[round(v, 1) for v in pose['joints'].values()]}")
    print("MuJoCo 자세와 대조(세계 좌표):")
    lpos, laxes = world(laser)
    ok = [compare("레이저", (lpos, [laxes[2]]), {"pos": pose["laser"]["pos"], "axes": [pose["laser"]["dir"]]}),
          compare("카메라", world(cam.GetPrim()), pose["wrist_cam"])]
    return out, str(cam.GetPath()), all(ok)


def shoot(stage_path: Path, cam_path: str, resolution, png: Path, want_pos) -> None:
    import numpy as np
    import omni.replicator.core as rep
    import omni.usd
    from PIL import Image

    omni.usd.get_context().open_stage(str(stage_path))
    for _ in range(30):
        APP.update()
    rp = rep.create.render_product(cam_path, tuple(resolution))
    rgb = rep.AnnotatorRegistry.get_annotator("rgb")
    rgb.attach(rp)
    data = np.zeros(0)
    for _ in range(10):  # 처음 몇 번은 빈 영상이 나온다
        # delta_time=0: 시간을 흘리지 않는다. 흘리면 물리가 돌아 구동기 목표 없이 팔이 처진다
        rep.orchestrator.step(rt_subframes=32, delta_time=0.0)
        data = np.asarray(rgb.get_data())
        if data.size and data[..., :3].max() > 0:
            break
    if data.size == 0:
        raise SystemExit("영상이 비었다(렌더러가 그림을 내지 않았다)")
    from pxr import Usd, UsdGeom
    live = omni.usd.get_context().get_stage()
    m = UsdGeom.Xformable(live.GetPrimAtPath(cam_path)).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
    print(f"찍은 순간 카메라 위치(m) {[round(v, 4) for v in m.ExtractTranslation()]}, MuJoCo {[round(v, 4) for v in want_pos]}")
    Image.fromarray(data[..., :3]).save(png)
    print(f"손목 카메라 영상 → {png}  ({data.shape[1]}×{data.shape[0]}, 평균 밝기 {data[..., :3].mean():.0f})")


def main() -> int:
    global APP
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pose", type=Path, help="render.py가 쓴 *-pose.json")
    ap.add_argument("--usd", type=Path, help="변환 결과 폴더(기본 sim/out/usd_<장면>)")
    ap.add_argument("--frames", type=Path, default=SIM / "model" / "weld_arm.frames.json")
    ap.add_argument("--no-render", action="store_true", help="파일 만들기와 대조만 한다(Isaac Sim을 띄우지 않는다)")
    args = ap.parse_args()

    pose = json.loads(args.pose.read_text(encoding="utf-8"))
    frames = json.loads(args.frames.read_text(encoding="utf-8"))
    usd_dir = args.usd or SIM / "out" / f"usd_{pose['scene']}"

    if not args.no_render:  # Isaac Sim은 pxr보다 먼저 띄운다
        from isaacsim import SimulationApp
        APP = SimulationApp({"headless": True})
    else:
        try:
            import usdex.core  # noqa: F401
        except ImportError:
            pass

    stage_path, cam_path, same = author(pose, usd_dir, frames)
    print(f"자세를 얹은 파일 → {stage_path}")
    print("결과: 전부 같다" if same else "결과: 다른 것이 있다")
    if not args.no_render:
        png = args.pose.with_name(args.pose.name.replace("-pose.json", "-isaac_wrist_cam.png"))
        shoot(stage_path, cam_path, frames["wrist_cam_local"]["resolution"], png, pose["wrist_cam"]["pos"])
        APP.close()
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
