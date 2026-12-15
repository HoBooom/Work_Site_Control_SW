"""프레임 연결부 데모(ADR 0043)의 트윈 자료를 만든다: 스파이더 크기로 키운 철구조물, 연결부 A·B·C의 용접선, 스파이더 팔이 C를 용접하는 관절 궤적.

로봇이 실물에서 찾은 알루미늄 프레임(둘러보기 지도의 world.frame, 떠 둔 화면 data/snaps/<이름>)을 그대로 본떠 스파이더 옆 바닥에 s배로 세운다.
현장과 같은 방향: 실물에서 다리가 팔 쪽으로 뻗듯 트윈에서도 다리가 스파이더 쪽으로 뻗는다(거울상 아님).
용접은 현장 영상(welding.mp4)처럼 C의 아래 마디: 기둥·아래 가로대·다리가 만나는 안쪽 모서리에서 두 번(2→3: 가로대를 따라, 2→1: 다리를 따라).
스파이더는 제자리에 서서(몸통 고정) 팔만 움직인다. 관절 각은 여기서 역기구학으로 풀고, 시각은 영상에서 아크가 켜진 구간에 맞춘다.
결과 digital-twin/demo/frame-joints.json 은 서버 Mock(관절 궤적)과 화면(구조물·이름표·용접선·영상 시각)이 함께 읽는다.
영상의 팔 카메라 쪽(오른쪽 절반)은 frontend/public/demo/wrist.mp4 로 잘라 둔다(git 제외: 실험실이 찍혀 있다).

  uv run --with numpy --with scipy python tools/mock/make_joint_demo.py --video ~/Downloads/welding.mp4
"""
from __future__ import annotations

import argparse
import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares

ROOT = Path(__file__).resolve().parents[2]
URDF = ROOT / "frontend/public/robots/spider-welder/robot.urdf"
OUT = ROOT / "digital-twin/demo/frame-joints.json"
SITE, CELL = "ship-block", "spider-1"
FIXTURE = ROOT / "digital-twin/fixtures/ship-block-basic.jsonl"  # Mock이 쓰는 대기 자세(몸통·발)의 원본
FLOOR_Z = 0.32  # 바닥 외판 윗면(site-config surfaces.bottom-shell)
ARM = ["arm_1", "arm_2", "arm_3", "arm_4", "arm_5", "arm_6"]
# 토치 끝(토치 링크 좌표): 화면(Robot.tsx torchTip)과 같은 규칙 = 토치 첫 형상에서 원점에서 가장 먼 꼭짓점
TIP = np.array([0.1795, 0.0, -0.1379])
NOZZLE = np.array([0.396, 0.0, -0.918])  # 노즐이 향하는 쪽(토치 링크 좌표, 두 형상의 끝을 이은 방향)
# 시간(Mock 운동 시각 ms, tools/mock/sites.json의 motion과 같다): 대기 500, 실행 2000→8000, 끝 9500. 실행 구간 = 영상 0초 → 끝
T_IDLE, T_RUN0, T_RUN1, T_DONE = 500, 2000, 8000, 9500
VIDEO_OUT = ROOT / "frontend/public/demo/wrist.mp4"
WRIST_CROP = (750, 470, 430, 88)  # 영상(1280×720)의 팔 카메라 쪽: 너비, 높이, x, y(위 글씨 줄·아래 범례를 뺀다)
STROKES_S = [(13.2, 17.4), (26.7, 30.7)]  # 영상이 없을 때 쓸 아크 구간(초), welding.mp4에서 잰 값
DURATION_S = 38.25


def strokes_at(J: dict, bars: list, ids: list, pick: str, w: float, length: float):
    """아래 마디의 두 용접선(화면 joint-demo.ts jointStrokes와 같은 규칙). 2 = 기둥·가로대·다리의 안쪽 윗모서리,
    3 = 가로대를 따라 이웃 기둥 쪽, 1 = 다리를 따라. 돌려주는 값 [[2, 3], [2, 1]]"""
    p = J[f"{pick}-bottom"]
    leg = next(b for b in bars if b[0] == f"leg-{pick}")
    d_leg = (leg[3] - leg[2]) * np.array([1, 1, 0])
    d_leg /= np.linalg.norm(d_leg)
    others = [J[f"{i}-bottom"] for i in ids if i != pick]
    near = min(others, key=lambda q: np.linalg.norm(q - p))
    d_bar = (near - p) * np.array([1, 1, 0])
    d_bar /= np.linalg.norm(d_bar)
    two = p + (d_leg + d_bar) * (w / 2) + np.array([0, 0, w / 2])
    return [[two, two + d_bar * length], [two, two + d_leg * length]]


