"""우리 팔의 MuJoCo 모델을 만든다: 공식 SO-101(그리퍼 제외) + 우리 끝단(레이저·카메라).

    uv run --project sim python sim/make_model.py                       # 모델·장면 생성
    uv run --project sim python sim/make_model.py --plate plate_01.stl  # 출력판 파일에서 끝단을 다시 떼어 낸다

만드는 것(sim/model/, 손으로 고치지 않는다):
    weld_arm.xml        팔. 관절 5개(shoulder_pan, shoulder_lift, elbow_flex, wrist_flex, wrist_roll)
    scene_pin.xml       팔 앞에 가로로 눕힌 연결핀(원통 둘레 이음 2개)
    scene_pipe.xml      사각 파이프 맞대기(윗면 직선 이음)
    scene_*.seam.json   이음선 정답(점과 바깥쪽 법선, m)
    weld_arm.frames.json  관절 0에서 끝단·레이저·카메라 자세(다른 도구로 옮긴 모델과 대조하는 기준)

끝단 좌표계: 원점 = 손목 회전축 위의 서보 혼 면, -z = 끝단이 뻗는 방향, 레이저는 +x로 25mm.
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


def build_arm(tool: dict) -> ET.ElementTree:
    tree = ET.parse(VENDOR / "so101.xml")
    root = tree.getroot()
    root.set("model", "weld_arm")
    root.find("compiler").set("meshdir", "../vendor/robotstudio_so101/assets")

    cam = tool["camera"]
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

    # 레이저: 구멍 끝에서 -z로 나간다. 사이트의 z축 = 빔 방향
    exit_pt = head_to_tool_frame(np.array([LASER_BORE_XY[0], LASER_BORE_XY[1], LASER_EXIT_Z]))
    ET.SubElement(head, "geom", name="laser_module", type="cylinder", material="laser_body",
                  pos=f"{exit_pt[0]:.5f} {exit_pt[1]:.5f} {exit_pt[2] + 0.018:.5f}", size="0.005 0.020",
                  contype="0", conaffinity="0", group="2", mass="0")
    ET.SubElement(head, "site", name="laser", pos=" ".join(f"{v:.5f}" for v in exit_pt), quat="0 1 0 0",
                  size="0.002", rgba="1 0 0 1", group="3")

    # 카메라(가정값): MuJoCo 카메라는 자기 -z를 본다. 끝단 -z를 보게 두고 레이저 쪽으로 기울일 수 있다
    cx, cy, cz = (v * 1e-3 for v in cam["pos_mm"])
    if "quat_wxyz" in cam:  # 실물 보정 값(끝단 좌표, MuJoCo 카메라 축)
        q = np.asarray(cam["quat_wxyz"], dtype=float) / np.linalg.norm(cam["quat_wxyz"])
    else:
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


def scene_base(name: str) -> ET.Element:
    root = ET.Element("mujoco", model=name)
    ET.SubElement(root, "include", file="weld_arm.xml")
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
              length: float = 0.22, y: float = 0.0, yaw_deg: float = 0.0):
    """연결핀을 팔 앞에 가로(y축 방향)로 눕힌다. 치수는 실측 전 가정값.

    y, yaw_deg(수직축으로 돌린 각)를 주면 그만큼 옮겨 놓는다(놓을 자리 찾기용). 기본값이면 예전과 같은 장면이다.
    """
    root = scene_base("scene_pin")
    world = root.find("worldbody")
    z = collar_d / 2
    yaw = np.radians(yaw_deg)
    attrs = {"name": "pin", "pos": f"{x} {y} {z}" if (y or yaw_deg) else f"{x} 0 {z}"}
    if yaw_deg:
        attrs["quat"] = f"{np.cos(yaw / 2)} 0 0 {np.sin(yaw / 2)}"
    body = ET.SubElement(world, "body", **attrs)
    ET.SubElement(body, "geom", name="pin_tube", type="cylinder", material="zinc", euler="1.5708 0 0",
                  size=f"{tube_d / 2} {length / 2}")
    ET.SubElement(body, "geom", name="pin_collar", type="cylinder", material="zinc", euler="1.5708 0 0",
                  size=f"{collar_d / 2} {collar_w / 2}")
    seams = {"frame": "world, m", "assumed_dimensions": True,
             "collar_left": circle_seam((x, 0, z), +(collar_w / 2 + SEAM_INSET), tube_d / 2),
             "collar_right": circle_seam((x, 0, z), -(collar_w / 2 + SEAM_INSET), tube_d / 2)}
    if y or yaw_deg:
        c, s_ = np.cos(yaw), np.sin(yaw)
        rot = np.array([[c, -s_, 0], [s_, c, 0], [0, 0, 1]])
        for name in ("collar_left", "collar_right"):
            for pt in seams[name]:
                local = np.array(pt["p"]) - np.array([x, 0, z])
                pt["p"] = (np.array([x, y, z]) + rot @ local).tolist()
                pt["n"] = (rot @ np.array(pt["n"])).tolist()
    return root, seams


def scene_pipe(x: float = 0.24, side: float = 0.050, piece: float = 0.12, gap: float = 0.001,
               y: float = 0.0, yaw_deg: float = 0.0, z: float = 0.0):
    """사각 파이프 두 개를 y축 방향으로 맞댄다. 윗면 이음선은 x방향 직선. 치수는 실측 전 가정값.

    y, yaw_deg(작업물을 수직축으로 돌린 각), z(받침대 높이)를 주면 그만큼 옮겨 놓는다(놓을 자리 찾기용).
    z > 0이면 파이프 아래에 받침대 상자를 둔다. 기본값이면 예전과 같은 장면이다.
    """
    root = scene_base("scene_pipe")
    world = root.find("worldbody")
    half = side / 2
    yaw = np.radians(yaw_deg)
    holder = world
    if y or yaw_deg or z:
        holder = ET.SubElement(world, "body", name="work", pos=f"{x} {y} {z}",
                               quat=f"{np.cos(yaw / 2)} 0 0 {np.sin(yaw / 2)}")
        if z > 0:
            ET.SubElement(holder, "geom", name="stand", type="box", material="steel", rgba="0.35 0.35 0.38 1",
                          pos=f"0 0 {-z / 2}", size=f"{half + 0.01} {piece + 0.01} {z / 2}")
        ox = 0.0
    else:
        ox = x
    for sign, name in ((+1, "pipe_a"), (-1, "pipe_b")):
        ET.SubElement(holder, "geom", name=name, type="box", material="steel",
                      pos=f"{ox} {sign * (piece / 2 + gap / 2)} {half}", size=f"{half} {piece / 2} {half}")
    # 틈의 바닥(이음 뿌리). 윗면보다 0.5mm 낮아서 레이저 점이 틈 안에 맺힌다
    ET.SubElement(holder, "geom", name="pipe_root", type="box", material="steel", rgba="0.2 0.2 0.22 1",
                  pos=f"{ox} 0 {half - 0.00025}", size=f"{half} {gap / 2} {half - 0.00025}")
    c, s_ = np.cos(yaw), np.sin(yaw)

    def world_pt(lx):
        return (x + c * lx, y + s_ * lx, z + side)

    seams = {"frame": "world, m", "assumed_dimensions": True,
             "butt_top": line_seam(world_pt(-half), world_pt(half), (0, 0, 1))}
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
    for name, (root, seams) in {"scene_pin": scene_pin(), "scene_pipe": scene_pipe()}.items():
        write_xml(OUT / f"{name}.xml", copy.deepcopy(root))
        (OUT / f"{name}.seam.json").write_text(json.dumps(seams, indent=1), encoding="utf-8")
    write_frames(OUT / "weld_arm.frames.json")
    print(f"모델을 만들었다 → {OUT}")


if __name__ == "__main__":
    main()
