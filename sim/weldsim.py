"""가상 팔 공통 도구: 장면 읽기, 레이저가 닿는 점, 이음선 점을 겨누는 자세 풀기."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import mujoco
import numpy as np

MODEL_DIR = Path(__file__).resolve().parent / "model"
TOOL = json.loads((Path(__file__).resolve().parent / "arm" / "tool.json").read_text(encoding="utf-8"))
# 평소 쓰는 손목 회전 각. 자세를 풀 때 이 근처에 머문다
WORK_ROLL = float(np.radians(TOOL["work_roll_deg"]))
JOINTS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll")
# 팔을 앞으로 숙인 자세들. 자세 풀이의 출발점으로 쓴다
# 레이저가 맞을 수 있는 형상 묶음: 0 작업물·바닥, 2 팔의 보이는 형상. 1(레이저 점 표시)과 3(거친 충돌 상자)은 뺀다
LIMIT_MARGIN = np.radians(3.0)
RAY_GROUPS = np.array([1, 0, 1, 0, 0, 0], dtype=np.uint8)
SEEDS = (
    (0.0, 0.2, 0.6, 0.9, 0.0),
    (0.0, -0.4, 1.1, 0.8, 0.0),
    (0.0, 0.6, 0.2, 0.5, 0.0),
    (0.0, -0.9, 1.5, 0.2, 0.0),
    (0.0, 0.0, 0.9, 1.4, 0.0),
)


@dataclass
class Scene:
    model: mujoco.MjModel
    data: mujoco.MjData
    seams: dict
    laser_site: int
    head_body: int
    spot_mocap: int

    @classmethod
    def load(cls, name: str) -> "Scene":
        model = mujoco.MjModel.from_xml_path(str(MODEL_DIR / f"{name}.xml"))
        data = mujoco.MjData(model)
        seams = json.loads((MODEL_DIR / f"{name}.seam.json").read_text(encoding="utf-8"))
        return cls(model, data, seams, model.site("laser").id, model.body("tool_head").id,
                   model.body("laser_spot").mocapid[0])

    def set_pose(self, q) -> None:
        self.data.qpos[:5] = q
        mujoco.mj_forward(self.model, self.data)

    def laser(self) -> tuple[np.ndarray, np.ndarray]:
        """레이저가 나가는 점과 방향(세계 좌표)."""
        origin = self.data.site_xpos[self.laser_site].copy()
        direction = self.data.site_xmat[self.laser_site].reshape(3, 3)[:, 2].copy()
        return origin, direction

    def laser_hit(self):
        """레이저가 처음 닿는 점. 닿는 것이 없으면 None. 끝단 자신은 뺀다."""
        origin, direction = self.laser()
        geom = np.zeros(1, dtype=np.int32)
        dist = mujoco.mj_ray(self.model, self.data, origin, direction, RAY_GROUPS, 1, self.head_body, geom)
        if dist < 0:
            return None, None, None
        return origin + dist * direction, float(dist), self.model.geom(int(geom[0])).name

    def place_spot(self) -> None:
        hit, _, _ = self.laser_hit()
        self.data.mocap_pos[self.spot_mocap] = hit if hit is not None else (0, 0, -1)
        mujoco.mj_forward(self.model, self.data)

    def in_collision(self) -> bool:
        return self.data.ncon > 0

    def spot_visible(self) -> bool:
        """레이저 점이 손목 카메라 화면 안에 있고, 카메라와 점 사이를 가리는 것이 없나."""
        hit, _, _ = self.laser_hit()
        if hit is None:
            return False
        m, cam = self.model, self.model.camera("wrist_cam").id
        eye = self.data.cam_xpos[cam]
        rel = self.data.cam_xmat[cam].reshape(3, 3).T @ (hit - eye)
        if rel[2] >= 0:
            return False
        half_v = np.radians(m.cam_fovy[cam]) / 2
        width, height = m.cam_resolution[cam]
        half_h = np.arctan(np.tan(half_v) * width / height)
        if abs(np.arctan2(rel[1], -rel[2])) > half_v or abs(np.arctan2(rel[0], -rel[2])) > half_h:
            return False
        gap = float(np.linalg.norm(hit - eye))
        geom = np.zeros(1, dtype=np.int32)
        seen = mujoco.mj_ray(m, self.data, eye, (hit - eye) / gap, RAY_GROUPS, 1, self.head_body, geom)
        return seen < 0 or seen > gap - 5e-4


@dataclass
class Aim:
    q: np.ndarray
    miss_mm: float          # 레이저 빔과 목표 점 사이의 가장 가까운 거리
    blocked: bool           # 목표에 닿기 전에 다른 것에 가렸나
    incidence_deg: float    # 표면에 수직이면 0
    standoff_mm: float
    limit_margin_deg: float  # 가장 가까운 관절 한계까지 남은 각도
    collision: bool
    spot_visible: bool      # 손목 카메라가 레이저 점을 보나
    ok: bool


def solve_aim(scene: Scene, target, normal, standoff: float = 0.06, seed=None, iters: int = 300,
              direction_gain: float = 0.3, roll_gain: float = 0.05, roll: float | None = None,
              lock_roll: bool = False) -> Aim:
    """레이저가 target에 닿고, 되도록 표면에 수직(-normal)으로 들어가는 관절 각을 찾는다.

    위치를 먼저 맞추고, 위치를 흐트러뜨리지 않는 남은 움직임으로만 방향을 수직 쪽으로 돌린다
    (이 팔은 레이저를 옆으로 기울일 수 없어서 수직이 안 되는 점이 많다).
    lock_roll=True면 손목 회전을 지금 값에 고정하고 나머지 4개로 푼다(레이저가 회전축에서 25mm 떨어져 있어
    따라가는 도중 손목을 돌리면 레이저 점이 크게 움직인다).
    """
    m, d = scene.model, scene.data
    target, normal = np.asarray(target, float), np.asarray(normal, float)
    # 관절 한계에서 LIMIT_MARGIN만큼 안쪽까지만 쓴다(한계에 붙은 자세는 실물에서 불안하다)
    lo, hi = m.jnt_range[:5, 0] + LIMIT_MARGIN, m.jnt_range[:5, 1] - LIMIT_MARGIN
    roll = WORK_ROLL if roll is None else roll
    q = np.append(np.array(seed if seed is not None else SEEDS[0], float)[:4], roll)
    q = np.clip(q, lo, hi)
    jacp, jacr = np.zeros((3, m.nv)), np.zeros((3, m.nv))
    for _ in range(iters):
        scene.set_pose(q)
        origin, direction = scene.laser()
        mujoco.mj_jacSite(m, d, jacp, jacr, scene.laser_site)
        skew = np.array([[0, -direction[2], direction[1]], [direction[2], 0, -direction[0]],
                         [-direction[1], direction[0], 0]])
        d_dir = -skew @ jacr[:, :5]
        d_tip = jacp[:, :5] + standoff * d_dir
        err_pos = target - (origin + standoff * direction)
        pull = direction_gain * d_dir.T @ (-normal - direction)
        pull[4] += roll_gain * (roll - q[4])  # 카메라가 기울지 않게 손목 회전을 작업 각 쪽으로
        active = np.ones(5, bool)  # 한계에 붙어서 더 못 가는 관절은 빼고 나머지로 푼다
        if lock_roll:
            active[4] = False
        for _ in range(5):
            jt = d_tip[:, active]
            pinv = jt.T @ np.linalg.inv(jt @ jt.T + 1e-8 * np.eye(3))
            step = np.zeros(5)
            step[active] = pinv @ err_pos + (np.eye(int(active.sum())) - pinv @ jt) @ pull[active]
            stuck = active & (((q <= lo + 1e-9) & (step < 0)) | ((q >= hi - 1e-9) & (step > 0)))
            if not stuck.any() or active.sum() - stuck.sum() < 3:
                break
            active &= ~stuck
        scale = min(1.0, 0.15 / (np.abs(step).max() + 1e-12))
        q_next = np.clip(q + scale * step, lo, hi)
        moved = np.abs(q_next - q).max()
        q = q_next
        if np.linalg.norm(err_pos) < 2e-5 and moved < 2e-5:
            break
    scene.set_pose(q)
    origin, direction = scene.laser()
    _, dist, _ = scene.laser_hit()
    along = float((target - origin) @ direction)
    miss = float(np.linalg.norm(target - (origin + along * direction)))
    blocked = along <= 0 or (dist is not None and dist < along - 1e-3)
    incidence = float(np.degrees(np.arccos(np.clip(direction @ -normal, -1, 1))))
    margin = float(np.degrees(np.minimum(q - m.jnt_range[:5, 0], m.jnt_range[:5, 1] - q).min()))
    collision = scene.in_collision()
    ok = miss < 5e-4 and not blocked and not collision
    return Aim(q, miss * 1e3, blocked, incidence, along * 1e3, margin, collision, scene.spot_visible(), ok)


def best_aim(scene: Scene, target, normal, standoff: float = 0.06, warm=None) -> Aim:
    """여러 출발 자세와 카메라 방향(레이저의 왼쪽·오른쪽)으로 풀어 본 뒤 하나를 고른다.

    닿는 것 가운데 카메라가 레이저 점을 보는 것을 먼저, 그다음 표면에 수직에 가까운 것을 고른다.
    밴드처럼 턱이 있는 이음은 카메라가 턱 반대편에 있으면 점이 가려서, 손목을 반대로 돌린 쪽도 본다.
    """
    seeds = ([warm] if warm is not None else []) + [np.array(s) for s in SEEDS]
    # 반대편 손목 각: 180° 돌린 각 가운데 관절 한계에 덜 걸리는 쪽(한계 밖이면 한계까지만 간다)
    lo, hi = scene.model.jnt_range[4] + np.array([LIMIT_MARGIN, -LIMIT_MARGIN])
    flipped = min((WORK_ROLL + np.pi, WORK_ROLL - np.pi), key=lambda r: abs(r - np.clip(r, lo, hi)))
    results = [solve_aim(scene, target, normal, standoff, seed=s, roll=float(np.clip(roll, lo, hi)))
               for roll in (WORK_ROLL, flipped) for s in seeds]
    good = [r for r in results if r.ok]
    if good:
        return min(good, key=lambda r: (not r.spot_visible, r.incidence_deg))
    return min(results, key=lambda r: r.miss_mm)


def seam_ik(scene: Scene, seam: list, standoff: float = 0.06, need_visible: bool = True):
    """이음선 전체를 끊김 없이 따라가는 자세 열을 푼다(용접 중에 손목이 휙 돌면 안 된다).

    손목 회전 계열(평소 각 / 180° 돌린 각)과 출발 자세마다, 첫 점만 여러 출발점으로 풀고
    나머지 점은 바로 앞 자세에서 이어서 푼다. 모든 점이 닿고(필요하면 카메라도 점을 보고)
    이웃 점 사이 관절 변화가 가장 작은 열을 고른다. 돌려주는 값: (Aim 목록, 이웃 점 사이 최대 관절 변화(도)).
    """
    lo, hi = scene.model.jnt_range[4] + np.array([LIMIT_MARGIN, -LIMIT_MARGIN])
    flipped = min((WORK_ROLL + np.pi, WORK_ROLL - np.pi), key=lambda r: abs(r - np.clip(r, lo, hi)))
    best = None
    for roll in (WORK_ROLL, flipped):
        roll = float(np.clip(roll, lo, hi))
        for seed in SEEDS:
            first = solve_aim(scene, seam[0]["p"], seam[0]["n"], standoff, seed=np.array(seed), roll=roll)
            if not first.ok:
                continue
            aims = [first]
            for pt in seam[1:]:
                aims.append(solve_aim(scene, pt["p"], pt["n"], standoff, seed=aims[-1].q, iters=200, roll=roll))
            jump = max(float(np.degrees(np.abs(b.q - a.q).max())) for a, b in zip(aims, aims[1:]))
            good = all(a.ok and (a.spot_visible or not need_visible) for a in aims)
            key = (not good, jump > 10.0, max(a.incidence_deg for a in aims), jump)
            if best is None or key < best[0]:
                best = (key, aims, jump)
    if best is None:
        return [], float("inf")
    return best[1], best[2]
