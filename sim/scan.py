"""둘러보기 기록(ADR 0017, sim/docs/map-experiments.md 실험 2): 팔이 작업물을 여러 시점에서 본 장면을 파일로 남긴다.

깊이 모델(Spark)과 지도 평가(sim/eval_map.py)가 같은 입력을 쓰도록, 시점마다 영상·깊이 정답·카메라 자세(진짜, 믿는 것)·
이음선 확률을 저장한다. 실물 팔 기록도 같은 형식으로 남기면(깊이 정답만 빠진다) 평가 코드를 그대로 쓴다.

  uv run --project sim python sim/scan.py --scene pin --seed 0 --views 24
  uv run --project sim python sim/scan.py --scene pipe --seed 0 --views 24 --joint-noise-deg 0.25 --handeye-err 1 2

출력 data/scans/<scene>-s<seed>[-<꼬리표>]/
  meta.json        장면·안쪽 값(K)·시점별 관절(진짜/믿는)·카메라→세계 4×4(OpenCV 축: x 오른쪽, y 아래, z 앞)·이음선 정답(세계 m)
  NNN.png          영상(RGB)
  NNN_depth.npy    깊이 정답(float32, m, 카메라 z축 거리). 실물에는 없다
  NNN_prob.png     이음선 확률(0~255): 정답 마스크 또는 학습 모델
  NNN_mask.png     이음선 정답 마스크(0/255). 실물에는 없다
  views[].laser    레이저 점: 영상에서 찾은 픽셀과 삼각측량 깊이(실물에도 있다), 깊이 정답(비교용)
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import bridge  # noqa: E402
from exp_pose_noise import NullMqtt  # noqa: E402

GL_TO_CV = np.diag([1.0, -1.0, -1.0])  # MuJoCo 카메라(-z를 본다, y 위) → OpenCV(z를 본다, y 아래)


def cam_to_world(ds) -> np.ndarray:
    """지금 믿는(또는 truth() 안이면 진짜) 카메라의 카메라→세계 4×4, OpenCV 축"""
    eye, R = ds.cam_pose()
    T = np.eye(4)
    T[:3, :3] = R @ GL_TO_CV
    T[:3, 3] = eye
    return T


def find_spot(rgb: np.ndarray, min_red: int = 110) -> tuple[float, float] | None:
    """영상에서 레이저 점(빨강이 초록·파랑보다 훨씬 센 픽셀들)의 무게중심 픽셀. 없으면 None"""
    r = rgb[..., 0].astype(np.int32)
    red = r - np.maximum(rgb[..., 1], rgb[..., 2]).astype(np.int32)
    ys, xs = np.nonzero(red > min_red)
    if len(xs) < 2:
        return None
    w = red[ys, xs].astype(np.float64)
    return float((xs * w).sum() / w.sum()), float((ys * w).sum() / w.sum())


def laser_in_camera(ds) -> tuple[np.ndarray, np.ndarray]:
    """레이저의 나가는 점·방향을 카메라 좌표(MuJoCo 축)로. 둘 다 끝단에 붙어 있어 팔 자세와 상관없이 늘 같다(보정으로 한 번 잰다)"""
    with ds.truth():
        eye, R = ds.cam_pose()
    o, d = ds.s.laser()
    return R.T @ (o - eye), R.T @ d


def laser_depth(ds, uv, o_c: np.ndarray, d_c: np.ndarray) -> float | None:
    """레이저 점 픽셀의 깊이(카메라 z축 거리, m): 픽셀 광선과 레이저 광선이 가장 가까워지는 곳(삼각측량).
    카메라 기준으로만 계산하므로 팔 자세 오차가 들어가지 않는다"""
    u, v = uv
    r = np.array([(u - ds.cx) / ds.f, -(v - ds.cy) / ds.f, -1.0])
    # 픽셀 광선 t·r 과 레이저 o + s·d 사이 가장 가까운 점
    a, b, c = r @ r, r @ d_c, d_c @ d_c
    w0 = -o_c
    dd, e = r @ w0, d_c @ w0
    den = a * c - b * b
    if abs(den) < 1e-12:
        return None
    t = (b * e - c * dd) / den
    return float(t) if t > 0 else None


def laser_measure(ds, o_c, d_c, depth_gt: np.ndarray) -> dict | None:
    """레이저 점을 켠 영상에서 점을 찾아 깊이를 잰다(빔 선은 그리지 않는다: 연기가 없으면 실물도 점만 보인다)"""
    ds.s.place_spot()
    with ds.truth():
        img = ds.render()
    ds.d.mocap_pos[ds.s.spot_mocap] = (0, 0, -1)
    import mujoco
    mujoco.mj_forward(ds.m, ds.d)
    uv = find_spot(img)
    if uv is None:
        return None
    z = laser_depth(ds, uv, o_c, d_c)
    if z is None:
        return None
    iu, iv = int(round(uv[0])), int(round(uv[1]))
    g = float(depth_gt[min(max(iv, 0), ds.h - 1), min(max(iu, 0), ds.w - 1)])
    return {"px": [round(uv[0], 2), round(uv[1], 2)], "depth_m": round(z, 6), "gt_depth_m": round(g, 6)}


def scan_poses(arm, views: int, rings: int) -> list[np.ndarray]:
    """훑기 시점: 브리지의 둘레 시점을 거리·기울기를 바꿔 rings겹으로 늘린다(모델은 20~40장을 원한다)"""
    a = arm.a
    out = []
    per = max(3, math.ceil(views / rings))
    for k in range(rings):
        a.scan_mm = 130.0 - 15.0 * k
        a.views = per
        out += arm.scan_poses()
    a.scan_mm, a.views = 130.0, 7
    return out[:views]


def record(scene: str, seed: int, views: int = 24, rings: int = 2, servo: float = 0.0, handeye=(0.0, 0.0),
           learned: bool = False, tag: str | None = None, out_root: Path | None = None) -> Path:
    p = bridge.make_parser().parse_args([])
    p.scene, p.seed, p.joint_noise_deg, p.handeye_err, p.oracle = scene, seed, servo, list(handeye), not learned
    p.live_map = False
    bridge.Mqtt = NullMqtt
    arm = bridge.SimArm(p)
    ds = arm.ds
    name = f"{scene}-s{seed}" + (f"-{tag}" if tag else "")
    out = (out_root or ROOT / "data" / "scans") / name
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob("*"):
        f.unlink()
    poses = scan_poses(arm, views, rings)
    o_c, d_c = laser_in_camera(ds)
    rows = []
    for i, q in enumerate(poses):
        ds.set_pose(q)
        q_bel = ds.q
        q_true = q_bel + (arm.nrng.normal(0, arm.jsig, 5) if arm.jsig else 0.0)
        T_bel = cam_to_world(ds)  # 믿는 관절 + 핸드-아이 오차
        ds.set_pose(q_true)
        with ds.truth():
            rgb = arm.view()
            depth = ds.render_depth().astype(np.float32)
            mask = ds.seam_mask(depth, all_seams=True)
            oracle = None if arm.perc.learned else ds.seam_mask(depth)
            T_true = cam_to_world(ds)
        laser = laser_measure(ds, o_c, d_c, depth)
        prob = arm.perc.prob(rgb, oracle)
        ds.set_pose(q_bel)
        Image.fromarray(rgb).save(out / f"{i:03d}.png")
        np.save(out / f"{i:03d}_depth.npy", depth)
        Image.fromarray((np.clip(prob, 0, 1) * 255).astype(np.uint8)).save(out / f"{i:03d}_prob.png")
        Image.fromarray((mask > 0).astype(np.uint8) * 255).save(out / f"{i:03d}_mask.png")
        rows.append({"i": i, "q_bel_deg": np.degrees(q_bel).round(4).tolist(), "q_true_deg": np.degrees(q_true).round(4).tolist(),
                     "T_bel": T_bel.round(7).tolist(), "T_true": T_true.round(7).tolist(), "laser": laser})
    K = [[ds.f, 0, ds.cx], [0, ds.f, ds.cy], [0, 0, 1]]
    meta = {
        "format": "weld-scan/1", "source": "sim-mujoco", "scene": scene, "seed": seed,
        "workpiece": {"offset_m": ds.offset.round(6).tolist(), "yaw_deg": round(math.degrees(ds.yaw), 4)},
        "image_size": [ds.w, ds.h], "K": [[round(v, 6) for v in r] for r in K],
        "noise": {"servo_deg": servo, "handeye_deg": handeye[0], "handeye_mm": handeye[1]},
        "perception": arm.perc.version,
        "laser_in_camera_cv": {"origin_m": (GL_TO_CV @ o_c).round(6).tolist(), "dir": (GL_TO_CV @ d_c).round(6).tolist()}, "map_bounds_m": arm.map.bounds.tolist(),
        "seam_gt_m": [C.round(6).tolist() for C in ds.label_curves()],
        "views": rows,
    }
    (out / "meta.json").write_text(json.dumps(meta, indent=1))
    return out


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser(description="둘러보기 기록(영상·깊이 정답·자세)")
    ap.add_argument("--scene", choices=["pipe", "pin"], default="pin")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--views", type=int, default=24)
    ap.add_argument("--rings", type=int, default=2, help="거리·기울기를 바꾼 둘레 수")
    ap.add_argument("--joint-noise-deg", type=float, default=0.0)
    ap.add_argument("--handeye-err", type=float, nargs=2, default=[0.0, 0.0], metavar=("DEG", "MM"))
    ap.add_argument("--learned", action="store_true", help="이음선 확률을 학습 모델로(기본 정답 마스크)")
    ap.add_argument("--tag", default=None)
    ap.add_argument("--out-root", default=None)
    a = ap.parse_args()
    out = record(a.scene, a.seed, a.views, a.rings, a.joint_noise_deg, tuple(a.handeye_err), a.learned, a.tag,
                 Path(a.out_root) if a.out_root else None)
    n = len(json.loads((out / "meta.json").read_text())["views"])
    print(f"저장: {out} (시점 {n}개)")


if __name__ == "__main__":
    main()
