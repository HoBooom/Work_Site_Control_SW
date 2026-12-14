"""서지 않고 지나며 찍는 둘러보기(ADR 0032)를 가상 팔로 잰다: 서서 찍은 지도와 무엇이 달라지나.

가상 팔은 실물과 같은 계획(arm_scan.plan)으로 돈다. 지나며 찍는 줄은 사다리꼴 빠르기로 돌고, 영상은 30장/초 눈금에서 찍힌다.
실물에서 생길 어긋남을 넣는다: lag_ms(영상이 찍힌 때보다 관절 각을 늦게 읽는다), jitter_ms(그 차이가 시점마다 흔들린다).
지도(ReconWorld, 가상 대응점·깊이)가 그 어긋남을 스스로 풀어야 한다(recon.time_offset).

가상 팔이 못 보는 것: 영상 번짐, 줄 단위 셔터(대응점이 기하로 만든 값이라 영상이 흐려도 그대로다). 그것은 실물 영상으로 따로 잰다.

  uv run --project sim --with scipy python reality/exp/eval_sweep.py              # 표 + data/sweep/eval.json
  uv run --project sim --with scipy python reality/exp/eval_sweep.py --only stop,sweep-lag60
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "reality"))
sys.path.insert(0, str(ROOT / "tools" / "arm-bridge"))
sys.path.insert(0, str(ROOT / "sim"))

CLUTTER = [  # sim/bridge.py CLUTTER와 같다
    ("cyl", (0.02, 0.035, 0), (0.13, 0.22, 0.035)),
    ("box", (0.03, 0.04, 0.025), (0.10, -0.24, 0.025)),
    ("box", (0.02, 0.02, 0.06), (0.32, 0.24, 0.06)),
]
FRAME_S = 1.0 / 30.0


def sim_scan(preset: str = "around", motion: str = "stop", deg_s: float = 15.0, lag_ms: float = 0.0, jitter_ms: float = 0.0,
             seed: int = 0, dense_sweep: bool = False):
    """가상 팔의 둘러보기 시점들(arm/view와 같은 꼴) + 놓인 자리 + 정보(걸릴 시간 어림, 작업물 정답 자리).
    dense_sweep: refind처럼 20°마다 서던 줄을, 지나며 찍을 때는 10°마다 찍는다(서지 않으니 시점이 늘어도 팔 시간은 같다)"""
    import mujoco
    from PIL import Image

    import arm_scan as S
    from demo_scene import DemoScene
    from perceive import quat_xyzw
    from world import BasePlace, encode_depth_mm

    ds = DemoScene("scene_pin")
    kinds = {"cyl": mujoco.mjtGeom.mjGEOM_CYLINDER, "box": mujoco.mjtGeom.mjGEOM_BOX}
    ds.clutter = [(kinds[k], s, p, (0.5, 0.5, 0.5, 1)) for k, s, p in CLUTTER]
    place = BasePlace.load("weld-lab", "arm-1")
    q0 = [0.0, -42.5, 40.2, 92.0, 0.0]
    steps = S.plan(q0, preset)
    if dense_sweep and motion == "sweep":
        steps = densify_runs(S, steps)
    rn = S.runs(steps) if motion == "sweep" else {}
    total = sum(1 for s in steps if s[2])
    rng = np.random.default_rng(seed)
    out: list[dict] = []

    def shot(q_img, ring, last, q_rep=None, rate=None):
        ds.set_pose(np.radians(q_img))
        rgb, depth = ds.render(), ds.render_depth()
        eye, R = ds.cam_pose()
        b = io.BytesIO()
        Image.fromarray(rgb).save(b, "JPEG", quality=90)
        v = {"scan_id": "scan-t", "seq": len(out), "total": total, "last": last, "ring": ring,
             "joints_deg": S.joints_dict(q_img if q_rep is None else q_rep), "frame_size": [rgb.shape[1], rgb.shape[0]],
             "jpeg": base64.b64encode(b.getvalue()).decode(), "depth_png": encode_depth_mm(depth * 1000.0),
             "camera": {"position_mm": place.to_site(eye * 1000.0)[0].tolist(), "orientation_xyzw": quat_xyzw(place.R @ R), "fov_deg": 60.0}}
        if rate is not None:
            v["motion"], v["joint_rate_deg_s"] = "sweep", S.joints_dict(rate)
        out.append(v)

    k = 0
    while k < len(steps):
        ring, q, view = steps[k]
        if k in rn:
            j = rn[k]
            qs = [s[1] for s in steps[k:j + 1]]
            d = 1.0 if qs[-1][0] > qs[0][0] else -1.0
            T, at = S.sweep_profile(qs[-1][0] - qs[0][0], deg_s)
            phase = float(rng.uniform(0, FRAME_S))
            shot(qs[0], ring, False)
            for qk in qs[1:-1]:
                t_cross = S.crossing_time(at, T, abs(qk[0] - qs[0][0]) - S.SWEEP_EARLY_DEG)
                t_img = phase + np.ceil((t_cross - phase) / FRAME_S) * FRAME_S          # 그 각을 지난 뒤의 첫 영상
                t_rep = t_img + (lag_ms + float(rng.normal(0, jitter_ms))) / 1000.0     # 관절 각은 그보다 늦게 읽힌다
                pan = lambda t: qs[0][0] + d * at(t)[0]  # noqa: E731
                shot([pan(t_img)] + qk[1:], ring, False, q_rep=[pan(t_rep)] + qk[1:], rate=[d * at(t_rep)[1], 0.0, 0.0, 0.0, 0.0])
            shot(qs[-1], ring, j == len(steps) - 1)
            k = j + 1
            continue
        if view:
            shot(q, ring, k == len(steps) - 1)
        k += 1
    info = {"views": total, "scan_s": round(S.estimate_s(steps, motion, deg_s), 1)}
    return out, place, info


def densify_runs(S, steps):
    """같은 고리에서 밑동이 20° 떨어진 이웃 시점 사이에 하나씩 더 넣는다"""
    out = []
    for a, b in zip(steps, steps[1:] + [None]):
        out.append(a)
        if b is not None and a[2] and b[2] and a[0] == b[0] and a[0] != "home" and abs(abs(b[1][0] - a[1][0]) - 20.0) < 0.01 and a[1][1:] == b[1][1:]:
            out.append((a[0], [0.5 * (a[1][0] + b[1][0])] + list(a[1][1:]), True))
    return out


def build(views, place, time_fix: bool = True):
    import recon_map as RM

    wb = RM.ReconWorld(place, RM.SimMatcher(), mono=RM.SimDepth(), log=lambda *a: None)
    wb.time_fix = time_fix
    t0 = time.time()
    for v in views:
        wb.add(v)
    body = wb.message("ready")
    return wb, body, time.time() - t0


def score(wb, body, place, info, ref=None) -> dict:
    """정답(가상 장면)과 견준 값. ref(서서 찍은 지도의 score)가 있으면 그것과의 차이도"""
    rep = wb.report
    objs = body.get("objects") or []
    # 가운데 = 윤곽을 싼 네모의 가운데(꼭짓점 평균은 꼭짓점 수에 따라 몇 mm 흔들린다)
    fps = [place.to_base(np.array(o["footprint_mm"]))[:, :2] for o in objs]
    cents = [0.5 * (f.min(0) + f.max(0)) for f in fps]
    pos, hgt = [], []
    for kind, size, p in CLUTTER:
        d = [float(np.linalg.norm(c - np.array(p[:2]) * 1000.0)) for c in cents] or [999.0]
        i = int(np.argmin(d))
        pos.append(d[i])
        hgt.append(abs(objs[i]["height_mm"] - size[2 if kind == "box" else 1] * 2000.0) if objs else 999.0)
    tgt = next((c for c, o in zip(cents, objs) if o["kind"] == "target"), None)
    look = wb.look_message()
    P = wb.final["P"]
    desk = P[(np.hypot(P[:, 0], P[:, 1]) < 400) & (np.abs(P[:, 2]) < 6)]
    vr = rep.get("view_refine") or {}
    out = {"views": len(wb.frames), "objects": len(objs),
           "epi_px": rep.get("sampson_px"), "epi_px_refined": (vr.get("sampson_px") or [None, None])[-1] if isinstance(vr.get("sampson_px"), list) else vr.get("sampson_px"),
           "table_z_mm": round(float(rep["table"]["z_mm"]), 2), "table_tilt_deg": round(float(rep["table"]["tilt_deg"]), 2),
           "desk_std_mm": round(float(np.std(desk[:, 2])), 2) if len(desk) else None,
           "clutter_pos_mm": [round(v, 1) for v in pos], "clutter_height_mm": [round(v, 1) for v in hgt],
           "target_xy_mm": None if tgt is None else [round(float(v), 1) for v in tgt],
           "look": look.get("status"), "look_joints": look.get("joints_deg"), "time_offset": rep.get("time_offset"), "scan_s": info["scan_s"]}
    if ref is not None and ref.get("target_xy_mm") and out["target_xy_mm"]:
        out["target_vs_stop_mm"] = round(float(np.linalg.norm(np.array(out["target_xy_mm"]) - np.array(ref["target_xy_mm"]))), 1)
    if ref is not None and ref.get("look_joints") and out["look_joints"]:
        out["look_vs_stop_deg"] = round(max(abs(out["look_joints"][k] - ref["look_joints"][k]) for k in ref["look_joints"]), 2)
    return out


CASES = {  # 이름: (preset, motion, lag_ms, jitter_ms, 시각 차이 풀기, 촘촘히)
    "stop": ("around", "stop", 0, 0, True, False),
    "sweep-lag0": ("around", "sweep", 0, 0, True, False),
    "sweep-lag60-nofix": ("around", "sweep", 60, 0, False, False),
    "sweep-lag60": ("around", "sweep", 60, 0, True, False),
    "sweep-lag120-nofix": ("around", "sweep", 120, 0, False, False),
    "sweep-lag120": ("around", "sweep", 120, 0, True, False),
    "sweep-lag60-jit15": ("around", "sweep", 60, 15, True, False),
    "refind-stop": ("refind", "stop", 0, 0, True, False),
    "refind-sweep-lag60": ("refind", "sweep", 60, 0, True, False),
    "refind-sweep10-lag60": ("refind", "sweep", 60, 0, True, True),
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--deg-s", type=float, default=15.0)
    ap.add_argument("--out", default=str(ROOT / "data" / "sweep" / "eval.json"))
    a = ap.parse_args()
    names = [n for n in CASES if not a.only or n in a.only.split(",")]
    res, ref = {}, None
    for n in names:
        preset, motion, lag, jit, fix, dense = CASES[n]
        views, place, info = sim_scan(preset, motion, a.deg_s, lag, jit, dense_sweep=dense)
        wb, body, sec = build(views, place, fix)
        r = score(wb, body, place, info, ref if preset == "around" else res.get("refind-stop"))
        r.update(preset=preset, motion=motion, lag_ms=lag, jitter_ms=jit, time_fix=fix, build_s=round(sec, 1))
        if n == "stop":
            ref = r
        res[n] = r
        to = r.get("time_offset") or {}
        print(f"{n:22s} 시점 {r['views']:2d} 팔 {r['scan_s']:5.1f}s 에피폴라 {r['epi_px']}px 풀린 차이 {to.get('dt_ms')}ms({to.get('px_before')}→{to.get('px_after')}px) "
              f"작업대 {r['table_z_mm']}mm·{r['table_tilt_deg']}° 둘레 물체 {r['clutter_pos_mm']}mm 높이 {r['clutter_height_mm']}mm "
              f"대상 자리 차 {r.get('target_vs_stop_mm')}mm 바라보기 {r['look']} {r.get('look_vs_stop_deg')}° 지도 {r['build_s']}s", flush=True)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1))
    print("→", out)


if __name__ == "__main__":
    main()
