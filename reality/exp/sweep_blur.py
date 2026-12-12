"""실물 둘러보기 영상에 '움직이며 찍은 번짐'을 입힌 사본을 만든다(ADR 0032).

가상 팔은 번짐을 못 본다(대응점이 기하로 만든 값이다). 그래서 서서 찍은 실물 둘러보기에, 밑동이 deg_s로 도는 동안
노출 exposure_ms만큼 셔터가 열려 있었을 때의 번짐을 입혀 지도를 다시 만들어 본다(world.py --replay <사본> --depth recon).

번짐: 그 시점의 관절 각에서 밑동만 ±(deg_s × 노출 ÷ 2) 돌린 카메라 자세 아홉을 내고(팔 보정 값 그대로),
      작업대 면(밑동 좌표 높이 0)을 거쳐 가운데 자세의 영상으로 옮긴 아홉 장의 평균. 줄의 처음·끝과 시작 자세는 서서 찍으니 그대로 둔다.
줄 단위 셔터(--rolling-ms): 영상의 맨 윗줄과 맨 아랫줄이 그만큼 다른 때에 찍힌다고 보고, 줄마다 그때의 밑동 각으로 옮긴다(위가 먼저).
      관절 각은 가운데 줄의 때의 것 그대로다(지도가 푸는 시각 차이 하나로는 위아래 기울기를 못 편다).
못 넣는 것: 작업대보다 높은 물체의 시차 차이(40mm 핀에서 번짐 길이의 약 20%), 실제 카메라의 읽는 방향·시간(재지 않았다).

  python reality/exp/sweep_blur.py data/scans/<id> data/scans_blur/<id>-e20 --exposure-ms 20 [--deg-s 15] [--rolling-ms 33]
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "arm-bridge"))


def blur_h(rig, q: dict, dpan: float):
    """밑동을 dpan(deg) 더 돌린 카메라의 픽셀 → 지금 카메라의 픽셀(작업대 면을 거친 호모그래피 3×3)"""
    T0, Td = rig.pose(q), rig.pose(dict(q, shoulder_pan=q["shoulder_pan"] + dpan))
    R0, o0, Rd, od = T0[:3, :3], T0[:3, 3], Td[:3, :3], Td[:3, 3]
    n_c, d_c = Rd.T @ np.array([0.0, 0.0, 1.0]), -od[2]   # 작업대 면을 돌린 카메라 좌표로: n_c·X = d_c
    K = rig.K()
    return K @ (R0.T @ Rd + np.outer(R0.T @ (od - o0), n_c) / d_c) @ np.linalg.inv(K)


def blurred(rig, rgb: np.ndarray, q: dict, span_deg: float, n: int = 9, roll_deg: float = 0.0) -> np.ndarray:
    """노출 동안 밑동이 span_deg 돈 번짐. roll_deg가 있으면 줄 단위 셔터: 맨 윗줄에서 맨 아랫줄까지 밑동이 roll_deg 더 돈다"""
    import cv2

    h, w = rgb.shape[:2]
    warp = lambda dp: cv2.warpPerspective(rgb, blur_h(rig, q, float(dp)), (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,  # noqa: E731
                                          borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
    if abs(roll_deg) < 1e-9:
        acc = np.zeros(rgb.shape, np.float32)
        for dp in np.linspace(-span_deg / 2.0, span_deg / 2.0, n):
            acc += warp(dp)
        return np.clip(acc / n, 0, 255).astype(np.uint8)
    half = (abs(roll_deg) + span_deg) / 2.0
    m = 25
    ds = np.linspace(-half, half, m)
    stack = np.stack([warp(dp) for dp in ds])                       # (m, h, w, 3)
    centre = roll_deg * (np.arange(h) / max(h - 1, 1) - 0.5)        # 줄마다 셔터가 열린 가운데 때의 밑동 각
    out = np.zeros(rgb.shape, np.float32)
    for y in range(h):
        k = np.flatnonzero(np.abs(ds - centre[y]) <= span_deg / 2.0 + 1e-9)
        if len(k) == 0:
            k = np.array([int(np.argmin(np.abs(ds - centre[y])))])
        out[y] = stack[k, y].mean(0)
    return np.clip(out, 0, 255).astype(np.uint8)


def main() -> None:
    import cv2

    import arm_scan as S
    import recon as RC

    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--exposure-ms", type=float, default=20.0)
    ap.add_argument("--deg-s", type=float, default=S.SWEEP_DEG_S)
    ap.add_argument("--rolling-ms", type=float, default=0.0, help="줄 단위 셔터: 맨 윗줄 → 맨 아랫줄을 읽는 시간")
    a = ap.parse_args()
    src, dst = Path(a.src), Path(a.dst)
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    views = [json.loads(x) for x in (src / "views.jsonl").read_text().splitlines() if x.strip()]
    rings = [v.get("ring") for v in views]
    rig = RC.real_rig()
    span = a.deg_s * a.exposure_ms / 1000.0
    roll = a.deg_s * a.rolling_ms / 1000.0
    px, moved = [], 0
    for i, v in enumerate(views):
        name = f"{int(v['seq']):03d}.jpg"
        ring = v.get("ring")
        mid = ring in RC.RINGS and 0 < i < len(views) - 1 and rings[i - 1] == ring and rings[i + 1] == ring
        if not mid:
            shutil.copy(src / name, dst / name)
            continue
        bgr = cv2.imread(str(src / name))
        if (bgr.shape[1], bgr.shape[0]) != tuple(rig.size):
            rig.f0, rig.size = rig.f0 * bgr.shape[1] / rig.size[0], (bgr.shape[1], bgr.shape[0])
        H = blur_h(rig, v["joints_deg"], span)
        c = np.array([bgr.shape[1] / 2.0, bgr.shape[0] / 2.0, 1.0])
        p = H @ c
        px.append(float(np.linalg.norm(p[:2] / p[2] - c[:2])))
        cv2.imwrite(str(dst / name), blurred(rig, bgr, v["joints_deg"], span, roll_deg=roll), [cv2.IMWRITE_JPEG_QUALITY, 92])
        moved += 1
    shutil.copy(src / "views.jsonl", dst / "views.jsonl")
    for n in ("look.jpg", "look.json", "calib.json"):
        if (src / n).exists():
            shutil.copy(src / n, dst / n)
    info = {"src": src.name, "exposure_ms": a.exposure_ms, "deg_s": a.deg_s, "span_deg": round(span, 3), "rolling_ms": a.rolling_ms, "rolling_deg": round(roll, 3), "blurred_views": moved, "views": len(views),
            "blur_px_center_median": round(float(np.median(px)), 1) if px else 0.0, "blur_px_center_max": round(float(max(px)), 1) if px else 0.0}
    (dst / "blur.json").write_text(json.dumps(info, ensure_ascii=False, indent=1))
    print(json.dumps(info, ensure_ascii=False))


if __name__ == "__main__":
    main()
