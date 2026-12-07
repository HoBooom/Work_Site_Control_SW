"""실물 팔 보정 계산(ADR 0017, sim/docs/map-experiments.md 실험 4). 팔 옆에서 찍은 기록을 맥에서 계산한다.

실험 1에서 추종 오차 1mm 안을 지키려면 관절 0.2°, 핸드-아이 0.5°·1mm 안이 필요했다. 그것을 실물에서 재고 맞추는 계산이다.
장치를 열지 않는다(사진·관절 값 파일만 읽는다).

  1 손목 카메라 안쪽 값      바둑판 사진 15~20장 → K, 왜곡(OpenCV calibrateCamera. opencv는 이때만 쓴다)
  2 핸드-아이(AX = XB)       관절 값(→ 끝단 자세, 운동학)과 바둑판 자세(→ 카메라 자세) 쌍 10장 이상 → 끝단→카메라 X
  3 레이저 광선(카메라 기준)  바둑판 면 위 레이저 점을 거리를 바꿔 5장 이상 → 광선(나가는 점, 방향). 레이저 점 깊이 재기에 쓴다
  4 되돌아오기(반복 정밀도)  같은 자세로 10번 오가며 레이저 점 픽셀 → 흩어짐(mm). 서보 오차 σ를 실물 값으로 바꾼다

이 파일의 2~4는 numpy만 쓴다(sim/test_real_calib.py가 가짜 자료로 검사한다).
"""

from __future__ import annotations

import numpy as np


# ── 회전 도구 ──

def _skew(v):
    return np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])


def rot_log(R: np.ndarray) -> np.ndarray:
    """회전 행렬 → 회전 벡터(축 × 각, rad)"""
    c = np.clip((np.trace(R) - 1) / 2, -1.0, 1.0)
    th = np.arccos(c)
    if th < 1e-9:
        return np.zeros(3)
    if np.pi - th < 1e-6:  # 180° 근처: 대칭 부분에서 축을 뽑는다
        A = (R + np.eye(3)) / 2
        ax = A[:, int(np.argmax(np.diag(A)))]
        return ax / np.linalg.norm(ax) * th
    w = np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]]) / (2 * np.sin(th))
    return w * th


def rot_exp(w: np.ndarray) -> np.ndarray:
    th = np.linalg.norm(w)
    if th < 1e-12:
        return np.eye(3)
    K = _skew(w / th)
    return np.eye(3) + np.sin(th) * K + (1 - np.cos(th)) * K @ K


def inv(T: np.ndarray) -> np.ndarray:
    R, t = T[:3, :3], T[:3, 3]
    out = np.eye(4)
    out[:3, :3] = R.T
    out[:3, 3] = -R.T @ t
    return out


def pose_diff(T1: np.ndarray, T2: np.ndarray) -> tuple[float, float]:
    """두 자세의 차이(회전 도, 이동 mm)"""
    D = inv(T1) @ T2
    return float(np.degrees(np.linalg.norm(rot_log(D[:3, :3])))), float(np.linalg.norm(D[:3, 3]) * 1000)


# ── 2 핸드-아이 ──

def hand_eye(T_base_tool: list[np.ndarray], T_cam_board: list[np.ndarray]) -> np.ndarray:
    """손목 카메라(eye-in-hand) 보정: 끝단→카메라 X(4×4)를 푼다. Park & Martin(1994).

    T_base_tool[i]: 팔 받침 → 끝단(관절 값으로 운동학), T_cam_board[i]: 카메라 → 바둑판(사진에서 solvePnP).
    두 자세 i, j 사이 끝단 움직임 A = T_tool_i⁻¹ T_tool_j, 카메라 움직임 B = T_cb_i T_cb_j⁻¹ 이면 A X = X B."""
    n = len(T_base_tool)
    As, Bs = [], []
    for i in range(n):
        for j in range(i + 1, n):
            As.append(inv(T_base_tool[i]) @ T_base_tool[j])
            Bs.append(T_cam_board[i] @ inv(T_cam_board[j]))
    M = np.zeros((3, 3))
    for A, B in zip(As, Bs):
        M += np.outer(rot_log(B[:3, :3]), rot_log(A[:3, :3]))
    # R = (MᵀM)^(-1/2) Mᵀ
    w, V = np.linalg.eigh(M.T @ M)
    R = V @ np.diag(1 / np.sqrt(np.maximum(w, 1e-12))) @ V.T @ M.T
    if np.linalg.det(R) < 0:
        R = -R
    C = np.vstack([A[:3, :3] - np.eye(3) for A in As])
    d = np.concatenate([R @ B[:3, 3] - A[:3, 3] for A, B in zip(As, Bs)])
    t = np.linalg.lstsq(C, d, rcond=None)[0]
    X = np.eye(4)
    X[:3, :3], X[:3, 3] = R, t
    return X


