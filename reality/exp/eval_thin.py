"""둘러보기 시점을 덜어 내며 지도가 얼마나 버티는지 잰다(ADR 0038). Spark에서 돈다(맥에서는 ./x thin).

  python reality/exp/eval_thin.py data/scans/<scan> --keep 100,75,60,50,40,30,25,20,15 --out data/rebuild/thin-<scan>.json

남길 몫마다: 줄(near·mid·far·top)마다 고르게 남긴 시점으로 둘러보기 폴더를 만들고(영상·모델 결과·대응점은 원본을 가리킨다: 다시 계산하지 않는다),
world.py --replay로 지도를 만든 뒤 잰다.
- 프레임 맞추기(frame_fit): 찾았나, 너비·윗면·기둥 사이·다리, 마디 자리가 전부 쓴 지도와 얼마나 다른가(mm)
- 기하: 에피폴라(다듬은 뒤), 작업대 기울기·rms, 삼각측량 점 수, 작업대를 덮은 칸
- 시간: 끝난 뒤 기하 계산(잰 값), 처음부터 돌릴 때의 어림 = 시점 × 장마다 모델 일 + 쌍 × 짝 맞추기(잰 빠르기) + 기하
시점 번호(seq)는 원본 그대로 둔다(저장해 둔 모델 결과·대응점의 열쇠다).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import frame_fit as FF  # noqa: E402
import recon as RC  # noqa: E402

PER_VIEW_S = 0.45 + 1.2 + 0.28   # 깊이 + 물체 찾기 + 윤곽(2026-12-12 Spark에서 잰 값)
PER_PAIR_S = 0.35                # RoMa v2 한 쌍
PARALLEL = 0.86                  # 모델 일과 짝 맞추기가 함께 도는 만큼(215시점 첫 계산 1,140초 ÷ 따로 더한 1,329초)


def thin(scan: Path, keep_pct: float) -> tuple[Path, int]:
    """남길 몫의 둘러보기 폴더(원본 옆 <scan>-kNN). (폴더, 남긴 고리 시점 수)"""
    views = [json.loads(x) for x in (scan / "views.jsonl").read_text().splitlines()]
    by_ring: dict[str, list[int]] = {}
    for k, v in enumerate(views):
        if v.get("ring") in RC.RINGS:
            by_ring.setdefault(v["ring"], []).append(k)
    keep = {k for k, v in enumerate(views) if v.get("ring") not in RC.RINGS}  # 처음·끝 자세는 늘 둔다
    n_ring = 0
    for ring, idx in by_ring.items():
        n = max(2, int(round(len(idx) * keep_pct / 100.0)))
        pick = sorted({idx[int(round(i))] for i in np.linspace(0, len(idx) - 1, n)})
        keep |= set(pick)
        n_ring += len(pick)
    sid = f"{scan.name}-k{int(keep_pct):02d}"
    out = scan.parent / sid
    out.mkdir(exist_ok=True)
    with (out / "views.jsonl").open("w") as fo:
        for k, v in enumerate(views):
            if k not in keep:
                continue
            v = dict(v, scan_id=sid)
            fo.write(json.dumps(v, ensure_ascii=False) + "\n")
            for name in (f"{int(v['seq']):03d}.jpg",):
                dst = out / name
                if not dst.exists():
                    dst.symlink_to((scan / name).resolve())
    for name in ("cache", "matches.npz"):  # 모델 결과·대응점은 원본 것을 읽기만 한다
        if (scan / name).exists() and not (out / name).exists():
            (out / name).symlink_to((scan / name).resolve())
    return out, n_ring


def joints_of(P: np.ndarray) -> tuple[dict | None, np.ndarray | None]:
    f = FF.fit(P)
    if f is None:
        return None, None
    return f, np.array([j["at_mm"] for j in f["joints"]], float)


def measure(dump: Path, ref_joints: np.ndarray | None) -> dict:
    z = np.load(dump)
    P = z["P"].astype(float)
    rep = json.loads(str(z["report"]))
    f, J = joints_of(P)
    vr, tb, sec = rep.get("view_refine") or {}, rep.get("table") or {}, rep.get("seconds") or {}
    desk = P[np.abs(P[:, 2]) < 6.0]
    cells = len({(int(x // 8), int(y // 8)) for x, y in desk[:, :2]})
    out = {"views": rep.get("views"), "pairs": rep.get("pairs"), "points": int(len(P)), "tri_points": rep.get("tri_points"),
           "desk_cells_8mm": cells, "sampson_px": rep.get("sampson_px"), "refined_px": vr.get("sampson_px_after"),
           "table_tilt_deg": tb.get("tilt_deg"), "table_rms_mm": tb.get("rms_mm"), "time_offset_ms": (rep.get("time_offset") or {}).get("dt_ms"),
           "objects": len(rep.get("objects") or []), "geometry_s": sec.get("total")}
    if f is None:
        out["frame"] = None
    else:
        ft = f["fit"]
        out["frame"] = {"top_mm": ft["top_mm"], "bar_len_mm": ft["bar_len_mm"], "post_gaps_mm": [round(float(v), 1) for v in np.diff(ft["posts_s_mm"])],
                        "legs": sum(v is not None for v in ft["legs_seen_mm"]), "bars": len(f["bars"]), "dist_mm": ft["dist_from_base_mm"], "yaw_deg": ft["yaw_deg"]}
        if ref_joints is not None and J is not None and J.shape == ref_joints.shape:
            d = np.linalg.norm(J - ref_joints, axis=1)
            out["frame"]["joint_shift_mm"] = [round(float(d.mean()), 1), round(float(d.max()), 1)]
    v, p = out["views"] or 0, out["pairs"] or 0
    out["scratch_est_s"] = round(PARALLEL * (v * PER_VIEW_S + p * PER_PAIR_S) + (out["geometry_s"] or 0.0), 0)
    out["_joints"] = None if J is None else J.tolist()
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("scan")
    ap.add_argument("--keep", default="100,75,60,50,40,30,25,20,15")
    ap.add_argument("--out")
    ap.add_argument("--site", default="ship-block")
    ap.add_argument("--cell", default="spider-1")
    a = ap.parse_args()
    scan = Path(a.scan).resolve()
    m0 = (scan / "matches.npz").stat().st_mtime if (scan / "matches.npz").exists() else None
    rows, ref = {}, None
    env = dict(os.environ, HF_HUB_OFFLINE="1")
    for pct in [float(x) for x in a.keep.split(",")]:
        d, n = thin(scan, pct)
        dump = ROOT / "data" / "rebuild" / f"{d.name}.npz"
        dump.parent.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        r = subprocess.run([sys.executable, "-u", str(HERE / "world.py"), "--replay", str(d), "--site", a.site, "--cell", a.cell, "--depth", "recon",
                            "--cache", "--save-dir", str(d.parent), "--dump", str(dump)], capture_output=True, text=True, env=env, cwd=ROOT)
        wall = time.time() - t0
        if r.returncode != 0 or not dump.exists():
            rows[int(pct)] = {"error": (r.stderr or r.stdout)[-300:], "views": n}
            print(f"{int(pct):3d}%  실패: {rows[int(pct)]['error'][-120:]}", flush=True)
            continue
        row = measure(dump, ref)
        row["wall_s"] = round(wall, 1)
        if ref is None and row.get("_joints") is not None:  # 첫 몫(전부)이 기준
            ref = np.array(row["_joints"], float)
        row.pop("_joints", None)
        rows[int(pct)] = row
        fr = row["frame"] or {}
        print(f"{int(pct):3d}%  시점 {row['views']:3d} 쌍 {row['pairs']:4d}  에피폴라 {row['refined_px']}px  작업대 {row['table_tilt_deg']}°/{row['table_rms_mm']}mm  "
              f"프레임 {'없음' if not fr else str(fr.get('bar_len_mm')) + '×' + str(fr.get('top_mm'))}  마디 이동 {fr.get('joint_shift_mm')}  "
              f"기하 {row['geometry_s']}초  처음부터 약 {row['scratch_est_s']:.0f}초", flush=True)
    if m0 is not None and (scan / "matches.npz").stat().st_mtime != m0:
        print("경고: 원본 matches.npz가 바뀌었다", flush=True)
    if a.out:
        Path(a.out).write_text(json.dumps({"scan": scan.name, "per_view_s": PER_VIEW_S, "per_pair_s": PER_PAIR_S, "rows": rows}, ensure_ascii=False, indent=1))
        print("남김:", a.out)


if __name__ == "__main__":
    main()
