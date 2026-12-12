"""아크광 화면만 보고 실시간으로 보간을 시행해 그린다(브리지 안, 2026-12-13 시연).

tools/scan-upper-view/arc_live_interp.py(녹화 영상으로 해 본 것)를 브리지가 장마다 부르게 옮겼다.
녹화판과 다른 점: 미끄러지기 시작을 영상으로 짐작하지 않고 로봇이 알려 준다(Scanner가 이음선 구간에 들어선 순간).
  li = LiveInterp({0: 3번 사진, 1: 1번 사진}, ratio={0: 1.0, 1: 0.9})
  out = li.update(바로 세운 아크 화면, 아크 켜짐, 미끄러지는 중, 지금 시각)   # 그린 화면
  li.summary() → 획마다 설정점과의 거리
"""
import cv2
import numpy as np

TIP = (372, 219)      # 바로 세운 960x600 화면의 막대기 끝(원본 588, 381)
ROD = [(0, 120), (0, 200), (380, 245), (380, 195)]
NAMES = ["2 -> 3", "2 -> 1", "3", "4", "5", "6"]


def warp(H, pts):
    return cv2.perspectiveTransform(np.asarray(pts, np.float64).reshape(-1, 1, 2), H).reshape(-1, 2)


class LiveInterp:
    def __init__(self, photos=None, ratio=None, n_steps=12, step_s=0.25, names=None, lag_s=0.3, from_photo=None, vec=None):
        self.photos = {int(k): v for k, v in (photos or {}).items()}
        self.ratio = {int(k): float(v) for k, v in (ratio or {}).items()}
        self.n, self.step_s = int(n_steps), float(step_s)
        self.names = names or NAMES
        self.prev, self.st, self.k = None, None, -1
        self.errs = {}
        self.mask = None
        self.lag_s = float(lag_s)   # 명령 → 화면 속 토치가 움직이기까지(카메라 + 서보, 녹화로 잼 약 0.3초)
        self.hist = []              # (시각, 로봇이 보낸 걸음 수)
        self.vec = {int(k): np.asarray(v, float) for k, v in (vec or {}).items()}  # 미리 잰 이음새 벡터(아크 없는 가르친 사진끼리, px)
        self.from_photo = from_photo  # 획의 출발 점(2번)을 가르친 사진: 있으면 방향 = 2번 사진 → 목표 사진(이음새와 평행)

    def _mask(self, h, w):
        m = np.zeros((h, w), np.uint8)
        cv2.circle(m, TIP, 300, 255, -1)
        cv2.circle(m, TIP, 95, 0, -1)          # 아크 번짐은 토치와 함께 화면에 고정
        cv2.fillPoly(m, [np.array(ROD, np.int32)], 0)
        return m

    @staticmethod
    def torch(f):
        x0, y0 = TIP[0] - 80, TIP[1] - 80
        m = f[y0:y0 + 160, x0:x0 + 160].min(axis=2) > 245
        if m.sum() < 30:
            return None
        ys, xs = np.nonzero(m)
        return np.array([x0 + xs.mean(), y0 + ys.mean()])

    def _step_h(self, ga, gb):
        p = cv2.goodFeaturesToTrack(ga, 250, 0.01, 8, mask=self.mask)
        if p is None or len(p) < 12:
            return np.eye(3)
        q, st, _ = cv2.calcOpticalFlowPyrLK(ga, gb, p, None, winSize=(21, 21), maxLevel=3)
        ok = st.ravel() == 1
        if ok.sum() < 12:
            return np.eye(3)
        H, _ = cv2.findHomography(p[ok], q[ok], cv2.RANSAC, 2.0)
        return np.eye(3) if H is None else H

    def _photo_tip(self, photo, frame):
        ref = cv2.imread(photo)
        if ref is None:
            return None
        ref = cv2.resize(cv2.rotate(ref, cv2.ROTATE_180), (frame.shape[1], frame.shape[0]))
        sift = cv2.SIFT_create(1500)
        ka, da = sift.detectAndCompute(cv2.cvtColor(ref, cv2.COLOR_BGR2GRAY), self.mask)
        kb, db = sift.detectAndCompute(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), self.mask)
        if da is None or db is None:
            return None
        m = [x for x, y in cv2.BFMatcher().knnMatch(da, db, k=2) if x.distance < 0.75 * y.distance]
        if len(m) < 15:
            return None
        H, _ = cv2.findHomography(np.float32([ka[x.queryIdx].pt for x in m]), np.float32([kb[x.trainIdx].pt for x in m]), cv2.RANSAC, 3.0)
        return None if H is None else warp(H, [TIP])[0]

    def update(self, f, on, gliding, now, progress=None):
        h, w = f.shape[:2]
        if self.mask is None:
            self.mask = self._mask(h, w)
        g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
        tp = self.torch(f) if on else None
        on = on and tp is not None
        if on and self.st is None:
            self.k += 1
            self.st = {"H": np.eye(3), "raw": [], "trail": [], "plan": None, "t0": None, "i0": 0}
        st = self.st
        if st is not None and self.prev is not None:
            st["H"] = st["H"] @ np.linalg.inv(self._step_h(self.prev, g))
        self.prev = g
        out = f.copy()
        if st is not None and on:
            p = warp(st["H"], [tp])[0]
            st["raw"].append(p)
            st["trail"].append(np.mean(st["raw"][-3:], axis=0))
            if st["plan"] is None and gliding:  # 로봇이 이음선 구간에 들어섰다 → 이 장에서 목표를 정하고 보간 시작
                start = st["trail"][-1].copy()
                goal = None
                if self.k in self.vec:  # 아크 화면에서 사진 맞대기는 틀릴 수 있다(2026-12-13): 미리 잰 벡터로
                    goal = start + self.vec[self.k] * self.ratio.get(self.k, 1.0)
                elif self.k in self.photos:
                    q = self._photo_tip(self.photos[self.k], f)
                    q0 = self._photo_tip(self.from_photo, f) if self.from_photo else None
                    if q is not None and q0 is not None:  # 지금 토치에서, 가르친 2번 → 목표 방향으로 평행하게(2026-12-13: 토치가 2번에서 조금 어긋나면 선이 기울었다)
                        goal = start + (warp(st["H"], [q])[0] - warp(st["H"], [q0])[0]) * self.ratio.get(self.k, 1.0)
                    elif q is not None:
                        g = warp(st["H"], [q])[0]
                        goal = start + (g - start) * self.ratio.get(self.k, 1.0)
                if goal is not None:
                    st["plan"] = np.array([start + (goal - start) * s / self.n for s in range(self.n + 1)])
                    st["t0"], st["i0"] = now, len(st["trail"]) - 1
                    self.hist = []
        if st is not None:
            Hi = np.linalg.inv(st["H"])
            name = self.names[self.k] if self.k < len(self.names) else str(self.k)
            if st["plan"] is not None:
                if progress is not None:  # 로봇이 보낸 걸음 수를 lag_s만큼 늦춰(화면 속 토치와 같은 때로)
                    self.hist.append((now, float(progress)))
                    past = [p for t, p in self.hist if t <= now - self.lag_s]
                    kf = min(self.n, past[-1] if past else 0.0)
                else:
                    kf = min(self.n, max(0.0, now - st["t0"] - self.lag_s) / self.step_s)
                sp = st["plan"][0] + (st["plan"][-1] - st["plan"][0]) * kf / self.n
                pl, spi = warp(Hi, st["plan"]), warp(Hi, [sp])[0]
                tr = np.array(st["trail"][st["i0"]:])
                trw = warp(Hi, tr) if len(tr) > 1 else None
                self._draw(out, pl, trw, spi, 1)
                if on:
                    e = float(np.linalg.norm(st["trail"][-1] - sp))
                    self.errs.setdefault(self.k, []).append(e)
                    cv2.putText(out, "step %4.1f/%d  error %4.1f px" % (kf, self.n, e), (20, 80), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2, cv2.LINE_AA)
                self._zoom(out, f, pl, trw, spi)
            cv2.putText(out, "%s  %s" % (name, ("live interpolation" if st["plan"] is not None else "contact - settling") if on else "done"),
                        (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2, cv2.LINE_AA)
        self._legend(out)
        if not on and st is not None:   # 아크 꺼짐(들어 올림) → 획 끝
            self.st = None
        return out

    @staticmethod
    def _draw(img, pl, tr, sp, s):
        cv2.polylines(img, [pl.astype(np.int32)], False, (255, 220, 0), 2, cv2.LINE_AA)
        for p in pl:
            cv2.circle(img, tuple(int(v) for v in p), 4 * s, (255, 220, 0), -1, cv2.LINE_AA)
        if tr is not None:
            cv2.polylines(img, [tr.astype(np.int32)], False, (0, 140, 255), 3, cv2.LINE_AA)
        cv2.circle(img, tuple(int(v) for v in sp), 9 * s, (0, 255, 255), 2, cv2.LINE_AA)

    @staticmethod
    def _zoom(out, f, pl, tr, sp, Z=60, ZK=3):
        h, w = f.shape[:2]
        x0, y0 = TIP[0] - Z, TIP[1] - Z
        big = cv2.resize(f[y0:y0 + 2 * Z, x0:x0 + 2 * Z], (2 * Z * ZK, 2 * Z * ZK), interpolation=cv2.INTER_CUBIC)
        tz = lambda pts: (np.asarray(pts) - [x0, y0]) * ZK
        LiveInterp._draw(big, tz(pl), None if tr is None else tz(tr), tz([sp])[0], 1)
        bh, bw = big.shape[:2]
        out[10:10 + bh, w - bw - 10:w - 10] = big
        cv2.rectangle(out, (w - bw - 10, 10), (w - 10, 10 + bh), (255, 255, 255), 2)
        cv2.putText(out, "x3 zoom (arc view)", (w - bw, 10 + bh - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2, cv2.LINE_AA)

    @staticmethod
    def _legend(out):
        h = out.shape[0]
        cv2.rectangle(out, (16, h - 94), (470, h - 14), (0, 0, 0), -1)
        cv2.circle(out, (34, h - 76), 6, (255, 220, 0), -1)
        cv2.putText(out, "interpolated path (12 steps, live)", (50, h - 69), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
        cv2.circle(out, (34, h - 52), 8, (0, 255, 255), 2)
        cv2.putText(out, "current setpoint", (50, h - 45), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
        cv2.line(out, (26, h - 27), (44, h - 27), (0, 140, 255), 3)
        cv2.putText(out, "arc (torch) trail", (50, h - 21), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)

    def summary(self):
        out = []
        for k, v in sorted(self.errs.items()):
            v = np.array(v)
            out.append("%s: 보간 %d장, 설정점과 거리 중앙 %.1fpx, 90%% %.1fpx, 최대 %.1fpx, 마지막 %.1fpx"
                       % (self.names[k] if k < len(self.names) else k, len(v), np.median(v), np.percentile(v, 90), v.max(), v[-1]))
        return out
