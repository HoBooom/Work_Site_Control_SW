"""데모용: 연결핀을 어디에 놓고 밴드 오른쪽 이음 원의 어느 호를 용접하면, 팔이 넉넉한 가동범위 안에서 끊김 없이 정확히 겨누나.

    ~/env_isaaclab/bin/python sim/place_pin.py

핀은 팔 앞에 가로(y축)로 눕히고(밴드가 바닥에 닿는다), 놓는 자리(x, y, 돌린 각)와 호(시작·끝 각)를 바꿔 가며
호 위 2° 간격 점마다 이어서 자세를 푼다(weldsim.seam_ik). 각도는 원 위쪽이 0°, 팔 쪽이 음수.
"합격" = 모든 점이 빔 0.5mm 안, 가림·충돌 없음, 손목 카메라가 점을 봄, 입사각 30° 이하, 관절 한계에서 15° 안쪽,
이웃 점(2°) 사이 관절 변화 MAX_JUMP 이하. 밴드 오른쪽 이음(카메라가 있는 쪽)만 본다(왼쪽은 손목을 거의 끝까지 돌려야 한다).
치수·카메라는 어림값. 결과: sim/out/place_pin.json
"""

from __future__ import annotations

import itertools
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import make_model  # noqa: E402
import weldsim  # noqa: E402

MARGIN_DEG = 15.0
MAX_INC = 30.0
MAX_JUMP = 8.0     # 2° 사이. 관 둘레를 60mm 거리에서 돌면 끝단이 크게 움직여 2°에 관절 4° 안팎은 정상
STANDOFF = 0.06
SEAM = "collar_right"
ARCS = ((-60, 0), (-48, 12), (-72, -12), (-42, 18), (-72, 18))
XS = (0.20, 0.22, 0.24, 0.26, 0.28, 0.30)
YS = (-0.04, 0.0, 0.04)
YAWS = (-20.0, 0.0, 20.0)


def load_scene(x, y=0.0, yaw=0.0):
    root, seams = make_model.scene_pin(x=x, y=y, yaw_deg=yaw)
    tag = f"_pin_{os.getpid()}"
    make_model.write_xml(make_model.OUT / f"{tag}.xml", root)
    (make_model.OUT / f"{tag}.seam.json").write_text(json.dumps(seams), encoding="utf-8")
    try:
        scene = weldsim.Scene.load(tag)
    finally:
        (make_model.OUT / f"{tag}.xml").unlink()
        (make_model.OUT / f"{tag}.seam.json").unlink()
    return scene, seams


def arc_points(seams, a0, a1, step=2):
    pts = {round(p["deg"]): p for p in seams[SEAM]}
    return [pts[d] for d in range(a0, a1 + 1, step)]


def check(job):
    (x, y, yaw), (a0, a1) = job
    weldsim.LIMIT_MARGIN = np.radians(MARGIN_DEG)
    scene, seams = load_scene(x, y, yaw)
    rows, jump = weldsim.seam_ik(scene, arc_points(seams, a0, a1), STANDOFF)
    base = {"x": x, "y": y, "yaw": yaw, "arc": [a0, a1]}
    if not rows:
        return {**base, "pass": False, "n_good": 0}
    good = [a.ok and a.spot_visible and a.incidence_deg <= MAX_INC for a in rows]
    return {**base, "pass": all(good) and jump <= MAX_JUMP, "n_good": int(sum(good)), "n": len(rows),
            "jump_deg": round(jump, 2), "max_inc_deg": round(max(a.incidence_deg for a in rows), 1),
            "min_margin_deg": round(min(a.limit_margin_deg for a in rows), 1)}


def main() -> None:
    places = list(itertools.product(XS, YS, YAWS))
    jobs = list(itertools.product(places, ARCS))
    with ProcessPoolExecutor(max_workers=min(18, os.cpu_count() or 4)) as ex:
        res = list(ex.map(check, jobs, chunksize=2))
    out = HERE / "out" / "place_pin.json"
    out.write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(f"밴드 오른쪽 이음. 관절 여유 {MARGIN_DEG:.0f}°, 입사각 {MAX_INC:.0f}° 이하, 카메라가 점을 봄, 끊김 없음\n")
    for arc in ARCS:
        sub = [r for r in res if tuple(r["arc"]) == arc]
        ok = [r for r in sub if r["pass"]]
        print(f"호 {arc[0]:+d}° ~ {arc[1]:+d}° ({arc[1] - arc[0]}°, 길이 {np.radians(arc[1] - arc[0]) * 21.35:.0f}mm): "
              f"합격 {len(ok)}/{len(sub)}")
        for yaw in YAWS:
            print(f"  돌린 각 {yaw:+.0f}°   y\\x(mm) " + " ".join(f"{x * 1000:4.0f}" for x in XS))
            for y in YS:
                cells = []
                for x in XS:
                    r = next(r for r in sub if (r["x"], r["y"], r["yaw"]) == (x, y, yaw))
                    cells.append("   O" if r["pass"] else f"{r['n_good']:4d}")
                print(f"                {y * 1000:+5.0f}   " + " ".join(cells))
        print()
    print(f"자세한 값 → {out}")


if __name__ == "__main__":
    main()
