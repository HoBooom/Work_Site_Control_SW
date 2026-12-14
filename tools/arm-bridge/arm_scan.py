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
  top           프레임 상단(frame_top만): 위팔 −75°·아래팔 −7°·손목 98°. 카메라 작업대 위 290mm에서 16° 아래를 본다.
                화면 위 끝이 밑동에서 300mm 앞 높이 320mm·500mm 앞 353mm(프레임 윗면 302mm 바로 위까지), 아래 끝은 350mm 앞 86mm(far 줄과 겹친다).
                막대 끝은 밑동에서 246mm·높이 257mm: 첫 녹화(2026-12-12)에서 far 줄 막대 끝이 325mm·175mm를 ±90° 지나도 닿지 않아
                프레임 기둥은 330mm 너머이고, 윗 가로대(282~302mm) 아래 25mm에 머문다. 카메라가 290mm 위로 서면서 프레임 위를 보려면
                막대 끝이 카메라보다 117mm 앞이라 이보다 낮게·가깝게 둘 수 없다(sim에서 자세를 다 훑어 고름)
  home          시작 자세 q0(처음과 끝. 같은 자세라 이어 붙이기 검사가 된다)

preset:
  around  촘촘히(기본): near·mid·far 세 줄을 밑동 10°마다 → 57곳 + 시작·끝 = 59. 이웃 시점이 80% 넘게 겹친다.
          2026-12-08 실물: 30°마다 19곳은 겹침이 적어, 같은 자세를 두 번 찍어도 다시점 모델이 낸 카메라 방향이 11~127° 달랐다
  sparse  예전 19곳(near·far 30°마다 + up 3곳)
  quick   가까운 줄 3곳(시험)
  chase   around + high 줄 10곳 = 69. 뒤 위에서 내려다보는 화면(ADR 0024)을 받쳐 줄 높은 시점을 더한다(far보다 71mm 높다).
          팔이 낼 수 있는 가장 높은 카메라 자리다(27° 아래를 볼 때). 시뮬에서 지나는 길 모두 부딪힘 없음
  frame_top  around + 프레임 상단 줄(top) 밑동 10°마다 19곳 = 78곳(2026-12-12, ADR 0035). upper의 위를 보는 줄은 카메라(390~430mm)가
          프레임 윗면(302mm)보다 높아 천장만 보였고 far 줄(350mm 앞 231mm까지)과 그 줄(357mm부터) 사이가 비어 프레임 윗부분을 건너뛰었다.
          top 줄은 far 줄과 겹치며 프레임 윗면 바로 위까지만 본다. far는 −90→+90, top은 +90→−90(줄마다 방향이 반대라 시각 차이가 풀린다)
  refind  대상이 사라졌을 때 스스로 다시 둘러보기(ADR 0031): near·mid 두 줄을 밑동 20°마다 → 20곳 + 시작·끝 = 22.
          지나는 길은 around의 앞 두 줄 그대로다(서는 곳만 줄었다). 실물 59장에서 그 20장만 남겨 다시 계산하면
          대상 자리 0.5mm·이음선 0.6mm 차이로 같다. mid 줄을 빼면 레이저 줄기를 못 맞추고(near만: 대상 자리 10mm 차이), far 줄은 없어도 된다
