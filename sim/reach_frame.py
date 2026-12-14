"""막대 끝단으로 알루미늄 프레임 연결부의 이음선에 닿을 수 있나, 둘러보기가 막대로 부딪히지 않나 잰다(ADR 0034).

    uv run --project sim python sim/reach_frame.py                  # 닿는 범위 표(팔 ↔ 프레임 거리 d, B 마디 옆 자리 y_b)
    uv run --project sim python sim/reach_frame.py --scan           # 둘러보기 계획(arm_scan.plan)이 작업대·프레임과 부딪히나
    uv run --project sim python sim/reach_frame.py --json out.json  # 표를 파일로도

"닿음" = 막대 끝이 이음선 점에서 0.5mm 안, 막대가 그 점까지 가리지 않고, 팔·캡·막대가 아무것과도 부딪히지 않고, 막대가 모서리 이등분선에서
MAX_TILT 안. 관절은 한계 3° 안쪽까지. 카메라는 두 자리를 본다: 모델의 옛 자리(camera)와 옮긴 자리 어림(camera_rod, tool.json).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import mujoco
import numpy as np

import make_model
from reach import load_temp
from weldsim import TOOL, best_aim

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools" / "arm-bridge"))
import arm_scan  # noqa: E402

MAX_TILT = 40.0       # 막대와 모서리 이등분선 사이(45°면 막대가 한 면에 눕는다)
SAMPLES = (0, 5, 10, 15, 20)   # 이음선 21점(1mm 간격) 가운데 재는 점
DS = (0.20, 0.25, 0.30, 0.35)
YBS = (-0.30, -0.20, -0.10, 0.0, 0.10, 0.20)
REST_SIM = (0.0, -95.0, 85.0, 60.0, 0.0)          # sim/bridge.py REST
HOME_REAL = (-27.7, -73.5, 43.6, 92.1, 2.6)        # 실물 둘러보기 시작 자세(2026-12-10 175355)


def rod_camera(scene, cam: dict):
    """tool.json의 카메라 항목(끝단 좌표 mm, 돌림)을 지금 자세의 세계 (눈, 축 열)로."""
    q = make_model._quat_mul(make_model._axis_quat("z", cam["roll_deg"]), make_model._axis_quat("y", -cam["toe_in_deg"]))
    rc = np.zeros(9)
    mujoco.mju_quat2Mat(rc, np.array(q, float))
    hb = scene.head_body
    R = scene.data.xmat[hb].reshape(3, 3)
    eye = scene.data.xpos[hb] + R @ (np.array(cam["pos_mm"]) * 1e-3)
    return eye, R @ rc.reshape(3, 3)


def seam_report(scene, name: str, reach: float) -> dict:
    pts = scene.seams[name]
    rows, warm = [], None
    for i in SAMPLES:
        pt = pts[i]
        aim = best_aim(scene, pt["p"], pt["n"], standoff=reach, warm=warm)
        good = aim.ok and aim.incidence_deg <= MAX_TILT
        warm = aim.q if aim.ok else None
        seen_rod = False
        if good:
            scene.set_pose(aim.q)
            eye, rot = rod_camera(scene, TOOL["camera_rod"])
            c = TOOL["camera_rod"]
            seen_rod = scene.sees(pt["p"], eye, rot, c["fovy_deg"], (c["width"], c["height"]))
        rows.append({"s_mm": i, "ok": bool(good), "tilt_deg": round(aim.incidence_deg, 1), "miss_mm": round(aim.miss_mm, 2),
                     "collision": bool(aim.collision), "blocked": bool(aim.blocked), "margin_deg": round(aim.limit_margin_deg, 1),
                     "seen_old_cam": bool(good and aim.spot_visible), "seen_rod_cam": bool(seen_rod),
                     "q_deg": np.degrees(aim.q).round(1).tolist()})
    ok = [r for r in rows if r["ok"]]
    return {"n": len(rows), "ok": len(ok), "tilt_mean": round(float(np.mean([r["tilt_deg"] for r in ok])), 1) if ok else None,
            "seen_old": sum(r["seen_old_cam"] for r in ok), "seen_rod": sum(r["seen_rod_cam"] for r in ok), "rows": rows}


def reach_table(nodes=("A", "B", "C")) -> dict:
    out = {}
    print(f"막대 끝을 이음선에 댄다(0mm). 이등분선에서 {MAX_TILT:.0f}° 안. 칸 = 닿는 점/잰 점 · 기울기 평균 · 카메라가 보는 점(옛 자리/옮긴 자리)\n")
    for d in DS:
        for yb in YBS:
            root, seams = make_model.scene_frame(d=d, y_b=yb)
            scene = load_temp(root, seams)
            reach = scene.tip_reach()
            key = f"d{d:.2f}_y{yb:+.2f}"
            out[key] = {}
            print(f"[d = {d * 1000:.0f}mm, B 마디 y = {yb * 1000:+.0f}mm]")
            for name, meta in seams["candidates"].items():
                if meta["node"] not in nodes or "_top_" in name and meta["node"] != "B":
                    continue
                if meta["blocked_by"]:
                    continue
                r = seam_report(scene, name, reach)
                out[key][name] = r
                cell = f"{r['ok']}/{r['n']}"
                if r["ok"]:
                    cell += f" · {r['tilt_mean']:4.1f}° · 봄 {r['seen_old']}/{r['seen_rod']}"
                print(f"  {name:12s} {cell}")
            print()
    return out


def scan_check(presets=("around", "refind", "chase", "sparse"), step_deg: float = 2.0) -> dict:
    """둘러보기 계획의 자세와 그 사이 길(관절 직선, step_deg마다)에서 부딪힘·막대 끝 높이. 작업대만 있을 때와 프레임(기본 자리)이 있을 때."""
    out = {}
    scenes = {"작업대만": make_model.scene_frame(d=3.0), "프레임": make_model.scene_frame()}
    for label, (root, seams) in scenes.items():
        scene = load_temp(root, seams)
        m, dd = scene.model, scene.data
        for q0name, q0 in (("가상 쉬는 자세", REST_SIM), ("실물 시작 자세", HOME_REAL)):
            for preset in presets:
                steps = arm_scan.plan(list(q0), preset)
                hits, min_tip, worst, path = set(), 9.0, None, []
                prev = np.array(steps[0][1], float)
                for ring, q, _ in steps:
                    q = np.array(q, float)
                    n = max(1, int(np.ceil(np.abs(q - prev).max() / step_deg)))
                    for s in np.linspace(0, 1, n + 1)[1:]:
                        path.append((ring, prev + (q - prev) * s))
                    prev = q
                for ring, q in path:
                    scene.set_pose(np.radians(q))
                    z = float(dd.site_xpos[scene.tip_site][2])
                    if z < min_tip:
                        min_tip, worst = z, (ring, q.round(1).tolist())
                    for c in dd.contact[: dd.ncon]:
                        a, b = m.geom(c.geom1).name or f"#{c.geom1}", m.geom(c.geom2).name or f"#{c.geom2}"
                        hits.add((ring, tuple(sorted((a, b)))))
                rings = sorted({h[0] for h in hits})
                pairs = sorted({h[1] for h in hits})
                key = f"{label}/{q0name}/{preset}"
                out[key] = {"poses": len(path), "collisions": len(hits), "rings": rings, "pairs": [list(p) for p in pairs][:8],
                            "min_tip_z_mm": round(min_tip * 1000, 1), "lowest": worst}
                print(f"{key:30s} 길 {len(path):4d}곳 · 부딪힘 {'없음' if not hits else f'{len(hits)}건 {rings} {pairs[:3]}'} · 막대 끝 가장 낮은 높이 {min_tip * 1000:6.1f}mm {worst[0]}")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--scan", action="store_true", help="둘러보기 부딪힘 검사만")
    ap.add_argument("--json", type=Path, help="결과를 이 파일로도 쓴다")
    a = ap.parse_args()
    res = {"scan": scan_check()} if a.scan else {"reach": reach_table()}
    if a.json:
        a.json.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
