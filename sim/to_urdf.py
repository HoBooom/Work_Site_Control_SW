"""우리 팔(sim/model/weld_arm.xml) → 관제 트윈용 URDF(digital-twin/assets/robot/so101-welder/).

    uv run --project sim python sim/to_urdf.py          # 먼저 fetch_so101.py, make_model.py

관제 웹(/lab/robot?robot=so101-welder&live=…)이 실제 팔의 관절각(arm/status joints_deg → robot/state)으로 움직이는 모델이다.
관절 이름은 팔 브리지가 보내는 이름(so101_1~so101_5)을 쓴다. 메시는 공식 SO-101(Apache-2.0)과 우리 끝단 STL을 그대로 복사한다.
MJCF의 pos·quat는 원래 메시 좌표 기준이므로(컴파일 뒤 값이 아니라) XML 값을 그대로 옮긴다. 생성물: 손으로 고치지 않는다.
"""
from __future__ import annotations

import shutil
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

SIM = Path(__file__).resolve().parent
SRC = SIM / "model" / "weld_arm.xml"
OUT = SIM.parent / "digital-twin" / "assets" / "robot" / "so101-welder"

# MJCF 관절 → 브리지 이름(follow5.py 서보 순서 1~5)
JOINTS = {
    "shoulder_pan": "so101_1",
    "shoulder_lift": "so101_2",
    "elbow_flex": "so101_3",
    "wrist_flex": "so101_4",
    "wrist_roll": "so101_5",
}


def vec(s: str | None, n: int, default: list[float]) -> np.ndarray:
    return np.array([float(x) for x in s.split()]) if s else np.array(default, float)


def quat_to_rpy(q: np.ndarray) -> np.ndarray:
    """MJCF 쿼터니언(w x y z, 정규화 전) → URDF rpy(R = Rz(y)·Ry(p)·Rx(r))"""
    w, x, y, z = q / np.linalg.norm(q)
    R = np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
            [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
            [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
        ]
    )
    p = np.arcsin(-np.clip(R[2, 0], -1, 1))
    if abs(np.cos(p)) > 1e-6:
        r, yw = np.arctan2(R[2, 1], R[2, 2]), np.arctan2(R[1, 0], R[0, 0])
    else:  # 짐벌 잠김: yaw를 0으로
        r, yw = np.arctan2(-R[1, 2], R[1, 1]), 0.0
    return np.array([r, p, yw])


def stl(tris: np.ndarray) -> bytes:
    """삼각형 (n, 3, 3) → 바이너리 STL"""
    n = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    rec = np.zeros(len(tris), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"], rec["v"] = n, tris
    return b"\0" * 80 + np.uint32(len(tris)).tobytes() + rec.tobytes()


def box_tris(h: np.ndarray) -> np.ndarray:
    """반 크기 h인 상자(가운데 원점)"""
    c = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]) * h
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return np.array([[c[a], c[b], c[d]] for a, b, cc, d in faces for a, b, d in ((a, b, cc), (a, cc, d))])


def cylinder_tris(r: float, half: float, seg: int = 24) -> np.ndarray:
    """Z축 원기둥(가운데 원점)"""
    t = np.linspace(0, 2 * np.pi, seg, endpoint=False)
    ring = np.stack([r * np.cos(t), r * np.sin(t), np.zeros(seg)], 1)
    lo, hi = ring - [0, 0, half], ring + [0, 0, half]
    out = []
    for i in range(seg):
        j = (i + 1) % seg
        out += [[lo[i], lo[j], hi[j]], [lo[i], hi[j], hi[i]], [[0, 0, half], hi[i], hi[j]], [[0, 0, -half], lo[j], lo[i]]]
    return np.array(out, float)


def f(a) -> str:
    return " ".join(f"{v:.10g}" for v in np.where(np.abs(a) < 1e-12, 0.0, a))


def origin(el: ET.Element) -> str:
    return f'<origin xyz="{f(vec(el.get("pos"), 3, [0, 0, 0]))}" rpy="{f(quat_to_rpy(vec(el.get("quat"), 4, [1, 0, 0, 0])))}"/>'


