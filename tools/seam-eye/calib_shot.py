"""MIC: 보정 촬영. 손목 카메라 960x600 몇 장을 ~/seam-eye/calib/<이름>_N.jpg로 저장하고 빨간 점 후보(큰 것부터 3개)를 JSON으로 찍는다.
    python3 ~/seam-eye/calib_shot.py --name d70 --n 3
"""
import argparse, glob, json, os, time
import cv2
import numpy as np

ap = argparse.ArgumentParser()
ap.add_argument("--name", required=True)
ap.add_argument("--n", type=int, default=3)
a = ap.parse_args()
d = os.path.expanduser("~/seam-eye/calib"); os.makedirs(d, exist_ok=True)
c = sorted(glob.glob("/dev/v4l/by-id/*Arducam*index0"))
idx = int(os.path.realpath(c[0]).replace("/dev/video", "")) if c else 0
cap = cv2.VideoCapture(idx, cv2.CAP_V4L2)
cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
cap.set(cv2.CAP_PROP_FRAME_WIDTH, 960); cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 600)
for _ in range(10):
    cap.read()
for i in range(a.n):
    ok, im = cap.read()
    p = os.path.join(d, "%s_%d.jpg" % (a.name, i)); cv2.imwrite(p, im)
    x = im.astype(np.int16)
    m = (((x[..., 2] - np.maximum(x[..., 1], x[..., 0])) > 80) & (x[..., 2] > 180)).astype(np.uint8)
    k, lab, st, ce = cv2.connectedComponentsWithStats(m)
    bl = sorted([(int(st[i_, 4]), [round(float(ce[i_][0]), 1), round(float(ce[i_][1]), 1)]) for i_ in range(1, k) if st[i_, 4] >= 20], key=lambda b: -b[0])[:3]
    print(json.dumps({"name": a.name, "i": i, "size": list(im.shape[1::-1]), "blobs": bl, "file": p}), flush=True)
    time.sleep(0.3)
cap.release()