팔이 지나는 길은 sparse와 같다(같은 세 손목 각 사이, 같은 밑동 범위). 서는 곳만 늘었다.
motion(ADR 0032):
  stop    시점마다 서서 찍는다(기본). 실물 59곳 139초: 한 곳 약 2초 가운데 10° 이동은 0.4~0.5초뿐이고 나머지는 서서 찍는 시간이다
  sweep   한 줄을 서지 않고 지나며 찍는다. 줄의 처음·끝만 서고, 사이 시점은 밑동이 그 각을 지날 때의 영상에
          그 순간 관절 각(영상 앞뒤로 읽어 사이를 채운 값)과 빠르기(joint_rate_deg_s)를 싣는다.
          영상이 찍힌 때와 관절을 읽은 때의 차이는 지도 쪽이 푼다(reality/recon.time_offset). 줄마다 도는 방향이 반대라야 풀린다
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
STANCE_TOP = (-75.0, -7.0)  # 프레임 상단 줄(frame_top): 위팔을 세우고 아래팔을 거의 수평으로(막대 끝이 밑동 가까이·윗 가로대 아래에 머문다)
WRIST = {"near": 92.0, "mid": 76.0, "far": 60.0, "up": 25.0, "high": 92.0, "up2": 0.0, "up3": -25.0, "top": 98.0}
# upper(2026-12-11): 작업판 위에 알루미늄 프레임을 세웠다. 용접할 선이 팔보다 위(프레임 윗부분)에 있어서
# 같은 자세(STANCE)에서 손목만 들어 위를 올려다보는 줄 셋을 더한다. 카메라 기울기 = 위팔+아래팔+손목(모델 각)의 반대:
#   up  손목 25°: 13° 위, 카메라 높이 약 305mm   up2 손목 0°: 38° 위, 약 350mm   up3 손목 −25°: 63° 위, 약 380mm
# (reality/kinematics.Arm으로 계산. 실물 프레임 치수는 모른다: outer_pan_deg로 밑동 범위를 줄여 프레임 기둥을 피한다)
UP_RINGS = ("up", "up2", "up3")
PANS_UP = tuple(float(v) for v in range(-90, 91, 15))
# 2026-12-11 실물 시험 두 번: 위 STANCE(어깨 −79°)에서는 윗 프레임이 화면에 안 들어왔다(천장·기둥 하나만). 사용자 제안대로 어깨(2번)를 들어
# chase의 높은 자세(STANCE_HIGH, 실물에서 돈 자세)에 서서 손목으로 위를 본다: 15° 위 약 392mm · 40° 위 437mm · 65° 위 464mm
UP_WRIST = {"up": 50.0, "up2": 25.0, "up3": 0.0}
# frame(2026-12-11 실물 영상): 65° 위는 천장만 보이고 카메라 머리가 윗 프레임 뒤 가로대 몇 cm 아래까지 갔다. 이음부(위 코너 브래킷)는
# 40° 위에서 잘 보였다 → 15·30·40° 위(손목 50·35·25°)만, 밑동 −90~+90° 15°마다 = 39곳
FRAME_WRIST = {"up": 50.0, "up2": 35.0, "up3": 25.0}
PANS = (-90.0, -60.0, -30.0, 0.0, 30.0, 60.0, 90.0)
PANS_HIGH = tuple(float(v) for v in range(90, -91, -20))
PANS_DENSE = tuple(float(v) for v in range(-90, 91, 10))
CHUNK_DEG = 10.0  # 한 번에 움직이는 최대 각(관절마다)
LOAD_LIMIT = 60.0  # 부하(%)가 이보다 크면 그 자리에 세우고 그만둔다
NEAR_R_PX = 290.0  # 레이저 점이 영상 가운데서 이만큼 멀면 앞의 면이 가깝다(아래 시작 자세 기준과 큰 쪽을 쓴다)
NEAR_MARGIN_PX = 30.0  # 시작 자세(쉬는 자세, 작업물 바로 위)의 레이저 점보다 이만큼 더 바깥이면 그보다 가깝다
NEAR_HITS = 2  # 연달아 이만큼 넘어야 멈춘다(놋쇠 반사가 한 장 잘못 잡히는 것을 거른다)
FINE_TOL_TICKS = 3     # 이음선 따라가기: 눈금 3(0.26°) 안에 들게
FINE_PUSH_TICKS = 25   # 덜 간 만큼 목표를 더 미는 한도(2.2°)
TRACE_SPEED = 120      # 따라가기 서보 속도(눈금/초 단위, 둘러보기 300)
TRACE_MAX_APPROACH_DEG = 25.0  # 이음선 첫 점까지 바로 가도 되는 관절 차이(2026-12-11: 쉬는 자세에서 위 모서리 첫 점으로 바로 간 일이 있었다)
SWEEP_DEG_S = 15.0     # 지나며 찍을 때 밑동 빠르기(deg/s). 26°/s(둘러보기 속도)면 영상이 초당 290px쯤 흘러 번진다
SWEEP_ACC_DEG_S2 = 45.0  # 가상 팔·시간 어림에 쓰는 가속(실물은 서보가 정한다)
SWEEP_EARLY_DEG = 0.3  # 찍을 각보다 이만큼 앞에서부터 '지났다'고 본다(가장 가까운 영상을 고르게)
SWEEP_AHEAD_DEG = 12.0  # 지나는 동안 목표는 지금 밑동 각에서 이만큼 앞까지만 둔다: 영상·감시가 끊기면 팔이 그 안에서 스스로 선다(서서 찍을 때의 10° 한 걸음과 같은 크기)
SWEEP_LATE_DEG = 1.0   # 기다려 받은 영상 없이 찍을 각을 이만큼 지나면 와 있던 영상이라도 쓴다(놓치는 것보다 낫다. 그 수를 기록에 남긴다)
FRESH_S = 0.004        # 영상을 이보다 오래 기다려 받았으면 '방금 온 영상'이다(이미 와 있던 영상은 언제 찍혔는지 모른다)
STOP_S = 1.55          # 서서 찍는 한 곳의 고정 시간(흔들림 기다림 0.35 + 카메라 버퍼 비우기 + 서보 읽기·전송). 실물 2026-12-10 59곳에서 역산
MOVE_DEG_S = 26.4      # 둘러보기 서보 속도 300눈금/초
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
    elif preset == "refind":
        steps.append(("transit", at(PANS_HIGH[-1], WRIST["near"]), False))
        steps += [("near", at(p, WRIST["near"]), True) for p in reversed(PANS_HIGH)]
        steps += [("mid", at(p, WRIST["mid"]), True) for p in PANS_HIGH]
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
    elif preset == "frame_top":
        steps.append(("transit", at(PANS_DENSE[0], WRIST["near"]), False))
        steps += [("near", at(p, WRIST["near"]), True) for p in PANS_DENSE]
        steps += [("mid", at(p, WRIST["mid"]), True) for p in reversed(PANS_DENSE)]
        pans = outer(PANS_DENSE)
        steps += [("far", at(p, WRIST["far"]), True) for p in pans]
        top = list(reversed(pans))
        steps += [("top", [p, STANCE_TOP[0], STANCE_TOP[1], WRIST["top"], roll], True) for p in top]
        steps.append(("transit", at(top[-1], WRIST["far"]), False))  # 서기 자세로 내려와(그 밑동 각에서) 돌아온다
        steps.append(("transit", at(q0[0], WRIST["near"]), False))
    elif preset in ("upper", "upper_quick", "frame"):
        # upper: around(아래 세 줄, 작업판·배율 기준) 다음에 위를 보는 세 줄(밑동 15°마다, 줄마다 방향을 바꾼다)
        # upper_quick: 위를 보는 세 줄만 밑동 −30°·0°·+30°(실물 프레임 근처에서 먼저 시험)
        if preset == "upper":
            steps.append(("transit", at(PANS_DENSE[0], WRIST["near"]), False))
            steps += [("near", at(p, WRIST["near"]), True) for p in PANS_DENSE]
            steps += [("mid", at(p, WRIST["mid"]), True) for p in reversed(PANS_DENSE)]
            steps += [("far", at(p, WRIST["far"]), True) for p in outer(PANS_DENSE)]
            pans = outer(PANS_UP)
        elif preset == "frame":
            pans = outer(PANS_UP)
        else:
            pans = outer((-30.0, 0.0, 30.0))
        wr = FRAME_WRIST if preset == "frame" else UP_WRIST
        for k, ring in enumerate(UP_RINGS):
            seq = list(reversed(pans)) if (k % 2 == 0) == (preset == "upper") else list(pans)
            steps += [(ring, [p, STANCE_HIGH[0], STANCE_HIGH[1], wr[ring], roll], True) for p in seq]
        last_pan = steps[-1][1][0]
        steps.append(("transit", [last_pan, STANCE_HIGH[0], STANCE_HIGH[1], WRIST["high"], roll], False))  # 선 채로 손목을 내려 아래를 본 뒤
        steps.append(("transit", at(q0[0], WRIST["far"]), False))   # 서기 자세로 내려와 돌아온다
        steps.append(("transit", at(q0[0], WRIST["near"]), False))
    else:  # sparse
        steps.append(("transit", at(PANS[0], WRIST["near"]), False))
        steps += [("near", at(p, WRIST["near"]), True) for p in PANS]
        steps += [("far", at(p, WRIST["far"]), True) for p in reversed(PANS)]
        steps += [("up", at(p, WRIST["up"]), True) for p in (-90.0, 0.0, 90.0)]
        steps.append(("transit", at(q0[0], WRIST["near"]), False))
    steps.append(("home", list(q0), True))
    return steps


def runs(steps):
    """계획에서 '서지 않고 지날 수 있는 줄'을 찾는다(ADR 0032): 찍는 시점이 이어지고, 같은 고리이고, 밑동만 한 방향으로 달라진다(셋 넘게).
    돌려주는 값: {줄 첫 시점의 계획 번호: 줄 끝 시점의 계획 번호}"""
    out, k, n = {}, 0, len(steps)
    while k < n:
        j = k
        if steps[k][2] and steps[k][0] != "home":
            d = 0.0
            while j + 1 < n and steps[j + 1][2] and steps[j + 1][0] == steps[k][0]:
                a, b = steps[j][1], steps[j + 1][1]
                dp = b[0] - a[0]
                if abs(dp) < 1.0 or max(abs(x - y) for x, y in zip(a[1:], b[1:])) > 0.01 or (d and dp * d < 0):
                    break
                d, j = dp, j + 1
        if j - k >= 2:
            out[k] = j
        k = j + 1
    return out


