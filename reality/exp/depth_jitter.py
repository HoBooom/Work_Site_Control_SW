"""깊이 모델의 장 사이 흔들림과 속도(ADR 0028의 '판단을 쉬는 장'이 왜 생기는지 재는 자).

멈춰 있는 카메라가 이어서 찍은 영상(arm/frame을 받아 둔 JPEG들)에 깊이 모델을 차례로 돌린다. 장면은 그대로이므로
깊이도 그대로여야 한다. 달라진 만큼이 모델의 흔들림이다.

  scale_cv_pct   장마다의 통째 배율(첫 장과의 깊이 비의 중앙값)이 흔들린 정도(표준편차 ÷ 평균, %)
  pixel_cv_pct   통째 배율을 맞춘 뒤 픽셀마다 시간 방향 표준편차 ÷ 평균의 중앙값(%) = 화면 안에서 따로 노는 흔들림
  pixel_cv_p90   그 90% 값(가장자리·반사면)
  ms             장당 시간(처음 3장 빼고 중앙값)

  Spark: ~/env_depth/bin/python reality/exp/depth_jitter.py --frames ~/dp2/live_frames --depth mapanything
         ~/env_dp2/bin/python   reality/exp/depth_jitter.py --frames ~/dp2/live_frames --depth depthpro2-s depthpro2-s-stream depthpro2-b
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def measure(model, frames: list[np.ndarray]) -> dict:
    ds, ms = [], []
    for rgb in frames:
        t0 = time.time()
        d, _K = model(rgb)
        ms.append((time.time() - t0) * 1000.0)
        ds.append(np.asarray(d, np.float32)[::4, ::4])
    D = np.stack(ds[3:])  # 처음 3장은 데우기(연속 영상 모드는 기억이 차기 전)
    ok = np.all(np.isfinite(D) & (D > 0), 0)
    ref = D[0]
    s = np.array([np.median(d[ok] / ref[ok]) for d in D])
    Dn = D / s[:, None, None]
    cv = (Dn.std(0) / Dn.mean(0))[ok]
    return {"frames": int(len(D)), "valid_pct": round(100.0 * float(ok.mean()), 1), "scale_cv_pct": round(100.0 * float(s.std() / s.mean()), 3),
            "pixel_cv_pct": round(100.0 * float(np.median(cv)), 3), "pixel_cv_p90": round(100.0 * float(np.percentile(cv, 90)), 3),
            "ms": round(float(np.median(ms[3:])), 1), "ms_p90": round(float(np.percentile(ms[3:], 90)), 1),
            "depth_median": round(float(np.median(ref[ok])), 4)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", required=True)
    ap.add_argument("--depth", nargs="+", required=True)
    ap.add_argument("--fov", type=float, default=50.8)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    import depth as DM  # noqa: PLC0415

    files = sorted(Path(a.frames).expanduser().glob("*.jpg"))
    frames = [np.array(Image.open(f).convert("RGB")) for f in files]
    res = {}
    for name in a.depth:
        res[name] = measure(DM.make(name, a.fov), frames)
        print(name, json.dumps(res[name], ensure_ascii=False), flush=True)
    if a.out:
        p = Path(a.out).expanduser()
        old = json.loads(p.read_text()) if p.exists() else {}
        p.write_text(json.dumps({**old, **res}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
