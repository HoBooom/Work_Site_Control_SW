"""작업 전 둘러보기(ADR 0019): 팔을 여러 방향으로 돌려 주위를 찍는다. MIC 시스템 python3(3.8)와 맥(가상 팔)이 같이 쓴다.

  plan(q0_deg, preset)   둘러보기 자세 목록(모델 관절 각, deg). 순수 계산이라 가상 팔(sim/bridge.py)도 같은 목록을 쓴다
  Calib                  서보 눈금 ↔ 모델 관절 각(joint_calib.json: 0점·방향, 2026-12-03 실물에서 맞춘 값)
  find_laser(bgr)        레이저 점 픽셀(빨간 둘레 + 밝은 심). 팀원 코드 없이 우리가 찾는다
  Scanner                실물 실행: 우리 서보 드라이버(sts.py)로 10°씩 나눠 움직이고, 사이마다 부하·레이저 근접을 본다

둘러보기 줄(모델 각):
  자세(stance)  위팔 −79°, 아래팔 41°: 작업판 위 135~250mm(팀원 관측 자세 근처, 시뮬에서 부딪힘 없음)
  near          손목 92°: 54° 아래를 본다. 밑동 −90° → +90°
  mid           손목 76°: 그 사이. 밑동 +90° → −90°
  far           손목 60°: 20° 아래(멀리). 밑동 −90° → +90°
  up            손목 25°: 수평보다 조금 위(sparse만). 밑동 −90°, 0°, +90° 3곳
  high          높은 자세(위팔 −50°, 아래팔 −15°, 손목 92°): 작업판 위 296mm에서 27° 아래를 본다(chase만). 밑동 +90° → −90°, 20°마다
  home          시작 자세 q0(처음과 끝. 같은 자세라 이어 붙이기 검사가 된다)

preset:
  around  촘촘히(기본): near·mid·far 세 줄을 밑동 10°마다 → 57곳 + 시작·끝 = 59. 이웃 시점이 80% 넘게 겹친다.
          2026-12-08 실물: 30°마다 19곳은 겹침이 적어, 같은 자세를 두 번 찍어도 다시점 모델이 낸 카메라 방향이 11~127° 달랐다
  sparse  예전 19곳(near·far 30°마다 + up 3곳)
  quick   가까운 줄 3곳(시험)
  chase   around + high 줄 10곳 = 69. 뒤 위에서 내려다보는 화면(ADR 0024)을 받쳐 줄 높은 시점을 더한다(far보다 71mm 높다).
          팔이 낼 수 있는 가장 높은 카메라 자리다(27° 아래를 볼 때). 시뮬에서 지나는 길 모두 부딪힘 없음
팔이 지나는 길은 sparse와 같다(같은 세 손목 각 사이, 같은 밑동 범위). 서는 곳만 늘었다.
레이저는 끄고 둘러본다(브리지 laser.py). 스위치가 없으면 켜진 채 찍고 view의 laser가 always_on이다.
"""
from __future__ import annotations

import json
import math
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
JOINTS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll")
STANCE = (-79.0, 41.0)  # 위팔, 아래팔
STANCE_HIGH = (-50.0, -15.0)  # 높은 줄: 팔을 더 세운다
WRIST = {"near": 92.0, "mid": 76.0, "far": 60.0, "up": 25.0, "high": 92.0}
PANS = (-90.0, -60.0, -30.0, 0.0, 30.0, 60.0, 90.0)
PANS_HIGH = tuple(float(v) for v in range(90, -91, -20))
PANS_DENSE = tuple(float(v) for v in range(-90, 91, 10))
CHUNK_DEG = 10.0  # 한 번에 움직이는 최대 각(관절마다)
LOAD_LIMIT = 60.0  # 부하(%)가 이보다 크면 그 자리에 세우고 그만둔다
NEAR_R_PX = 290.0  # 레이저 점이 영상 가운데서 이만큼 멀면 앞의 면이 가깝다(아래 시작 자세 기준과 큰 쪽을 쓴다)
NEAR_MARGIN_PX = 30.0  # 시작 자세(쉬는 자세, 작업물 바로 위)의 레이저 점보다 이만큼 더 바깥이면 그보다 가깝다
NEAR_HITS = 2  # 연달아 이만큼 넘어야 멈춘다(놋쇠 반사가 한 장 잘못 잡히는 것을 거른다)
# 2026-12-08 첫 실물 둘러보기: 시작 자세에서 이미 299px(작업물 위 쉬는 자리), 가까운 고리 60°로 가다 320px 한 번에 멈췄다.
# 실물 레이저 점은 거리가 무한대여도 영상 가운데로 가지 않는다(보정 전). 그래서 고정 문턱 대신 '쉬는 자세보다 더 가까운가'로 본다