def sweep_profile(span_deg, v=SWEEP_DEG_S, acc=SWEEP_ACC_DEG_S2):
    """사다리꼴 빠르기로 span_deg를 도는 움직임. (걸리는 시간, at(t) → (지나온 각, 빠르기))"""
    span, v, acc = abs(float(span_deg)), float(v), float(acc)
    ta = v / acc
    if acc * ta * ta >= span:  # 다 빨라지기 전에 늦춰야 한다
        ta = math.sqrt(span / acc)
        v = acc * ta
    tc = (span - acc * ta * ta) / v if v > 0 else 0.0
    total = 2 * ta + tc

    def at(t):
        if t <= 0:
            return 0.0, 0.0
        if t < ta:
            return 0.5 * acc * t * t, acc * t
        if t < ta + tc:
            return 0.5 * acc * ta * ta + v * (t - ta), v
        if t < total:
            r = total - t
            return span - 0.5 * acc * r * r, acc * r
        return span, 0.0

    return total, at


def crossing_time(at, total, s, tol=1e-4):
    """지나온 각이 s가 되는 때(이분법)"""
    lo, hi = 0.0, total
    while hi - lo > tol:
        mid = 0.5 * (lo + hi)
        if at(mid)[0] < s:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def estimate_s(steps, motion="stop", deg_s=SWEEP_DEG_S, stop_s=STOP_S, move_deg_s=MOVE_DEG_S):
    """둘러보기에 걸릴 시간 어림(초). 서서 찍는 곳마다 stop_s, 옮겨 가는 길은 가장 많이 도는 관절 ÷ move_deg_s(10°마다 0.13초 더: 멈췄다 가는 몫),
    지나며 찍는 줄은 사다리꼴 빠르기. 실물 59곳(139초)에서 맞춘 값이라 어림이다"""
    rn = runs(steps) if motion == "sweep" else {}
    t, k = 0.0, 0
    while k < len(steps):
        if k > 0:
            d = max(abs(a - b) for a, b in zip(steps[k - 1][1], steps[k][1]))
            t += d / move_deg_s + 0.13 * math.ceil(d / CHUNK_DEG) if d > 0.01 else 0.0
        if k in rn:
            j = rn[k]
            t += 2 * stop_s + sweep_profile(steps[j][1][0] - steps[k][1][0], deg_s)[0]
            k = j + 1
            continue
        if steps[k][2]:
            t += stop_s
        k += 1
    return t


def look_route(q_now, q_goal):
    """대상 바라보기 자세로 가는 길(ADR 0029). 둘러보기와 같은 길: 둘러보기 자세로 서서(지금 밑동) → 밑동을 돌리고 → 그 자세.
    q_goal은 둘러보기가 다닌 범위 안(reality/look_pose.BOUNDS)이라, 지나는 자세가 모두 둘러보기에서 지나 본 곳이다"""
    q_now, q_goal = [float(v) for v in q_now], [float(v) for v in q_goal]
    if max(abs(a - b) for a, b in zip(q_now, q_goal)) <= 1.0:
        return []  # 이미 그 자세
    if (abs(q_now[1] - q_goal[1]) <= 2.0 and abs(q_now[2] - q_goal[2]) <= 2.0 and abs(q_now[0] - q_goal[0]) <= 20.0
            and abs(q_now[3] - q_goal[3]) <= 20.0):
        return [q_goal]  # 같은 서기 자세에서 밑동·손목만 조금: 둘러보기 줄처럼 바로 간다(모서리를 여러 각도로 볼 때)
    lift, elbow = STANCE
    stand = [q_now[0], lift, elbow, WRIST["near"], q_now[4]]
    turn = [q_goal[0], lift, elbow, WRIST["near"], q_now[4]]
    out = []
    for q in (stand, turn, q_goal):
        if not out or max(abs(a - b) for a, b in zip(out[-1], q)) > 0.5:
            out.append(q)
    if max(abs(a - b) for a, b in zip(q_now, out[0])) <= 0.5:
        out = out[1:] or [q_goal]
    return out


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

    def allow(self, q, now=True):
        """시작 자세가 모델 범위 밖이어도(쉬는 자세는 받침에 기대 범위를 조금 넘는다) 그 자리로는 돌아갈 수 있게 범위를 넓힌다.
        그 자세를 '지금 각'으로 기억한다: to_ticks가 목표를 360° 차이 나는 같은 각 가운데 지금에 가까운 쪽으로 옮긴다"""
        self.range = [[min(lo, v), max(hi, v)] for v, (lo, hi) in zip(q, self.range)]
        if now:  # 쉬는 자세처럼 '갈 수 있게만' 넓히는 것은 지금 각이 아니다
            self.ref = [float(v) for v in q]

    def clamp(self, q):
        return [min(hi, max(lo, v)) for v, (lo, hi) in zip(q, self.range)]

    def to_ticks(self, q):
        """관절 각 → 서보 눈금. 손목 돌림은 0점(83눈금)이 눈금 0/4095 경계 바로 옆이라, 3° 남짓 돌아가 있으면 351°로 읽힌다.
        그대로 −5°를 시키면 서보가 경계를 못 넘어 반대로 거의 한 바퀴 돈다(2026-12-11 실물: 카메라 줄이 꼬였다).
        그래서 ① 목표를 지금 각(allow)에 가까운 같은 각(±360°)으로 옮기고 ② 눈금을 0~tpr−1 안에 묶는다(경계 너머 목표는 경계에 선다)"""
        q = list(q)
        ref = getattr(self, "ref", None)
        if ref is not None:
            q = [v + 360.0 * round((r - v) / 360.0) for v, r in zip(q, ref)]
            if HOLD_ROLL:  # 손목 돌림은 지금 자리를 그대로 쥔다: 우리 일(둘러보기·바라보기·따라가기)은 돌림을 바꾸지 않는다(−5.5° 그대로)
                q[4] = ref[4]
        t = [int(round(z + s * v * self.tpr / 360.0)) for v, z, s in zip(self.clamp(q), self.zero, self.sign)]
        if ref is not None:
            t0 = [int(round(z + s * v * self.tpr / 360.0)) for v, z, s in zip(ref, self.zero, self.sign)]
            for i, (a, b) in enumerate(zip(t, t0)):
                if abs(a - b) > self.tpr // 2:  # 반 바퀴 넘게 돌라는 목표는 어떤 관절도 내지 않는다
                    raise Abort("관절 %d이 반 바퀴 넘게 돌아야 한다(%d → %d 눈금): 줄이 꼬일 수 있어 멈춘다" % (i + 1, b, a))
        return t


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
    if "far_px" in d:  # 넷째 값: p0에서 p1 반대쪽(먼 쪽)으로 이보다 더 간 점은 레이저일 수 없다
        return p0, np.array([-u[1], u[0]]), float(d.get("tol_px", 40.0)), float(d["far_px"])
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
            p0, nrm, tol = line[0], line[1], line[2]
            dx, dy = cx * 2 + 0.5 - p0[0], cy * 2 + 0.5 - p0[1]
            if abs(dx * nrm[0] + dy * nrm[1]) > tol:
                continue
            # 선 위라도 '무한히 먼 자리'를 지나 더 간 점은 레이저일 수 없다(거리가 멀수록 점은 p0 쪽 끝의 한 점으로 모인다).
            # 2026-12-11 위를 보는 둘러보기: 천장 조명의 분홍 테두리를 p0에서 먼 쪽으로 440~530px 간 자리에서 잡아 멈췄다
            # (실물 레이저 점은 가장 먼 가운데 줄에서도 p0에서 32px)
            if len(line) > 3 and dx * nrm[1] - dy * nrm[0] < -line[3]:
                continue
        halo = int(red[max(0, int(cy) - 7):min(h, int(cy) + 8), max(0, int(cx) - 7):min(w, int(cx) + 8)].sum())
        if halo > best_halo:
            best, best_halo = (float(cx * 2 + 0.5), float(cy * 2 + 0.5)), halo
    return best


