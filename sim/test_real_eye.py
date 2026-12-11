"""학습한 연결핀 눈을 실물 사진(sim/out/real_test/<폴더>)에 돌려 본다. 팔·카메라 없이 DGX에서.

    ~/env_isaaclab/bin/python sim/test_real_eye.py [--model sim/out/percept_pin_dr.pt] [--dir sim/out/real_test/pin_2026-12-03]

폴더: 사진(*.jpg, 960x600, 손목 카메라 원본)과 info.json(관절 틱). 'on_seam'은 점이 이음선 위, 'off_<n>mm'는
이음선에서 약 n mm 떨어짐(사진에서 잰 어림값). 좋은 눈이면 on_seam의 옆 거리는 0 가까이, off_7mm는 몇 mm로 나와야 한다.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np
import torch

SIM = Path(__file__).resolve().parent
sys.path.insert(0, str(SIM / "isaac"))
from weld_tasks.student_net import PerceptNet, crop_gray  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", type=Path, default=SIM / "out" / "percept_pin_dr.pt")
    ap.add_argument("--dir", type=Path, default=SIM / "out" / "real_test" / "pin_2026-12-03")
    a = ap.parse_args()
    ck = torch.load(a.model, map_location="cpu")
    n_out = ck.get("n_out", len(ck["scale"]))
    net = PerceptNet(n_out + (1 if ck.get("dr") else 0))
    net.load_state_dict(ck["model"])
    net.eval()
    scale = torch.tensor(ck["scale"])
    info = json.loads((a.dir / "info.json").read_text())
    cal = json.loads((SIM / "arm" / "joint_calib.json").read_text())
    k = 2 * math.pi / cal["ticks_per_rev"]

    def q_of(t):
        return torch.tensor([[s * (x - z) * k for x, z, s in zip(t, cal["zero_ticks"], cal["sign"])]], dtype=torch.float32)

    print(f"모델 {a.model.name}")
    for f in sorted(a.dir.glob("*.jpg")):
        ticks = info["ticks_46mm"] if "46mm" in f.stem else info["ticks"]
        rgb = cv2.imread(str(f))[..., ::-1].copy()
        img = crop_gray(torch.from_numpy(rgb)[None])
        with torch.no_grad():
            out = net(img, q_of(ticks))[0]
        y = out[:n_out] / scale
        side = y[:3].norm().item()
        p = torch.sigmoid(out[-1]).item() if ck.get("dr") else float("nan")
        print(f"  {f.stem:14s} 옆 거리 {side:5.2f}mm (x {y[0]:5.2f} y {y[1]:5.2f} z {y[2]:5.2f}), 거리 오차 {y[3]:6.2f}mm, "
              f"점 보임 {p:.2f}, 칠한 픽셀 {(img == 255).sum().item()}")


if __name__ == "__main__":
    main()