def plan(q0, preset="around", outer_pan=None):
    """[(ring, q_deg(5), 찍나)] . q0 = 시작 자세(모델 각). 처음·끝은 q0에서 찍는다.
    outer_pan: (작은 각, 큰 각). 바깥 줄(far)과 높은 줄(high)은 밑동이 이 범위 안인 곳만 돈다(한쪽에 가까운 물체가 있을 때)"""
    q0 = [float(v) for v in q0]
    lo, hi = (float(outer_pan[0]), float(outer_pan[1])) if outer_pan else (-360.0, 360.0)
    outer = lambda pans: [p for p in pans if lo - 0.5 <= p <= hi + 0.5]  # noqa: E731
    roll = q0[4]
    lift, elbow = STANCE

    def at(pan, wrist):
        return [pan, lift, elbow, wrist, roll]

    steps = [("home", list(q0), True), ("transit", at(q0[0], WRIST["near"]), False)]
    if preset == "quick":
        for p in (-30.0, 0.0, 30.0):
            steps.append(("near", at(p, WRIST["near"]), True))
        steps.append(("transit", at(q0[0], WRIST["near"]), False))
    elif preset in ("around", "chase"):
        steps.append(("transit", at(PANS_DENSE[0], WRIST["near"]), False))
        steps += [("near", at(p, WRIST["near"]), True) for p in PANS_DENSE]
        steps += [("mid", at(p, WRIST["mid"]), True) for p in reversed(PANS_DENSE)]
        steps += [("far", at(p, WRIST["far"]), True) for p in outer(PANS_DENSE)]
        if preset == "chase" and outer(PANS_HIGH):   # far 줄이 끝난 자리에서 팔을 세워 높은 줄을 되짚어 온다
            steps += [("high", [p, STANCE_HIGH[0], STANCE_HIGH[1], WRIST["high"], roll], True) for p in outer(PANS_HIGH)]
            steps.append(("transit", at(outer(PANS_HIGH)[-1], WRIST["far"]), False))
        steps.append(("transit", at(q0[0], WRIST["near"]), False))
    else:  # sparse
        steps.append(("transit", at(PANS[0], WRIST["near"]), False))
        steps += [("near", at(p, WRIST["near"]), True) for p in PANS]
        steps += [("far", at(p, WRIST["far"]), True) for p in reversed(PANS)]
        steps += [("up", at(p, WRIST["up"]), True) for p in (-90.0, 0.0, 90.0)]
        steps.append(("transit", at(q0[0], WRIST["near"]), False))
    steps.append(("home", list(q0), True))
    return steps


def chunks(a, b, max_deg=CHUNK_DEG):
    """a → b를 관절마다 max_deg 이하로 나눈 중간 자세들(b 포함)"""
    n = max(1, int(math.ceil(max(abs(y - x) for x, y in zip(a, b)) / max_deg)))
    return [[x + (y - x) * k / n for x, y in zip(a, b)] for k in range(1, n + 1)]


