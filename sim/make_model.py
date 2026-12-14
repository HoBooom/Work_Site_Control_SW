"""우리 팔의 MuJoCo 모델을 만든다: 공식 SO-101(그리퍼 제외) + 우리 끝단(막대·카메라, ADR 0034. 옛 레이저 끝단은 arm/tool.laser.json).

    uv run --project sim python sim/make_model.py                       # 모델·장면 생성
    uv run --project sim python sim/make_model.py --plate plate_01.stl  # 출력판 파일에서 끝단을 다시 떼어 낸다

만드는 것(sim/model/, 손으로 고치지 않는다):
    weld_arm.xml        팔. 관절 5개(shoulder_pan, shoulder_lift, elbow_flex, wrist_flex, wrist_roll), 막대 끝단(arm/tool.json)
    weld_arm_laser.xml  같은 팔에 옛 레이저 끝단(arm/tool.laser.json). 아래 두 장면(옛 과제·옛 시연)이 쓴다
    scene_pin.xml       팔 앞에 가로로 눕힌 연결핀(원통 둘레 이음 2개), 레이저 끝단
    scene_pipe.xml      사각 파이프 맞대기(윗면 직선 이음), 레이저 끝단
    scene_frame.xml     알루미늄 프레임(앞판 + 다리 셋, 2020 프로파일, 삼각 브래킷). 마디마다 이음선 후보(ADR 0034)
    scene_*.seam.json   이음선 정답(점과 바깥쪽 법선, m)
    weld_arm.frames.json  관절 0에서 끝단·레이저·카메라 자세(다른 도구로 옮긴 모델과 대조하는 기준)

끝단 좌표계: 원점 = 손목 회전축 위의 서보 혼 면, -z = 끝단이 뻗는 방향, 막대(옛 레이저 축)는 +x로 25mm.
사이트 tip = 막대 끝(공구 끝, z축 = 막대 방향). 사이트 laser = 같은 축의 옛 레이저 출구(옮겨 가는 동안 옛 코드가 쓴다. 실물에는 레이저가 없다).
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
VENDOR = HERE / "vendor" / "robotstudio_so101"
ARM = HERE / "arm"
OUT = HERE / "model"

# --- 끝단 부품(plate_01.stl 안의 3760개 삼각형짜리 부품)에서 잰 값, mm ---
HEAD_TRIANGLES = 3760
HORN_CENTER_XY = (143.925, 117.2)   # 서보 혼이 앉는 둥근 받침의 중심
HORN_SEAT_Z = 1.0                   # 혼 면이 닿는 바닥(공식 그리퍼의 혼 자리와 면적이 같다)
LASER_BORE_XY = (168.925, 117.2)    # 레이저 구멍 중심(지름 10.3). 회전축에서 25.0
LASER_EXIT_Z = 79.05                # 구멍이 끝나는 윗면
TOWER = ((158.93, 178.93), (107.2, 127.2), (24.05, 79.05))   # 레이저 기둥
SIDE_PLATE = ((186.93, 192.93), (101.2, 133.2), (20.1, 56.1))  # 옆판(긴 구멍)
BOSS_R, BOSS_Z = 12.0, (0.0, 12.6)

PRINT_BLUE = "0.10 0.22 0.78 1"
SEAM_INSET = 0.0005  # 이음선 정답은 밴드 옆면에서 0.5mm 떨어진 관 표면(모서리 안쪽)에 둔다


# ---------- STL ----------

def read_stl(path: Path) -> np.ndarray:
    raw = path.read_bytes()
    n = struct.unpack("<I", raw[80:84])[0]
    if 84 + 50 * n != len(raw):
        raise ValueError(f"바이너리 STL이 아니다: {path}")
    rec = np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    return np.frombuffer(raw, dtype=rec, count=n, offset=84)["v"].astype(np.float64)


def write_stl(path: Path, tris: np.ndarray) -> None:
    normal = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    length = np.linalg.norm(normal, axis=1, keepdims=True)
    normal = np.divide(normal, length, out=np.zeros_like(normal), where=length > 0)
    rec = np.zeros(len(tris), dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
    rec["n"], rec["v"] = normal, tris
    path.write_bytes(b"weld tool head (laser + camera), frame: horn seat, metres".ljust(80, b" ")
                     + struct.pack("<I", len(tris)) + rec.tobytes())


def split_parts(tris: np.ndarray) -> list[np.ndarray]:
    """꼭짓점을 공유하는 삼각형끼리 묶어 부품별로 나눈다."""
    _, inv = np.unique(np.round(tris.reshape(-1, 3), 3), axis=0, return_inverse=True)
    inv = inv.reshape(-1, 3)
    parent = np.arange(inv.max() + 1)

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a, b, c in inv:
        ra = find(a)
        parent[find(b)] = ra
        parent[find(c)] = ra
    root = np.array([find(i) for i in inv[:, 0]])
    return [tris[root == r] for r in np.unique(root)]


def head_to_tool_frame(points_mm: np.ndarray) -> np.ndarray:
    """출력판 좌표(mm) → 끝단 좌표(m). x축으로 180° 돌린 것이라 면 방향이 유지된다."""
    p = np.asarray(points_mm, dtype=np.float64)
    out = np.empty_like(p)
    out[..., 0] = p[..., 0] - HORN_CENTER_XY[0]
    out[..., 1] = -(p[..., 1] - HORN_CENTER_XY[1])
    out[..., 2] = HORN_SEAT_Z - p[..., 2]
    return out * 1e-3


def extract_head(plate: Path) -> None:
    parts = [p for p in split_parts(read_stl(plate)) if len(p) == HEAD_TRIANGLES]
    if len(parts) != 1:
        raise SystemExit(f"삼각형 {HEAD_TRIANGLES}개짜리 부품을 하나로 찾지 못했다({len(parts)}개)")
    ARM.mkdir(parents=True, exist_ok=True)
    write_stl(ARM / "tool_head.stl", head_to_tool_frame(parts[0]))
    print(f"끝단 부품을 떼어 냈다 → {ARM / 'tool_head.stl'}")


# ---------- 팔 ----------

def _box(span) -> tuple[str, str]:
    lo = head_to_tool_frame(np.array([span[0][0], span[1][0], span[2][0]]))
    hi = head_to_tool_frame(np.array([span[0][1], span[1][1], span[2][1]]))
    centre, half = (lo + hi) / 2, np.abs(hi - lo) / 2
    return " ".join(f"{v:.5f}" for v in centre), " ".join(f"{v:.5f}" for v in half)


def _quat_mul(a, b):
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return (aw * bw - ax * bx - ay * by - az * bz, aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx, aw * bz + ax * by - ay * bx + az * bw)


def _axis_quat(axis: str, deg: float):
    h = math.radians(deg) / 2
    v = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}[axis]
    return (math.cos(h), v[0] * math.sin(h), v[1] * math.sin(h), v[2] * math.sin(h))


def add_rod(head: ET.Element, asset: ET.Element, rod: dict) -> None:
    """캡(옛 레이저 기둥에 끼움) + 막대 + 빨간 끝. 캡·막대는 부딪힘 형상이고, 빨간 끝은 닿아야 하므로 부딪힘에서 뺀다
    (막대 부딪힘 형상은 끝에서 끝 지름만큼 짧게 끝난다)."""
    ax, ay = (v * 1e-3 for v in rod["axis_xy_mm"])
    z_top, z_neck, z_root, z_tip = (rod[k] * 1e-3 for k in ("cap_top_z_mm", "cap_neck_z_mm", "root_z_mm", "tip_z_mm"))
    r_rod, r_tip = rod["diameter_mm"] * 5e-4, rod["tip_diameter_mm"] * 5e-4
    h_head, h_neck = rod["cap_mm"]["head"] * 5e-4, rod["cap_mm"]["neck"] * 5e-4
    ET.SubElement(asset, "material", name="cap_black", rgba="0.06 0.06 0.06 1")
    ET.SubElement(asset, "material", name="rod_steel", rgba="0.78 0.79 0.81 1", specular="0.8", shininess="0.8")
    ET.SubElement(asset, "material", name="tip_red", rgba="0.85 0.05 0.08 1", specular="0.4")
    for name, z0, z1, h in (("cap_head", z_top, z_neck, h_head), ("cap_neck", z_neck, z_root, h_neck)):
        ET.SubElement(head, "geom", name=name, type="box", material="cap_black", group="2",
                      pos=f"{ax:.5f} {ay:.5f} {(z0 + z1) / 2:.5f}", size=f"{h:.5f} {h:.5f} {abs(z1 - z0) / 2:.5f}", mass="0.004")
    ET.SubElement(head, "geom", name="rod", type="capsule", material="rod_steel", group="2", mass="0.006",
                  fromto=f"{ax:.5f} {ay:.5f} {z_root:.5f} {ax:.5f} {ay:.5f} {z_tip + 2 * r_tip + r_rod:.5f}",
                  size=f"{r_rod:.5f}")
    ET.SubElement(head, "geom", name="rod_tip", type="sphere", material="tip_red", contype="0", conaffinity="0",
                  group="2", mass="0", pos=f"{ax:.5f} {ay:.5f} {z_tip + r_tip:.5f}", size=f"{r_tip:.5f}")
    ET.SubElement(head, "site", name="tip", pos=f"{ax:.5f} {ay:.5f} {z_tip:.5f}", quat="0 1 0 0",
                  size="0.0015", rgba="1 0.1 0.1 1", group="3")


def build_arm(tool: dict, camera_key: str = "camera") -> ET.ElementTree:
    tree = ET.parse(VENDOR / "so101.xml")
    root = tree.getroot()
    root.set("model", "weld_arm")
    root.find("compiler").set("meshdir", "../vendor/robotstudio_so101/assets")

    cam = tool[camera_key]
    visual = root.find("visual")
    ET.SubElement(visual, "global", offwidth=str(max(1280, cam["width"])), offheight=str(max(960, cam["height"])))

    # 그리퍼를 떼어 내고 그 몸체(wrist_roll 관절의 자식)를 끝단으로 바꾼다
    head = root.find(".//body[@name='gripper']")
    for child in list(head):
        if not (child.tag == "joint" and child.get("name") == "wrist_roll"):
            head.remove(child)
    head.set("name", "tool_head")

    asset = root.find("asset")
    unused = ("wrist_roll_follower", "moving_jaw")
    for el in list(asset):
        name = el.get("file", "") + el.get("name", "")
        if any(u in name for u in unused):
            asset.remove(el)
    for mat in asset.findall("material"):
        if "sts3215" not in mat.get("name"):
            mat.set("rgba", PRINT_BLUE)
    ET.SubElement(asset, "mesh", name="tool_head", file="../../../arm/tool_head.stl")
    ET.SubElement(asset, "material", name="tool_head_material", rgba=PRINT_BLUE)
    ET.SubElement(asset, "material", name="laser_body", rgba="0.75 0.62 0.2 1")
    ET.SubElement(asset, "material", name="camera_body", rgba="0.05 0.05 0.05 1")

    tower_c, tower_h = _box(TOWER)
    plate_c, plate_h = _box(SIDE_PLATE)
    boss_mid = (HORN_SEAT_Z - sum(BOSS_Z) / 2) * 1e-3
    mass = float(tool["head_mass_kg"])
    com = head_to_tool_frame(np.array([165.0, HORN_CENTER_XY[1], 35.0]))
    ET.SubElement(head, "inertial", pos=" ".join(f"{v:.5f}" for v in com), mass=f"{mass}",
                  diaginertia=" ".join(f"{mass * v:.3e}" for v in (6.0e-4, 7.5e-4, 4.0e-4)))
    ET.SubElement(head, "geom", type="mesh", mesh="tool_head", material="tool_head_material",
                  **{"class": "visual"})
    ET.SubElement(head, "geom", name="head_tower", type="box", pos=tower_c, size=tower_h, **{"class": "collision"})
    ET.SubElement(head, "geom", name="head_plate", type="box", pos=plate_c, size=plate_h, **{"class": "collision"})
    ET.SubElement(head, "geom", name="head_boss", type="cylinder", pos=f"0 0 {boss_mid:.5f}",
                  size=f"{BOSS_R * 1e-3:.4f} {(BOSS_Z[1] - BOSS_Z[0]) / 2 * 1e-3:.4f}", **{"class": "collision"})

    # 옛 레이저 출구: 구멍 끝에서 -z로 나간다. 사이트의 z축 = 빔 방향(= 막대 방향)
    exit_pt = head_to_tool_frame(np.array([LASER_BORE_XY[0], LASER_BORE_XY[1], LASER_EXIT_Z]))
    rod = tool.get("rod")
    if rod is None:
        ET.SubElement(head, "geom", name="laser_module", type="cylinder", material="laser_body",
                      pos=f"{exit_pt[0]:.5f} {exit_pt[1]:.5f} {exit_pt[2] + 0.018:.5f}", size="0.005 0.020",
                      contype="0", conaffinity="0", group="2", mass="0")
    ET.SubElement(head, "site", name="laser", pos=" ".join(f"{v:.5f}" for v in exit_pt), quat="0 1 0 0",
                  size="0.002", rgba="1 0 0 1", group="3")
    if rod is not None:
        add_rod(head, asset, rod)

    # 카메라(가정값): MuJoCo 카메라는 자기 -z를 본다. 끝단 -z를 보게 두고 막대 쪽으로 기울일 수 있다
    cx, cy, cz = (v * 1e-3 for v in cam["pos_mm"])
    q = _quat_mul(_axis_quat("z", cam["roll_deg"]), _axis_quat("y", -cam["toe_in_deg"]))
    qs = " ".join(f"{v:.6f}" for v in q)
    ET.SubElement(head, "camera", name="wrist_cam", mode="fixed", pos=f"{cx:.5f} {cy:.5f} {cz:.5f}", quat=qs,
                  fovy=str(cam["fovy_deg"]), resolution=f"{cam['width']} {cam['height']}")
    ET.SubElement(head, "geom", name="camera_board", type="box", material="camera_body",
                  pos=f"{cx:.5f} {cy:.5f} {cz + 0.006:.5f}", quat=qs, size="0.019 0.019 0.004",
                  contype="0", conaffinity="0", group="2", mass="0")

    actuators = root.find("actuator")
    for act in list(actuators):
        if act.get("name") == "gripper":
            actuators.remove(act)
    return tree


# ---------- 작업물과 이음선 ----------

def circle_seam(centre, axis_y: float, radius: float, n: int = 181):
    """y = axis_y 평면 위, 축이 y방향인 원. 위쪽(+z)이 0°, 팔 쪽(-x)이 -90°."""
    out = []
    for deg in np.linspace(-180, 180, n):
        a = math.radians(deg)
        normal = (math.sin(a), 0.0, math.cos(a))
        out.append({"deg": float(deg),
                    "p": [centre[0] + radius * normal[0], axis_y, centre[2] + radius * normal[2]],
                    "n": list(normal)})
    return out


def line_seam(p0, p1, normal, n: int = 51):
    p0, p1 = np.array(p0), np.array(p1)
    return [{"s": float(s), "p": (p0 + (p1 - p0) * s).tolist(), "n": list(normal)} for s in np.linspace(0, 1, n)]


def scene_base(name: str, arm: str = "weld_arm.xml") -> ET.Element:
    """arm: 막대 끝단(weld_arm.xml, ADR 0034) 또는 옛 레이저 끝단(weld_arm_laser.xml: 연결핀·파이프 장면, 옛 시연)."""
    root = ET.Element("mujoco", model=name)
    ET.SubElement(root, "include", file=arm)
    ET.SubElement(root, "statistic", center="0.18 0 0.1", extent="0.5")
    vis = ET.SubElement(root, "visual")
    ET.SubElement(vis, "headlight", diffuse="0.5 0.5 0.5", ambient="0.35 0.35 0.35", specular="0 0 0")
    ET.SubElement(vis, "rgba", haze="0.15 0.2 0.3 1")
    asset = ET.SubElement(root, "asset")
    ET.SubElement(asset, "texture", type="skybox", builtin="gradient", rgb1="0.75 0.8 0.85", rgb2="0.25 0.28 0.32",
                  width="256", height="1536")
    ET.SubElement(asset, "texture", type="2d", name="bench", builtin="checker", rgb1="0.72 0.72 0.70",
                  rgb2="0.66 0.66 0.64", width="256", height="256")
    ET.SubElement(asset, "material", name="bench", texture="bench", texrepeat="8 8", reflectance="0.05")
    ET.SubElement(asset, "material", name="zinc", rgba="0.78 0.72 0.42 1", specular="0.8", shininess="0.7",
                  reflectance="0.15")
    ET.SubElement(asset, "material", name="steel", rgba="0.42 0.44 0.47 1", specular="0.6", shininess="0.5")
    ET.SubElement(asset, "material", name="laser_spot", rgba="1 0.05 0.05 1", emission="1")
    world = ET.SubElement(root, "worldbody")
    ET.SubElement(world, "light", pos="0.2 -0.4 0.9", dir="0 0.4 -0.9", diffuse="0.8 0.8 0.8", castshadow="true")
    ET.SubElement(world, "geom", name="bench", type="plane", size="0 0 0.05", material="bench")
    ET.SubElement(world, "camera", name="overview", pos="0.62 -0.62 0.42", xyaxes="0.72 0.69 0 -0.25 0.26 0.93")
    ET.SubElement(world, "camera", name="side", pos="0.16 -0.85 0.14", xyaxes="1 0 0 0 0.1 1")
    spot = ET.SubElement(world, "body", name="laser_spot", mocap="true", pos="0 0 -1")
    ET.SubElement(spot, "geom", type="sphere", size="0.0012", material="laser_spot", contype="0", conaffinity="0",
                  group="1")
    return root


def scene_pin(x: float = 0.24, tube_d: float = 0.0427, collar_d: float = 0.0486, collar_w: float = 0.020,
              length: float = 0.22):
    """연결핀을 팔 앞에 가로(y축 방향)로 눕힌다. 치수는 실측 전 가정값."""
    root = scene_base("scene_pin", "weld_arm_laser.xml")
    world = root.find("worldbody")
    z = collar_d / 2
    body = ET.SubElement(world, "body", name="pin", pos=f"{x} 0 {z}")
    ET.SubElement(body, "geom", name="pin_tube", type="cylinder", material="zinc", euler="1.5708 0 0",
                  size=f"{tube_d / 2} {length / 2}")
    ET.SubElement(body, "geom", name="pin_collar", type="cylinder", material="zinc", euler="1.5708 0 0",
                  size=f"{collar_d / 2} {collar_w / 2}")
    seams = {"frame": "world, m", "assumed_dimensions": True,
             "collar_left": circle_seam((x, 0, z), +(collar_w / 2 + SEAM_INSET), tube_d / 2),
             "collar_right": circle_seam((x, 0, z), -(collar_w / 2 + SEAM_INSET), tube_d / 2)}
    return root, seams


def scene_pipe(x: float = 0.24, side: float = 0.050, piece: float = 0.12, gap: float = 0.001):
    """사각 파이프 두 개를 y축 방향으로 맞댄다. 윗면 이음선은 x방향 직선. 치수는 실측 전 가정값."""
    root = scene_base("scene_pipe", "weld_arm_laser.xml")
    world = root.find("worldbody")
    half = side / 2
    for sign, name in ((+1, "pipe_a"), (-1, "pipe_b")):
        ET.SubElement(world, "geom", name=name, type="box", material="steel",
                      pos=f"{x} {sign * (piece / 2 + gap / 2)} {half}", size=f"{half} {piece / 2} {half}")
    # 틈의 바닥(이음 뿌리). 윗면보다 0.5mm 낮아서 레이저 점이 틈 안에 맺힌다
    ET.SubElement(world, "geom", name="pipe_root", type="box", material="steel", rgba="0.2 0.2 0.22 1",
                  pos=f"{x} 0 {half - 0.00025}", size=f"{half} {gap / 2} {half - 0.00025}")
    seams = {"frame": "world, m", "assumed_dimensions": True,
             "butt_top": line_seam((x - half, 0, side), (x + half, 0, side), (0, 0, 1))}
    return root, seams


# 알루미늄 프레임(ADR 0034, 실측 sim/docs/rod-frame.md). 프레임 좌표(m): u = 아래 가로대를 따라 A 끝(0) → C 끝,
# v = 앞판 뒷면(0) → 팔 쪽 면(P) → 다리 끝(P + 다리), z = 위. 기둥 자리(u, 왼쪽 면)와 브래킷 자리는 사진에서 읽은 어림이다.
FRAME_PROFILE = 0.020
FRAME_LENGTH = 0.530      # A ~ C (53cm)
FRAME_HEIGHT = 0.302      # 바깥 높이 (30.2cm, 가로대 사이 26.2cm)
FRAME_LEG = 0.280         # 다리 (28cm)
FRAME_POSTS = {"A": 0.0, "B": 0.120, "C": 0.510}   # 기둥 왼쪽 면 u. B ~ C 39cm(실측)에서 B를 놓았다
BRACKET_LEGS = (0.020, 0.025)  # 삼각 브래킷 두 다리(사용자 실측: 짧은 쪽 2cm, 긴 쪽 2.5cm). 짧은 다리가 첫 면(가로대 쪽)에 붙는다고 보았다
BRACKET_WIDTH = 0.018
# 브래킷이 붙은 쪽(사진): +1 = C 쪽(u+), -1 = A 쪽(u-)
FRAME_BRACKETS = {"leg": {"A": (+1,), "B": (+1,), "C": (-1,)},
                  "post": {"A": (+1,), "B": (+1,), "C": (-1,)},
                  "top": {"A": (+1,), "B": (-1,), "C": (-1,)}}


def scene_frame(d: float = 0.30, y_b: float = 0.10, yaw_deg: float = 0.0):
    """알루미늄 프레임을 팔 앞에 둔다. 아래 가로대의 팔 쪽 면이 x = d, B 기둥 가운데가 y = y_b(팔 왼쪽이 +y), 다리는 팔 쪽(-x)으로 눕는다.
    yaw_deg: 프레임을 B 마디 둘레로 돌린다(위에서 반시계 +). 이음선 후보는 마디마다 두 프로파일이 맞닿은 선분(안쪽 모서리)이다."""
    P = FRAME_PROFILE
    root = scene_base("scene_frame")
    asset, world = root.find("asset"), root.find("worldbody")
    ET.SubElement(asset, "material", name="alu", rgba="0.74 0.76 0.79 1", specular="0.7", shininess="0.6", reflectance="0.08")
    ET.SubElement(asset, "material", name="alu_slot", rgba="0.36 0.38 0.40 1")
    ET.SubElement(asset, "material", name="bracket", rgba="0.83 0.84 0.86 1", specular="0.9", shininess="0.9")
    uB = FRAME_POSTS["B"] + P / 2
    c, s_ = math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))
    origin = np.array([d + P, y_b + uB, 0.0])   # (u, v) = (0, 0)을 B 둘레로 돌리기 전 자리
    R = np.array([[0.0, -1.0, 0.0], [-1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])  # (u, v, z) → (x, y, z): u는 -y, v는 -x
    pivot = np.array([d, y_b, 0.0])
    Rz = np.array([[c, -s_, 0.0], [s_, c, 0.0], [0.0, 0.0, 1.0]])

    def W(u, v, z):
        p = origin + R @ np.array([u, v, z], float)
        return pivot + Rz @ (p - pivot)

    def Wd(du, dv, dz):
        return Rz @ R @ np.array([du, dv, dz], float)

    quat = f"{math.cos(math.radians(yaw_deg) / 2):.6f} 0 0 {math.sin(math.radians(yaw_deg) / 2):.6f}"
    fr = ET.SubElement(world, "body", name="frame", pos="0 0 0", quat="1 0 0 0")
    bars = {"base": ((0, FRAME_LENGTH), (0, P), (0, P)),
            "top": ((0, FRAME_LENGTH), (0, P), (FRAME_HEIGHT - P, FRAME_HEIGHT))}
    for k, u0 in FRAME_POSTS.items():
        bars[f"post_{k}"] = ((u0, u0 + P), (0, P), (P, FRAME_HEIGHT - P))
        bars[f"leg_{k}"] = ((u0, u0 + P), (P, P + FRAME_LEG), (0, P))
    for name, ((u0, u1), (v0, v1), (z0, z1)) in bars.items():
        centre = W((u0 + u1) / 2, (v0 + v1) / 2, (z0 + z1) / 2)
        half = np.abs(R @ np.array([u1 - u0, v1 - v0, z1 - z0])) / 2
        ET.SubElement(fr, "geom", name=f"frame_{name}", type="box", material="alu", quat=quat,
                      pos=" ".join(f"{v:.5f}" for v in centre), size=" ".join(f"{v:.5f}" for v in half))
        # 홈(2020의 6mm 홈)을 긴 면마다 어두운 띠로 그린다(보이기만)
        size_uvz = np.array([u1 - u0, v1 - v0, z1 - z0])
        ax = int(np.argmax(size_uvz))
        for side in range(3):
            if side == ax:
                continue
            for sign in (-1, 1):
                off = np.zeros(3)
                off[side] = sign * (size_uvz[side] / 2 + 5e-5)
                dims = np.full(3, 0.003)
                dims[ax], dims[side] = size_uvz[ax] / 2 - 0.001, 5e-5
                cen = np.array([(u0 + u1) / 2, (v0 + v1) / 2, (z0 + z1) / 2]) + off
                ET.SubElement(fr, "geom", type="box", material="alu_slot", quat=quat, contype="0", conaffinity="0",
                              group="1", mass="0", pos=" ".join(f"{v:.5f}" for v in W(*cen)),
                              size=" ".join(f"{v:.5f}" for v in np.abs(R @ dims)))

    seams = {"frame": "world, m", "assumed_dimensions": True,
             "placement": {"d": d, "y_b": y_b, "yaw_deg": yaw_deg, "profile": P, "posts_u": FRAME_POSTS},
             "candidates": {}}
    nb = [0]

    def bracket(corner, e, n1, n2, c0):
        """안쪽 모서리(corner, 방향 e)에서 n1 쪽으로 짧은 다리, n2 쪽으로 긴 다리(BRACKET_LEGS)인 쐐기(볼록 껍질).
        n1·n2는 두 면의 법선이고, n1 방향 다리는 n2 면(가로대) 위에 눕는다."""
        pts = []
        la, lb = BRACKET_LEGS
        for cc in (c0, c0 + BRACKET_WIDTH):
            for a, b in ((0, 0), (la, 0), (0, lb)):
                pts.append(corner + cc * e + a * n1 + b * n2)
        nb[0] += 1
        name = f"bracket_{nb[0]}"
        ET.SubElement(asset, "mesh", name=name, vertex=" ".join(f"{v:.5f}" for p in pts for v in p))
        ET.SubElement(fr, "geom", name=name, type="mesh", mesh=name, material="bracket")

    def seam(name, node, kind, p0, p1, n1, n2, blocked):
        n = (n1 + n2) / np.linalg.norm(n1 + n2)
        pts = line_seam(p0, p1, n.tolist(), n=21)
        seams[name] = pts
        seams["candidates"][name] = {"node": node, "kind": kind, "length_mm": round(float(np.linalg.norm(p1 - p0)) * 1e3, 1),
                                     "faces_normals": [n1.round(4).tolist(), n2.round(4).tolist()],
                                     "blocked_by": "bracket" if blocked else None}

    U, V, Z = Wd(1, 0, 0), Wd(0, 1, 0), Wd(0, 0, 1)
    for k, u0 in FRAME_POSTS.items():
        for sgn in (-1, +1):
            uc = u0 if sgn < 0 else u0 + P
            if not (0 < uc < FRAME_LENGTH):
                continue   # 가로대 끝과 같은 면 = 바깥 모서리
            side = "a" if sgn < 0 else "c"
            # 다리 옆면 ↔ 가로대 팔 쪽 면: 세로 선(z 0 → P)
            blk = sgn in FRAME_BRACKETS["leg"][k]
            if blk:
                bracket(W(uc, P, 0), Z, sgn * U, V, 0.001)
            seam(f"{k}_leg_{side}", k, "inside_corner", W(uc, P, 0), W(uc, P, P), sgn * U, V, blk)
            # 기둥 옆면 ↔ 가로대 윗면: 가로 선(v 0 → P)
            blk = sgn in FRAME_BRACKETS["post"][k]
            if blk:
                bracket(W(uc, 0, P), V, sgn * U, Z, 0.001)
            seam(f"{k}_post_{side}", k, "inside_corner", W(uc, 0, P), W(uc, P, P), sgn * U, Z, blk)
            # 기둥 옆면 ↔ 위 가로대 아랫면
            blk = sgn in FRAME_BRACKETS["top"][k]
            if blk:
                bracket(W(uc, 0, FRAME_HEIGHT - P), V, sgn * U, -Z, 0.001)
            seam(f"{k}_top_{side}", k, "inside_corner", W(uc, 0, FRAME_HEIGHT - P), W(uc, P, FRAME_HEIGHT - P), sgn * U, -Z, blk)
        # 다리 윗면 ↔ 기둥 팔 쪽 면: 가로 선(u 방향)
        seam(f"{k}_leg_top", k, "inside_corner", W(u0, P, P), W(u0 + P, P, P), Z, V, False)
    return root, seams


def write_frames(path: Path) -> None:
    """관절이 모두 0일 때 끝단·레이저·카메라의 자세를 적는다. 다른 도구로 옮긴 모델(USD 등)과 대조하는 기준이다.

    좌표는 받침(base) 기준, m. axes의 i번째 행이 그 물체의 i번째 축(x, y, z)의 방향이다.
    """
    import mujoco

    model = mujoco.MjModel.from_xml_path(str(OUT / "weld_arm.xml"))
    data = mujoco.MjData(model)
    mujoco.mj_forward(model, data)

    def frame(pos, mat):
        return {"pos": [round(float(v), 6) for v in pos],
                "axes": [[round(float(v), 6) for v in row] for row in np.asarray(mat).reshape(3, 3).T]}

    head, laser, cam = model.body("tool_head").id, model.site("laser").id, model.camera("wrist_cam").id
    frames = {
        "note": "all joints at 0; frame = base; metres; axes[i] = direction of local axis i",
        "tool_head": frame(data.xpos[head], data.xmat[head]),
        "laser": frame(data.site_xpos[laser], data.site_xmat[laser]),
        **({"tip": frame(data.site_xpos[model.site("tip").id], data.site_xmat[model.site("tip").id])}
           if any(model.site(i).name == "tip" for i in range(model.nsite)) else {}),
        "wrist_cam": frame(data.cam_xpos[cam], data.cam_xmat[cam]),
        "wrist_cam_local": {"pos": [round(float(v), 6) for v in model.cam_pos[cam]],
                            "quat_wxyz": [round(float(v), 6) for v in model.cam_quat[cam]],
                            "fovy_deg": float(model.cam_fovy[cam]),
                            "resolution": [int(v) for v in model.cam_resolution[cam]]},
    }
    path.write_text(json.dumps(frames, indent=1), encoding="utf-8")


def write_xml(path: Path, root: ET.Element | ET.ElementTree) -> None:
    tree = root if isinstance(root, ET.ElementTree) else ET.ElementTree(root)
    ET.indent(tree, space="  ")
    tree.write(path, encoding="utf-8", xml_declaration=False)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--plate", type=Path, help="끝단이 들어 있는 출력판 STL(plate_01.stl). 주면 끝단을 다시 떼어 낸다")
    args = ap.parse_args()
    if args.plate:
        extract_head(args.plate)
    if not (ARM / "tool_head.stl").exists():
        raise SystemExit("sim/arm/tool_head.stl 이 없다. --plate 로 출력판 파일을 준다")
    if not (VENDOR / "so101.xml").exists():
        raise SystemExit("공식 모델이 없다. 먼저: uv run --project sim python sim/fetch_so101.py")

    tool = json.loads((ARM / "tool.json").read_text(encoding="utf-8"))
    OUT.mkdir(exist_ok=True)
    write_xml(OUT / "weld_arm.xml", build_arm(tool))
    write_xml(OUT / "weld_arm_laser.xml", build_arm(json.loads((ARM / "tool.laser.json").read_text(encoding="utf-8"))))
    for name, (root, seams) in {"scene_pin": scene_pin(), "scene_pipe": scene_pipe(), "scene_frame": scene_frame()}.items():
        write_xml(OUT / f"{name}.xml", copy.deepcopy(root))
        (OUT / f"{name}.seam.json").write_text(json.dumps(seams, indent=1), encoding="utf-8")
    write_frames(OUT / "weld_arm.frames.json")
    print(f"모델을 만들었다 → {OUT}")


if __name__ == "__main__":
    main()
