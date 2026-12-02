"""작업물(사각 파이프 맞대기)을 몸체 하나짜리 USD로 만든다.

MuJoCo 장면(make_model.py의 scene_pipe)과 같은 치수다. 세 상자(파이프 두 개, 이음 뿌리)를 한 몸체로 묶어서
과제가 환경마다 작업물 위치·방향을 한 번에 바꿀 수 있게 한다. 물리로 밀리거나 떨어지지 않게 kinematic이다.

작업물 좌표: 원점 = 바닥 위 맞대기 가운데, 파이프는 y 방향으로 뻗고, 윗면 이음선은 x 방향 직선(z = side).
치수는 실측 전 가정값이다(sim/docs/README.md).
"""

from __future__ import annotations

from pathlib import Path

SIDE = 0.050      # 파이프 단면 한 변(m)
PIECE = 0.12      # 파이프 한 토막 길이(m)
GAP = 0.001       # 맞대기 틈(m)
ROOT_DROP = 0.0005  # 이음 뿌리가 윗면보다 낮은 정도(m)


def seam_local(s):
    """이음선 위 점(작업물 좌표). s = 0~1. 끝점은 MuJoCo의 scene_pipe.seam.json과 같다(x 0.24 기준)."""
    half = SIDE / 2
    return (-half + s * SIDE, 0.0, SIDE)


def ensure_pipe_usd(path: Path) -> Path:
    from pxr import Gf, Usd, UsdGeom, UsdPhysics

    path.parent.mkdir(parents=True, exist_ok=True)
    stage = Usd.Stage.CreateInMemory()
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    root = UsdGeom.Xform.Define(stage, "/Work")
    stage.SetDefaultPrim(root.GetPrim())
    UsdPhysics.RigidBodyAPI.Apply(root.GetPrim()).CreateKinematicEnabledAttr(True)
    UsdPhysics.MassAPI.Apply(root.GetPrim()).CreateMassAttr(1.0)

    half = SIDE / 2
    boxes = {
        "pipe_a": ((0, +(PIECE / 2 + GAP / 2), half), (SIDE, PIECE, SIDE), (0.42, 0.44, 0.47)),
        "pipe_b": ((0, -(PIECE / 2 + GAP / 2), half), (SIDE, PIECE, SIDE), (0.42, 0.44, 0.47)),
        "pipe_root": ((0, 0, (SIDE - ROOT_DROP) / 2), (SIDE, GAP, SIDE - ROOT_DROP), (0.2, 0.2, 0.22)),
    }
    for name, (pos, size, color) in boxes.items():
        cube = UsdGeom.Cube.Define(stage, f"/Work/{name}")
        cube.CreateSizeAttr(1.0)
        cube.CreateDisplayColorAttr([Gf.Vec3f(*color)])
        xf = UsdGeom.Xformable(cube)
        xf.AddTranslateOp().Set(Gf.Vec3d(*pos))
        xf.AddScaleOp().Set(Gf.Vec3f(*size))
        UsdPhysics.CollisionAPI.Apply(cube.GetPrim())
    text = stage.GetRootLayer().ExportToString()
    if not path.exists() or path.read_text() != text:
        path.write_text(text)
    return path


if __name__ == "__main__":
    import sys

    print(ensure_pipe_usd(Path(sys.argv[1])))
