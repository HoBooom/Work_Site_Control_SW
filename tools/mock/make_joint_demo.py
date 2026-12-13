"""프레임 연결부 데모(ADR 0043)의 트윈 자료를 만든다: 스파이더 크기로 키운 철구조물, 연결부 A·B·C의 용접선, 스파이더 팔이 C를 용접하는 관절 궤적.

로봇이 실물에서 찾은 알루미늄 프레임(둘러보기 지도의 world.frame, 떠 둔 화면 data/snaps/<이름>)을 그대로 본떠
스파이더 앞 바닥에 s배로 세운다. 다리는 스파이더 반대쪽으로 뻗고, 기둥 앞면이 스파이더를 본다.
스파이더는 제자리에 서서(몸통 고정) 팔만 움직여 C 기둥 앞면의 짧은 세로 용접선을 따라간다. 관절 각은 여기서 역기구학으로 푼다.
결과 digital-twin/demo/frame-joints.json 은 서버 Mock(관절 궤적)과 화면(구조물·이름표·용접선)이 함께 읽는다.

  uv run --with numpy --with scipy python tools/mock/make_joint_demo.py [--snap frame-demo] [--scale 2]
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
# 시간(Mock 운동 시각 ms, tools/mock/sites.json의 motion과 같다): 대기 500, 실행 2000→8000, 끝 9500
T_IDLE, T_RUN0, T_RUN1, T_DONE = 500, 2000, 8000, 9500
T_NEAR, T_SEAM0, T_SEAM1, T_BACK = 3000, 3600, 7200, 7600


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
    ap.add_argument("--scale", type=float, default=3.0, help="실물 프레임을 몇 배로 키워 스파이더 앞에 세우나")
    ap.add_argument("--front", type=float, default=0.5, help="스파이더 몸통 가운데에서 고른 연결부 기둥 앞면까지(m, +x)")
    ap.add_argument("--side", type=float, default=0.35, help="고른 연결부를 스파이더 옆으로 비킨 거리(m, +y). 위에서 볼 때 몸통에 가리지 않게")
    ap.add_argument("--pick", default="C")
    ap.add_argument("--reason", default="", help="고른 까닭 한 줄(없으면 '찾은 연결부 · 작업 지시 순서')")
    a = ap.parse_args()

    w, fr = world_frame(a.snap)
    s = a.scale
    prof = fr["profile_mm"] / 1000
    J = {j["id"]: np.array(j["at_mm"]) / 1000 for j in fr["joints"]}
    bars = [(b["id"], b["kind"], np.array(b["a_mm"]) / 1000, np.array(b["b_mm"]) / 1000) for b in fr["bars"]]
    z0 = min(min(b[2][2], b[3][2]) for b in bars) - prof / 2  # 프레임 밑면(작업대 윗면)
    ids = sorted({k.split("-")[0] for k in J})
    tops = {i: J[f"{i}-top"] for i in ids}
    # 실물 프레임의 축: u = 첫 기둥 → 끝 기둥(위 가로대, 수평), n = 기둥 → 다리 끝(수평)
    u = tops[ids[-1]] - tops[ids[0]]
    u[2] = 0
    u /= np.linalg.norm(u)
    leg = next(b for b in bars if b[1] == "leg")
    n = leg[3] - leg[2]
    n[2] = 0
    n -= u * (n @ u)
    n /= np.linalg.norm(n)
    hand = np.sign(np.cross(u, n)[2])
    # 실물 팔 밑동에서 연결부까지(고른 까닭에 쓴다)
    base_real = np.array(w["base_mm"]) / 1000 if w.get("base_mm") else None
    dist = {i: float(np.linalg.norm((tops[i] - base_real)[:2])) for i in ids} if base_real is not None else {}

    rows = [json.loads(x) for x in FIXTURE.read_text().splitlines() if x.strip()]
    rest = next(r["payload"] for r in rows if r["topic"].endswith(f"{CELL}/robot/state") and r["t"] >= T_IDLE)
    body = np.array(rest["base"]["position_m"])
    # 트윈: 스파이더는 +x를 본다. 기둥 앞면이 스파이더 쪽(-x), 다리는 +x로. 실물과 같은 손잡이(거울상 아님)
    n_t = np.array([1.0, 0, 0])
    u_t = np.array([0, -(hand or 1.0), 0])  # (u × n).z 의 부호를 실물과 같게: (0,-1,0) × (1,0,0) = +z
    pick_top = tops[a.pick]
    anchor = np.array([body[0] + a.front + s * prof / 2, body[1] + a.side, FLOOR_Z])  # 고른 연결부 기둥 가운데의 바닥 자리

    def place(p):
        d = p - pick_top
        return anchor + s * (d @ u) * u_t + s * (d @ n) * n_t + np.array([0, 0, s * (p[2] - z0)])

    tb = [{"id": i, "kind": k, "a": place(p).round(4).tolist(), "b": place(q).round(4).tolist()} for i, k, p, q in bars]
    tj = [{"id": k, "kind": "top" if k.endswith("top") else "bottom", "at": place(v).round(4).tolist()} for k, v in J.items()]
    w_t = prof * s
    seams = {}
    for i in ids:
        top = place(tops[i])
        face = top - n_t * (w_t / 2 + 0.004)  # 기둥 앞면(스파이더 쪽) 조금 앞
        seams[i] = [(face - [0, 0, w_t / 2 + 0.012]).round(4).tolist(), (face - [0, 0, w_t / 2 + 0.012 + 0.11]).round(4).tolist()]

    # 역기구학: 노즐이 기둥 앞면을 향해(+x) 20° 아래로
    ch = chain()
    want = np.array([1.0, 0, -0.36])
    a0, a1 = np.array(seams[a.pick][0]), np.array(seams[a.pick][1])
    zero = np.zeros(6)
    near, e_near, _ = ik(ch, body, a0 - want / np.linalg.norm(want) * 0.07, want, np.array([0, -0.6, 1.2, 0, 0.6, 0]))
    path, errs, angs = [], [], []
    q = near
    for k in range(9):
        t = a0 + (a1 - a0) * k / 8
        q, e, g = ik(ch, body, t, want, q)
        path.append(q)
        errs.append(e)
        angs.append(g)
    back, _, _ = ik(ch, body, a1 - want / np.linalg.norm(want) * 0.08, want, path[-1])

    def pay(qv):
        jt = dict(rest["joints"])
        for nme, v in zip(ARM, qv):
            jt[nme] = round(math.degrees(v), 3)
        out = {"joints": jt, "base": rest["base"]}
        if rest.get("contacts"):
            out["contacts"] = rest["contacts"]
        return out

    track = [[0, pay(zero)], [T_IDLE, pay(zero)], [T_RUN0, pay(zero)], [T_NEAR, pay(near)]]
    for k, qv in enumerate(path):
        track.append([round(T_SEAM0 + (T_SEAM1 - T_SEAM0) * k / 8), pay(qv)])
    track += [[T_BACK, pay(back)], [T_RUN1, pay(back * 0.4)], [T_DONE, pay(zero)]]  # 물러나 쉬는 자세로
    span = T_RUN1 - T_RUN0
    reason = a.reason or f"로봇 지도에서 연결부 {'·'.join(ids)}를 찾았다 · 작업 지시 순서대로 {a.pick}부터"
    body_out = {
        "v": 1,
        "site": SITE,
        "cell": CELL,
        "made_from": {"snap": a.snap, "map_id": w.get("map_id"), "scale": s, "profile_real_mm": fr["profile_mm"], "note": "실물 프레임(로봇 둘러보기 지도)을 s배로 키워 스파이더 앞에 세운 것. 치수는 실물 × s"},
        "frame": {"profile_m": round(w_t, 4), "bars": tb, "joints": tj},
        "targets": [{"id": i, "seam": seams[i], "real_dist_mm": round(dist[i] * 1000) if dist else None} for i in ids],
        "pick": {"id": a.pick, "candidates": ids, "reason": reason},
        "weld_window": [round((T_SEAM0 - T_RUN0) / span, 3), round((T_SEAM1 - T_RUN0) / span, 3)],
        "motion": {"cell": CELL, "track": track},
        "ik": {"seam_err_mm_max": round(max(errs) * 1000, 2), "nozzle_err_deg_max": round(max(angs), 1), "approach_err_mm": round(e_near * 1000, 2)},
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(body_out, ensure_ascii=False, indent=1) + "\n")
    print(f"냈다: {OUT.relative_to(ROOT)}  배율 {s} · 각재 {w_t * 1000:.0f}mm · 연결부 {ids} · 고름 {a.pick}")
    print(f"  역기구학: 용접선 위치 오차 최대 {body_out['ik']['seam_err_mm_max']}mm · 노즐 방향 오차 최대 {body_out['ik']['nozzle_err_deg_max']}° · 다가가기 {body_out['ik']['approach_err_mm']}mm")
    print(f"  까닭: {reason}")


if __name__ == "__main__":
    main()
