"""MIC-711D에서 학습된 눈(PerceptNet, ONNX)을 실제 손목 카메라 영상에 돌려 본다. 팔은 움직이지 않는다(1단계: 보기만).

필요한 것: 시스템 python3(3.8)의 OpenCV(dnn)·numpy. torch는 필요 없다. 모델은 DGX에서 sim/export_eye.py로 만든다.

    # 그림 파일로(카메라 없이). 관절 각은 deg, weldsim 순서(shoulder_pan, shoulder_lift, elbow_flex, wrist_flex, wrist_roll)
    python3 tools/seam-eye/eye_preview.py --model ~/seam-eye/eye_pipe_dr.onnx --image a.png --q 0,0,0,0,0
    # 카메라로(다른 프로그램이 카메라를 쓰고 있으면 못 연다: weld-arm-bridge가 잡고 있다)
    python3 tools/seam-eye/eye_preview.py --model ~/seam-eye/eye_pipe_dr.onnx --camera --frames 20 --q 0,0,0,0,0

하는 일(한 장마다):
- 학습 때 해상도로 맞춘다(모델 json의 image. 보정 뒤 모델은 카메라 그대로 960x600).
- 학습 때와 같은 자리(CROP)의 빨강 채널 192x192를 눈에 넣는다 → 이음선이 레이저 점에서 어디 있는지(카메라 좌표, mm) 등.
- 진단: 잘라 낸 영상에서 가장 밝은 빨강 덩어리 자리 vs 가정한 레이저 점 자리(60mm일 때, 모델 json의 카메라 값으로 계산).
  둘이 많이 다르면 카메라 보정이 어긋났다는 뜻이다(이때 눈의 답도 믿을 수 없다).
- 그림(--out 폴더): 자르기 상자, 가정한 레이저 점(초록), 찾은 밝은 점(빨강), 눈이 본 이음선 점·방향(노랑), 글자.
- 한 줄 JSON을 찍는다.
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import time

import cv2
import numpy as np


def load(model):
    meta = json.load(open(os.path.splitext(model)[0] + ".json", encoding="utf-8"))
    net = cv2.dnn.readNetFromONNX(model)
    return net, meta


def to_size(frame, W, H):
    """학습 때 해상도(W, H)로. 비율이 다르면 가운데를 그 비율로 자른 뒤 줄인다."""
    h, w = frame.shape[:2]
    if (w, h) == (W, H):
        return frame
    if abs(w * H - h * W) > 4 * max(W, H):
        nw = min(w, h * W // H)
        nh = nw * H // W
        x0, y0 = (w - nw) // 2, (h - nh) // 2
        frame = frame[y0:y0 + nh, x0:x0 + nw]
    return cv2.resize(frame, (W, H), interpolation=cv2.INTER_AREA)


def project(p, f, W=640, H=480):
    z = -p[2]
    if z < 1e-4:
        return None
    return int(round(W / 2 + f * p[0] / z)), int(round(H / 2 - f * p[1] / z))


def bright_spot(red, level, min_px):
    """잘라 낸 빨강 채널에서 level 이상 픽셀의 가장 큰 덩어리 중심(u, v)과 픽셀 수."""
    m = (red >= level).astype(np.uint8)
    n = int(m.sum())
    if n < min_px:
        return None, n
    k, lab, stats, cents = cv2.connectedComponentsWithStats(m)
    i = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    return (float(cents[i][0]), float(cents[i][1])), n


def paint_spot(c):
    """잘라 낸 BGR(int16) → 빨강 채널, 레이저 점 한 덩어리만 255. 학습(sim/isaac/weld_tasks/student_net.crop_gray)과 똑같은 규칙.
    후보 = 빨강 > 2.2 x max(초록, 파랑) 이고 빨강 > 60. 후보가 가장 빽빽한 곳(15x15 평균 최대)에서 30px 안만 칠한다."""
    red = c[..., 2]
    cand = (red > 2.2 * np.maximum(c[..., 1], c[..., 0])) & (red > 60)
    dens = cv2.boxFilter(cand.astype(np.float32), -1, (15, 15), normalize=True, borderType=cv2.BORDER_CONSTANT)
    cy, cx = np.unravel_index(int(np.argmax(dens)), dens.shape)
    yy, xx = np.mgrid[:red.shape[0], :red.shape[1]]
    spot = cand & ((yy - cy) ** 2 + (xx - cx) ** 2 <= 30 ** 2)
    return np.where(spot, 255, red).astype(np.uint8)


def run_one(net, meta, frame_bgr, q_rad):
    y0, y1, x0, x1 = meta["crop_y0y1x0x1"]
    W, H = meta["image"]
    fr = to_size(frame_bgr, W, H)
    c = fr[y0:y1, x0:x1].astype(np.int16)
    red = paint_spot(c)
    net.setInput(red.astype(np.float32)[None, None], "img")
    net.setInput(np.asarray(q_rad, np.float32)[None], "q")
    t0 = time.time()
    out = net.forward()[0]
    ms = (time.time() - t0) * 1000
    names = meta["outputs"]
    res = {k: round(float(v), 3) for k, v in zip(names, out)}
    if "visible_logit" in res:
        res["visible_p"] = round(1 / (1 + math.exp(-res["visible_logit"])), 3)
    spot, npx = bright_spot(red, meta["spot_level"], meta["spot_min_px"])
    f = (H / 2) / math.tan(math.radians(meta["fovy_deg"] / 2))
    lo, ld = np.array(meta["laser_origin_cam_m"]), np.array(meta["laser_dir_cam"])
    exp_spot = lo + meta["standoff_m"] * ld
    exp_px = project(exp_spot, f, W, H)
    diag = {"bright_px": npx, "expected_spot_px": exp_px,
            "found_spot_px": None if spot is None else [round(spot[0] + x0, 1), round(spot[1] + y0, 1)],
            "infer_ms": round(ms, 1)}
    return fr, res, diag, (lo, ld, f, exp_px, spot, W, H)


def draw(fr, meta, res, diag, geo, title):
    lo, ld, f, exp_px, spot, W, H = geo
    y0, y1, x0, x1 = meta["crop_y0y1x0x1"]
    im = fr.copy()
    cv2.rectangle(im, (x0, y0), (x1, y1), (255, 255, 255), 1)
    if exp_px:
        cv2.circle(im, exp_px, 6, (0, 220, 0), 1)
    if spot is not None:
        cv2.circle(im, (int(spot[0] + x0), int(spot[1] + y0)), 3, (0, 0, 255), -1)
    # 눈이 본 이음선: 추정 레이저 점(60mm + 거리 오차) + 옆 벡터, 방향 ±10mm
    s = lo + (meta["standoff_m"] + res["standoff_err_mm"] / 1000) * ld
    p = s + np.array([res["side_x_mm"], res["side_y_mm"], res["side_z_mm"]]) / 1000
    t = np.array([res["tan_x"], res["tan_y"], res["tan_z"]])
    a, b, c = project(p - 0.01 * t, f, W, H), project(p + 0.01 * t, f, W, H), project(p, f, W, H)
    if a and b:
        cv2.arrowedLine(im, a, b, (0, 230, 255), 2, tipLength=0.15)
    if c:
        cv2.drawMarker(im, c, (0, 230, 255), cv2.MARKER_CROSS, 14, 2)
    side = math.sqrt(res["side_x_mm"] ** 2 + res["side_y_mm"] ** 2 + res["side_z_mm"] ** 2)
    lines = [title, f"side {side:.2f}mm  standoff err {res['standoff_err_mm']:+.2f}mm  edges {res['d_start_mm']:.1f}/{res['d_end_mm']:.1f}mm",
             f"bright px {diag['bright_px']}  found {diag['found_spot_px']}  expected {diag['expected_spot_px']}"]
    if "visible_p" in res:
        lines.append(f"eye: spot visible p={res['visible_p']:.2f}")
    cv2.rectangle(im, (0, 0), (W, 16 * len(lines) + 6), (0, 0, 0), -1)
    for i, s_ in enumerate(lines):
        cv2.putText(im, s_, (6, 16 + 16 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
    return im


def read_q_from_jog(calib_path):
    """jog_server.py(서보 연결을 쥐고 있다)에 read를 보내 틱을 받고, joint_calib.json으로 관절 각(rad)으로 바꾼다."""
    import re
    log, fifo = os.path.expanduser("~/seam-eye/jog.log"), os.path.expanduser("~/seam-eye/jog.fifo")
    n0 = sum(1 for _ in open(log))
    with open(fifo, "w") as f:
        f.write("read\n")
    for _ in range(40):
        time.sleep(0.05)
        lines = open(log).read().splitlines()[n0:]
        hit = [ln for ln in lines if re.search(r"\{1: \(", ln)]
        if hit:
            ticks = [int(t) for t in re.findall(r"\d: \((\d+),", hit[-1])]
            cal = json.load(open(calib_path))
            k = 2 * math.pi / cal["ticks_per_rev"]
            return [sg * (t - z) * k for t, z, sg in zip(ticks, cal["zero_ticks"], cal["sign"])], ticks
    raise SystemExit("jog_server에서 관절 값을 못 받음(jog_server.py가 돌고 있나?)")


def open_camera(index):
    if index is None:  # 이름(Arducam)으로 찾기
        cands = sorted(glob.glob("/dev/v4l/by-id/*Arducam*index0"))
        dev = os.path.realpath(cands[0]) if cands else "/dev/video0"
        index = int(dev.replace("/dev/video", ""))
    cap = cv2.VideoCapture(index, cv2.CAP_V4L2)
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 960)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 600)
    if not cap.isOpened():
        raise SystemExit(f"카메라 /dev/video{index}를 못 연다(다른 프로그램이 쓰는 중일 수 있다: weld-arm-bridge)")
    return cap, index


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--image", nargs="*", default=[])
    ap.add_argument("--camera", action="store_true")
    ap.add_argument("--cam-index", type=int, default=None)
    ap.add_argument("--frames", type=int, default=10)
    ap.add_argument("--every", type=float, default=0.5, help="카메라: 몇 초마다 한 장")
    ap.add_argument("--q", default="0,0,0,0,0", help="관절 각 deg 5개(weldsim 순서, MuJoCo 0점)")
    ap.add_argument("--q-list", default=None, help="그림마다 다른 관절 각: JSON 파일 {\"q\": [[rad x5], ...]}")
    ap.add_argument("--jog", action="store_true", help="관절 각을 jog_server에서 읽는다(장마다)")
    ap.add_argument("--calib", default=os.path.expanduser("~/seam-eye/joint_calib.json"))
    ap.add_argument("--out", default=os.path.expanduser("~/seam-eye/out"))
    a = ap.parse_args()
    net, meta = load(a.model)
    os.makedirs(a.out, exist_ok=True)
    q_deg = [float(v) for v in a.q.split(",")]
    q_fixed = [math.radians(v) for v in q_deg]
    q_list = json.load(open(a.q_list))["q"] if a.q_list else None
    print(json.dumps({"model": os.path.basename(a.model), "task": meta["task"], "q_deg": q_deg,
                      "assumed": meta.get("assumed")}, ensure_ascii=False), flush=True)

    def handle(i, frame, name):
        q = q_list[i] if q_list else q_fixed
        if a.jog:
            q, ticks = read_q_from_jog(a.calib)
            name += " ticks " + ",".join(map(str, ticks))
        fr, res, diag, geo = run_one(net, meta, frame, q)
        im = draw(fr, meta, res, diag, geo, f"{name}  ({frame.shape[1]}x{frame.shape[0]} -> {meta['image'][0]}x{meta['image'][1]})")
        path = os.path.join(a.out, f"eye_{i:03d}.png")
        cv2.imwrite(path, im)
        print(json.dumps({"i": i, "src": name, "out": res, "diag": diag, "png": path}, ensure_ascii=False), flush=True)

    for i, p in enumerate(a.image):
        frame = cv2.imread(p)
        if frame is None:
            print(json.dumps({"i": i, "src": p, "error": "못 읽음"}, ensure_ascii=False))
            continue
        handle(i, frame, os.path.basename(p))
    if a.camera:
        cap, idx = open_camera(a.cam_index)
        try:
            for _ in range(5):
                cap.read()
            for i in range(a.frames):
                ok, frame = cap.read()
                if not ok:
                    print(json.dumps({"i": i, "error": "프레임 못 받음"}, ensure_ascii=False))
                    break
                cv2.imwrite(os.path.join(a.out, f"raw_{i:03d}.jpg"), frame)
                handle(i, frame, f"camera /dev/video{idx}")
                time.sleep(a.every)
        finally:
            cap.release()


if __name__ == "__main__":
    main()
