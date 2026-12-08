"""팔 운동학 사슬을 MuJoCo 모델(sim/model/weld_arm.xml)에서 뽑아 numpy만으로 쓰는 JSON으로 낸다(ADR 0019).

Spark·MIC에는 MuJoCo가 없다. 둘러보기 지도(reality/world.py)는 관절 각 → 손목 카메라 자세를 이 파일과
reality/kinematics.py로 계산한다. 모델(카메라 자리 sim/arm/tool.json 포함)을 바꾸면 다시 돌린다.

  uv run --project sim python reality/export_chain.py          # → reality/arm_chain.json
"""

from __future__ import annotations

import json
from pathlib import Path

import mujoco

ROOT = Path(__file__).resolve().parents[1]
JOINTS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll")


def export(xml: Path = ROOT / "sim" / "model" / "weld_arm.xml", camera: str = "wrist_cam") -> dict:
    m = mujoco.MjModel.from_xml_path(str(xml))
    cam = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_CAMERA, camera)
    chain = []
    b = int(m.cam_bodyid[cam])
    while b != 0:  # 카메라가 달린 몸통에서 세계까지 거슬러 올라간다
        link = {"body": mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_BODY, b), "pos": m.body_pos[b].tolist(), "quat_wxyz": m.body_quat[b].tolist()}
        j0, nj = int(m.body_jntadr[b]), int(m.body_jntnum[b])
        if nj:
            if nj != 1 or m.jnt_type[j0] != mujoco.mjtJoint.mjJNT_HINGE:
                raise SystemExit(f"{link['body']}: 경첩 관절 하나만 다룬다")
            link.update(joint=mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_JOINT, j0), axis=m.jnt_axis[j0].tolist(), anchor=m.jnt_pos[j0].tolist(),
                        range_rad=m.jnt_range[j0].tolist())
        chain.append(link)
        b = int(m.body_parentid[b])
    chain.reverse()
    names = [c.get("joint") for c in chain if c.get("joint")]
    if tuple(names) != JOINTS:
        raise SystemExit(f"관절 순서가 다르다: {names}")
    return {
        "_comment": "reality/export_chain.py가 sim/model/weld_arm.xml에서 뽑았다. 세계 = 팔 밑동 좌표(z 위, 작업대 윗면 z=0), m. 카메라는 MuJoCo 관례(-z를 본다, +y 위)",
        "joints": list(JOINTS),
        "chain": chain,
        "camera": {"name": camera, "pos": m.cam_pos[cam].tolist(), "quat_wxyz": m.cam_quat[cam].tolist(), "fovy_deg": float(m.cam_fovy[cam])},
    }


if __name__ == "__main__":
    out = Path(__file__).with_name("arm_chain.json")
    out.write_text(json.dumps(export(), indent=1) + "\n")
    print("썼다:", out)
