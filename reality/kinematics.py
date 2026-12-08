"""팔 관절 각 → 손목 카메라 자세(numpy만, ADR 0019). 사슬은 reality/arm_chain.json(export_chain.py가 MuJoCo 모델에서 뽑는다).

실물 서보 눈금 → 모델 관절 각은 tools/arm-bridge/joint_calib.json(0점·방향, 2026-12-03 실물에서 맞춘 값)을 쓴다.
팔 쪽 브리지가 이미 바꿔서 arm/view.joints_deg로 보낸다. 여기서는 각만 받는다.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
CHAIN = HERE / "arm_chain.json"
GL_TO_CV = np.diag([1.0, -1.0, -1.0])  # MuJoCo 카메라 축(-z를 본다, y 위) → OpenCV 축(z를 본다, y 아래)


def quat_to_R(q_wxyz) -> np.ndarray:
    w, x, y, z = (float(v) for v in q_wxyz)
    n = math.sqrt(w * w + x * x + y * y + z * z)
    w, x, y, z = w / n, x / n, y / n, z / n
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def axis_angle(axis, th: float) -> np.ndarray:
    a = np.asarray(axis, float)
    a = a / np.linalg.norm(a)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + math.sin(th) * K + (1 - math.cos(th)) * K @ K


def _tf(R: np.ndarray, t) -> np.ndarray:
    T = np.eye(4)
    T[:3, :3] = R
    T[:3, 3] = t
    return T


class Arm:
    def __init__(self, path: Path = CHAIN):
        d = json.loads(Path(path).read_text())
        self.joints: list[str] = d["joints"]
        self.chain = d["chain"]
        self.cam = d["camera"]
        self.fovy_deg = float(self.cam["fovy_deg"])

    def range_deg(self, name: str) -> tuple[float, float]:
        for c in self.chain:
            if c.get("joint") == name:
                lo, hi = c["range_rad"]
                return math.degrees(lo), math.degrees(hi)
        raise KeyError(name)

    def camera_gl(self, q_rad) -> np.ndarray:
        """관절 각(rad, joints 순서) → 카메라→밑동 4×4(MuJoCo 카메라 축, m)"""
        q = dict(zip(self.joints, (float(v) for v in q_rad)))
        T = np.eye(4)
        for c in self.chain:
            T = T @ _tf(quat_to_R(c["quat_wxyz"]), c["pos"])
            if c.get("joint"):
                p = np.asarray(c["anchor"], float)
                R = axis_angle(c["axis"], q[c["joint"]])
                T = T @ _tf(R, p - R @ p)  # 축이 anchor를 지나게
        return T @ _tf(quat_to_R(self.cam["quat_wxyz"]), self.cam["pos"])

    def camera_cv(self, q_rad) -> np.ndarray:
        """카메라→밑동 4×4, OpenCV 축(x 오른쪽, y 아래, z 앞). 깊이 점(카메라 좌표)을 밑동 좌표로 옮길 때 쓴다"""
        T = self.camera_gl(q_rad).copy()
        T[:3, :3] = T[:3, :3] @ GL_TO_CV
        return T

    def camera_from_deg(self, joints_deg: dict) -> np.ndarray:
        return self.camera_cv([math.radians(joints_deg[n]) for n in self.joints])
