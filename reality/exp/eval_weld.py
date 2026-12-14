"""이음선 따라가기 기록 재기(ADR 0030). 실물 팔이 남긴 weld-traces/<시각>-<plan_id>/(trace.jsonl + 점마다 한 장)를
둘러보기 지도(보정 값·작업대 맞춤 A·레이저 줄기)와 이음선 경로(world-weld.json)로 잰다.

점마다:
  - 찍힌 레이저 점(영상) → 읽은 관절 각의 카메라 빛줄기 → 맞춘 핀 원기둥과 만나는 점 → 축 위치 s
  - 이음선(칼라 끝) s와의 차이 = 축 방향 오차(mm). 원래 겨눈 자리는 칼라 끝에서 FILLET_MM 바깥
  - 그 장의 영상에서 바로: 레이저 점 → 진짜 칼라 끝 경계까지 축 방향 거리(px → mm). 핀 모델과 상관없는 오차
  - 레이저 줄기 모델로 읽은 관절 각에서 예상한 점과 찍힌 점의 차이(px) = 줄기 보정·관절 읽기 오차
  - 시킨 관절 각과 읽은 관절 각의 차이(°)

    uv run --project sim --with scipy python reality/exp/eval_weld.py data/robot/weld-traces/<기록> data/scans/<둘러보기> [--out 표.json]
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

import recon as RC  # noqa: E402
import weld_path as WP  # noqa: E402


def ray_cylinder(o, d, pin: WP.Pin):
    """빛줄기 o + λd(λ>0)가 원기둥(축 C0 + s·u, 반지름 r)과 처음 만나는 점 또는 None"""
    u = pin.u
    w = o - pin.C0
    dp = d - np.dot(d, u) * u
    wp = w - np.dot(w, u) * u
    a, b, c = np.dot(dp, dp), 2 * np.dot(dp, wp), np.dot(wp, wp) - pin.r ** 2
    disc = b * b - 4 * a * c
    if a < 1e-12 or disc < 0:
        return None
    lam = (-b - math.sqrt(disc)) / (2 * a)
    if lam <= 0:
        lam = (-b + math.sqrt(disc)) / (2 * a)
    return None if lam <= 0 else o + lam * d


def edge_offset(rig, R, t, pin, X, gray, lp, toward=1.0, strip=(14.0, 40.0), reach=(-25.0, 70.0)):
    """레이저 점에서 축 방향(칼라 쪽 = toward)으로 칼라 끝 경계까지의 거리. 점 바로 위·아래(축에 수직으로 strip px)
    두 띠에서 축 방향 밝기 변화를 재 가장 센 자리(레이저 번짐을 피한다). px/mm는 점 자리에서 원기둥 축을 투영해 잰다.
    돌려주는 값: edge_px(점 → 경계, 칼라 쪽 +), px_per_mm, err_edge_mm(+ = 점이 칼라 끝보다 관 쪽 = 바깥)"""
    from scipy import ndimage as ndi  # noqa: PLC0415

    a, _ = _proj_pts(rig, R, t, np.array([X, X + toward * pin.u]))
    d = a[1] - a[0]
    ppm = float(np.linalg.norm(d))
    if not np.isfinite(ppm) or ppm < 0.5:
        return None
    d /= ppm
    n = np.array([-d[1], d[0]])
    g = ndi.gaussian_filter(gray, 1.2)
    gx, gy = ndi.sobel(g, 1), ndi.sobel(g, 0)
    H, W = g.shape
    ts = np.arange(reach[0], reach[1] + 0.1, 1.0)
    prof = np.zeros(len(ts))
    c = np.asarray(lp, float)
    offs = np.concatenate([np.arange(-strip[1], -strip[0] + 0.1, 2.0), np.arange(strip[0], strip[1] + 0.1, 2.0)])
    for i, tt in enumerate(ts):
        P = c[None] + tt * d[None] + offs[:, None] * n[None]
        xi, yi = np.round(P[:, 0]).astype(int), np.round(P[:, 1]).astype(int)
        k = (xi >= 0) & (xi < W) & (yi >= 0) & (yi < H)
        if k.sum() > 8:
            prof[i] = abs(float(np.mean(gx[yi[k], xi[k]] * d[0] + gy[yi[k], xi[k]] * d[1])))
    j = int(np.argmax(prof))
    return {"edge_px": float(ts[j]), "px_per_mm": round(ppm, 2), "err_edge_mm": round(float(ts[j]) / ppm, 2),
            "edge_strength": round(float(prof[j]), 1), "edge_contrast": round(float(prof[j] / (np.median(prof) + 1e-6)), 1)}


def _proj_pts(rig, R, t, P):
    return WP._proj(rig, R, t, P)


def q_of(v) -> dict:
    return dict(zip(WP.JOINTS, [float(x) for x in v]))


def evaluate(trace_dir: Path, scan_dir: Path) -> dict:
    from PIL import Image  # noqa: PLC0415

    m = json.loads((scan_dir / "map_v2.json").read_text())
    rig = RC.Rig.from_json(m["rig"])
    A = np.load(scan_dir / "map_v2.npz")["A"]
    views = [json.loads(ln) for ln in (scan_dir / "views.jsonl").read_text().splitlines() if ln.strip()]
    beam = WP.beam_from_views(rig, A, views)
    weld = json.loads((trace_dir / "world-weld.json").read_text())
    pj = weld["pin"]
    pin = WP.Pin(pj["c0_mm"], pj["axis"], pj["r_mm"], list(pj["seams_s_mm"]))
    k_seam = 0 if weld.get("seam") == "minus" else 1
    seam_s = pin.seams[k_seam]
    aim_s = seam_s + (-1 if k_seam == 0 else 1) * WP.FILLET_MM
    out_sign = -1.0 if k_seam == 0 else 1.0  # 칼라 바깥(관 쪽)이 +가 되게
    rows = [json.loads(ln) for ln in (trace_dir / "trace.jsonl").read_text().splitlines() if ln.strip()]
    pts = []
    for r in rows:
        img = trace_dir / ("%03d.jpg" % r["k"])
        lp = r.get("laser_px")
        q_read, q_tgt = q_of(r["read"]), q_of(r["target"])
        R, t = WP._camera(rig, A, q_read)
        rec = {"k": r["k"], "laser_px": lp, "joint_err_deg": np.round(np.array(r["read"][:4]) - np.array(r["target"][:4]), 2).tolist()}
        o, dv = WP.beam_world(rig, A, beam, q_read)
        hit = ray_cylinder(o, dv, pin)
        if hit is not None:
            uvp, _ = WP._proj(rig, R, t, hit[None])
            rec["pred_px"] = np.round(uvp[0], 1).tolist()
            rec["pred_s_mm"] = round(float(np.dot(hit - pin.C0, pin.u)), 2)
        if lp is not None:
            d_cam = rig.rays(np.array([lp], float))[0]
            X = ray_cylinder(t, R @ d_cam, pin)
            if X is None:
                pass
            else:
                s = float(np.dot(X - pin.C0, pin.u))
                rec["s_mm"] = round(s, 2)
                rec["err_seam_mm"] = round(out_sign * (s - seam_s), 2)  # +: 칼라 끝보다 관 쪽(바깥), −: 칼라 위
                rec["err_aim_mm"] = round(out_sign * (s - aim_s), 2)
                rec["theta_deg"] = round(math.degrees(math.atan2(*reversed(_angle(pin, X)))), 1)
            if "pred_px" in rec:
                rec["pred_err_px"] = round(float(np.hypot(*(np.array(rec["pred_px"]) - np.array(lp)))), 1)
            if img.exists() and X is not None:  # 영상에서 바로: 레이저 점 → 진짜 칼라 끝까지(축 방향, px → mm)
                gray = np.asarray(Image.open(img).convert("L"), float)
                e = edge_offset(rig, R, t, pin, X, gray, lp, toward=1.0 if k_seam == 0 else -1.0)
                if e is not None:
                    rec.update(e)
        pts.append(rec)

    def stat(key):
        v = np.array([p[key] for p in pts if key in p], float)
        return None if not len(v) else {"n": int(len(v)), "mean": round(float(v.mean()), 2), "abs_mean": round(float(np.abs(v).mean()), 2),
                                        "max_abs": round(float(np.abs(v).max()), 2), "std": round(float(v.std()), 2)}

    je = np.abs(np.array([p["joint_err_deg"] for p in pts]))
    return {"trace": trace_dir.name, "scan": scan_dir.name, "plan_id": weld.get("plan_id"), "seam": weld.get("seam"),
            "points": len(pts), "laser_found": sum(p["laser_px"] is not None for p in pts),
            "seam_s_mm": seam_s, "aim_s_mm": aim_s, "pin": pj, "beam": {"b_mm": np.round(beam["b_mm"], 2).tolist(), "res_px": round(beam["res_px"], 2)},
            "err_seam_mm": stat("err_seam_mm"), "err_aim_mm": stat("err_aim_mm"), "err_edge_mm": stat("err_edge_mm"),
            "pred_err_px": stat("pred_err_px"),
            "joint_err_deg": {"mean": np.round(je.mean(0), 2).tolist(), "max": np.round(je.max(0), 2).tolist()},
            "theta_deg": [min(p["theta_deg"] for p in pts if "theta_deg" in p), max(p["theta_deg"] for p in pts if "theta_deg" in p)]
            if any("theta_deg" in p for p in pts) else None,
            "rows": pts}


def _angle(pin: WP.Pin, X):
    """핀 둘레 각(0 = 꼭대기, 위에서 볼 때)"""
    u = pin.u
    up = np.array([0.0, 0.0, 1.0]) - np.dot([0.0, 0.0, 1.0], u) * u
    up /= np.linalg.norm(up)
    side = np.cross(u, up)
    v = X - pin.C0
    v = v - np.dot(v, u) * u
    return float(np.dot(v, up)), float(np.dot(v, side))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("trace")
    ap.add_argument("scan")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    r = evaluate(Path(a.trace), Path(a.scan))
    print(json.dumps({k: v for k, v in r.items() if k != "rows"}, ensure_ascii=False, indent=1))
    for p in r["rows"]:
        print(p["k"], p.get("laser_px"), "s", p.get("s_mm"), "seam", p.get("err_seam_mm"), "edge", p.get("err_edge_mm"), p.get("edge_px"), p.get("px_per_mm"), p.get("edge_contrast"),
              "pred_px", p.get("pred_err_px"), "θ", p.get("theta_deg"), "joint", p["joint_err_deg"])
    if a.out:
        Path(a.out).write_text(json.dumps(r, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
