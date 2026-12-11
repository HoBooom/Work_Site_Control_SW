"""시연용 가상 장면(ADR 0015): 작업물 놓인 자리를 흔들고, 손목 카메라 RGB·깊이를 그리고, 픽셀 ↔ 세계 좌표를 바꾼다.

weldsim.Scene(팔·레이저·자세 풀기)을 감싼다. 좌표는 MuJoCo 세계(Z-up, m). 사이트 좌표로 옮기는 것은 bridge.py가 한다.
"""

from __future__ import annotations

import math
from contextlib import contextmanager

import mujoco
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from weldsim import Scene, best_aim, solve_aim

# 장면마다 움직일 작업물(몸체 이름, 세계에 바로 붙은 형상 이름)과 기본 이음선
WORKPIECE = {
    "scene_pin": {"bodies": ["pin"], "geoms": [], "seam": "collar_left", "arc_deg": (-55.0, 55.0)},
    "scene_pipe": {"bodies": [], "geoms": ["pipe_a", "pipe_b", "pipe_root"], "seam": "butt_top", "arc_deg": None},
}
MATERIALS = ("zinc", "steel", "bench")


def _qz(yaw: float) -> np.ndarray:
    return np.array([math.cos(yaw / 2), 0.0, 0.0, math.sin(yaw / 2)])


def _qmul(a, b) -> np.ndarray:
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return np.array([w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2, w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
                     w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2])


def _rz(yaw: float) -> np.ndarray:
    c, s = math.cos(yaw), math.sin(yaw)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])


def densify(points: np.ndarray, step: float) -> np.ndarray:
    """꺾은선을 step(m) 간격으로 촘촘히"""
    out = [points[0]]
    for a, b in zip(points[:-1], points[1:]):
        n = max(1, int(np.ceil(np.linalg.norm(b - a) / step)))
        out.extend(a + (b - a) * (k / n) for k in range(1, n + 1))
    return np.array(out)


