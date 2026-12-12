"""실물 이음새 모델로 새 둘러보기 사진을 바로 추론(2026-12-13, 브랜치 scan-upper-view).

  python reality/infer_real_seam.py data/scans/<scan_id> --weights <real_seam_unet.pt> --out <폴더>
결과: <out>/pred_sheet.jpg(모든 시점, 빨강 = 이음새라고 본 곳), <out>/pred_hits.jpg(이음새가 잡힌 시점만 크게), <out>/pred.json(시점마다 픽셀 수·시간)
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sim"))
from train_seam import SeamUNet, norm  # noqa: E402

W, H = 384, 240


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scan")
    ap.add_argument("--weights", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--thr", type=float, default=0.5)
    ap.add_argument("--min-px", type=int, default=30, help="이만큼(960 기준 픽셀) 넘게 칠해야 '잡힘'")
    a = ap.parse_args()
    scan, out = Path(a.scan), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    m = SeamUNet().to(dev)
    m.load_state_dict(torch.load(a.weights, map_location=dev))
    m.eval()
    files = sorted(scan.glob("[0-9][0-9][0-9].jpg"))
    rows, tiles, hits = [], [], []
    for f in files:
        img = cv2.rotate(cv2.imread(str(f)), cv2.ROTATE_180)  # 카메라가 180° 돌아 달렸다 → 바로 세움
        x = cv2.cvtColor(cv2.resize(img, (W, H), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)
        t0 = time.time()
        with torch.no_grad():
            p = torch.sigmoid(m(norm(torch.from_numpy(x).permute(2, 0, 1)[None].float().div(255).to(dev))))[0, 0].cpu().numpy()
        ms = (time.time() - t0) * 1000
        pr = cv2.resize(p, (img.shape[1], img.shape[0])) > a.thr
        n = int(pr.sum())
        ov = img.copy()
        ov[pr] = (0, 0, 255)
        vis = cv2.addWeighted(img, 0.45, ov, 0.55, 0)
        cv2.putText(vis, "%s  %dpx" % (f.stem, n), (12, 40), 0, 1.2, (255, 255, 255), 3)
        tiles.append(cv2.resize(vis, (480, 300)))
        if n >= a.min_px:
            hits.append(vis)
        rows.append({"view": f.stem, "seam_px": n, "ms": round(ms, 1)})
    while len(tiles) % 6:
        tiles.append(np.zeros_like(tiles[0]))
    cv2.imwrite(str(out / "pred_sheet.jpg"), np.vstack([np.hstack(tiles[i:i + 6]) for i in range(0, len(tiles), 6)]))
    if hits:
        ht = [cv2.resize(h, (640, 400)) for h in hits]
        while len(ht) % 3:
            ht.append(np.zeros_like(ht[0]))
        cv2.imwrite(str(out / "pred_hits.jpg"), np.vstack([np.hstack(ht[i:i + 3]) for i in range(0, len(ht), 3)]))
    json.dump({"scan": scan.name, "weights": a.weights, "views": rows}, open(out / "pred.json", "w"), indent=1)
    ms = [r["ms"] for r in rows[1:]] or [0]
    print("시점 %d, 이음새 잡힌 시점 %d, 추론 %.1fms/장" % (len(rows), len(hits), float(np.median(ms))))


if __name__ == "__main__":
    main()
