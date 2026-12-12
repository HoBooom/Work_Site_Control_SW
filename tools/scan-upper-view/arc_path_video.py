"""아크광 영상 위에 보간 경로를 겹친 영상(2026-12-13 시연).

따라가기 폴더의 camera.mp4(아크 없음)로 장면 움직임을 재고, arc.mp4 위에 그린다.
막대기 끝은 화면에서 늘 같은 자리(바로 세운 화면 372, 219)라, 장면 쪽에서 보면 끝이 지나간 길 = 장면 움직임의 역.
  * 획(아크가 켜진 구간)마다 첫 장을 기준 장면으로 잡고, 이웃 장끼리 끝 둘레 특징점 흐름으로 호모그래피를 이어 붙인다.
    막대기는 카메라와 함께 움직여 화면에 고정이라 그 띠는 뺀다.
  * 보간 경로: 획의 시작 점과 끝 점(기준 장면에서) 사이를 12걸음으로 나눈 점(로봇에 보낸 관절 보간과 같은 수).
    관절 보간이 작업 공간에서 곧은 선과 0.3mm 안이라 곧은 선 위의 점으로 그린다.
  * 지나간 길: 장마다 끝 자리를 기준 장면으로 옮긴 것.
  python tools/scan-upper-view/arc_path_video.py data/arc-demo/<폴더>
"""
import os
import sys

import cv2
import numpy as np

TIP = (372, 219)          # 바로 세운 960x600 화면의 막대기 끝(원본 588, 381)
ROD = [(0, 120), (0, 200), (380, 245), (380, 195)]  # 막대기 띠(화면에 고정)
N_STEPS = 12
Z, ZK = 60, 3             # 확대 창: 끝 둘레 ±60px를 3배


def frames(path):
    cap = cv2.VideoCapture(path)
    out = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        out.append(f)
    return out


def arc_runs(cam, arc):
    on = [i for i, (a, b) in enumerate(zip(cam, arc)) if np.abs(a.astype(np.int16) - b).mean() > 3]
    runs = []
    for i in on:
        if runs and i - runs[-1][1] <= 2:
            runs[-1][1] = i
        else:
            runs.append([i, i])
    return runs


def step_h(a, b, mask):
    """a → b 호모그래피(끝 둘레 특징점 흐름)"""
    ga, gb = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY), cv2.cvtColor(b, cv2.COLOR_BGR2GRAY)
    p = cv2.goodFeaturesToTrack(ga, 400, 0.01, 8, mask=mask)
    if p is None or len(p) < 12:
        return np.eye(3)
    q, st, _ = cv2.calcOpticalFlowPyrLK(ga, gb, p, None, winSize=(21, 21), maxLevel=3)
    ok = st.ravel() == 1
    if ok.sum() < 12:
        return np.eye(3)
    H, _ = cv2.findHomography(p[ok], q[ok], cv2.RANSAC, 2.0)
    return np.eye(3) if H is None else H


def warp(H, pts):
    p = np.asarray(pts, np.float64).reshape(-1, 1, 2)
    return cv2.perspectiveTransform(p, H).reshape(-1, 2)


def photo_tip(photo, frame, mask):
    """가르칠 때 찍은 사진(원본, 거꾸로)에서 막대기 끝이 짚은 자리 → 지금 장(frame) 좌표. 끝 둘레 SIFT 짝 + 호모그래피"""
    ref = cv2.rotate(cv2.imread(photo), cv2.ROTATE_180)
    ref = cv2.resize(ref, (frame.shape[1], frame.shape[0]))
    sift = cv2.SIFT_create(1500)
    ka, da = sift.detectAndCompute(cv2.cvtColor(ref, cv2.COLOR_BGR2GRAY), mask)
    kb, db = sift.detectAndCompute(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), mask)
    if da is None or db is None:
        return None
    m = [x for x, y in cv2.BFMatcher().knnMatch(da, db, k=2) if x.distance < 0.75 * y.distance]
    if len(m) < 15:
        return None
    A = np.float32([ka[x.queryIdx].pt for x in m])
    B = np.float32([kb[x.trainIdx].pt for x in m])
    H, inl = cv2.findHomography(A, B, cv2.RANSAC, 3.0)
    if H is None:
        return None
    print("  가르친 사진 짝 %d개 중 맞음 %d개" % (len(m), int(inl.sum())))
    return warp(H, [TIP])[0]


