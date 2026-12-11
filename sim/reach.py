"""가상 팔이 두 과제의 이음선을 어디까지, 어떤 각도로 겨눌 수 있는지 잰다.

    uv run --project sim python sim/reach.py

작업물을 팔에서 떨어진 거리(x)를 바꿔 가며 놓고, 이음선의 점마다 자세를 풀어 본다.
"닿음"은 빔이 목표에서 0.5mm 안이고 가림·충돌이 없는 경우다. 관절은 한계에서 3° 안쪽까지만 쓴다.
"""

from __future__ import annotations

import json

import numpy as np

import make_model
from weldsim import MODEL_DIR, Scene, best_aim

STANDOFF = 0.06
GOOD_INCIDENCE = 30.0  # 이보다 비스듬하면 용접 흉내로 보기 어렵다고 둔 기준


def load_temp(root, seams) -> Scene:
    make_model.write_xml(MODEL_DIR / "_reach.xml", root)
    (MODEL_DIR / "_reach.seam.json").write_text(json.dumps(seams), encoding="utf-8")
    try:
        return Scene.load("_reach")
    finally:
        (MODEL_DIR / "_reach.xml").unlink()
        (MODEL_DIR / "_reach.seam.json").unlink()


def sweep(scene: Scene, seam: list):
    rows, warm = [], None
    for pt in seam:
        aim = best_aim(scene, pt["p"], pt["n"], STANDOFF, warm=warm)
        warm = aim.q if aim.ok else None
        rows.append((pt.get("deg", pt.get("s")), aim))
    return rows


def longest_run(keys, flags):
    """연속으로 True인 가장 긴 구간의 (시작, 끝)."""
    best, start = None, None
    for key, flag in list(zip(keys, flags)) + [(None, False)]:
        if flag and start is None:
            start = key
        if not flag and start is not None:
            if best is None or last - start > best[1] - best[0]:
                best = (start, last)
            start = None
        last = key
    return best


def main() -> None:
    print(f"레이저 끝과 표면 거리 {STANDOFF * 1000:.0f} mm. 각도는 원 위쪽이 0°, 팔 쪽이 음수.\n")
    for seam, label in (("collar_right", "밴드 오른쪽 이음 원(카메라가 있는 쪽)"), ("collar_left", "밴드 왼쪽 이음 원")):
        print(f"연결핀(가로로 눕힘), {label}")
        print("  거리x(mm)  입사각 30° 이내로 닿는 호   그중 카메라가 점을 보는 호   손목 회전(도)")
        for x in (0.16, 0.20, 0.24, 0.28, 0.32):
            root, seams = make_model.scene_pin(x=x)
            rows = sweep(load_temp(root, seams), seams[seam][::3])
            keys = [k for k, _ in rows]
            near = [a.ok and a.incidence_deg <= GOOD_INCIDENCE for _, a in rows]
            good = longest_run(keys, near)
            seen = longest_run(keys, [n and a.spot_visible for n, (_, a) in zip(near, rows)])
            fmt = lambda r: f"{r[0]:+5.0f} ~ {r[1]:+5.0f} ({r[1] - r[0]:3.0f}°)" if r else "없음".ljust(19)
            rolls = [int(round(np.degrees(a.q[4]))) for n, (_, a) in zip(near, rows) if n and a.spot_visible]
            span = f"{min(rolls):+d} ~ {max(rolls):+d}" if rolls else "-"
            print(f"  {x * 1000:7.0f}    {fmt(good)}       {fmt(seen)}         {span}")
        print()

    print("사각 파이프 맞대기, 윗면 직선 이음(길이 50 mm)")
    print("  거리x(mm)  닿는 점   입사각 평균  가장 큰 입사각  카메라가 점을 봄")
    for x in (0.16, 0.20, 0.24, 0.28, 0.32):
        root, seams = make_model.scene_pipe(x=x)
        rows = sweep(load_temp(root, seams), seams["butt_top"][::5])
        oks = [a for _, a in rows if a.ok]
        if not oks:
            print(f"  {x * 1000:7.0f}    0/{len(rows)}")
            continue
        inc = np.array([a.incidence_deg for a in oks])
        print(f"  {x * 1000:7.0f}    {len(oks)}/{len(rows)}     {inc.mean():6.1f}°     {inc.max():6.1f}°        "
              f"{sum(a.spot_visible for a in oks)}/{len(oks)}")


if __name__ == "__main__":
    main()
