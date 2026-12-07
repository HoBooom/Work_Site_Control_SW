"""실물 보정 계산(sim/real_calib.py)을 정답을 아는 가짜 자료로 검사한다"""

from __future__ import annotations

import numpy as np

from real_calib import fit_laser, hand_eye, hand_eye_residual, inv, laser_depth, pose_diff, ray_plane, repeatability, rot_exp, rot_log


def rand_T(rng, rot=1.0, trans=0.2):
    T = np.eye(4)
    T[:3, :3] = rot_exp(rng.normal(0, rot, 3))
    T[:3, 3] = rng.normal(0, trans, 3)
    return T


def test_rot_log_exp_roundtrip():
    rng = np.random.default_rng(0)
    for _ in range(50):
        w = rng.normal(0, 1, 3)
        w *= min(1.0, 3.0 / np.linalg.norm(w))
        assert np.allclose(rot_log(rot_exp(w)), w, atol=1e-6)


def test_hand_eye_recovers_x():
    rng = np.random.default_rng(1)
    X = rand_T(rng, 0.5, 0.03)  # 끝단 → 카메라
    board = rand_T(rng, 0.3, 0.3)  # 받침 → 바둑판
    tools = [rand_T(rng, 0.6, 0.15) for _ in range(12)]
    cams = [inv(T @ X) @ board for T in tools]  # 카메라 → 바둑판
    # 사진 쪽 잡음: 0.1°, 0.3mm
    noisy = []
    for C in cams:
        N = np.eye(4)
        N[:3, :3] = rot_exp(rng.normal(0, np.radians(0.1), 3))
        N[:3, 3] = rng.normal(0, 0.0003, 3)
        noisy.append(C @ N)
    Xh = hand_eye(tools, noisy)
    rot, mm = pose_diff(X, Xh)
    assert rot < 0.3 and mm < 2.0, (rot, mm)
    res = hand_eye_residual(tools, noisy, Xh)
    assert res["trans_mm_median"] < 3.0


def test_laser_fit_and_depth():
    rng = np.random.default_rng(2)
    K = np.array([[415.7, 0, 320], [0, 415.7, 240], [0, 0, 1.0]])
    o_true = np.array([-0.028, 0.0, 0.008])
    d_true = np.array([0.02, 0.01, 1.0])
    d_true /= np.linalg.norm(d_true)
    pts = []
    for z in (0.08, 0.11, 0.14, 0.17, 0.2):
        # 레이저 위 점 → 바둑판 면(그 점을 지나고 조금 기운 면)
        p = o_true + d_true * ((z - o_true[2]) / d_true[2])
        T = np.eye(4)
        T[:3, :3] = rot_exp(rng.normal(0, 0.2, 3))
        T[:3, 3] = p
        uv = (K @ p)[:2] / p[2] + rng.normal(0, 0.2, 2)
        pts.append(ray_plane(K, uv, T))
    o, d, res_mm = fit_laser(np.array(pts))
    assert np.degrees(np.arccos(min(1.0, d @ d_true))) < 0.5
    # 나가는 점은 z=0 면 위로 옮겨 준다: 같은 직선인지 본다(참 나가는 점에서 맞춘 직선까지 거리)
    v = o_true - o
    assert np.linalg.norm(v - (v @ d) * d) * 1000 < 1.0
    p = o_true + d_true * 0.15
    uv = (K @ p)[:2] / p[2]
    z = laser_depth(K, uv, o, d)
    assert abs(z - p[2]) * 1000 < 1.5


def test_repeatability_units():
    spots = np.array([[320.0, 240.0], [321.0, 240.0], [319.0, 240.0], [320.0, 241.0], [320.0, 239.0]])
    r = repeatability(spots, 0.06, 415.7)
    assert 0.1 < r["spot_sd_mm"] < 0.2
