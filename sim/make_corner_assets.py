"""가상 코너 팔(sim/corner_arm.py)이 재생할 자료 묶음을 만든다(ADR 0050). 실물에서 받은 것을 줄여 저장소에 둔다.

  sim/.venv/bin/python sim/make_corner_assets.py            # 기본 자료로 sim/corner_assets/ 를 다시 만든다

들어가는 것(모두 실물 기록):
  world.json     둘러보기 지도 한 장(브로커에서 떠 둔 world 메시지, data/snaps/<이름>/world.json)
  scan.json      그 지도를 만든 둘러보기 녹화의 관절 각(초당 약 5번)과 사진 목록
  scan/*.jpg     그 녹화의 손목 카메라 사진(480×300으로 줄임, 몇 장마다 하나)
  jog/*.jpg      구역 A를 가르칠 때 가까이서 찍은 사진(tools/scan-upper-view/jogdab-20261212)
  weld-C/*.jpg   구역 C를 실물로 용접할 때의 손목 카메라 영상(브리지가 아크광을 얹은 것, frontend/public/demo/wrist.mp4)
  weld-C.json    그 영상의 길이와 아크가 켜진 구간(ADR 0043에서 잰 값)

원본(data/, frontend/public/demo/)은 git 밖이라, 이 스크립트는 원본이 있는 컴퓨터에서만 다시 돌린다.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / "corner_assets"
SIZE = (480, 300)
JOINTS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll")
ARC_ON_S = [[13.25, 17.5], [26.75, 30.75]]  # wrist.mp4에서 아크가 켜진 구간(ADR 0043)
SKIP_S = [[44.3, 52.4], [61.2, 64.4]]  # 녹화 가운데 옆에 앉은 사람이 화면에 걸린 구간(초). 저장소가 공개라 그 사진은 넣지 않는다(가까운 다른 사진이 대신 나간다)


def small(src: Path, dst: Path, quality: int = 68) -> None:
    Image.open(src).convert("RGB").resize(SIZE, Image.LANCZOS).save(dst, format="JPEG", quality=quality, optimize=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--snap", default="frame-demo", help="data/snaps/<이름>: 떠 둔 지도")
    ap.add_argument("--rec", default=None, help="data/scan-videos/<이름>: 둘러보기 녹화(기본: 지도의 map_id)")
    ap.add_argument("--every", type=int, default=8, help="둘러보기 사진을 몇 장마다 하나 쓸지")
    ap.add_argument("--weld-video", default="frontend/public/demo/wrist.mp4")
    ap.add_argument("--weld-fps", type=float, default=3.0)
    a = ap.parse_args()

    world = json.loads((ROOT / "data" / "snaps" / a.snap / "world.json").read_text())
    rec = ROOT / "data" / "scan-videos" / (a.rec or world["map_id"])
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "scan").mkdir(parents=True)
    (OUT / "jog").mkdir()
    (OUT / "weld-C").mkdir()
    (OUT / "world.json").write_text(json.dumps(world, ensure_ascii=False, separators=(",", ":")))

    # 둘러보기 녹화: 관절 각(시간순)과 사진. 사진마다 가장 가까운 때의 관절 각을 붙인다
    meta = json.loads((rec / "meta.json").read_text())
    t0 = meta["start_ms"]
    joints = [json.loads(line) for line in (rec / "joints.jsonl").read_text().splitlines() if line.strip()]
    frames = [json.loads(line) for line in (rec / "frames.jsonl").read_text().splitlines() if line.strip()]
    track = []
    last = -1.0
    for j in joints:
        t = (j["t_ms"] - t0) / 1000
        if t - last >= 0.18:
            last = t
            track.append([round(t, 2)] + [round(float(v), 2) for v in j["deg"][:4]] + [round(float(j["deg"][4]) % 360, 2)])
    shots = []
    for f in frames[:: a.every]:
        if any(lo <= (f["t_ms"] - t0) / 1000 <= hi for lo, hi in SKIP_S):
            continue
        name = f"{f['i']:06d}.jpg"
        small(rec / "frames" / name, OUT / "scan" / name)
        shots.append({"t_s": round((f["t_ms"] - t0) / 1000, 2), "file": f"scan/{name}"})
    # 쉬는 자세 = 그 녹화를 시작한 자세(서버의 WELD_REST_Q로 넘긴다). 손목 돌림은 가르친 경로의 값(-6.15)에 맞춘다
    (OUT / "rest_q.json").write_text(json.dumps([round(float(v), 2) for v in joints[0]["deg"][:4]] + [-6.15]))
    (OUT / "scan.json").write_text(json.dumps({
        "made_from": f"실물 둘러보기 녹화 {meta['scan_id']}(preset {meta.get('preset')}, {meta.get('motion')}, {meta['duration_s']}초)",
        "map_id": world["map_id"], "joints": list(JOINTS), "duration_s": meta["duration_s"], "track": track, "frames": shots,
    }, ensure_ascii=False))

    # 구역 A를 가르칠 때 가까이서 찍은 사진(관절 각이 함께 있다)
    jog = []
    for p in sorted((ROOT / "tools" / "scan-upper-view" / "jogdab-20261212").glob("*jogtip*.jpg")):
        q = json.loads(p.with_suffix(".json").read_text())["joints_deg"]
        small(p, OUT / "jog" / p.name)
        jog.append({"file": f"jog/{p.name}", "deg": [round(float(q[n]), 2) for n in JOINTS[:4]]})
    (OUT / "jog.json").write_text(json.dumps({"made_from": "tools/scan-upper-view/jogdab-20261212(구역 A 둘레)", "frames": jog}, ensure_ascii=False))

    # 구역 C 실물 용접 영상 → 사진. 화면이 손목 영상을 180° 돌려 보이므로(카메라가 거꾸로 달렸다) 여기서 미리 뒤집어 둔다
    video = ROOT / a.weld_video
    n = 0
    if video.exists() and shutil.which("ffmpeg"):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-vf", f"fps={a.weld_fps},scale={SIZE[0]}:{SIZE[1]},hflip,vflip",
                        "-q:v", "7", str(OUT / "weld-C" / "%04d.jpg")], check=True)
        n = len(list((OUT / "weld-C").glob("*.jpg")))
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
                                   capture_output=True, text=True, check=True).stdout.strip())
        (OUT / "weld-C.json").write_text(json.dumps({
            "made_from": "실물 구역 C 용접의 손목 카메라 영상(브리지가 아크광을 얹은 것, 2026-12-13)", "fps": a.weld_fps, "frames": n,
            "duration_s": round(dur, 2), "arc_on_s": ARC_ON_S}, ensure_ascii=False))
    size = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file())
    print(f"{OUT.relative_to(ROOT)}: 지도 {world['map_id']}({world['count']}점), 둘러보기 사진 {len(shots)}장 · 관절 {len(track)}줄, "
          f"가까이 찍은 사진 {len(jog)}장, C 용접 사진 {n}장, 모두 {size / 1e6:.1f}MB")


if __name__ == "__main__":
    main()
