"""변환한 팔(USD)에 손목 카메라를 달고, 끝단·레이저·카메라 자세가 MuJoCo 모델과 같은지 대조한다.

MuJoCo → USD 변환 도구(mujoco_usd_converter)는 카메라를 옮기지 않는다. 그래서 변환 결과를 참조하는
새 파일(weld_arm_cam.usda)을 만들고 그 안에서 끝단 밑에 카메라를 단다. 변환 결과 자체는 고치지 않는다.

Spark에서(Isaac Lab 가상환경, 저장소 루트):

    mujoco_usd_converter sim/model/weld_arm.xml sim/out/usd_weld_arm
    python sim/isaac/add_camera.py

기준 값은 sim/model/weld_arm.frames.json(make_model.py가 쓴다)이다.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

try:  # 변환 도구와 같은 USD 묶음을 쓴다. 없으면(usd-core만 있는 환경) 그냥 pxr을 쓴다
    import usdex.core  # noqa: F401
except ImportError:
    pass
from pxr import Gf, Usd, UsdGeom

SIM = Path(__file__).resolve().parents[1]
POS_TOL_MM = 0.2
ANGLE_TOL_DEG = 0.2


def find(stage: Usd.Stage, name: str, kind=None):
    """이름이 같은 prim을 찾는다. kind를 주면 그 종류(예: Xform)만."""
    hits = [p for p in stage.Traverse() if p.GetName() == name and (kind is None or p.GetTypeName() == kind)]
    return hits[0] if hits else None


def pose_in(prim: Usd.Prim, base_inv: Gf.Matrix4d, metres: float):
    """받침 기준 위치(m)와 축 방향(i번째 행 = i번째 축)."""
    m = UsdGeom.Xformable(prim).ComputeLocalToWorldTransform(Usd.TimeCode.Default()) * base_inv
    pos = [v * metres for v in m.ExtractTranslation()]
    rot = m.ExtractRotationMatrix().GetOrthonormalized()
    return pos, [[rot[i][j] for j in range(3)] for i in range(3)]


def compare(label: str, got, want) -> bool:
    pos, axes = got
    miss = math.dist(pos, want["pos"]) * 1000
    worst = 0.0
    for a, b in zip(axes, want["axes"]):
        dot = max(-1.0, min(1.0, sum(x * y for x, y in zip(a, b))))
        worst = max(worst, math.degrees(math.acos(dot)))
    ok = miss <= POS_TOL_MM and worst <= ANGLE_TOL_DEG
    print(f"  {label:<10} 위치 차이 {miss:7.3f} mm   축 방향 차이 {worst:6.3f}°   {'같다' if ok else '다르다'}")
    return ok


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--usd", type=Path, default=SIM / "out" / "usd_weld_arm", help="변환 결과 폴더")
    ap.add_argument("--frames", type=Path, default=SIM / "model" / "weld_arm.frames.json")
    args = ap.parse_args()

    source = args.usd / "weld_arm.usda"
    if not source.exists():
        print(f"변환 결과가 없다: {source}", file=sys.stderr)
        return 2
    want = json.loads(args.frames.read_text(encoding="utf-8"))

    asset = Usd.Stage.Open(str(source))
    root = asset.GetDefaultPrim()
    if not root:
        print("변환 결과에 기본 prim이 없다", file=sys.stderr)
        return 2
    metres = UsdGeom.GetStageMetersPerUnit(asset)
    print(f"변환 결과: 기본 prim {root.GetPath()}, 위쪽 축 {UsdGeom.GetStageUpAxis(asset)}, 단위 {metres} m")

    out = args.usd / "weld_arm_cam.usda"
    stage = Usd.Stage.CreateNew(str(out)) if not out.exists() else Usd.Stage.Open(str(out))
    stage.GetRootLayer().Clear()
    UsdGeom.SetStageUpAxis(stage, UsdGeom.GetStageUpAxis(asset))
    UsdGeom.SetStageMetersPerUnit(stage, metres)
    top = stage.DefinePrim(root.GetPath(), root.GetTypeName())
    top.GetReferences().AddReference(f"./{source.name}")
    stage.SetDefaultPrim(top)

    head = find(stage, "tool_head", "Xform")
    base = find(stage, "base", "Xform") or top
    laser = find(stage, "laser")
    if head is None or laser is None:
        print(f"끝단이나 레이저 자리를 찾지 못했다(tool_head {head}, laser {laser})", file=sys.stderr)
        return 2
    print(f"끝단 {head.GetPath()}\n레이저 {laser.GetPath()}\n받침 {base.GetPath()}")

    local = want["wrist_cam_local"]
    cam = UsdGeom.Camera.Define(stage, head.GetPath().AppendChild("wrist_cam"))
    xform = UsdGeom.Xformable(cam.GetPrim())
    xform.ClearXformOpOrder()
    xform.AddTranslateOp().Set(Gf.Vec3d(*[v / metres for v in local["pos"]]))
    w, x, y, z = local["quat_wxyz"]
    xform.AddOrientOp(UsdGeom.XformOp.PrecisionDouble).Set(Gf.Quatd(w, Gf.Vec3d(x, y, z)))
    width, height = local["resolution"]
    focal = 18.0
    v_aperture = 2 * focal * math.tan(math.radians(local["fovy_deg"]) / 2)
    cam.CreateFocalLengthAttr(focal)
    cam.CreateVerticalApertureAttr(v_aperture)
    cam.CreateHorizontalApertureAttr(v_aperture * width / height)
    cam.CreateClippingRangeAttr(Gf.Vec2f(0.005 / metres, 5.0 / metres))
    stage.GetRootLayer().Save()
    print(f"카메라를 달았다 → {out}  ({cam.GetPath()}, 세로 화각 {local['fovy_deg']}°, {width}×{height})")

    base_inv = UsdGeom.Xformable(base).ComputeLocalToWorldTransform(Usd.TimeCode.Default()).GetInverse()
    print("MuJoCo 모델과 대조(관절 0, 받침 기준):")
    results = [
        compare("끝단", pose_in(head, base_inv, metres), want["tool_head"]),
        compare("레이저", pose_in(laser, base_inv, metres), want["laser"]),
        compare("카메라", pose_in(cam.GetPrim(), base_inv, metres), want["wrist_cam"]),
    ]
    joints = sorted(p.GetName() for p in stage.Traverse() if p.GetTypeName() == "PhysicsRevoluteJoint")
    expected = ["elbow_flex", "shoulder_lift", "shoulder_pan", "wrist_flex", "wrist_roll"]
    print(f"  관절       {joints}   {'같다' if joints == expected else '다르다'}")
    results.append(joints == expected)
    print("결과: 전부 같다" if all(results) else "결과: 다른 것이 있다")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
