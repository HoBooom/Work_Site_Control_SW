"""손목 카메라 센서 설정. 자리·화각은 weld_arm.frames.json의 wrist_cam_local(어림값)이다."""

from __future__ import annotations

import json
import math
from pathlib import Path

import isaaclab.sim as sim_utils
from isaaclab.sensors import CameraCfg

SIM = Path(__file__).resolve().parents[2]

TOOL_HEAD = "{ENV_REGEX_NS}/Robot/Geometry/base/shoulder/upper_arm/lower_arm/wrist/tool_head"


def camera_cfg(renderer: str) -> CameraCfg:
    local = json.loads((SIM / "model" / "weld_arm.frames.json").read_text(encoding="utf-8"))["wrist_cam_local"]
    w, x, y, z = local["quat_wxyz"]
    width, height = local["resolution"]
    focal = 18.0
    v_ap = 2 * focal * math.tan(math.radians(local["fovy_deg"]) / 2)
    if renderer == "newton":
        from isaaclab_newton.renderers import NewtonWarpRendererCfg

        rcfg = NewtonWarpRendererCfg(enable_shadows=True)
    else:
        from isaaclab_physx.renderers import IsaacRtxRendererCfg

        rcfg = IsaacRtxRendererCfg()
    return CameraCfg(
        prim_path=f"{TOOL_HEAD}/wrist_cam",
        update_latest_camera_pose=True,
        offset=CameraCfg.OffsetCfg(pos=tuple(local["pos"]), rot=(x, y, z, w), convention="opengl"),
        spawn=sim_utils.PinholeCameraCfg(
            focal_length=focal, vertical_aperture=v_ap, horizontal_aperture=v_ap * width / height,
            clipping_range=(0.005, 5.0),
        ),
        data_types=["rgb"],
        width=width,
        height=height,
        renderer_cfg=rcfg,
    )
