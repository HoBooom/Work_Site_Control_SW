"""모델을 빠르게 한 설정으로 지도를 처음부터 다시 만들어, 지금 지도와 견준다(2026-12-13). Spark에서 돈다.

  python -u reality/exp/eval_opt.py data/scans/<scan> --runs "base=;safe=half,msda,compile;fast=half,msda,compile@fast"

설정 하나 = 이름=RECON_OPT[@RoMa 설정][#MoGe 해상도]. 저장해 둔 모델 결과 · 대응점을 쓰지 않도록 둘러보기 폴더를 새로 만든다(영상은 원본을 가리킨다).
잰다: 처음부터 끝까지 걸린 시간, 모델 일을 기다린 시간, 프레임 마디가 기준 지도에서 옮겨 간 거리(mm), 프레임 치수, 에피폴라, 작업대.
기준 = 지금 쓰는 지도(data/rebuild/<scan>.npz).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "exp"))
import eval_thin as ET  # noqa: E402


def fresh_copy(scan: Path, name: str) -> Path:
    out = ROOT / "data" / "rebuild" / "opt" / "scans" / f"{scan.name}-{name}"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    with (out / "views.jsonl").open("w") as fo:
        for ln in (scan / "views.jsonl").read_text().splitlines():
            v = json.loads(ln)
            fo.write(json.dumps(dict(v, scan_id=out.name), ensure_ascii=False) + "\n")
    for p in scan.glob("*.jpg"):
        (out / p.name).symlink_to(p.resolve())
    for p in ("tool_mask.png", "tool_view.json"):
        if (scan / p).exists():
            (out / p).symlink_to((scan / p).resolve())
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("scan")
    ap.add_argument("--runs", default="base=;safe=half,msda,compile;fast=half,msda,compile@fast")
    ap.add_argument("--site", default="ship-block")
    ap.add_argument("--cell", default="spider-1")
    ap.add_argument("--out", default="data/rebuild/opt/maps.json")
    a = ap.parse_args()
    scan = (ROOT / a.scan).resolve()
    ref = ET.measure(ROOT / "data" / "rebuild" / f"{scan.name}.npz", None)
    ref_j = np.array(ref["_joints"], float) if ref.get("_joints") else None
    rows = {"ref(지금 지도)": {k: v for k, v in ref.items() if k != "_joints"}}
    print("기준", json.dumps(rows["ref(지금 지도)"], ensure_ascii=False), flush=True)
    for spec in a.runs.split(";"):
        name, rest = spec.split("=", 1)
        res = None
        if "#" in rest:
            rest, res = rest.split("#")
        roma = "base"
        if "@" in rest:
            rest, roma = rest.split("@")
        d = fresh_copy(scan, name)
        dump = ROOT / "data" / "rebuild" / "opt" / f"map-{name}.npz"
        env = dict(os.environ, HF_HUB_OFFLINE="1", RECON_OPT=rest)
        if res:
            env["RECON_MOGE_RES"] = res
        t0 = time.time()
        r = subprocess.run([sys.executable, "-u", str(HERE / "world.py"), "--replay", str(d), "--site", a.site, "--cell", a.cell, "--depth", "recon",
                            "--roma", roma, "--cache", "--save-dir", str(d.parent), "--dump", str(dump)], capture_output=True, text=True, env=env, cwd=ROOT)
        wall = time.time() - t0
        (ROOT / "data" / "rebuild" / "opt" / f"map-{name}.log").write_text(r.stdout[-20000:] + "\n" + r.stderr[-20000:])
        if r.returncode != 0 or not dump.exists():
            rows[name] = {"error": (r.stderr or r.stdout)[-400:]}
            print(name, "실패", rows[name]["error"][-200:], flush=True)
            continue
        row = ET.measure(dump, ref_j)
        row.pop("_joints", None)
        row.pop("scratch_est_s", None)
        z = np.load(dump)
        sec = json.loads(str(z["report"])).get("seconds") or {}
        row.update({"opt": rest, "roma": roma, "moge_res": res or 9, "wall_s": round(wall, 1), "wait_models_s": sec.get("wait_models")})
        rows[name] = row
        print(name, json.dumps(row, ensure_ascii=False), flush=True)
    Path(ROOT / a.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    print("남김:", a.out)


if __name__ == "__main__":
    main()
