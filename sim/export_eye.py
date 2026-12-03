"""학습된 눈(PerceptNet)을 ONNX로 바꿔 MIC-711D(파이썬 3.8, OpenCV 4.5, torch 없음)에서 돌릴 수 있게 한다.

    ~/env_isaaclab/bin/python sim/export_eye.py --task pipe --dr     # sim/out/percept_pipe_dr.pt → sim/out/eye/
    ~/env_isaaclab/bin/python sim/export_eye.py --task pin --dr

결과(sim/out/eye/):
- eye_<task>[_dr].onnx: 입력 img (1,1,192,192) float 0~255(잘라 낸 빨강 채널), q (1,5) 라디안(weldsim.JOINTS 순서, MuJoCo 0점).
  출력 out (1,n): 학습 단위를 실제 단위로 되돌린 값(mm, 단위 벡터, 마지막은 '점이 보이나' 로짓(--dr만)).
- eye_<task>[_dr].json: 출력 이름, 자르기, 학습 때 카메라(해상도·세로 화각), 카메라 좌표의 레이저 출발점·방향.
  카메라 좌표는 OpenGL 식(앞 = -z, 위 = +y). 카메라 값은 sim/arm/tool.json(2026-12-03 실물 보정).
torch·onnxruntime·OpenCV 결과가 같은지 확인하고 끝낸다.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import torch
from torch import nn

SIM = Path(__file__).resolve().parent
sys.path.insert(0, str(SIM / "isaac"))
from weld_tasks.student_net import PerceptNet, cam_intrinsics  # noqa: E402

NAMES = ["side_x_mm", "side_y_mm", "side_z_mm", "standoff_err_mm", "tan_x", "tan_y", "tan_z",
         "d_start_mm", "d_end_mm", "nrm_x", "nrm_y", "nrm_z"]


class Wrapped(nn.Module):
    """배치 1, 입력 정규화·좌표 채널·단위 되돌리기를 그래프 안에 넣는다(OpenCV dnn이 expand를 못 읽어서 상수로)."""

    def __init__(self, net: PerceptNet, scale: torch.Tensor):
        super().__init__()
        self.net = net
        self.register_buffer("coords", net.coords.clone())
        self.register_buffer("inv", 1.0 / scale)

    def forward(self, img, q):
        x = torch.cat([img / 255.0 - 0.5, self.coords], 1)
        return self.net.head(torch.cat([self.net.fc_img(self.net.cnn(x)), q], -1)) * self.inv


def laser_in_cam():
    f = json.loads((SIM / "model" / "weld_arm.frames.json").read_text(encoding="utf-8"))
    cp, cR = np.array(f["wrist_cam"]["pos"]), np.array(f["wrist_cam"]["axes"]).T
    lp, ld = np.array(f["laser"]["pos"]), np.array(f["laser"]["axes"][2])
    return (cR.T @ (lp - cp)).tolist(), (cR.T @ ld).tolist()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", choices=["pipe", "pin"], default="pipe")
    ap.add_argument("--dr", action="store_true")
    a = ap.parse_args()
    tag = f"{a.task}{'_dr' if a.dr else ''}"
    ck = torch.load(SIM / "out" / f"percept_{tag}.pt", map_location="cpu")
    n_out = ck.get("n_out", len(ck["scale"]))
    n_head = n_out + (1 if ck.get("dr") else 0)
    net = PerceptNet(n_head)
    net.load_state_dict(ck["model"])
    net.eval()
    scale = torch.cat([torch.tensor(ck["scale"]), torch.ones(n_head - n_out)])
    w = Wrapped(net, scale).eval()

    out_dir = SIM / "out" / "eye"
    out_dir.mkdir(parents=True, exist_ok=True)
    onnx_path = out_dir / f"eye_{tag}.onnx"
    img = torch.rand(1, 1, 192, 192) * 255
    q = (torch.rand(1, 5) - 0.5)
    torch.onnx.export(w, (img, q), str(onnx_path), input_names=["img", "q"], output_names=["out"],
                      opset_version=11, dynamo=False, do_constant_folding=True)
    lo, ld = laser_in_cam()
    meta = {
        "task": a.task, "dr": bool(ck.get("dr")), "outputs": NAMES[:n_out] + (["visible_logit"] if n_head > n_out else []),
        "crop_y0y1x0x1": ck["crop"], "image": ck.get("image", [640, 480]), "fovy_deg": _fovy(ck),
        "laser_origin_cam_m": lo, "laser_dir_cam": ld, "standoff_m": 0.06,
        "spot_level": 210, "spot_min_px": 15,
        "joints": ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"],
        "assumed": "관절 0점은 재지 않은 어림값. 카메라는 2026-12-03 실물 보정(주점 가운데, 왜곡 무시)",
    }
    (out_dir / f"eye_{tag}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")

    # 같은 답인지
    with torch.no_grad():
        ref = w(img, q).numpy()
    import onnxruntime as ort
    ses = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    r_ort = ses.run(None, {"img": img.numpy(), "q": q.numpy()})[0]
    import cv2
    dnn = cv2.dnn.readNetFromONNX(str(onnx_path))
    dnn.setInput(img.numpy(), "img")
    dnn.setInput(q.numpy(), "q")
    r_cv = dnn.forward()
    print(f"{onnx_path.name}: 출력 {n_head}개, 최대 차이 onnxruntime {np.abs(ref - r_ort).max():.2e}, "
          f"OpenCV {np.abs(ref - r_cv).max():.2e}")
    print("레이저(카메라 좌표) 출발점", np.round(lo, 4), "방향", np.round(ld, 4),
          "→ 60mm 점 픽셀", _px(np.array(lo) + 0.06 * np.array(ld)))


def _fovy(ck):
    """학습 때 카메라의 세로 화각. 보정 전 모델(image 없음)은 60°."""
    if "image" not in ck:
        return 60.0
    return json.loads((SIM / "model" / "weld_arm.frames.json").read_text())["wrist_cam_local"]["fovy_deg"]


def _px(p):
    w, h, f = cam_intrinsics()
    return round(w / 2 + f * p[0] / -p[2], 1), round(h / 2 - f * p[1] / -p[2], 1)


if __name__ == "__main__":
    main()