def hand_eye_residual(T_base_tool, T_cam_board, X) -> dict:
    """보정이 맞는지: 바둑판의 받침 기준 자세가 사진마다 얼마나 흩어지나(회전 도, 이동 mm)"""
    boards = [T @ X @ Tcb for T, Tcb in zip(T_base_tool, T_cam_board)]  # 받침 → 끝단 → 카메라 → 바둑판
    ref = boards[0]
    diffs = np.array([pose_diff(ref, B) for B in boards[1:]])
    return {"rot_deg_median": float(np.median(diffs[:, 0])), "trans_mm_median": float(np.median(diffs[:, 1])),
            "rot_deg_max": float(diffs[:, 0].max()), "trans_mm_max": float(diffs[:, 1].max())}


# ── 3 레이저 광선 ──

def ray_plane(K: np.ndarray, uv, T_cam_board: np.ndarray) -> np.ndarray:
    """픽셀 광선과 바둑판 면(바둑판 z=0)이 만나는 점(카메라 좌표, OpenCV 축, m)"""
    r = np.linalg.solve(K, np.array([uv[0], uv[1], 1.0]))
    n = T_cam_board[:3, 2]
    p0 = T_cam_board[:3, 3]
    t = (n @ p0) / (n @ r)
    return r * t


def fit_laser(points_cam: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
    """레이저 점들(카메라 좌표)을 지나는 직선: (카메라 z=0 면 위의 나가는 점, 방향(+z 쪽), 직선에서 벗어난 정도 mm)"""
    P = np.asarray(points_cam, float)
    c = P.mean(0)
    _, _, Vt = np.linalg.svd(P - c)
    d = Vt[0] / np.linalg.norm(Vt[0])
    if d[2] < 0:
        d = -d
    o = c - d * (c[2] / d[2])  # z = 0인 점
    res = np.linalg.norm((P - c) - np.outer((P - c) @ d, d), axis=1)
    return o, d, float(res.max() * 1000)


def laser_depth(K: np.ndarray, uv, origin: np.ndarray, direction: np.ndarray) -> float | None:
    """레이저 점 픽셀 → 깊이(카메라 z, m). 픽셀 광선과 레이저 광선이 가장 가까운 곳(sim/scan.py와 같은 식, OpenCV 축)"""
    r = np.linalg.solve(K, np.array([uv[0], uv[1], 1.0]))
    a, b, c = r @ r, r @ direction, direction @ direction
    w0 = -origin
    dd, e = r @ w0, direction @ w0
    den = a * c - b * b
    if abs(den) < 1e-12:
        return None
    t = (b * e - c * dd) / den
    return float(t * r[2]) if t > 0 else None


# ── 4 되돌아오기 ──

def repeatability(spots_px: np.ndarray, depth_m: float, f_px: float) -> dict:
    """같은 자세로 여러 번 오갔을 때 레이저 점 픽셀의 흩어짐 → 작업면 위 mm. 서보 오차 σ(도)의 어림도 낸다:
    레이저가 작업면까지 depth_m 거리면 끝단이 θ 돌 때 점은 대략 depth·θ 움직인다(팔 길이에서 오는 몫은 빼고 본 하한)"""
    P = np.asarray(spots_px, float)
    sd_px = float(np.sqrt(np.mean(np.sum((P - P.mean(0)) ** 2, axis=1))))
    sd_mm = sd_px * depth_m / f_px * 1000
    return {"spot_sd_px": round(sd_px, 3), "spot_sd_mm": round(sd_mm, 3),
            "servo_sigma_deg_upper": round(float(np.degrees(sd_mm / 1000 / depth_m)), 3)}