class Calib:
    def __init__(self, path=os.path.join(HERE, "joint_calib.json")):
        d = json.load(open(path))
        self.ids = d["ids"]
        self.zero = d["zero_ticks"]
        self.sign = d["sign"]
        self.tpr = d.get("ticks_per_rev", 4096)
        self.range = d["range_deg"]

    def to_deg(self, ticks):
        return [s * (t - z) * 360.0 / self.tpr for t, z, s in zip(ticks, self.zero, self.sign)]

    def allow(self, q):
        """시작 자세가 모델 범위 밖이어도(쉬는 자세는 받침에 기대 범위를 조금 넘는다) 그 자리로는 돌아갈 수 있게 범위를 넓힌다"""
        self.range = [[min(lo, v), max(hi, v)] for v, (lo, hi) in zip(q, self.range)]

    def clamp(self, q):
        return [min(hi, max(lo, v)) for v, (lo, hi) in zip(q, self.range)]

    def to_ticks(self, q):
        return [int(round(z + s * v * self.tpr / 360.0)) for v, z, s in zip(self.clamp(q), self.zero, self.sign)]


def joints_dict(q):
    return {n: round(float(v), 2) for n, v in zip(JOINTS, q)}


def load_laser_line(path=os.path.join(HERE, "laser_line.json")):
    """레이저 점이 지나는 선 (p0, 방향, 법선, 허용 px) 또는 None"""
    try:
        with open(path) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    import numpy as np
    p0, p1 = np.array(d["p0"], float), np.array(d["p1"], float)
    u = (p1 - p0) / np.linalg.norm(p1 - p0)
    return p0, np.array([-u[1], u[0]]), float(d.get("tol_px", 40.0))


def find_laser(bgr, min_halo=4, line=None):
    """레이저 점 (x, y) 픽셀 또는 None(numpy만, reality/perceive.find_laser와 같은 규칙).
    레이저는 가운데가 하얗게 포화되고 둘레가 빨갛다. 빨간 칠·붉은 반사는 하얀 심이 없어 빠진다"""
    import numpy as np

    x = bgr[::2, ::2].astype(np.int16)  # 반으로 줄여 빠르게
    b, g, r = x[..., 0], x[..., 1], x[..., 2]
    core = (r > 235) & (g > 185) & (b > 185)
    red = (r - np.maximum(g, b)) > 60
    ys, xs = np.nonzero(core)
    if len(ys) == 0 or len(ys) > 20000:
        return None
    h, w = core.shape
    left = np.ones(len(ys), bool)
    best, best_halo = None, min_halo - 1
    for _ in range(30):  # 하얀 덩어리마다(가까운 것끼리 묶는다)
        idx = np.nonzero(left)[0]
        if not len(idx):
            break
        k = idx[0]
        near = left & ((ys - ys[k]) ** 2 + (xs - xs[k]) ** 2 <= 36)
        left &= ~near
        if near.sum() > 1000:  # 넓게 하얀 곳(종이 반사)은 레이저가 아니다
            continue
        cy, cx = ys[near].mean(), xs[near].mean()
        if line is not None:  # 레이저 선에서 먼 하얀 점(놋쇠 반사)은 버린다
            p0, nrm, tol = line
            if abs((cx * 2 + 0.5 - p0[0]) * nrm[0] + (cy * 2 + 0.5 - p0[1]) * nrm[1]) > tol:
                continue
        halo = int(red[max(0, int(cy) - 7):min(h, int(cy) + 8), max(0, int(cx) - 7):min(w, int(cx) + 8)].sum())
        if halo > best_halo:
            best, best_halo = (float(cx * 2 + 0.5), float(cy * 2 + 0.5)), halo
    return best


def encode_jpeg(bgr, quality=88):
    try:
        import cv2

        ok, jpg = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, quality])
        return jpg.tobytes()
    except ImportError:  # 맥 검사(가상 환경에 opencv가 없다)
        import io

        from PIL import Image

        b = io.BytesIO()
        Image.fromarray(bgr[..., ::-1]).save(b, "JPEG", quality=quality)
        return b.getvalue()


class Abort(Exception):
    pass