def arc_windows(video: Path) -> tuple[list[tuple[float, float]], float]:
    """영상의 팔 카메라 쪽에서 아크(하얗게 타는 곳)가 켜진 구간(초)"""
    import subprocess  # noqa: PLC0415

    w, h, x, y = WRIST_CROP
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)], capture_output=True, text=True, check=True).stdout)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"fps=4,crop={w}:{h}:{x}:{y},scale=75:47,format=gray", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    on = (np.frombuffer(raw, np.uint8).reshape(-1, 47, 75) > 230).mean(axis=(1, 2)) > 0.03
    out, k = [], 0
    while k < len(on):
        if on[k]:
            j = k
            while j + 1 < len(on) and on[j + 1]:
                j += 1
            if j - k >= 4:  # 1초 넘게
                out.append((round(k / 4, 2), round((j + 1) / 4, 2)))
            k = j + 1
        else:
            k += 1
    return out, dur


def crop_video(video: Path) -> None:
    import subprocess  # noqa: PLC0415

    w, h, x, y = WRIST_CROP
    VIDEO_OUT.parent.mkdir(parents=True, exist_ok=True)
    for enc in (["-c:v", "libx264", "-crf", "26", "-preset", "veryfast"], ["-c:v", "h264_videotoolbox", "-b:v", "1500k"], ["-c:v", "libopenh264", "-b:v", "1500k"]):
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-vf", f"crop={w}:{h}:{x}:{y},scale=640:-2", "-an", "-movflags", "+faststart", *enc, str(VIDEO_OUT)], capture_output=True)
        if r.returncode == 0:
            return
    raise SystemExit("영상을 자르지 못했다(ffmpeg 부호기 없음)")


def rot(axis, a):
    x, y, z = np.asarray(axis, float) / np.linalg.norm(axis)
    c, s, C = math.cos(a), math.sin(a), 1 - math.cos(a)
    return np.array([[c + x * x * C, x * y * C - z * s, x * z * C + y * s], [y * x * C + z * s, c + y * y * C, y * z * C - x * s], [z * x * C - y * s, z * y * C + x * s, c + z * z * C]])


def chain():
    r = ET.parse(URDF).getroot()
    js = {j.get("name"): j for j in r.findall("joint")}
    out = []
    for n in [*ARM, "tool_joint"]:
        j = js[n]
        o = j.find("origin")
        a = j.find("axis")
        out.append((n, np.array([float(v) for v in o.get("xyz").split()]), np.array([float(v) for v in a.get("xyz").split()]) if a is not None else None))
    return out


def fk(ch, base, q):
    """몸통 자세(위치, 돌림 없음)와 팔 관절 각(rad) → 토치 끝 위치, 노즐 방향(사이트 m)"""
    R, p = np.eye(3), np.asarray(base, float).copy()
    for k, (_, xyz, axis) in enumerate(ch):
        p = p + R @ xyz
        if axis is not None:
            R = R @ rot(axis, q[k])
    return p + R @ TIP, R @ (NOZZLE / np.linalg.norm(NOZZLE))


def ik(ch, base, target, want_dir, seed):
    want = np.asarray(want_dir, float) / np.linalg.norm(want_dir)

    def res(q):
        tip, d = fk(ch, base, q)
        return np.concatenate([(tip - target) * 20, (d - want) * 1.0, (q - seed) * 0.02])

    s = least_squares(res, seed, method="lm", max_nfev=4000)
    tip, d = fk(ch, base, s.x)
    return s.x, float(np.linalg.norm(tip - target)), float(math.degrees(math.acos(np.clip(d @ want, -1, 1))))


