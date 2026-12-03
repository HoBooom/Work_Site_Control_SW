"""데모용: 사각 파이프 토막을 어디에 놓으면 팔이 이음선 전체를 넉넉한 가동범위 안에서 정확히 겨누나 찾는다.

    ~/env_isaaclab/bin/python sim/place_pipe.py            # 또는 uv run --project sim python sim/place_pipe.py

팔 받침은 고정이고 토막만 놓는다. 놓는 자리(x 앞쪽 거리, y 옆, 돌린 각, 받침대 높이)를 바꿔 가며
이음선의 점마다 역기구학(weldsim.best_aim)으로 자세를 푼다. 관절은 한계에서 MARGIN_DEG 안쪽만 쓰게 한다.
"합격" = 모든 점에서 빔이 목표 0.5mm 안, 가림·충돌 없음, 손목 카메라가 점을 봄, 입사각 MAX_INC 이하,
그리고 이음선 전체를 한 자세 계열로 끊김 없이(이웃 점 사이 관절 변화 MAX_JUMP 이하) 따라감(weldsim.seam_ik).
치수·카메라는 어림값(sim/arm/tool.json)이다. 결과: sim/out/place_pipe.json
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

MARGIN_DEG = 15.0   # 관절 한계에서 이만큼 안쪽만 쓴다
MAX_INC = 30.0      # 레이저가 표면 수직에서 이보다 기울면 불합격
MAX_JUMP = 10.0     # 이웃 점(5mm 간격) 사이 관절 변화가 이보다 크면 불합격(손목이 휙 도는 자세)
STANDOFF = 0.06
XS = np.round(np.arange(0.14, 0.301, 0.02), 3)
YS = (-0.06, -0.03, 0.0, 0.03, 0.06)
YAWS = (-30.0, 0.0, 30.0)
ZS = (0.0, 0.04)


def load_scene(x, y=0.0, yaw=0.0, z=0.0):
    """그 자리에 토막을 놓은 MuJoCo 장면과 이음선 정답."""
    root, seams = make_model.scene_pipe(x=x, y=y, yaw_deg=yaw, z=z)
    tag = f"_place_{os.getpid()}"
    make_model.write_xml(make_model.OUT / f"{tag}.xml", root)
    (make_model.OUT / f"{tag}.seam.json").write_text(json.dumps(seams), encoding="utf-8")
    try:
        scene = weldsim.Scene.load(tag)
    finally:
        (make_model.OUT / f"{tag}.xml").unlink()
        (make_model.OUT / f"{tag}.seam.json").unlink()
    return scene, seams


def check(place):
    x, y, yaw, z = place
    weldsim.LIMIT_MARGIN = np.radians(MARGIN_DEG)
    scene, seams = load_scene(x, y, yaw, z)
    rows, jump = weldsim.seam_ik(scene, seams["butt_top"][::5], STANDOFF)
    if not rows:
        return {"x": x, "y": y, "yaw": yaw, "z": z, "pass": False, "n_good": 0, "n": 11, "jump_deg": None,
                "max_miss_mm": None, "max_inc_deg": None, "min_margin_deg": None, "q_deg": []}
    good = [a.ok and a.spot_visible and a.incidence_deg <= MAX_INC for a in rows]
    return {
        "x": x, "y": y, "yaw": yaw, "z": z,
        "pass": all(good) and jump <= MAX_JUMP, "n_good": int(sum(good)), "n": len(rows),
        "jump_deg": round(jump, 2),
        "max_miss_mm": round(max(a.miss_mm for a in rows), 3),
        "max_inc_deg": round(max(a.incidence_deg for a in rows), 1),
        "min_margin_deg": round(min(a.limit_margin_deg for a in rows), 1),
        "q_deg": [np.degrees(a.q).round(2).tolist() for a in rows],
    }


def main() -> None:
    places = list(itertools.product(XS.tolist(), YS, YAWS, ZS))
    with ProcessPoolExecutor(max_workers=min(16, os.cpu_count() or 4)) as ex:
        res = list(ex.map(check, places))
    out = HERE / "out" / "place_pipe.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"margin_deg": MARGIN_DEG, "max_inc_deg": MAX_INC, "results": res}, indent=1),
                   encoding="utf-8")
    print(f"관절 여유 {MARGIN_DEG:.0f}°, 입사각 {MAX_INC:.0f}° 이하, 카메라가 점을 봄. 이음선 점 {res[0]['n']}개\n")
    for z in ZS:
        for yaw in YAWS:
            print(f"받침대 높이 {z * 1000:.0f}mm, 돌린 각 {yaw:+.0f}°   (O 합격, 숫자 = 합격한 점 수)")
            print("  y\\x(mm) " + " ".join(f"{x * 1000:4.0f}" for x in XS))
            for y in YS:
                cells = []
                for x in XS.tolist():
                    r = next(r for r in res if (r["x"], r["y"], r["yaw"], r["z"]) == (x, y, yaw, z))
                    cells.append("   O" if r["pass"] else f"{r['n_good']:4d}")
                print(f"  {y * 1000:+6.0f}  " + " ".join(cells))
            print()
    ok = [r for r in res if r["pass"]]
    if ok:
        best = max(ok, key=lambda r: (r["min_margin_deg"], -r["max_inc_deg"]))
        print(f"합격 {len(ok)}/{len(res)}. 여유가 가장 큰 자리: x {best['x'] * 1000:.0f}mm, y {best['y'] * 1000:+.0f}mm, "
              f"{best['yaw']:+.0f}°, 받침대 {best['z'] * 1000:.0f}mm → 관절 여유 {best['min_margin_deg']}°, "
              f"입사각 최대 {best['max_inc_deg']}°, 이웃 점 사이 관절 변화 최대 {best['jump_deg']}°")
    print(f"자세한 값 → {out}")


if __name__ == "__main__":
    main()
