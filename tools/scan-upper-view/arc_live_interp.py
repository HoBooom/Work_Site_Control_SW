"""아크광 화면만 보고 실시간으로 보간을 시행(2026-12-13 시연).

녹화가 끝난 뒤 영상 전체를 보던 arc_path_video.py와 달리, 여기서는 장마다 그때까지 들어온 아크 화면(arc.mp4)만 쓴다.
깨끗한 원본·미래의 장·끝난 뒤 고른 시작/끝은 쓰지 않는다. 미리 아는 것은 로봇 계획(12걸음, 걸음당 0.25초, 목표 비율)과
가르칠 때 찍은 사진(목표 자리)뿐이다.

장마다:
  1. 토치 = 아크 가운데(하얗게 탄 덩어리의 무게중심, 팀원 arc_mode처럼). 아크가 없으면 막대기 끝 자리.
  2. 장면 움직임 = 앞 장 → 이 장 특징점 흐름(아크 번짐 원·막대기 띠는 뺌)을 이어 붙인 호모그래피(지난 장만).
  3. 미끄러지기 시작 = 아크가 켜진 뒤 4장 넘게 서 있다가 3px 넘게 움직인 장(그 자리에서 판단, 몇 장 늦음).
     그 순간 목표를 정한다: 가르친 사진 ↔ 이 장 SIFT 짝으로 사진 속 막대기 끝 자리를 옮기고, 계획 비율(2→1은 0.9)만큼.
  4. 보간: 시작 → 목표를 12걸음으로 나누고, 시작 뒤 흐른 시간으로 지금 걸음의 목표점(설정점)을 낸다.
  5. 자취 = 토치를 기준 장면으로 옮긴 것, 지난 3장 평균(한쪽 거르기). 설정점과의 거리를 장마다 잰다.
  python tools/scan-upper-view/arc_live_interp.py data/arc-demo/<폴더> --cam-s 29.1 0:<3번 사진> 1:<1번 사진>
"""
import argparse
import os

import cv2
import numpy as np

TIP = (372, 219)
ROD = [(0, 120), (0, 200), (380, 245), (380, 195)]
N_STEPS, STEP_S = 12, 0.25
RATIO = {0: 1.0, 1: 0.9}      # 로봇 계획: 2→3은 3번까지, 2→1은 1번 쪽 90%(모서리를 넘지 않게)
NAMES = {0: "2 -> 3", 1: "2 -> 1"}


def torch_px(f):
    """아크 가운데: 막대기 끝 둘레 80px 안의 하얗게 탄 픽셀 무게중심. 없으면 None(아크 꺼짐)"""
    x0, y0 = TIP[0] - 80, TIP[1] - 80
    roi = f[y0:y0 + 160, x0:x0 + 160]
    m = (roi.min(axis=2) > 245).astype(np.uint8)
    if m.sum() < 30:
        return None
    ys, xs = np.nonzero(m)
    return np.array([x0 + xs.mean(), y0 + ys.mean()])


def warp(H, pts):
    return cv2.perspectiveTransform(np.asarray(pts, np.float64).reshape(-1, 1, 2), H).reshape(-1, 2)


def step_h(ga, gb, mask):
    p = cv2.goodFeaturesToTrack(ga, 400, 0.01, 8, mask=mask)
    if p is None or len(p) < 12:
        return np.eye(3)
    q, st, _ = cv2.calcOpticalFlowPyrLK(ga, gb, p, None, winSize=(21, 21), maxLevel=3)
    ok = st.ravel() == 1
    if ok.sum() < 12:
        return np.eye(3)
    H, _ = cv2.findHomography(p[ok], q[ok], cv2.RANSAC, 2.0)
    return np.eye(3) if H is None else H