def line_dist(line, c):
    """레이저 선까지 px. line = (p0, 법선) 또는 영상 위 꺾은선 [[x, y], …](깊이마다 비친 레이저 줄기, 렌즈 휨 포함)"""
    import numpy as np

    c = np.asarray(c, float)
    if isinstance(line, list) and len(line) > 2 and all(np.ndim(p) == 1 and len(p) == 2 for p in line):
        P = np.asarray(line, float)
        a, d = P[:-1], P[1:] - P[:-1]
        t = np.clip(((c - a) * d).sum(1) / np.maximum((d * d).sum(1), 1e-9), 0, 1)
        return float(np.linalg.norm(a + t[:, None] * d - c, axis=1).min())
    return abs(float((c - np.asarray(line[0], float)) @ np.asarray(line[1], float)))


def find_laser_red(bgr, line, expect=None, tol_px=25.0, radius_px=90.0, min_area=4, merge_px=22.0):
    """빨간 레이저 점 (x, y) 또는 None. 위를 보는 프레임 따라가기용(2026-12-11):
    거리가 멀거나 어두운 면에서는 점 가운데가 하얗게 포화되지 않아 find_laser가 놓치고 천장 조명을 잡는다.
    빨간 덩어리(r − max(g, b) > 60, r > 140) 가운데 ① 레이저 선(laser_line.json, 점은 거리만 바뀌면 이 선 위로만 움직인다)에서
    tol_px 안이고 ② expect(그 점을 겨눈 자리, 원본 영상 px)에서 radius_px 안인 것. 여럿이면 expect에 가장 가까운 것을 잡고,
    ③ 그 둘레 merge_px 안의 선 위 덩어리를 넓이로 무게 평균해 한 점으로 낸다: 이음새 꺾인 곳에 걸친 점(지름 2~3mm)은 두 면으로 갈라져
    둘로 보이는데, 진짜 겨눈 자리는 그 사이(꺾인 곳)다(2026-12-11 실물 217장, 깨끗한 한 점은 0장)"""
    import numpy as np

    x = bgr.astype(np.int16)
    b, g, r = x[..., 0], x[..., 1], x[..., 2]
    red = ((r - np.maximum(g, b)) > 60) & (r > 140)
    if not red.any():
        return None
    try:
        import cv2

        # 가운데는 노출을 낮춰도 하얗게 탄다(2026-12-11 노출 0.8ms까지): 빨간 테두리에 닿은 흰 화소는 점의 몸통
        white = x.min(axis=2) > 200
        red = red | (white & (cv2.dilate(red.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0))
        n, _lab, st, cen = cv2.connectedComponentsWithStats(red.astype(np.uint8), 8)
        blobs = [(cen[i], int(st[i, 4])) for i in range(1, n) if st[i, 4] >= min_area]
    except ImportError:  # 검사 환경: 4이웃 칠하기 없이 화소를 덩어리 하나로
        ys, xs = np.nonzero(red)
        blobs = [(np.array([xs.mean(), ys.mean()]), len(xs))]
    on = [(np.asarray(c, float), a) for c, a in blobs if line_dist(line, c) <= tol_px]
    best, best_d = None, None
    for c, area in on:
        d = float(np.linalg.norm(c - np.asarray(expect, float))) if expect is not None else -area
        if expect is not None and d > radius_px:
            continue
        if best_d is None or d < best_d:
            best, best_d = c, d
    if best is None:
        return None
    near = [(c, a) for c, a in on if np.linalg.norm(c - best) <= merge_px]
    w = np.array([a for _, a in near], float)
    m = (np.array([c for c, _ in near]) * w[:, None]).sum(0) / w.sum()
    return (float(m[0]), float(m[1]))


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


HOLD_ROLL = True  # 2026-12-11: 손목 돌림 0점이 서보 눈금 이음매 옆이라 돌림을 시키면 한 바퀴 돌 수 있다


class Abort(Exception):
    pass


class Scanner:
    """실물 둘러보기. grab() → BGR 영상, publish(view dict), status(phase, progress, step), stop_requested() → 까닭 또는 None"""

    def __init__(self, bus, calib, grab, publish, status, stop_requested, log=print, speed=300, beat=lambda: None,
                 trip_dir=os.path.join(HERE, "..", "..", "data", "robot", "scan-trips"), laser_state=lambda: "always_on", clock=time.time):
        self.clock = clock  # 지나며 찍을 때의 시계(검사에서는 가짜 시계)
        self.laser_state = laser_state  # 브리지 레이저 스위치 상태(on/off/always_on). 꺼져 있으면 레이저 근접 감시는 쉬고 부하만 본다
        self.bus, self.cal, self.grab, self.publish, self.status = bus, calib, grab, publish, status
        self.stop_requested, self.log, self.speed, self.beat = stop_requested, log, speed, beat
        self.trip_dir, self.scan_id = trip_dir, None
        self.near_limit, self.near_hits = NEAR_R_PX, 0
        self.laser_line = load_laser_line()
        self.contact, self.contact_air, self._gl, self._qr_prev = False, 0.0, [], None
        self.glide_prog, self._g0k = 0, 0  # 막대기 끝이 닿아 있나(아크광 시연, 2026-12-12)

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

    def _guard(self, look, frame=None):
        """부하와 레이저 근접을 본다. frame을 주면 그 영상으로 본다(지나며 찍을 때: 영상을 따로 받지 않는다)"""
        loads = self.bus.loads()
        if max(abs(v) for v in loads) > LOAD_LIMIT:
            self.bus.hold()
            raise Abort("부하가 커서 멈췄다(무언가에 닿았을 수 있다): %s" % [round(v) for v in loads])
        # 레이저가 꺼졌거나(off) 달려 있지 않으면(none: 막대 끝단) 레이저 근접 감시는 하지 않는다. 부하 감시는 늘 한다.
        # 2026-12-13 실물: 레이저 없이 always_on으로 두었더니 화면 구석의 빨간 펜치 손잡이를 레이저 점으로 보고 두 번 멈췄다
        if look and self.laser_state() not in ("off", "none"):
            frame = self.grab() if frame is None else frame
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
        ticks = self.bus.positions()
        self._send_view(scan_id, seq, total, ring, last, frame, self.cal.to_deg(ticks), ticks)

    def _send_view(self, scan_id, seq, total, ring, last, frame, q, ticks, rate=None):
        import base64

        spot = None if self.laser_state() in ("off", "none") else find_laser(frame, line=self.laser_line)
        body = {
            "scan_id": scan_id, "seq": seq, "total": total, "last": last, "ring": ring,
            "joints_deg": joints_dict(q), "ticks": [int(t) for t in ticks],
            "laser_px": None if spot is None else [round(spot[0], 1), round(spot[1], 1)],
            "laser": self.laser_state(),
            "frame_size": [int(frame.shape[1]), int(frame.shape[0])],
            "jpeg": base64.b64encode(encode_jpeg(frame)).decode("ascii"),
        }
        if rate is not None:  # 움직이는 중에 찍었다(ADR 0032)
            body["motion"] = "sweep"
            body["joint_rate_deg_s"] = joints_dict(rate)
        self.publish(body, frame)

    def _q_t(self):
        """(읽은 때, 모델 관절 각). 서보 읽기는 몇 ms 걸린다: 앞뒤 시각의 가운데"""
        t1 = self.clock()
        q = self.q_now()
        return 0.5 * (t1 + self.clock()), q

    def sweep(self, scan_id, seq, total, ring, qs, deg_s=SWEEP_DEG_S, last=False):
        """한 줄을 서지 않고 지나며 찍는다(ADR 0032). qs = 그 줄의 찍을 자세들(밑동만 한 방향으로 다르다). 팔은 qs[0]에 서 있다.
        처음·끝은 서서 찍는다. 사이는 밑동이 그 각을 지날 때 '기다려서 받은' 영상에, 영상 앞뒤로 읽은 관절 각의 사이 값과 빠르기를 싣는다.
        감시는 영상마다: 정지 명령, 부하, 레이저 근접. 새 영상이 없으면 그 자리에 선다(보지 않고 움직이지 않는다).
        돌려주는 값: (지나간 자세들, 놓친 시점 수)"""
        n = len(qs)
        self.status("scanning", seq / float(total), "%s %d/%d" % (ring, seq + 1, total))
        self.shoot(scan_id, seq, total, ring, last=False)
        d = 1.0 if qs[-1][0] > qs[0][0] else -1.0
        goal = self.cal.to_ticks(qs[-1])
        done, k, missed, late = [], 1, 0, 0

        def lead(pan):  # 지금 밑동 각에서 SWEEP_AHEAD_DEG 앞(줄 끝을 넘지 않는다)까지만 목표로 둔다
            to = pan + d * SWEEP_AHEAD_DEG
            to = min(to, qs[-1][0]) if d > 0 else max(to, qs[-1][0])
            return to, self.cal.to_ticks([to] + list(qs[-1][1:]))

        self.bus.set_speed(max(40, int(round(deg_s * self.cal.tpr / 360.0))), accel=20)
        try:
            ta, qa = self._q_t()
            lead_to, ticks = lead(qa[0])
            self.bus.goal(ticks)
            hist = [(ta, qa)]  # 지난 관절 각 몇 개: 빠르기는 0.25초쯤의 차이로 잰다(이웃 둘의 차이는 눈금 하나가 ±2.6°/s다)
            t_end = self.clock() + abs(qs[-1][0] - qs[0][0]) / max(deg_s, 1.0) * 1.5 + 6.0
            while k < n - 1:
                why = self.stop_requested()
                if why:
                    self.bus.hold()
                    raise Abort(why)
                self.beat()
                tw = self.clock()
                frame = self.grab()
                tf = self.clock()
                if frame is None:
                    self.bus.hold()
                    raise Abort("카메라 영상이 멈췄다(움직이며 찍을 수 없다)")
                tb, qb = self._q_t()
                span = max(tb - ta, 1e-3)
                q = [a + (b - a) / span * (tf - ta) for a, b in zip(qa, qb)]  # 영상이 온 때의 관절 각(앞뒤로 읽은 값 사이)
                hist = (hist + [(tb, qb)])[-9:]
                rate = [(b - a) / max(tb - hist[0][0], 1e-3) for a, b in zip(hist[0][1], qb)]
                self._guard(True, frame)
                ahead = lambda kk: (q[0] - qs[kk][0]) * d  # noqa: E731  그 시점의 밑동 각을 얼마나 지났나
                waited = (tf - tw) >= FRESH_S
                if (waited and ahead(k) >= -SWEEP_EARLY_DEG) or ahead(k) >= SWEEP_LATE_DEG:
                    late += 0 if waited else 1
                    while k + 1 < n - 1 and ahead(k + 1) >= -SWEEP_EARLY_DEG:  # 영상 한 장 사이에 두 곳을 지났다: 앞의 것은 놓쳤다
                        k, missed = k + 1, missed + 1
                    self.status("scanning", (seq + k) / float(total), "%s %d/%d" % (ring, seq + k + 1, total))
                    self._send_view(scan_id, seq + k, total, ring, False, frame, q, self.cal.to_ticks(q), rate)
                    done.append(q)
                    k += 1
                ta, qa = tb, qb
                if (qb[0] - qs[-1][0]) * d >= -0.5 or self.clock() > t_end:  # 줄 끝에 닿았다(또는 너무 오래 걸린다)
                    missed += n - 1 - k
                    break
                if (lead_to - qb[0]) * d < 0.6 * SWEEP_AHEAD_DEG and lead_to != qs[-1][0]:  # 감시를 통과했다: 목표를 더 앞으로
                    lead_to, ticks = lead(qb[0])
                    self.bus.goal(ticks)
            self.bus.goal(goal)
            self._wait(goal)
        finally:
            self.bus.set_speed(self.speed, accel=20)
        self._guard(True)
        if missed or late:
            self.log("지나며 찍기 %s: 놓친 시점 %d곳, 와 있던 영상을 쓴 시점 %d곳" % (ring, missed, late))
        self.late = getattr(self, "late", 0) + late
        self.status("scanning", (seq + n - 1) / float(total), "%s %d/%d" % (ring, seq + n, total))
        self.shoot(scan_id, seq + n - 1, total, ring, last=last)
        return done + [qs[-1]], missed

    def run(self, scan_id, preset="around", outer_pan=None, motion="stop", sweep_deg_s=None):
        """둘러보기 한 번. (끝까지 했나, 까닭). 끝나면(그만둬도) 시작 자세로 돌아온다.
        motion sweep이면 줄마다 서지 않고 지나며 찍는다(ADR 0032). 가짜 버스(바로 닿는다)는 서서 찍는다"""
        torque0 = self.bus.torque_state()
        self.bus.set_speed(self.speed, accel=20)
        self.bus.torque_on()
        q0 = self.q_now()
        self.cal.allow(q0)
        steps = plan(q0, preset, outer_pan)
        total = sum(1 for s in steps if s[2])
        self.scan_id, self.near_hits = scan_id, 0
        self.near_limit, r0 = self.home_near_limit()
        rn = runs(steps) if motion == "sweep" and not getattr(self.bus, "instant", False) else {}
        deg_s = float(sweep_deg_s or SWEEP_DEG_S)
        self.log("둘러보기 %s(%s%s): 시작 자세 %s, 시점 %d, 레이저 %s, 레이저 근접 문턱 %.0fpx(시작 자세 %s)"
                 % (scan_id, preset, ", 지나며 찍기 %.0f°/s × %d줄" % (deg_s, len(rn)) if rn else "", [round(v, 1) for v in q0], total,
                    self.laser_state(), self.near_limit, "없음" if r0 is None else "%.0fpx" % r0))
        path = [q0]  # 지나간 자세(그만두면 거꾸로 되짚어 돌아온다)
        seq, why = 0, None
        self.missed, self.late = 0, 0
        try:
            k = 0
            while k < len(steps):
                ring, q, view = steps[k]
                if k > 0:
                    path += self.move(path[-1], q, look=ring != "home")
                if k in rn:  # 이 줄은 서지 않고 지난다
                    j = rn[k]
                    went, miss = self.sweep(scan_id, seq, total, ring, [s[1] for s in steps[k:j + 1]], deg_s, last=(j == len(steps) - 1))
                    path += went
                    self.missed += miss
                    seq += j - k + 1
                    k = j + 1
                    continue
                if view:
                    self.status("scanning", seq / float(total), "%s %d/%d" % (ring, seq + 1, total))
                    self.shoot(scan_id, seq, total, ring, last=(k == len(steps) - 1))
                    seq += 1
                k += 1
            self.last_q = joints_dict(self.q_now())  # 끝난 자리(= 시작 자세): 브리지가 arm/status에 모델 관절 이름으로 싣는다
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


    def goto(self, q_goal, label="look", rest=None):
        """대상 바라보기 자세로(ADR 0029). 둘러보기와 같은 길·같은 감시(10°씩, 부하, 레이저 근접). (닿았나, 까닭). 그만두면 지나온 길로 되돌아온다.
        rest = 둘러보기를 시작한 쉬는 자세(받침에 기대 모델 범위를 조금 넘는다). 목표가 그 자세와 2° 안이면 그 자리까지 범위를 넓힌다
        (2026-12-11 실물: 넓히지 않아 위팔이 범위 끝 −100°에 잘려 쉬는 자세 −113.6°보다 13° 떠 섰다)"""
        self.bus.set_speed(self.speed, accel=20)
        self.bus.torque_on()
        q0 = self.q_now()
        self.cal.allow(q0)
        if rest is not None and max(abs(float(a) - float(b)) for a, b in zip(q_goal[:4], rest[:4])) <= 2.0:  # 돌림은 351°로 읽힐 수 있어 보지 않는다
            self.cal.allow(rest, now=False)
        self.near_hits = 0
        self.near_limit, r0 = self.home_near_limit()
        if HOLD_ROLL:
            q_goal = list(q_goal[:4]) + [q0[4]]  # 돌림은 쥔다: 길을 351° 차이로 잘게 나누지 않게
        route = look_route(q0, q_goal)
        self.log("바라보기 자세로(%s): %s → %s, 거쳐 가는 자세 %d, 레이저 근접 문턱 %.0fpx" % (label, [round(v, 1) for v in q0],
                 [round(v, 1) for v in q_goal], len(route), self.near_limit))
        path = [q0]
        try:
            for k, q in enumerate(route):
                self.status("scanning", k / float(len(route)), label)
                path += self.move(path[-1], q)
            return True, None
        except Abort as e:
            why = str(e)
            self.log("바라보기 자세를 그만둔다:", why)
        try:
            cur = self.q_now()
            for q in list(reversed(path[:-1]))[::3] + [q0]:
                self.move(cur, q, look=False)
                cur = q
        except Abort as e:
            self.bus.hold()
            why = "%s / 돌아오다 멈췄다: %s" % (why, e)
        return False, why


    def settle(self, q, tol=FINE_TOL_TICKS, tries=3, timeout=1.5):
        """q로 가서 눈금 tol 안에 들게 한다. 서보가 중력·유격으로 덜 가면 모자란 만큼 목표를 더 밀어 다시 보낸다(최대 FINE_PUSH_TICKS).
        돌려주는 값: 읽은 눈금"""
        target = self.cal.to_ticks(q)
        goal = list(target)
        pos = None
        for _ in range(tries):
            self.bus.goal(goal)
            self._wait(goal, timeout)
            time.sleep(0.15)  # _wait는 눈금 20 안이면 돌아온다: 멈출 때까지 조금 더 기다린 뒤 읽는다
            pos = self.bus.positions()
            err = [t - p for t, p in zip(target, pos)]
            if max(abs(e) for e in err) <= tol:
                break
            goal = [g + max(-FINE_PUSH_TICKS, min(FINE_PUSH_TICKS, e)) for g, e in zip(goal, err)]
        return pos

    def _descend(self, q_up, q_touch, opt):
        """q_up → q_touch 직선(관절 공간)을 from(0.6)부터 step_deg씩 내려가며 위팔·팔꿈치·손목 부하를 본다.
        시작 때 부하에서 jump(%)보다 바뀌면 닿음 → 그 자리에 선다. extra만큼 q_touch 너머까지 가도 안 닿으면 거기 선다. 돌려주는 값: 읽은 눈금"""
        f0, extra = float(opt.get("from", 0.6)), float(opt.get("extra", 0.15))
        step, jump = float(opt.get("step_deg", 0.25)), float(opt.get("jump", 6.0))
        d = [t - u for u, t in zip(q_up, q_touch)]
        span = max(abs(v) for v in d[:4]) or 1.0
        dt = step / span
        self.bus.set_speed(120, 10)
        time.sleep(0.3)
        # 부하(%)는 닿아도 거의 안 바뀐다(첫 실물: 5~15% 그대로, 위팔은 2.7° 막혀 있었다) → 막힘으로 본다:
        # 시킨 각과 읽은 각의 차이(가장 많이 움직이는 관절)가 공중에서 내려올 때보다 lag_deg 넘게 벌어지면 닿음
        jm = max(range(4), key=lambda j: abs(d[j]))
        sgn = 1.0 if d[jm] > 0 else -1.0
        lag_lim = float(opt.get("lag_deg", 0.8))
        base = [0.0] * 5
        for _ in range(3):
            base = [b + v / 3.0 for b, v in zip(base, self.bus.loads())]
        t, hit, rows, lag0 = f0, None, [], None
        while t < 1.0 + extra:
            t = min(1.0 + extra, t + dt)
            q = [u + t * v for u, v in zip(q_up, d)]
            self.bus.goal(self.cal.to_ticks(q))
            time.sleep(0.2)
            ld = self.bus.loads()
            qr = self.cal.to_deg(self.bus.positions())
            cur = [self.bus.current_ma(i) for i in self.bus.ids[1:4]] if hasattr(self.bus, "current_ma") else [0, 0, 0]
            lag = sgn * (q[jm] - qr[jm])  # 덜 간 만큼(+)
            lag0 = lag if lag0 is None else min(lag0, lag) if len(rows) < 3 else lag0
            rows.append((round(t, 3), round(lag, 2), [round(v) for v in ld[1:4]], [round(v) for v in cur], [round(qr[j] - q[j], 2) for j in (1, 2, 3)]))
            un = float(opt.get("unload", 0) or 0)  # 닿으면 틀이 팔 무게를 받쳐 위팔 부하가 공중의 un배 밑으로 떨어진다(전류 시험, 2026-12-12)
            if un and len(rows) >= 6:
                b = sum(r[2][0] for r in rows[:3]) / 3.0
                m = sum(r[2][0] for r in rows[-3:]) / 3.0
                if b >= 3.0 and m <= un * b:
                    hit = (t, ld, None)
                    self.contact, self.contact_air, self._gl = True, b, []
                    break
            if len(rows) >= 3 and lag - lag0 > lag_lim:
                hit = (t, ld, lag)
                break
            if max(abs(v) for v in ld) > LOAD_LIMIT or max(abs(a - b) for a, b in zip(ld[1:4], base[1:4])) > jump:
                hit = (t, ld, lag)
                break
        press = float(opt.get("press", 0) or 0)
        if hit and hit[2] is None and press > 0:  # 닿은 뒤 조금 더 눌러 끝이 확실히 앉게(2026-12-12: 0.97에서 서니 덜 찍혔다)
            for _ in range(max(1, int(round(press / dt)))):
                t = min(1.0 + extra, t + dt)
                self.bus.goal(self.cal.to_ticks([u + t * v for u, v in zip(q_up, d)]))
                time.sleep(0.15)
            self.log("닿은 뒤 더 눌러 t=%.2f" % t)
            self._pressed = True  # 누르면 위팔이 면을 밀어 부하가 오른다: 미끄러지는 동안 '떨어짐' 판단은 쉬고 들어 올릴 때 끈다
        if hit and hit[2] is not None:  # 막힌 만큼 시킨 각을 읽은 각 쪽으로 되돌려 세게 누르지 않게(가볍게 닿은 채)
            q = [u + t * v for u, v in zip(q_up, d)]
            back = (hit[2] - lag0) / max(abs(d[jm]), 1e-6)
            tb = max(f0, t - back)
            self.bus.goal(self.cal.to_ticks([u + tb * v for u, v in zip(q_up, d)]))
            time.sleep(0.3)
        self.log("내려가기(관절 %d): 공중 차이 %.2f°, 단계 %d, %s" % (jm, lag0 or 0.0, len(rows),
                 "닿음 t=%.2f 차이 %s 부하 %s%s" % (hit[0], "-" if hit[2] is None else "%.2f°" % hit[2], [round(v) for v in hit[1][1:4]], " (위팔 부하가 공중 %.1f%%의 %.0f%% 밑)" % (self.contact_air, 100 * float(opt.get("unload", 0) or 0)) if hit[2] is None else "") if hit else "안 닿음(t=%.2f까지)" % t))
        if opt.get("log_all"):  # 전류 시험(2026-12-12): 걸음마다 t, 덜 간 각, 부하 %, 전류 mA, (읽은−시킨) 위팔·팔꿈치·손목
            for r in rows:
                self.log("내려가기 걸음 %s" % (r,))
        else:
            self.log("내려가기(t, 덜 간 각, 위팔·팔꿈치·손목 부하): %s" % [r[:3] for r in rows[-10:]])
        if getattr(self, "_pressed", False):
            self.contact_air, self._pressed = 0.0, False
        self.bus.set_speed(min(self.speed, TRACE_SPEED), accel=10)
        return self.bus.positions()

    def _fresh(self):
        frame = None
        for _ in range(4):  # 카메라 버퍼의 옛 영상을 버린다
            frame = self.grab()
        return frame

    def _vis_fix(self, k, q, vis, tries=6, tol_px=6.0, min_score=0.62, gain=0.4, max_shift_px=120.0, max_total_deg=3.0):
        """가르친 사진(vis.ref[k])과 지금 화면을 견줘 장면이 밀린 만큼 관절을 고친다(2026-12-12). 돌려주는 값: 읽은 눈금"""
        import cv2
        import view_match as VM

        ref = cv2.imread(vis["ref"][k])
        q = list(q)
        q0 = list(q)
        pos = self.bus.positions()
        if ref is None:
            self.log("보정: 가르친 사진 없음", vis["ref"][k])
            return pos
        for it in range(tries):
            time.sleep(0.25)
            cur = self._fresh()
            if cur is None:
                break
            dx, dy, sc = VM.scene_shift(ref, cur, vis["tip_px"], vis["rod_dir"], center=vis.get("center", (520, 260)))
            fix = {"k": k, "it": it, "shift_px": [round(dx, 1), round(dy, 1)], "score": round(sc, 2)}
            if (dx * dx + dy * dy) ** 0.5 > max_shift_px:  # 19:03 점 4: 점수 0.55로 엉뚱한 곳(-196px)을 잡아 밑동을 반대로 돌렸다
                self.log("보정 점 %d: 밀림 %.1f,%.1fpx 너무 큼(점수 %.2f) → 그만" % (k, dx, dy, sc))
                break
            if sc < min_score or (dx * dx + dy * dy) ** 0.5 <= tol_px:
                self.log("보정 점 %d: 밀림 %.1f,%.1fpx 점수 %.2f → %s" % (k, dx, dy, sc, "그만(점수 낮음)" if sc < min_score else "맞음"))
                break
            dq = gain * VM.joint_fix(vis["J"][k], (dx, dy))  # 15:49 실물: 로그 10쌍에서 실제 움직임 = 모델의 1.1~4.8배(가운데 1.65) → 0.4씩
            q = [a + b for a, b in zip(q[:4], dq)] + list(q[4:])
            q = [q0[j] + max(-max_total_deg, min(max_total_deg, q[j] - q0[j])) if j < 4 else q[j] for j in range(len(q))]
            self.log("보정 점 %d: 밀림 %.1f,%.1fpx 점수 %.2f → 관절 %s" % (k, dx, dy, sc, [round(v, 2) for v in dq]))
            pos = self.settle(q, timeout=1.0)
        return pos

    def trace(self, path, q_return, step_s=0.33, dwell_s=1.2, label="weld", record=None, smooth=False, rec_every=6, waypoint=False, vis=None, dwell=None, descend=None, glide=None, glide_lead=None):
        """지도로 낸 이음선 경로(ADR 0030)를 따라간다. 지금 자세 → 첫 점(10°씩) → 머묾 → 점마다 서고 → 끝에서 머묾 → q_return.
        감시는 부하·정지(레이저 점은 이음선 위라 근접 감시는 쉰다). 그만두면 그 자리에 섰다가 q_return으로 물러난다.
        record(k, n, q_target, q_read) → 점마다 부른다(영상·레이저 점 기록). (끝까지 했나, 까닭)"""
        self.bus.set_speed(min(self.speed, TRACE_SPEED), accel=10)
        self.bus.torque_on()
        q0 = self.q_now()
        self.cal.allow(q0)
        if HOLD_ROLL:
            path = [list(q[:4]) + [q0[4]] for q in path]
            q_return = list(q_return[:4]) + [q0[4]]
        n = len(path)
        far = max(abs(a - b) for a, b in zip(q0[:4] if HOLD_ROLL else q0, path[0]))  # 돌림은 쥐고 있다(351°로 읽혀도)
        if far > TRACE_MAX_APPROACH_DEG:  # 첫 점까지는 바로(10°씩) 간다: 바라보기 자세(둘러보기 길)로 먼저 와 있어야 한다
            self.log("이음선 따라가기 거절(%s): 첫 점이 지금 자세에서 %.0f° 떨어져 있다(%.0f° 안이어야)" % (label, far, TRACE_MAX_APPROACH_DEG))
            return False, "첫 점이 지금 자세에서 %.0f° 떨어져 있다: 먼저 바라보기 자세로" % far
        self.log("이음선 따라가기(%s): %s → 첫 점 %s, 점 %d, 점마다 %.2f초" % (label, [round(v, 1) for v in q0], [round(v, 1) for v in path[0]], n, step_s))
        why = None
        try:
            self.status("running", 0.0, "approach")
            self.move(q0, path[0], look=False)
            pos = self.settle(path[0])
            if waypoint and vis and vis.get("ref") and vis["ref"][0]:
                pos = self._vis_fix(0, path[0], vis)
            if record:
                record(0, n, path[0], self.cal.to_deg(pos))
            self.status("running", 0.02, "weld")
            time.sleep(dwell_s)
            for k in range(1, n):
                t0 = time.time()
                if waypoint and glide and k < len(glide) and glide[k]:  # 이음선 구간: 서지 않고 목표만 앞으로 민다(지팡이처럼 딱딱 끊기지 않게, 2026-12-12)
                    if not getattr(self, "_gliding", False):
                        self.bus.set_speed(min(self.speed, TRACE_SPEED), accel=10)
                        self._gliding = True
                        self._g0k = k
                        if not self.contact:  # 닿음을 찾으며 내려가지 않은 획(가르친 자세로 바로 짚기, B·C)도 미끄러지는 동안은 닿은 것으로(아크광, 2026-12-13)
                            self.contact, self.contact_air, self._gl = True, 0.0, []
                    qc = list(path[k])
                    if glide_lead and self._qr_prev is not None:  # 늦게 따라오는 밑동·팔꿈치를 늦은 만큼 미리 더 보낸다(2026-12-12: 2→1에서 밑동 0.4~0.7°·팔꿈치 2° 늦어 옆으로 밀렸다)
                        for j in (0, 2):
                            qc[j] += max(-1.5, min(1.5, float(glide_lead) * (path[k - 1][j] - self._qr_prev[j])))
                    self.bus.goal(self.cal.to_ticks(qc))
                    self.glide_prog = k - self._g0k + 1  # 이 획에서 보낸 걸음 수(실시간 보간의 설정점, 2026-12-13)
                    time.sleep(float(glide[k]))
                    if glide_lead:
                        self._qr_prev = self.cal.to_deg(self.bus.positions())
                    if self.contact_air:  # 미끄러지는 동안: 위팔 부하가 공중의 80% 위로 3걸음 연달아 오르면 떠오른 것 → 아크 끔
                        self._gl.append(abs(self.bus.load_pct(self.bus.ids[1])))
                        on = not (len(self._gl) >= 3 and min(self._gl[-3:]) > 0.8 * self.contact_air)
                        if on != self.contact:
                            self.log("닿음 %s (위팔 부하 %s, 공중 %.1f)" % ("다시" if on else "떨어짐", self._gl[-3:], self.contact_air))
                        self.contact = on
                    if dwell and k < len(dwell) and dwell[k]:
                        self._wait(self.cal.to_ticks(qc), timeout=1.5)
                        time.sleep(float(dwell[k]))
                    self._guard(False)
                    if record and (k % 3 == 0 or (dwell and k < len(dwell) and dwell[k])):
                        record(k, n, path[k], self.cal.to_deg(self.bus.positions()))
                    self.status("running", 0.02 + 0.93 * k / float(n - 1), "weld")
                    continue
                self._gliding = False
                self.contact, self.contact_air = False, 0.0
                self._qr_prev = None
                if waypoint:  # 가르친 점만(2026-12-12): 잘게 자르지 않고 한 번에 보낸다. 관절마다 빠르기를 나눠 같이 닿게 → 서보가 한 번에 부드럽게
                    goal = self.cal.to_ticks(path[k] if not (descend and k < len(descend) and descend[k])
                                             else [h + float(descend[k].get("from", 0.6)) * (t - h) for h, t in zip(path[k - 1], path[k])])
                    cur = self.bus.positions()
                    dist = [abs(g - c) for g, c in zip(goal, cur)]
                    T = max(max(dist) / float(TRACE_SPEED), 0.3)
                    if hasattr(self.bus, "set_speeds"):
                        self.bus.set_speeds([max(8, int(round(dd / T))) for dd in dist])
                    self.bus.goal(goal)
                    self._wait(goal, timeout=T * 2 + 1.5)  # 눈금 20(1.8°) 안이면 돌아온다: 점에서는 끝까지 맞춘다
                    if descend and k < len(descend) and descend[k]:  # 닿을 때까지 천천히 내려가 부하로 멈춘다(2026-12-12)
                        pos = self._descend(path[k - 1], path[k], descend[k])
                    else:
                        pos = self.settle(path[k], timeout=1.0)
                    if not (descend and k < len(descend) and descend[k]) and vis and vis.get("ref") and k < len(vis["ref"]) and vis["ref"][k]:
                        pos = self._vis_fix(k, path[k], vis)
                    self._guard(False)
                    if dwell and k < len(dwell) and dwell[k]:
                        time.sleep(float(dwell[k]))  # 찍고 들기: 닿은 채 멈춤
                    if record:
                        record(k, n, path[k], self.cal.to_deg(pos))
                    self.status("running", 0.02 + 0.93 * k / float(n - 1), "weld")
                    continue
                if smooth:  # 멈추지 않고 잇기(2026-12-12): 도착을 기다리지 않고 목표만 step_s마다 앞으로 민다. 기록은 rec_every점마다
                    self.bus.goal(self.cal.to_ticks(path[k]))
                    if k % rec_every == 0 or k == n - 1:
                        self._guard(False)
                        if record:
                            record(k, n, path[k], self.cal.to_deg(self.bus.positions()))
                    self.status("running", 0.02 + 0.93 * k / float(n - 1), "weld")
                    rest = step_s - (time.time() - t0)
                    if rest > 0:
                        time.sleep(rest)
                    continue
                pos = self.settle(path[k], timeout=max(0.4, step_s * 2))
                self._guard(False)
                if record:
                    record(k, n, path[k], self.cal.to_deg(pos))
                self.status("running", 0.02 + 0.93 * k / float(n - 1), "weld")
                rest = step_s - (time.time() - t0)
                if rest > 0:
                    time.sleep(rest)
            time.sleep(dwell_s * 0.5)
            ok = True
        except Abort as e:
            why, ok = str(e), False
            self.log("이음선 따라가기를 그만둔다:", why)
            time.sleep(0.3)
        try:
            self.status("running", 0.97, "retract")
            self.bus.set_speed(self.speed, accel=20)
            cur = self.q_now()
            self.move(cur, list(q_return), look=False)
            self.settle(list(q_return))
        except Abort as e:
            self.bus.hold()
            why = "%s / 물러나다 멈췄다: %s" % (why, e)
            ok = False
        return ok, why



class FakeBus:
    """팔 없이 시험(브리지 --video, 맥 검사): 목표로 바로 간다. 부하 0"""
    instant = True  # 바로 닿는다: 지나며 찍기는 할 수 없다(서서 찍는다)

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

    def set_speeds(self, speeds):
        pass

    def goal(self, ticks):
        self.goals.append([int(v) for v in ticks])
        self.t = [int(v) for v in ticks]

    def hold(self):
        pass
