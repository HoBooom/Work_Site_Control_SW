"""밖에서 찍은 실제 수행 영상과 손목 카메라(아크광 + 보간 경로) 영상을 시간 맞춰 나란히(2026-12-13 시연).

  python tools/scan-upper-view/sync_video.py <밖 영상.mp4> data/arc-demo/<폴더> --offset 6.0 --cam-s 29.1
  * --cam-s: 손목 카메라 녹화가 실제로 걸린 초(브리지 로그의 따라가기 시작 → 아크광 줄). 카메라는 초당 15장으로 적혀 있지만
    실제로는 받은 만큼(약 10장/초)이라 이 값으로 시간을 다시 잡는다.
  * --offset: 밖 영상 시각 = 손목 카메라 시각 + offset. 두 영상의 움직임 크기를 맞대어 찾은 값(6.0초)
"""
import argparse
import os

import cv2
import numpy as np


def read_all(path):
    c = cv2.VideoCapture(path)
    fps = c.get(cv2.CAP_PROP_FPS) or 30.0
    out = []
    while True:
        ok, f = c.read()
        if not ok:
            break
        out.append(f)
    return out, fps


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("field")
    ap.add_argument("run")
    ap.add_argument("--offset", type=float, default=6.0)
    ap.add_argument("--cam-s", type=float, default=29.1)
    ap.add_argument("--out", default=None)
    ap.add_argument("--src", default="arc_path.mp4", help="오른쪽에 놓을 손목 카메라 영상(폴더 안 이름)")
    ap.add_argument("--anchors", default=None, help="밖 영상 초:손목 영상 초,... 구간마다 늘려 맞춘다(다른 실행을 같은 동작끼리 맞출 때)")
    ap.add_argument("--title", default="wrist camera + synthetic arc + interpolated path")
    a = ap.parse_args()
    field, ffps = read_all(a.field)
    cam, _ = read_all(os.path.join(a.run, a.src))
    cfps = len(cam) / a.cam_s
    H = 720
    fw = int(round(field[0].shape[1] * H / field[0].shape[0]))
    cw = 1280 - fw
    ch = int(round(cam[0].shape[0] * cw / cam[0].shape[1]))
    out = a.out or os.path.join(a.run, "sync_field_arc.mp4")
    vw = cv2.VideoWriter(out, cv2.VideoWriter_fourcc(*"mp4v"), ffps, (1280, H))
    for i, f in enumerate(field):
        t = i / ffps
        canvas = np.zeros((H, 1280, 3), np.uint8)
        canvas[:, :fw] = cv2.resize(f, (fw, H))
        if a.anchors:
            ft, wt = zip(*[tuple(float(v) for v in x.split(":")) for x in a.anchors.split(",")])
            k = int(np.interp(t, ft, wt) * cfps) if ft[0] <= t <= ft[-1] else (-1 if t < ft[0] else len(cam))
        else:
            k = int((t - a.offset) * cfps)
        live = 0 <= k < len(cam)
        c = cam[min(max(k, 0), len(cam) - 1)]
        c = cv2.resize(c, (cw, ch))
        if not live:
            c = (c * 0.35).astype(np.uint8)
            msg = "wrist camera records from weld start" if k < 0 else "weld finished"
            cv2.putText(c, msg, (30, ch // 2), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2, cv2.LINE_AA)
        y0 = (H - ch) // 2
        canvas[y0:y0 + ch, fw:] = c
        cv2.putText(canvas, "field view", (12, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2, cv2.LINE_AA)
        cv2.putText(canvas, a.title, (fw + 12, y0 - 14), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2, cv2.LINE_AA)
        cv2.putText(canvas, "t = %5.1f s" % t, (fw + 12, y0 + ch + 34), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (200, 200, 200), 2, cv2.LINE_AA)
        vw.write(canvas)
    vw.release()
    print(out, "손목 카메라 %.2f장/초, 밖 영상 %d장" % (cfps, len(field)))


if __name__ == "__main__":
    main()