class DemoScene:
    def __init__(self, name: str, seam: str | None = None):
        self.name = name
        self.wp = WORKPIECE[name]
        self.s = Scene.load(name)
        m = self.s.model
        self.m, self.d = m, self.s.data
        self.seam_name = seam or self.wp["seam"]
        self.cam = m.camera("wrist_cam").id
        self.w, self.h = (int(v) for v in m.cam_resolution[self.cam])
        self.f = (self.h / 2) / math.tan(math.radians(float(m.cam_fovy[self.cam])) / 2)
        self.cx, self.cy = self.w / 2, self.h / 2
        self._bodies = {b: (m.body(b).id, m.body_pos[m.body(b).id].copy(), m.body_quat[m.body(b).id].copy()) for b in self.wp["bodies"]}
        self._geoms = {g: (m.geom(g).id, m.geom_pos[m.geom(g).id].copy(), m.geom_quat[m.geom(g).id].copy()) for g in self.wp["geoms"]}
        bases = [p for _, p, _ in self._bodies.values()] + [p for _, p, _ in self._geoms.values()]
        self.center = np.mean(bases, axis=0) * np.array([1, 1, 0])
        self._seam_base = self.s.seams[self.seam_name]
        self._mat = {k: m.mat_rgba[m.material(k).id].copy() for k in MATERIALS if self._has_mat(k)}
        self._light = (m.light_pos.copy(), m.light_diffuse.copy(), m.vis.headlight.diffuse.copy(), m.vis.headlight.ambient.copy())
        self.offset, self.yaw = np.zeros(3), 0.0
        self.renderer = mujoco.Renderer(m, self.h, self.w)
        self.trail: list[np.ndarray] = []  # 용접한 자리(빛나는 비드로 그린다)
        self.beam = False
        # 믿는 카메라 자세의 오차(핸드-아이 보정 오차 흉내): (회전 3×3, 카메라 축 기준 이동 m). 렌더링(진짜 카메라)에는 영향이 없고
        # cam_pose·project·unproject·homography_plane(우리가 계산하는 기하)에만 들어간다. truth() 안에서는 진짜 자세를 준다
        self.cam_err: tuple[np.ndarray, np.ndarray] | None = None
        self._true = False
        # 팔 둘레 물체(둘러보기 지도 시험용, ADR 0019): (종류, 반 크기 m, 가운데 m, 색). 그리기·깊이에만 들어간다(부딪힘 없음)
        self.clutter: list[tuple] = []
        self.set_pose(np.zeros(5))

    def _has_mat(self, name: str) -> bool:
        try:
            self.m.material(name)
            return True
        except KeyError:
            return False

    # ── 장면 ──
    def place(self, dx: float = 0.0, dy: float = 0.0, yaw_deg: float = 0.0) -> None:
        """작업물을 기본 자리에서 (dx, dy) m 옮기고 yaw_deg 돌린다. 이음선 정답도 같이 옮긴다"""
        self.offset, self.yaw = np.array([dx, dy, 0.0]), math.radians(yaw_deg)
        R, q = _rz(self.yaw), _qz(self.yaw)
        for i, p, quat in self._bodies.values():
            self.m.body_pos[i] = self.center + R @ (p - self.center) + self.offset
            self.m.body_quat[i] = _qmul(q, quat)
        for i, p, quat in self._geoms.values():
            self.m.geom_pos[i] = self.center + R @ (p - self.center) + self.offset
            self.m.geom_quat[i] = _qmul(q, quat)
        mujoco.mj_forward(self.m, self.d)
        self.trail = []

    def seam_gt(self, arc_only: bool = True) -> tuple[np.ndarray, np.ndarray]:
        """이음선 정답 점과 법선(세계, m). 원 이음은 팔이 닿는 호(arc_deg)만"""
        R = _rz(self.yaw)
        pts = self._seam_base
        if arc_only and self.wp["arc_deg"] and "deg" in pts[0]:
            lo, hi = self.wp["arc_deg"]
            pts = [p for p in pts if lo <= p["deg"] <= hi]
        P = np.array([self.center + R @ (np.array(p["p"]) - self.center) + self.offset for p in pts])
        N = np.array([R @ np.array(p["n"]) for p in pts])
        return P, N

    def label_curves(self) -> list[np.ndarray]:
        """학습 정답에 그릴 모든 이음선(세계, m). 겉보기가 같은 선은 다 넣는다: 핀은 밴드 양쪽 원, 파이프는 틈이 드러난 세 면"""
        R = _rz(self.yaw)
        out = []
        for key, pts in self.s.seams.items():
            if not isinstance(pts, list):
                continue
            P = np.array([p["p"] for p in pts])
            if key == "butt_top":  # 윗면 직선 + 양 옆면(위 → 바닥)
                a, b = P[0], P[-1]
                P = np.array([[a[0], a[1], 0.0], a, b, [b[0], b[1], 0.0]])
            out.append(np.array([self.center + R @ (p - self.center) + self.offset for p in P]))
        return out

    def randomize(self, rng: np.random.Generator) -> None:
        """학습 자료용: 재질 색·조명을 흔든다(도메인 무작위화)"""
        m = self.m
        for k, base in self._mat.items():
            jitter = np.clip(base[:3] * rng.uniform(0.7, 1.25) + rng.normal(0, 0.04, 3), 0.05, 1.0)
            m.mat_rgba[m.material(k).id][:3] = jitter
        lp, ld, hd, ha = self._light
        m.light_pos[:] = lp + rng.normal(0, 0.15, lp.shape)
        m.light_diffuse[:] = np.clip(ld * rng.uniform(0.4, 1.4), 0, 1)
        m.vis.headlight.diffuse[:] = np.clip(hd * rng.uniform(0.3, 1.5), 0, 1)
        m.vis.headlight.ambient[:] = np.clip(ha * rng.uniform(0.3, 1.5), 0, 1)

    def reset_look(self) -> None:
        m = self.m
        for k, base in self._mat.items():
            m.mat_rgba[m.material(k).id] = base
        lp, ld, hd, ha = self._light
        m.light_pos[:], m.light_diffuse[:] = lp, ld
        m.vis.headlight.diffuse[:], m.vis.headlight.ambient[:] = hd, ha

    # ── 팔 ──
    def set_pose(self, q) -> None:
        self.s.set_pose(np.asarray(q, float))
        if self.beam:
            self.s.place_spot()
        else:
            self.d.mocap_pos[self.s.spot_mocap] = (0, 0, -1)
            mujoco.mj_forward(self.m, self.d)

    @property
    def q(self) -> np.ndarray:
        return self.d.qpos[:5].copy()

    def aim(self, target, normal, standoff: float, warm=None):
        return best_aim(self.s, target, normal, standoff, warm=warm)

    def aim_fast(self, target, normal, standoff: float, warm):
        """이어지는 점: 앞 자세에서 한 번만 푼다(빠르다). 안 되면 여러 출발점으로"""
        a = solve_aim(self.s, target, normal, standoff, seed=warm, roll=float(warm[4]), iters=120)
        return a if a.ok else best_aim(self.s, target, normal, standoff, warm=warm)

    def look_at(self, target, distance: float = 0.16, warm=None):
        """카메라가 target을 위에서 내려다보는 자세(레이저를 target 위 distance에서 겨눈다. 카메라는 레이저 바로 옆이다)"""
        return self.aim(target, np.array([0.0, 0.0, 1.0]), distance, warm=warm)

    # ── 카메라 ──
    def cam_pose(self) -> tuple[np.ndarray, np.ndarray]:
        """손목 카메라 위치와 회전(열 = 카메라 x·y·z축, 세계). 카메라는 자기 -z를 본다.
        cam_err가 있으면 우리가 믿는(틀린) 자세를 준다. 진짜 자세는 truth() 안에서"""
        eye, R = self.d.cam_xpos[self.cam].copy(), self.d.cam_xmat[self.cam].reshape(3, 3).copy()
        if self.cam_err is not None and not self._true:
            R_off, t_off = self.cam_err
            eye, R = eye + R @ t_off, R @ R_off
        return eye, R

    @contextmanager
    def truth(self):
        """이 안에서는 cam_pose가 진짜 카메라 자세다(정답 마스크를 화면에 그릴 때)"""
        old, self._true = self._true, True
        try:
            yield
        finally:
            self._true = old

    def project(self, P: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """세계 점들 → 픽셀(u, v)과 카메라 앞쪽 거리(m). 뒤에 있으면 거리 ≤ 0"""
        eye, R = self.cam_pose()
        rel = (np.atleast_2d(P) - eye) @ R
        z = -rel[:, 2]
        with np.errstate(divide="ignore", invalid="ignore"):
            uv = np.stack([self.cx + self.f * rel[:, 0] / z, self.cy - self.f * rel[:, 1] / z], axis=1)
        return uv, z

    def unproject(self, uv: np.ndarray, depth: np.ndarray) -> np.ndarray:
        """픽셀과 그 깊이(카메라 축 방향 거리, m) → 세계 점"""
        eye, R = self.cam_pose()
        uv = np.atleast_2d(uv).astype(float)
        z = np.atleast_1d(depth).astype(float)
        rel = np.stack([(uv[:, 0] - self.cx) / self.f * z, -(uv[:, 1] - self.cy) / self.f * z, -z], axis=1)
        return eye + rel @ R.T

    def homography_plane(self, z_plane: float) -> np.ndarray:
        """픽셀 → 높이 z_plane 평면 위 세계 (x, y) m 호모그래피(3×3)"""
        eye, R = self.cam_pose()
        K_inv = np.array([[1 / self.f, 0, -self.cx / self.f], [0, -1 / self.f, self.cy / self.f], [0, 0, -1.0]])
        M = R @ K_inv  # 픽셀(동차) → 세계 방향
        # 점 = eye + t·dir, t = (z_plane - eye_z) / dir_z.  [x, y, 1] ∝ [eye_x·dir_z + (z_plane-eye_z)·dir_x, …, dir_z]
        h = z_plane - eye[2]
        H = np.array([eye[0] * M[2] + h * M[0], eye[1] * M[2] + h * M[1], M[2]])
        return H

    # ── 그리기 ──
    def _add_clutter(self, scn) -> None:
        for kind, size, pos, rgba in self.clutter:
            if scn.ngeom >= scn.maxgeom:
                return
            g = scn.geoms[scn.ngeom]
            mujoco.mjv_initGeom(g, kind, np.asarray(size, float), np.asarray(pos, float), np.eye(3).reshape(-1), np.array(rgba, np.float32))
            _own_geom(g, scn.ngeom)
            scn.ngeom += 1

    def _decorate(self, scn) -> None:
        """레이저 빔과 용접 자국(과 둘레 물체)을 장면에 더한다"""
        self._add_clutter(scn)
        def add(kind, size, a, b, rgba):
            if scn.ngeom >= scn.maxgeom:
                return
            g = scn.geoms[scn.ngeom]
            mujoco.mjv_initGeom(g, kind, np.zeros(3), np.zeros(3), np.zeros(9), np.array(rgba, np.float32))
            mujoco.mjv_connector(g, kind, size, np.asarray(a, float), np.asarray(b, float))
            _own_geom(g, scn.ngeom)
            scn.ngeom += 1

        for a, b in zip(self.trail[:-1], self.trail[1:]):
            add(mujoco.mjtGeom.mjGEOM_CAPSULE, 0.0011, a, b, (1.0, 0.55, 0.1, 1.0))
        if self.beam:
            origin, _ = self.s.laser()
            hit, _, _ = self.s.laser_hit()
            if hit is not None:
                add(mujoco.mjtGeom.mjGEOM_CAPSULE, 0.0005, origin, hit, (1.0, 0.1, 0.1, 0.6))

    def render(self, camera: str = "wrist_cam", size: tuple[int, int] | None = None) -> np.ndarray:
        if size and size != (self.w, self.h):
            with mujoco.Renderer(self.m, size[1], size[0]) as r:
                r.update_scene(self.d, camera=camera)
                self._decorate(r.scene)
                return r.render()
        self.renderer.update_scene(self.d, camera=camera)
        self._decorate(self.renderer.scene)
        return self.renderer.render()

    def render_depth(self) -> np.ndarray:
        r = self.renderer
        r.enable_depth_rendering()
        try:
            r.update_scene(self.d, camera="wrist_cam")
            self._add_clutter(r.scene)
            return r.render().copy()
        finally:
            r.disable_depth_rendering()

    def seam_mask(self, depth: np.ndarray, width: int = 5, all_seams: bool = False) -> np.ndarray:
        """이음선 정답을 손목 카메라 화면에 그린 마스크(0/1). 가려진 곳은 뺀다.
        all_seams: 학습용으로 겉보기가 같은 이음선을 모두(label_curves). 아니면 지금 맡은 이음선 하나"""
        curves = self.label_curves() if all_seams else [self.seam_gt(arc_only=False)[0]]
        img = Image.new("L", (self.w, self.h), 0)
        draw = ImageDraw.Draw(img)
        for C in curves:
            uv, z = self.project(densify(C, 0.0005))
            prev = None
            for (u, v), zz in zip(uv, z):
                ok = zz > 0 and 0 <= u < self.w and 0 <= v < self.h
                if ok:
                    dz = depth[int(v), int(u)]
                    ok = abs(dz - zz) < 0.004  # 앞에 다른 것이 있으면 가려진 것
                if ok and prev is not None:
                    draw.line([prev, (u, v)], fill=1, width=width)
                prev = (u, v) if ok else None
        return np.array(img, np.uint8)


# ── 영상 외란(연기·아크 빛·흔들림). 학습 자료와 시연에서 같이 쓴다 ──

def _own_geom(g, k: int) -> None:
    """mjv_initGeom은 분류·대상 칸을 비우지 않는다. 칸에 남은 쓰레기 값(category -1 등)이면 렌더러가 가끔 빼먹는다(깊이에서 물체가 사라짐)"""
    g.category = int(mujoco.mjtCatBit.mjCAT_DECOR)
    g.objtype = int(mujoco.mjtObj.mjOBJ_UNKNOWN)
    g.objid = -1
    g.segid = k
    g.camdist = 0.0


def disturb(rgb: np.ndarray, rng: np.random.Generator, smoke: float = 0.0, glare: float = 0.0, noise: float = 0.0,
            blur: float = 0.0) -> np.ndarray:
    img = rgb.astype(np.float32)
    h, w = img.shape[:2]
    if smoke > 0:  # 회색 연기: 낮은 주파수 얼룩을 섞는다
        small = rng.random((max(2, h // 60), max(2, w // 60))).astype(np.float32)
        haze = np.array(Image.fromarray((small * 255).astype(np.uint8)).resize((w, h), Image.BICUBIC), np.float32) / 255
        a = (smoke * (0.4 + 0.6 * haze))[..., None]
        img = img * (1 - a) + 200.0 * a
    if glare > 0:  # 아크 빛: 밝은 원 하나
        cx, cy = rng.uniform(0, w), rng.uniform(0, h)
        yy, xx = np.mgrid[0:h, 0:w]
        r = rng.uniform(0.08, 0.3) * w
        g = np.exp(-((xx - cx) ** 2 + (yy - cy) ** 2) / (2 * r * r))[..., None]
        img = img + glare * 255 * g * np.array([1.0, 0.95, 0.8])
    if noise > 0:
        img = img + rng.normal(0, noise * 255, img.shape)
    out = np.clip(img, 0, 255).astype(np.uint8)
    if blur > 0:
        out = np.array(Image.fromarray(out).filter(ImageFilter.GaussianBlur(blur)))
    return out
