"""팔 모델(sim/model/weld_arm.xml, 막대 끝단)에서 마디별 뼈대와 겉면 점을 뽑는다(맥, MuJoCo). ADR 0041.

  uv run --project sim python reality/exp/arm_assets.py data/phone/arm_links.npz

마디(몸)마다: 부모, 부모 기준 자리·방향, 관절(축·고정점), 겉면 점(마디 좌표 m)·법선·색(모델 색: 파란 출력물, 검은 서보, 막대, 빨간 끝).
이것만 있으면 MuJoCo 없이 관절 각 → 마디 자세를 계산한다(prescan_arm.py의 fk).
"""
from __future__ import annotations

import sys
from pathlib import Path

import mujoco
import numpy as np

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "sim"))
import export_urdf as EU  # noqa: E402

SPACING_M = 0.0022


def quat_R(q):
    R = np.zeros(9)
    mujoco.mju_quat2Mat(R, np.asarray(q, float))
    return R.reshape(3, 3)


def sample(verts, faces, rng):
    """삼각형 겉면에 고르게 점(넓이에 비례). (점, 법선)"""
    a, b, c = verts[faces[:, 0]], verts[faces[:, 1]], verts[faces[:, 2]]
    n = np.cross(b - a, c - a)
    area = 0.5 * np.linalg.norm(n, axis=1)
    k = max(1, int(area.sum() / (SPACING_M ** 2)))
    f = rng.choice(len(faces), k, p=area / area.sum())
    u, v = rng.random(k), rng.random(k)
    flip = u + v > 1
    u[flip], v[flip] = 1 - u[flip], 1 - v[flip]
    P = a[f] + u[:, None] * (b[f] - a[f]) + v[:, None] * (c[f] - a[f])
    return P, n[f] / np.maximum(np.linalg.norm(n[f], axis=1, keepdims=True), 1e-12)


def main() -> None:
    out = Path(sys.argv[1])
    m = mujoco.MjModel.from_xml_path(str(ROOT / "sim" / "model" / "weld_arm.xml"))
    rng = np.random.default_rng(0)
    bodies = [b for b in range(1, m.nbody) if m.body(b).name != "laser_spot" and m.body_mocapid[b] < 0]
    idx = {b: k for k, b in enumerate(bodies)}
    names, parent, pos, rot, jname, jaxis, janchor = [], [], [], [], [], [], []
    P, N, C, L = [], [], [], []
    for b in bodies:
        names.append(m.body(b).name)
        parent.append(idx.get(int(m.body_parentid[b]), -1))
        pos.append(m.body_pos[b].copy())
        rot.append(quat_R(m.body_quat[b]))
        js = [j for j in range(m.njnt) if m.jnt_bodyid[j] == b]
        jname.append(m.joint(js[0]).name if js else "")
        jaxis.append(m.jnt_axis[js[0]].copy() if js else np.zeros(3))
        janchor.append(m.jnt_pos[js[0]].copy() if js else np.zeros(3))
        for g in range(m.ngeom):
            if m.geom_bodyid[g] != b or m.geom_group[g] != EU.VISUAL_GROUP:
                continue
            t = int(m.geom_type[g])
            if t == int(mujoco.mjtGeom.mjGEOM_MESH):
                mid = m.geom_dataid[g]
                va, vn = m.mesh_vertadr[mid], m.mesh_vertnum[mid]
                fa, fn = m.mesh_faceadr[mid], m.mesh_facenum[mid]
                V, F = m.mesh_vert[va:va + vn].astype(float), m.mesh_face[fa:fa + fn].astype(int)
            elif t in EU.PRIMITIVES:
                V, F = EU.primitive(t, m.geom_size[g])
            else:
                continue
            pts, nrm = sample(np.asarray(V, float), np.asarray(F, int), rng)
            Rg = quat_R(m.geom_quat[g])
            rgba = m.mat_rgba[m.geom_matid[g]] if m.geom_matid[g] >= 0 else m.geom_rgba[g]
            P.append(pts @ Rg.T + m.geom_pos[g])
            N.append(nrm @ Rg.T)
            C.append(np.tile(np.asarray(rgba[:3], float), (len(pts), 1)))
            L.append(np.full(len(pts), idx[b]))
    np.savez_compressed(out, names=np.array(names), parent=np.array(parent), pos=np.array(pos), rot=np.array(rot), jname=np.array(jname),
                        jaxis=np.array(jaxis), janchor=np.array(janchor), P=np.concatenate(P).astype(np.float32), N=np.concatenate(N).astype(np.float32),
                        C=np.concatenate(C).astype(np.float32), L=np.concatenate(L).astype(np.int16), spacing=SPACING_M)
    print(f"{out}: 마디 {names} 관절 {[j for j in jname if j]} 겉면 점 {sum(len(p) for p in P):,}")
    # 검사: 이 뼈대로 계산한 마디 자리 = MuJoCo
    d = mujoco.MjData(m)
    q = {"shoulder_pan": -12.0, "shoulder_lift": -114.0, "elbow_flex": 21.5, "wrist_flex": 111.0, "wrist_roll": -7.0}
    for j, v in q.items():
        d.qpos[m.jnt_qposadr[m.joint(j).id]] = np.radians(v)
    mujoco.mj_forward(m, d)
    sys.path.insert(0, str(HERE / "exp"))
    import prescan_arm as PA  # noqa: PLC0415
    Ts = PA.fk(dict(np.load(out)), q)
    err = max(float(np.linalg.norm(Ts[k][:3, 3] - d.xpos[b])) for k, b in enumerate(bodies))
    print(f"뼈대 검사: MuJoCo와 마디 자리 차이 최대 {err * 1000:.3f}mm")


if __name__ == "__main__":
    main()
