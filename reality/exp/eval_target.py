"""대상 사라짐 판정(world/target, ADR 0031)을 실물 영상으로 잰다.

바라보기 자세에서 찍은 영상 몇 장(대상이 제자리 · 사람이 옮긴 뒤)과 그때의 실시간 깊이(Spark에서 떠 둔 npz)를,
그 둘러보기의 지도에 대고 여러 장 연달아 본 것처럼 돌린다. 제자리면 present로 남아야 하고, 옮겼으면 need장 안에 lost가 돼야 한다.

  uv run --project sim --with scipy python reality/exp/eval_target.py                 # data/retarget/tl의 사례 모두
  깊이 뜨기(Spark): ~/dp2/dump_depth.py <모델> 50.8 tl_depth_<이름>.npz <영상…>
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "reality"))
import eval_rewatch as ER  # noqa: E402
import live_world as LW  # noqa: E402

# (이름, 영상, 지도를 만든 둘러보기, 그 영상을 찍은 관절 각을 가진 둘러보기(look.json), 기대)
CASES = [
    ("제자리 · 바라보기 영상", "tl_present_look", "scan-spider-1-20261210-165420-2", "scan-spider-1-20261210-165420-2", "present"),
    ("제자리 · 뒤에 찍은 장 1", "tl_present_b", "scan-spider-1-20261210-165420-2", "scan-spider-1-20261210-165420-2", "present"),
    ("제자리 · 뒤에 찍은 장 2", "tl_present_c", "scan-spider-1-20261210-165420-2", "scan-spider-1-20261210-165420-2", "present"),
    ("사람이 옮긴 뒤(옛 지도)", "tl_moved_a", "scan-spider-1-20261210-165420-2", "scan-spider-1-20261210-165420-2", "lost"),
    ("새 지도 · 바라보기 영상", "tl_new_present", "scan-spider-1-20261210-175355-1", "scan-spider-1-20261210-175355-1", "present"),
    ("새 지도 · 뒤에 찍은 장", "tl_new_look", "scan-spider-1-20261210-175355-1", "scan-spider-1-20261210-175355-1", "present"),
]


def run_case(img: Path, depth: np.ndarray, map_scan: Path, pose_scan: Path, frames: int, cfg: LW.Cfg | None = None) -> dict:
    _views, mp, rig, _ = ER.load_scan(map_scan)
    world = ER.world_from_map(mp, map_scan.name)
    tgt = next((o for o in world["objects"] if o["kind"] == "target"), None)
    lw = LW.LiveWorld(ER.Ident())
    if cfg is not None:
        lw.cfg = cfg
    lw.set_world(world)
    rgb = np.array(Image.open(img).convert("RGB"))
    T = rig.pose(json.loads((pose_scan / "look.json").read_text())["joints_deg"])
    cam = LW.RigCam(rig, rgb.shape[1], rgb.shape[0])
    rows = []
    for k in range(frames):
        body = lw.step(rgb, depth.astype(np.float32), cam, T, 1_000_000 + 250 * k)
        st = body.get("stats") or {}
        tg = LW.target_status(tgt, body, lw)
        rows.append({"status": body["status"], "target": tg["status"], "err": st.get("align_err_mm"), "judged": st.get("judged"),
                     "fit_pct": st.get("fit_pct"), "gone_pct": tg.get("gone_pct"),
                     "added_cm2": round(sum(c["area_mm2"] for c in body["changes"] if c["kind"] == "added") / 100, 1),
                     "removed": [(c.get("object_id"), round(c["area_mm2"])) for c in body["changes"] if c["kind"] == "removed"]})
    first = next((k + 1 for k, r in enumerate(rows) if r["target"] == "lost"), None)
    return {"rows": rows, "lost_at_frame": first, "final": rows[-1]["target"]}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", default="data/retarget/tl")
    ap.add_argument("--scans", default="data/scans")
    ap.add_argument("--models", nargs="+", default=["b", "ma"], help="tl_depth_<이름>.npz")
    ap.add_argument("--frames", type=int, default=8)
    ap.add_argument("--out", default="data/retarget/target_eval.json")
    a = ap.parse_args()
    d = ROOT / a.dir
    res = {}
    for m in a.models:
        z = np.load(d / f"tl_depth_{m}.npz")
        for name, key, ms, ps, want in CASES:
            if key not in z.files:
                continue
            r = run_case(d / f"{key}.jpg", z[key], ROOT / a.scans / ms, ROOT / a.scans / ps, a.frames)
            last = r["rows"][-1]
            ok = (r["final"] == "lost") == (want == "lost")
            print(f"{m:3s} {name:20s} 기대 {want:7s} → {r['final']:7s} {'○' if ok else '✗'}  lost {r['lost_at_frame']}장째  "
                  f"오차 {last['err']}mm 판단 {sum(1 for x in r['rows'] if x['judged'])}/{len(r['rows'])} 맞은 몫 {last['fit_pct']}% "
                  f"대상 꺼진 몫 {last['gone_pct']}% 새로 생김 {last['added_cm2']}cm² 없어짐 {last['removed']}", flush=True)
            res[f"{m}/{key}"] = dict(r, name=name, want=want, ok=ok)
    out = ROOT / a.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1))