def world_frame(snap: str):
    d = ROOT / "data/snaps" / snap
    ix = json.loads((d / "index.json").read_text())
    w = json.loads((d / ix["topics"]["world"]["file"]).read_text())
    return w, w["frame"]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--snap", default="frame-demo")
    ap.add_argument("--scale", type=float, default=3.0, help="실물 프레임을 몇 배로 키워 스파이더 옆에 세우나")
    ap.add_argument("--front", type=float, default=0.45, help="스파이더 몸통 가운데에서 고른 연결부 기둥까지(m, +x)")
    ap.add_argument("--side", type=float, default=0.5, help="고른 연결부 다리를 스파이더 옆으로 비킨 거리(m, -y)")
    ap.add_argument("--pick", default="A")
    ap.add_argument("--video", default="", help="현장 용접 영상(왼쪽 현장 보기 · 오른쪽 팔 카메라). 아크 시각을 재고 팔 카메라 쪽을 잘라 둔다")
    ap.add_argument("--reason", default="", help="고른 까닭 한 줄(없으면 '찾은 연결부 · 작업 지시 순서')")
    a = ap.parse_args()

    w, fr = world_frame(a.snap)
    s = a.scale
    prof = fr["profile_mm"] / 1000
    # 지도 프레임(frame_fit.py)은 한쪽 끝부터 A라 부른다. 가르친 코너 이름(corner_service.py DEFAULT_CORNERS)은 반대쪽부터 A다: 코너 이름에 맞춘다
    letters = sorted({j["id"].split("-")[0] for j in fr["joints"]})
    name = dict(zip(letters, reversed(letters)))
    ren = lambda i: "-".join(name.get(x, x) for x in i.split("-"))  # noqa: E731
    J = {ren(j["id"]): np.array(j["at_mm"]) / 1000 for j in fr["joints"]}
    bars = [(ren(b["id"]), b["kind"], np.array(b["a_mm"]) / 1000, np.array(b["b_mm"]) / 1000) for b in fr["bars"]]
    z0 = min(min(b[2][2], b[3][2]) for b in bars) - prof / 2  # 프레임 밑면(작업대 윗면)
    ids = sorted({k.split("-")[0] for k in J})
    tops = {i: J[f"{i}-top"] for i in ids}
    # 실물 프레임의 축: u = 첫 기둥 → 끝 기둥(가로대, 수평), n = 기둥 → 다리 끝(수평, 실물에서 팔 쪽)
    u = tops[ids[-1]] - tops[ids[0]]
    u[2] = 0
    u /= np.linalg.norm(u)
    leg = next(b for b in bars if b[1] == "leg")
    n = leg[3] - leg[2]
    n[2] = 0
    n -= u * (n @ u)
    n /= np.linalg.norm(n)
    hand = np.sign(np.cross(u, n)[2]) or 1.0
    base_real = np.array(w["base_mm"]) / 1000 if w.get("base_mm") else None
    dist = {i: float(np.linalg.norm((J[f"{i}-bottom"] - base_real)[:2])) for i in ids} if base_real is not None else {}

    rows = [json.loads(x) for x in FIXTURE.read_text().splitlines() if x.strip()]
    rest = next(r["payload"] for r in rows if r["topic"].endswith(f"{CELL}/robot/state") and r["t"] >= T_IDLE)
    body = np.array(rest["base"]["position_m"])
    # 트윈: 다리가 스파이더 쪽(-x)으로, 기둥은 스파이더 앞(+x). 실물과 같은 손잡이: (u_t × n_t).z = hand
    n_t = np.array([-1.0, 0, 0])
    u_t = np.array([0, hand, 0])  # (0,1,0) × (-1,0,0) = +z
    pick_bot = J[f"{a.pick}-bottom"]
    anchor = np.array([body[0] + a.front, body[1] - a.side, FLOOR_Z])  # 고른 연결부 기둥 가운데의 바닥 자리

    def place(p):
        d = p - pick_bot
        return anchor + s * (d @ u) * u_t + s * (d @ n) * n_t + np.array([0, 0, s * (p[2] - z0)])

    tb = [{"id": i, "kind": k, "a": place(p).round(4).tolist(), "b": place(q).round(4).tolist()} for i, k, p, q in bars]
    Jt = {k: place(v) for k, v in J.items()}
    bars_t = [(i, k, place(p), place(q)) for i, k, p, q in bars]
    tj = [{"id": k, "kind": "top" if k.endswith("top") else "bottom", "at": v.round(4).tolist()} for k, v in Jt.items()]
    w_t = prof * s
    strokes = {i: strokes_at(Jt, bars_t, ids, i, w_t, 2 * w_t) for i in ids}

    # 시각: 영상의 아크 구간 → 작업 진행률(실행 구간 = 영상 전체)
    wins, dur = (arc_windows(Path(a.video).expanduser()) if a.video else (STROKES_S, DURATION_S))
    if len(wins) != 2:
        print(f"  아크 구간이 둘이 아니다({wins}): 잰 값 {STROKES_S}를 쓴다")
        wins = STROKES_S
    if a.video:
        crop_video(Path(a.video).expanduser())
    tm = lambda v: round(T_RUN0 + (T_RUN1 - T_RUN0) * v / dur)  # noqa: E731

    # 역기구학: 노즐이 스파이더에서 모서리 쪽으로 45° 아래
    ch = chain()
    two = strokes[a.pick][0][0]
    flat = (two - body) * np.array([1, 1, 0])
    want = flat / np.linalg.norm(flat) + np.array([0, 0, -1.0])
    wn = want / np.linalg.norm(want)
    zero = np.zeros(6)
    errs, angs = [], []

    def solve(target, seed):
        q, e, g = ik(ch, body, target, want, seed)
        errs.append(e)
        angs.append(g)
        return q

    seed0 = np.array([math.atan2(flat[1], flat[0]), -0.6, 1.2, 0, 0.6, 0])
    near = solve(two - wn * 0.08, seed0)
    on2 = solve(two, near)
    seg1 = [solve(two + (strokes[a.pick][0][1] - two) * k / 5, on2) for k in range(6)]
    lift = solve(strokes[a.pick][0][1] - wn * 0.07, seg1[-1])
    near2 = solve(two - wn * 0.07, lift)
    seg2 = [solve(two + (strokes[a.pick][1][1] - two) * k / 5, on2) for k in range(6)]
    back = solve(strokes[a.pick][1][1] - wn * 0.1, seg2[-1])

    def pay(qv):
        jt = dict(rest["joints"])
        for nme, v in zip(ARM, qv):
            jt[nme] = round(math.degrees(v), 3)
        out = {"joints": jt, "base": rest["base"]}
        if rest.get("contacts"):
            out["contacts"] = rest["contacts"]
        return out

    (a0, a1), (b0, b1) = wins
    track = [[0, pay(zero)], [T_IDLE, pay(zero)], [T_RUN0, pay(zero)], [tm(a0 - 3.0), pay(near)], [tm(a0 - 0.6), pay(on2)]]
    track += [[tm(a0 + (a1 - a0) * k / 5), pay(q)] for k, q in enumerate(seg1)]
    track += [[tm(a1 + 1.5), pay(lift)], [tm(b0 - 3.0), pay(near2)], [tm(b0 - 0.6), pay(on2)]]
    track += [[tm(b0 + (b1 - b0) * k / 5), pay(q)] for k, q in enumerate(seg2)]
    track += [[tm(b1 + 2.0), pay(back)], [T_RUN1, pay(zero)], [T_DONE, pay(zero)]]
    reason = a.reason or f"로봇 지도에서 연결부 {'·'.join(ids)}를 찾았다 · 작업 지시 순서대로 {a.pick}부터"
    seam_err = max(errs[1:]) * 1000
    body_out = {
        "v": 1,
        "site": SITE,
        "cell": CELL,
        "made_from": {"snap": a.snap, "map_id": w.get("map_id"), "scale": s, "profile_real_mm": fr["profile_mm"], "note": "실물 프레임(로봇 둘러보기 지도)을 s배로 키워 스파이더 옆에 세운 것. 방향은 현장과 같다(다리가 팔 쪽). 치수는 실물 × s"},
        "stand": {"rotate_z_deg": -90, "center_m": [0.17, 0.52]},  # 코너 작업에서 화면이 구조물을 돌려 세우는 각(좌표·궤적은 그대로)
        "frame": {"profile_m": round(w_t, 4), "bars": tb, "joints": tj},
        "targets": [{"id": i, "at": "bottom", "strokes": [[p.round(4).tolist() for p in st] for st in strokes[i]], "real_dist_mm": round(dist[i] * 1000) if dist else None} for i in ids],
        "pick": {"id": a.pick, "at": "bottom", "candidates": ids, "reason": reason},
        "weld_windows": [[round(x / dur, 4), round(y / dur, 4)] for x, y in wins],
        "video": {"url": "/demo/wrist.mp4", "duration_s": round(dur, 2), "arc_s": wins} if (a.video or VIDEO_OUT.exists()) else None,
        "motion": {"cell": CELL, "track": track},
        "ik": {"seam_err_mm_max": round(seam_err, 2), "nozzle_err_deg_max": round(max(angs), 1), "points": len(errs)},
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(body_out, ensure_ascii=False, indent=1) + "\n")
    print(f"냈다: {OUT.relative_to(ROOT)}  배율 {s} · 각재 {w_t * 1000:.0f}mm · 연결부 {ids} · 고름 {a.pick} 아래 마디")
    print(f"  아크 구간(초): {wins} / 영상 {dur:.2f}초 → 진행률 {body_out['weld_windows']}")
    print(f"  역기구학 {len(errs)}점: 위치 오차 최대 {seam_err:.2f}mm · 노즐 방향 오차 최대 {max(angs):.1f}°")
    print(f"  까닭: {reason}")


if __name__ == "__main__":
    main()