def main() -> int:
    if not SRC.exists():
        print(f"{SRC} 없음: 먼저 sim/make_model.py", file=sys.stderr)
        return 1
    root = ET.parse(SRC).getroot()
    meshdir = (SRC.parent / root.find("compiler").get("meshdir")).resolve()
    meshes: dict[str, Path] = {}
    for m in root.find("asset").iter("mesh"):
        if not m.get("file"):
            continue
        p = (meshdir / m.get("file")).resolve()
        meshes[m.get("name") or Path(m.get("file")).stem] = p
    colors = {m.get("name"): m.get("rgba") for m in root.find("asset").iter("material") if m.get("rgba")}

    links: list[str] = []
    joints: list[str] = []
    used: set[str] = set()
    made: dict[str, bytes] = {}  # MJCF 기본 도형 → STL(하네스가 "삼각형 = STL 합"으로 검사한다)
    used_mat: set[str] = set()

    def visuals(body: ET.Element) -> list[str]:
        out = []
        for g in body.findall("geom"):
            visual = g.get("class") == "visual" or g.get("group") == "2"
            if not visual:
                continue
            typ = g.get("type") or ("mesh" if g.get("mesh") else "sphere")
            size = vec(g.get("size"), 3, [0, 0, 0])
            if typ == "mesh":
                name = g.get("mesh")
                geo = f'<mesh filename="meshes/{meshes[name].name}"/>'
                used.add(name)
            elif typ in ("cylinder", "box") and g.get("name"):
                file = f"{g.get('name')}.stl"
                made[file] = stl(cylinder_tris(size[0], size[1]) if typ == "cylinder" else box_tris(size))
                geo = f'<mesh filename="meshes/{file}"/>'
            else:
                continue
            mat = g.get("material")
            mat_xml = ""
            if mat in colors:
                used_mat.add(mat)
                mat_xml = f'<material name="{mat}"/>'
            out.append(f"    <visual>\n      {origin(g)}\n      <geometry>{geo}</geometry>\n      {mat_xml}\n    </visual>")
        return out

    def walk(body: ET.Element, parent: str | None) -> None:
        name = body.get("name")
        links.append(f'  <link name="{name}">\n' + "\n".join(visuals(body)) + "\n  </link>")
        if parent:
            j = body.find("joint")
            if j is not None:
                lo, hi = vec(j.get("range"), 2, [-np.pi, np.pi])
                joints.append(
                    f'  <joint name="{JOINTS[j.get("name")]}" type="revolute">\n'
                    f'    <parent link="{parent}"/>\n    <child link="{name}"/>\n    {origin(body)}\n'
                    f'    <axis xyz="{f(vec(j.get("axis"), 3, [0, 0, 1]))}"/>\n'
                    f'    <limit lower="{lo:.6g}" upper="{hi:.6g}" effort="2.94" velocity="5"/>\n  </joint>'
                )
            else:
                joints.append(
                    f'  <joint name="{parent}_to_{name}" type="fixed">\n'
                    f'    <parent link="{parent}"/>\n    <child link="{name}"/>\n    {origin(body)}\n  </joint>'
                )
        for c in body.findall("body"):
            walk(c, name)

    world = root.find("worldbody")
    base = world.find("body")
    if base.get("pos") not in (None, "0 0 0") or base.get("quat") not in (None, "1 0 0 0"):
        print("base가 원점이 아니다: 변환기를 고친다", file=sys.stderr)
        return 1
    walk(base, None)

    mats = "\n".join(f'  <material name="{n}"><color rgba="{colors[n]}"/></material>' for n in sorted(used_mat))
    urdf = (
        '<?xml version="1.0"?>\n<!--\n'
        "  생성 파일(sim/to_urdf.py ← sim/model/weld_arm.xml). 직접 고치지 않는다.\n"
        "  우리 팔: SO-101 몸체(mujoco_menagerie robotstudio_so101, Apache-2.0) + 레이저·카메라 끝단(sim/arm).\n"
        "  관절 so101_1~so101_5 = shoulder_pan, shoulder_lift, elbow_flex, wrist_flex, wrist_roll(팔 브리지 joints_deg와 같은 이름).\n"
        "  좌표: Z-up, m. 관절 0°는 MuJoCo 모델의 0°(서보 2048 틱으로 가정, 실물 대조 전).\n"
        "-->\n"
        f'<robot name="so101-welder">\n{mats}\n\n' + "\n\n".join(links) + "\n\n" + "\n\n".join(joints) + "\n</robot>\n"
    )
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "meshes").mkdir(parents=True)
    for name in sorted(used):
        shutil.copy2(meshes[name], OUT / "meshes" / meshes[name].name)
    for file, data in made.items():
        (OUT / "meshes" / file).write_bytes(data)
    (OUT / "robot.urdf").write_text(urdf)
    (OUT / "LICENSE-meshes.txt").write_text(
        "meshes/*so101*.stl, sts3215*.stl: mujoco_menagerie robotstudio_so101 (Apache-2.0), "
        + (SIM / "vendor/robotstudio_so101/SOURCE.txt").read_text().strip()
        + "\nmeshes/tool_head.stl: 우리 끝단(sim/arm/tool_head.stl). laser_module.stl, camera_board.stl: to_urdf.py가 만든 도형\n"
    )
    print(f"{OUT / 'robot.urdf'}: 링크 {len(links)}, 관절 {len(joints)}, 메시 {len(used) + len(made)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