class Scanner:
    """실물 둘러보기. grab() → BGR 영상, publish(view dict), status(phase, progress, step), stop_requested() → 까닭 또는 None"""

    def __init__(self, bus, calib, grab, publish, status, stop_requested, log=print, speed=300, beat=lambda: None,
                 trip_dir=os.path.join(HERE, "..", "..", "data", "robot", "scan-trips"), laser_state=lambda: "always_on"):
        self.laser_state = laser_state  # 브리지 레이저 스위치 상태(on/off/always_on). 꺼져 있으면 레이저 근접 감시는 쉬고 부하만 본다
        self.bus, self.cal, self.grab, self.publish, self.status = bus, calib, grab, publish, status
        self.stop_requested, self.log, self.speed, self.beat = stop_requested, log, speed, beat
        self.trip_dir, self.scan_id = trip_dir, None
        self.near_limit, self.near_hits = NEAR_R_PX, 0
        self.laser_line = load_laser_line()

    def home_near_limit(self):
        """시작 자세의 레이저 점으로 근접 문턱을 정한다: max(NEAR_R_PX, 시작 자세 + NEAR_MARGIN_PX)"""
        frame = None
        for _ in range(3):
            frame = self.grab()
            if frame is None:
                break
        spot = find_laser(frame, line=self.laser_line) if frame is not None else None
        if spot is None:
            return NEAR_R_PX, None
        h, w = frame.shape[:2]
        r0 = math.hypot(spot[0] - w / 2.0, spot[1] - h / 2.0)
        return max(NEAR_R_PX, r0 + NEAR_MARGIN_PX), r0

    def q_now(self):
        return self.cal.to_deg(self.bus.positions())

    def _wait(self, target_ticks, timeout=5.0):
        t0 = time.time()
        time.sleep(0.08)
        while time.time() - t0 < timeout:
            why = self.stop_requested()
            if why:
                self.bus.hold()
                raise Abort(why)
            self.beat()
            pos = self.bus.positions()
            if max(abs(p - t) for p, t in zip(pos, target_ticks)) < 20 or not self.bus.moving():
                return pos
            time.sleep(0.05)
        return self.bus.positions()

    def _guard(self, look):
        loads = self.bus.loads()
        if max(abs(v) for v in loads) > LOAD_LIMIT:
            self.bus.hold()
            raise Abort("부하가 커서 멈췄다(무언가에 닿았을 수 있다): %s" % [round(v) for v in loads])
        if look and self.laser_state() != "off":
            frame = self.grab()
            if frame is None:  # 새 영상이 없으면 앞을 못 본다: 보지 않고 움직이지 않는다
                self.bus.hold()
                raise Abort("카메라 영상이 멈췄다(레이저 근접 감시를 할 수 없다)")
            spot = find_laser(frame, line=self.laser_line) if frame is not None else None
            r = None
            if spot is not None:
                h, w = frame.shape[:2]
                r = math.hypot(spot[0] - w / 2.0, spot[1] - h / 2.0)
            if r is not None and r > self.near_limit:
                self.near_hits += 1
                self.save_trip(frame, r)
                if self.near_hits >= NEAR_HITS:
                    self.bus.hold()
                    raise Abort("레이저로 본 앞의 면이 너무 가깝다(점이 가운데서 %.0fpx, 문턱 %.0fpx, %d번 연달아)"
                                % (r, self.near_limit, self.near_hits))
            else:
                self.near_hits = 0

    def save_trip(self, frame, r):
        """멈춤 문턱을 넘은 영상을 남긴다(나중에 실패 화면 모음에서 본다): data/robot/scan-trips/"""
        if not self.trip_dir or frame is None:
            return
        try:
            os.makedirs(self.trip_dir, exist_ok=True)
            with open(os.path.join(self.trip_dir, "%s-%d-r%.0f.jpg" % (self.scan_id or "scan", int(time.time() * 1000) % 10 ** 8, r)), "wb") as f:
                f.write(encode_jpeg(frame))
        except OSError:
            pass

    def move(self, q_from, q_to, look=True):
        """q_from → q_to를 10°씩. 사이마다 부하·레이저 근접을 본다. 지나간 자세들을 돌려준다"""
        done = []
        for q in chunks(q_from, q_to):
            ticks = self.cal.to_ticks(q)
            self.bus.goal(ticks)
            self._wait(ticks)
            self._guard(look)
            done.append(q)
        return done

    def shoot(self, scan_id, seq, total, ring, last):
        time.sleep(0.35)  # 흔들림이 멎게
        frame = None
        for _ in range(4):  # 카메라 버퍼에 남은 옛 영상을 버린다
            frame = self.grab()
            if frame is None:
                break
        if frame is None:
            raise Abort("카메라 영상이 없다(멈췄거나 연결이 끊겼다)")
        jpg = encode_jpeg(frame)
        ticks = self.bus.positions()
        q = self.cal.to_deg(ticks)
        spot = None if self.laser_state() == "off" else find_laser(frame, line=self.laser_line)
        import base64

        self.publish({
            "scan_id": scan_id, "seq": seq, "total": total, "last": last, "ring": ring,
            "joints_deg": joints_dict(q), "ticks": [int(t) for t in ticks],
            "laser_px": None if spot is None else [round(spot[0], 1), round(spot[1], 1)],
            "laser": self.laser_state(),
            "frame_size": [int(frame.shape[1]), int(frame.shape[0])],
            "jpeg": base64.b64encode(jpg).decode("ascii"),
        }, frame)

    def run(self, scan_id, preset="around", outer_pan=None):
        """둘러보기 한 번. (끝까지 했나, 까닭). 끝나면(그만둬도) 시작 자세로 돌아온다"""
        torque0 = self.bus.torque_state()
        self.bus.set_speed(self.speed, accel=20)
        self.bus.torque_on()
        q0 = self.q_now()
        self.cal.allow(q0)
        steps = plan(q0, preset, outer_pan)
        total = sum(1 for s in steps if s[2])
        self.scan_id, self.near_hits = scan_id, 0
        self.near_limit, r0 = self.home_near_limit()
        self.log("둘러보기 %s(%s): 시작 자세 %s, 시점 %d, 레이저 %s, 레이저 근접 문턱 %.0fpx(시작 자세 %s)"
                 % (scan_id, preset, [round(v, 1) for v in q0], total, self.laser_state(), self.near_limit,
                    "없음" if r0 is None else "%.0fpx" % r0))
        path = [q0]  # 지나간 자세(그만두면 거꾸로 되짚어 돌아온다)
        seq, why = 0, None
        try:
            for k, (ring, q, view) in enumerate(steps):
                if k > 0:
                    path += self.move(path[-1], q, look=ring != "home")
                if view:
                    self.status("scanning", seq / float(total), "%s %d/%d" % (ring, seq + 1, total))
                    self.shoot(scan_id, seq, total, ring, last=(k == len(steps) - 1))
                    seq += 1
            return True, None
        except Abort as e:
            why = str(e)
            self.log("둘러보기를 그만둔다:", why)
        # 되짚어 돌아오기: 지나온 길을 거꾸로(부하만 본다)
        try:
            back = list(reversed(path[:-1]))
            cur = self.q_now()
            for q in back[::3] + [q0]:
                self.move(cur, q, look=False)
                cur = q
        except Abort as e:
            self.bus.hold()
            why = "%s / 돌아오다 멈췄다: %s" % (why, e)
        # 토크는 켠 채 둔다(torque0이 꺼져 있었어도): 끄면 중력으로 내려앉는다. 사람이 받친 뒤 끈다
        return False, why


class FakeBus:
    """팔 없이 시험(브리지 --video, 맥 검사): 목표로 바로 간다. 부하 0"""

    def __init__(self, ticks=(2161, 1667, 2376, 1919, 88), ids=(1, 2, 3, 4, 5)):
        self.ids, self.t, self.torque = tuple(ids), [int(v) for v in ticks], [False] * len(ids)
        self.goals = []

    def open(self):
        return self

    def close(self):
        pass

    def positions(self):
        return list(self.t)

    def loads(self):
        return [0.0] * len(self.ids)

    def moving(self):
        return False

    def torque_state(self):
        return list(self.torque)

    def torque_on(self):
        self.torque = [True] * len(self.ids)

    def set_speed(self, speed=300, accel=20):
        pass

    def goal(self, ticks):
        self.goals.append([int(v) for v in ticks])
        self.t = [int(v) for v in ticks]

    def hold(self):
        pass
