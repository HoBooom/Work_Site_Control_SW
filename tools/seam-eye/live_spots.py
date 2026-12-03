"""MIC: 손목 카메라 영상에서 빨간 점 후보를 찾아 번호(A, B, …)를 붙여 JPEG로 표준출력에 흘린다(4바이트 길이 + JPEG).
DGX 쪽 live_view.py가 ssh로 받아 창에 띄운다. 팔은 건드리지 않는다. --seconds 뒤 끝난다.
빨간 점 = 빨강이 초록·파랑보다 80 넘게 크고 빨강 180 이상인 덩어리(20픽셀 이상), 큰 것부터 3개.
"""
import argparse, glob, os, struct, sys, time
import cv2
import numpy as np

ap = argparse.ArgumentParser()
ap.add_argument("--seconds", type=float, default=120)
a = ap.parse_args()
c = sorted(glob.glob("/dev/v4l/by-id/*Arducam*index0"))
idx = int(os.path.realpath(c[0]).replace("/dev/video", "")) if c else 0
cap = cv2.VideoCapture(idx, cv2.CAP_V4L2)
cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
cap.set(cv2.CAP_PROP_FRAME_WIDTH, 960)
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 600)
if not cap.isOpened():
    sys.stderr.write("카메라를 못 연다\n"); sys.exit(1)
out = sys.stdout.buffer
t0 = time.time()
while time.time() - t0 < a.seconds:
    ok, im = cap.read()
    if not ok:
        break
    x = im.astype(np.int16)
    m = (((x[..., 2] - np.maximum(x[..., 1], x[..., 0])) > 80) & (x[..., 2] > 180)).astype(np.uint8)
    k, lab, st, ce = cv2.connectedComponentsWithStats(m)
    bl = sorted([(st[i, 4], ce[i]) for i in range(1, k) if st[i, 4] >= 20], key=lambda b: -b[0])[:3]
    for j, (area, (cx, cy)) in enumerate(bl):
        p = (int(cx), int(cy))
        cv2.circle(im, p, 22, (0, 255, 255), 2)
        cv2.putText(im, "%s (%d,%d) %dpx" % ("ABC"[j], p[0], p[1], area), (p[0] - 60, p[1] - 28),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2, cv2.LINE_AA)
    cv2.putText(im, "left %ds" % (a.seconds - (time.time() - t0)), (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
    ok, buf = cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 75])
    out.write(struct.pack(">I", len(buf)) + buf.tobytes())
    out.flush()
cap.release()