def photo_tip(photo, frame, mask):
    ref = cv2.resize(cv2.rotate(cv2.imread(photo), cv2.ROTATE_180), (frame.shape[1], frame.shape[0]))
    sift = cv2.SIFT_create(1500)
    ka, da = sift.detectAndCompute(cv2.cvtColor(ref, cv2.COLOR_BGR2GRAY), mask)
    kb, db = sift.detectAndCompute(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), mask)
    if da is None or db is None:
        return None
    m = [x for x, y in cv2.BFMatcher().knnMatch(da, db, k=2) if x.distance < 0.75 * y.distance]
    if len(m) < 15:
        return None
    H, inl = cv2.findHomography(np.float32([ka[x.queryIdx].pt for x in m]), np.float32([kb[x.trainIdx].pt for x in m]), cv2.RANSAC, 3.0)
    return None if H is None else warp(H, [TIP])[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("photos", nargs="*", help="획번호:가르친 사진")
    ap.add_argument("--cam-s", type=float, default=29.1)
    a = ap.parse_args()
    photos = {int(x.split(":", 1)[0]): x.split(":", 1)[1] for x in a.photos}
    cap = cv2.VideoCapture(os.path.join(a.run, "arc.mp4"))
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    dt = a.cam_s / n                       # 실제 장 간격(약 0.1초)
    W, Hh = int(cap.get(3)), int(cap.get(4))
    track = np.zeros((Hh, W), np.uint8)
    cv2.circle(track, TIP, 300, 255, -1)
    cv2.circle(track, TIP, 95, 0, -1)       # 아크 번짐은 토치와 함께 화면에 고정 → 빼야 장면 움직임이 나온다
    cv2.fillPoly(track, [np.array(ROD, np.int32)], 0)
    vw = cv2.VideoWriter(os.path.join(a.run, "arc_live.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 15.0, (W, Hh))
    prev_g, stroke, st = None, -1, None
    errs = {}
    i = 0
    while True:
        ok, f = cap.read()
        if not ok:
            break
        g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
        tp = torch_px(f)
        on = tp is not None
        if on and st is None:               # 아크 켜짐 = 닿음 → 새 획
            stroke += 1
            st = {"to_ref": np.eye(3), "trail": [], "still": 0, "start": None, "t0": None, "plan": None, "k": stroke, "raw": []}
        if st is not None and prev_g is not None:
            st["to_ref"] = st["to_ref"] @ np.linalg.inv(step_h(prev_g, g, track))
        if st is not None and on:
            p_ref = warp(st["to_ref"], [tp])[0]
            st["raw"].append(p_ref)
            sm = np.mean(st["raw"][-3:], axis=0)  # 지난 3장만
            st["trail"].append(sm)
            if st["start"] is None:
                mv = np.linalg.norm(st["raw"][-1] - st["raw"][-2]) if len(st["raw"]) > 1 else 0.0
                st["still"] = st["still"] + 1 if mv < 0.8 else st["still"]
                if st["still"] >= 4 and np.linalg.norm(sm - st["trail"][-2]) > 1.5 and len(st["trail"]) > 6:
                    # 미끄러지기 시작: 이 장에서 목표를 정하고 보간을 시작한다
                    st["start"] = st["trail"][-2].copy()
                    st["t0"] = i * dt
                    goal = None
                    if st["k"] in photos:
                        q = photo_tip(photos[st["k"]], f, track)
                        if q is not None:
                            goal = warp(st["to_ref"], [q])[0]
                    if goal is None:
                        goal = st["start"] + np.array([40.0, 30.0])
                    goal = st["start"] + (goal - st["start"]) * RATIO.get(st["k"], 1.0)
                    st["plan"] = np.array([st["start"] + (goal - st["start"]) * s / N_STEPS for s in range(N_STEPS + 1)])
                    st["i0"] = len(st["trail"]) - 2
        out = f.copy()
        if st is not None:
            Hi = np.linalg.inv(st["to_ref"])
            if st["plan"] is not None:
                el = i * dt - st["t0"]
                kf = min(N_STEPS, el / STEP_S)                         # 지금 걸음(보간)
                sp = st["plan"][0] + (st["plan"][-1] - st["plan"][0]) * kf / N_STEPS
                pl = warp(Hi, st["plan"])
                cv2.polylines(out, [pl.astype(np.int32)], False, (255, 220, 0), 2, cv2.LINE_AA)
                for s, p in enumerate(pl):
                    cv2.circle(out, tuple(int(v) for v in p), 4, (255, 220, 0), -1, cv2.LINE_AA)
                spi = warp(Hi, [sp])[0]
                cv2.circle(out, tuple(int(v) for v in spi), 9, (0, 255, 255), 2, cv2.LINE_AA)
                tr = np.array(st["trail"][st["i0"]:])
                if len(tr) > 1:
                    cv2.polylines(out, [warp(Hi, tr).astype(np.int32)], False, (0, 140, 255), 3, cv2.LINE_AA)
                if on:
                    e = float(np.linalg.norm(st["trail"][-1] - sp))
                    errs.setdefault(st["k"], []).append((el, e))
                    cv2.putText(out, "step %4.1f/12  error %4.1f px" % (kf, e), (20, 80), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2, cv2.LINE_AA)
                # 확대 창(아크 화면 그대로 ±60px를 3배, 오른쪽 위)
                Z, ZK = 60, 3
                x0, y0 = TIP[0] - Z, TIP[1] - Z
                big = cv2.resize(f[y0:y0 + 2 * Z, x0:x0 + 2 * Z], (2 * Z * ZK, 2 * Z * ZK), interpolation=cv2.INTER_CUBIC)
                tz = lambda pts: ((np.asarray(pts) - [x0, y0]) * ZK).astype(np.int32)
                cv2.polylines(big, [tz(pl)], False, (255, 220, 0), 2, cv2.LINE_AA)
                for p in tz(pl):
                    cv2.circle(big, tuple(int(v) for v in p), 5, (255, 220, 0), -1, cv2.LINE_AA)
                if len(tr) > 1:
                    cv2.polylines(big, [tz(warp(Hi, tr))], False, (0, 140, 255), 3, cv2.LINE_AA)
                cv2.circle(big, tuple(int(v) for v in tz([spi])[0]), 14, (0, 255, 255), 2, cv2.LINE_AA)
                bh, bw = big.shape[:2]
                out[10:10 + bh, W - bw - 10:W - 10] = big
                cv2.rectangle(out, (W - bw - 10, 10), (W - 10, 10 + bh), (255, 255, 255), 2)
                cv2.putText(out, "x3 zoom (arc view)", (W - bw, 10 + bh - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2, cv2.LINE_AA)
            label = NAMES.get(st["k"], str(st["k"]))
            cv2.putText(out, "%s  %s" % (label, ("live interpolation" if st["plan"] is not None else "contact - settling") if on else "done"),
                        (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2, cv2.LINE_AA)
        cv2.rectangle(out, (16, Hh - 94), (470, Hh - 14), (0, 0, 0), -1)
        cv2.circle(out, (34, Hh - 76), 6, (255, 220, 0), -1)
        cv2.putText(out, "interpolated path (12 steps, live)", (50, Hh - 69), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
        cv2.circle(out, (34, Hh - 52), 8, (0, 255, 255), 2)
        cv2.putText(out, "current setpoint", (50, Hh - 45), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
        cv2.line(out, (26, Hh - 27), (44, Hh - 27), (0, 140, 255), 3)
        cv2.putText(out, "arc (torch) trail", (50, Hh - 21), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
        vw.write(out)
        if not on and st is not None:  # 아크 꺼짐(들어 올림) → 획 끝
            st = None
        prev_g = g
        i += 1
    vw.release()
    for k, v in errs.items():
        v = np.array(v)
        print("%s: 보간 %d장, 설정점과 거리 중앙 %.1fpx, 90%% %.1fpx, 최대 %.1fpx, 마지막 %.1fpx"
              % (NAMES.get(k, k), len(v), np.median(v[:, 1]), np.percentile(v[:, 1], 90), v[:, 1].max(), v[-1, 1]))
    print(os.path.join(a.run, "arc_live.mp4"))


if __name__ == "__main__":
    main()