def main(d, end_photos=None):
    cam, arc = frames(os.path.join(d, "camera.mp4")), frames(os.path.join(d, "arc.mp4"))
    n = min(len(cam), len(arc))
    cam, arc = cam[:n], arc[:n]
    h, w = cam[0].shape[:2]
    mask = np.zeros((h, w), np.uint8)
    cv2.circle(mask, TIP, 260, 255, -1)
    cv2.fillPoly(mask, [np.array(ROD, np.int32)], 0)
    cv2.circle(mask, TIP, 30, 0, -1)
    runs = arc_runs(cam, arc)
    print("획", runs)
    names = ["2 -> 3", "2 -> 1"] + ["%d" % i for i in range(3, 10)]
    draw = {}  # 장 번호 → (보간 점, 지나간 길, 이름, 끝났나) 모두 그 장 화면 좌표
    report = []
    for r, (s, e) in enumerate(runs):
        to_ref = [np.eye(3)]  # 장 i → 기준(s) 장면
        for i in range(s + 1, e + 1):
            Hstep = step_h(cam[i - 1], cam[i], mask)  # i-1 → i
            to_ref.append(to_ref[-1] @ np.linalg.inv(Hstep))
        trail = np.array([warp(H, [TIP])[0] for H in to_ref])  # 기준 장면에서 끝이 지나간 자리
        # 아크는 닿는 순간 켜지지만, 그 뒤 더 눌러 앉히기·머묾(약 1.3초) 동안 끝은 이음선이 아니라 누르는 쪽으로 움직인다.
        # 미끄러지기 시작하는 장 = 앞쪽 절반에서 움직임이 가장 작은 곳(머묾)의 끝 → 보간선의 시작
        # 머묾 = 앞쪽 절반에서 4장 넘게 거의 서 있는 마지막 구간. 그 뒤 끝 점 쪽으로 3px 넘게 나아간 장부터가 미끄러지기
        sp = np.r_[0, np.linalg.norm(np.diff(trail, axis=0), axis=1)]
        half = max(8, len(trail) // 2)
        still_end, run = 0, 0
        for j in range(1, half):
            run = run + 1 if sp[j] < 0.6 else 0
            if run >= 4:
                still_end = j
        u0 = trail[-1] - trail[still_end]
        u0 = u0 / (np.linalg.norm(u0) + 1e-9)
        prog = (trail - trail[still_end]) @ u0
        ahead = [j for j in range(still_end, len(trail)) if prog[j] > 3.0]
        g0 = max(still_end, (ahead[0] - 1) if ahead else still_end)
        # 장면 움직임 재기의 지글거림을 걸러 그린다(가운데 5장 평균)
        k5 = np.ones(5) / 5
        smooth = trail.copy()
        if len(trail) > 9:
            for c in range(2):
                smooth[2:-2, c] = np.convolve(trail[:, c], k5, mode="valid")
        trail = smooth
        # 끝: 시작에서 가장 멀리 간 장(그 뒤 들어 올릴 때 끝이 되돌아오는 꼬리는 뺀다)
        g1 = g0 + int(np.argmax(np.linalg.norm(trail[g0:] - trail[g0], axis=1)))
        trail = trail[:g1 + 1]
        a, b = trail[g0], trail[-1]
        goal = None
        if end_photos and r in end_photos:  # 목표 = 가르친 사진에서 끝이 짚은 이음새 끝(로봇이 덜 간 만큼 자취가 못 미친다)
            q = photo_tip(end_photos[r], cam[e], mask)
            if q is not None:
                goal = warp(to_ref[-1], [q])[0]
                print("  %s 목표(이음새 끝)까지 자취가 못 미친 거리 %.1fpx" % (names[r], float(np.linalg.norm(goal - b))))
                b = goal
        plan = np.array([a + (b - a) * k / N_STEPS for k in range(N_STEPS + 1)])
        # 곧은 보간선에서 지나간 길이 얼마나 벗어났나(px, 기준 장면)
        u = (b - a) / (np.linalg.norm(b - a) + 1e-9)
        off = np.abs((trail[g0:] - a) @ np.array([-u[1], u[0]]))
        report.append((names[r], float(np.linalg.norm(b - a)), float(np.median(off)), float(off.max())))
        print("%s: 미끄러지기 시작 = 아크 켜진 뒤 %d장째" % (names[r], g0))
        hold = 25  # 획이 끝난 뒤에도 잠깐 보인다
        for j, i in enumerate(range(s, min(n, e + hold + 1))):
            H = to_ref[min(j, len(to_ref) - 1)]
            Hi = np.linalg.inv(H)
            jt = min(j, len(trail) - 1)
            draw[i] = (warp(Hi, plan), warp(Hi, trail[g0:jt + 1]) if jt > g0 else np.zeros((0, 2)), names[r], i > e)
    vw = cv2.VideoWriter(os.path.join(d, "arc_path.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 15.0, (w, h))
    for i in range(n):
        f = arc[i].copy()
        if i in draw:
            plan, trail, name, done = draw[i]
            ov = f.copy()
            cv2.polylines(ov, [plan.astype(np.int32)], False, (255, 220, 0), 2, cv2.LINE_AA)
            for k, p in enumerate(plan):
                cv2.circle(ov, tuple(int(v) for v in p), 6 if k in (0, N_STEPS) else 4, (255, 220, 0), -1, cv2.LINE_AA)
            if len(trail) > 1:
                cv2.polylines(ov, [trail.astype(np.int32)], False, (0, 140, 255), 3, cv2.LINE_AA)
            f = cv2.addWeighted(ov, 0.85, f, 0.15, 0)
            # 확대 창: 아크 없는 원본에서 끝 둘레 ±Z px를 ZK배로(오른쪽 위)
            x0, y0 = TIP[0] - Z, TIP[1] - Z
            crop = cam[i][max(0, y0):y0 + 2 * Z, max(0, x0):x0 + 2 * Z]
            big = cv2.resize(crop, (2 * Z * ZK, 2 * Z * ZK), interpolation=cv2.INTER_CUBIC)
            tz = lambda pts: ((np.asarray(pts) - [x0, y0]) * ZK).astype(np.int32)
            cv2.polylines(big, [tz(plan)], False, (255, 220, 0), 2, cv2.LINE_AA)
            for k, p in enumerate(tz(plan)):
                cv2.circle(big, tuple(int(v) for v in p), 7 if k in (0, N_STEPS) else 5, (255, 220, 0), -1, cv2.LINE_AA)
            if len(trail) > 1:
                cv2.polylines(big, [tz(trail)], False, (0, 140, 255), 3, cv2.LINE_AA)
            cv2.drawMarker(big, tuple(int(v) for v in tz([TIP])[0]), (255, 255, 255), cv2.MARKER_CROSS, 22, 2)
            bh, bw = big.shape[:2]
            f[10:10 + bh, w - bw - 10:w - 10] = big
            cv2.rectangle(f, (w - bw - 10, 10), (w - 10, 10 + bh), (255, 255, 255), 2)
            cv2.putText(f, "x%d zoom (camera)" % ZK, (w - bw, 10 + bh - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2, cv2.LINE_AA)
            cv2.putText(f, "%s  %s" % (name, "done" if done else "welding"), (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2, cv2.LINE_AA)
        cv2.rectangle(f, (16, h - 70), (430, h - 14), (0, 0, 0), -1)
        cv2.circle(f, (34, h - 52), 6, (255, 220, 0), -1)
        cv2.putText(f, "interpolated path (12 steps)", (50, h - 45), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
        cv2.line(f, (26, h - 27), (44, h - 27), (0, 140, 255), 3)
        cv2.putText(f, "actual tip trail", (50, h - 21), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
        vw.write(f)
    vw.release()
    for name, L, med, mx in report:
        print("%s: 길이 %.0fpx, 곧은 보간선에서 벗어남 중앙 %.1fpx, 최대 %.1fpx" % (name, L, med, mx))
    print(os.path.join(d, "arc_path.mp4"))


if __name__ == "__main__":
    # 뒤에 "획번호:사진" 을 주면 그 획의 목표를 가르친 사진의 이음새 끝으로(예: 0:.../jogtip-2.jpg)
    ends = {int(x.split(":", 1)[0]): x.split(":", 1)[1] for x in sys.argv[2:]}
    main(sys.argv[1], ends)
