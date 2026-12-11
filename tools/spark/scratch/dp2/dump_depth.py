"""몇 장의 실시간 깊이를 모델별로 떠 둔다(맥에서 판정 로직을 고칠 때 쓴다)"""
import sys, time, json
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0, str(Path.home() / "welding-hitl/reality"))
import depth as D
name, fov, out = sys.argv[1], float(sys.argv[2]), Path(sys.argv[3])
imgs = sys.argv[4:]
m = D.make(name, fov)
res = {}
for p in imgs:
    rgb = np.array(Image.open(p).convert("RGB"))
    for k in range(3):
        t0 = time.time(); d, K = m(rgb); ms = (time.time() - t0) * 1000
    res[Path(p).stem] = np.asarray(d, np.float16)
    print(p, d.shape, f"{ms:.0f}ms", float(np.nanmedian(d)))
np.savez_compressed(out, **res)
