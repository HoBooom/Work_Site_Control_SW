"""둘러보기 한 건에서 일부 줄만 남긴 폴더를 만든다(짧게 다시 둘러보기를 흉내). 시점별 모델 결과(cache)는 그대로 쓰고 대응점은 다시 낸다"""
import json, sys, shutil
from pathlib import Path
src, dst, rings = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3].split(",")
step = int(sys.argv[4]) if len(sys.argv) > 4 else 1
if dst.exists(): shutil.rmtree(dst)
(dst / "cache").mkdir(parents=True)
views = [json.loads(x) for x in (src / "views.jsonl").read_text().splitlines() if x.strip()]
keep, cnt = [], {}
for v in views:
    r = v.get("ring")
    if r == "home": keep.append(v); continue
    if r in rings:
        k = cnt.get(r, 0); cnt[r] = k + 1
        if k % step == 0: keep.append(v)
with (dst / "views.jsonl").open("w") as f:
    for v in keep: f.write(json.dumps(v) + "\n")
for v in keep:
    n = f"{int(v['seq']):03d}"
    (dst / f"{n}.jpg").symlink_to((src / f"{n}.jpg").resolve())
    c = src / "cache" / f"{n}.npz"
    if c.exists(): (dst / "cache" / f"{n}.npz").symlink_to(c.resolve())
for n in ("look.jpg", "look.json", "calib.json"):
    if (src / n).exists(): shutil.copy(src / n, dst / n)
t = [v["ts"] for v in keep]
print(dst.name, "시점", len(keep), {r: c for r, c in cnt.items()})
