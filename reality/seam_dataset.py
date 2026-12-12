"""이음새 학습 자료 1단계: 둘러보기 사진 → 코너 자리 레이블(자동) + 이음새 밑그림(사람이 확인)(2026-12-13, 브랜치 scan-upper-view).

frame_joints.py가 찾은 코너와 corner_paths.py가 어림한 이음새를 시점마다 되투영한다.
  - 코너 자리: 관절 자세 + 보정한 손목 카메라로 되투영한 픽셀(자동 정답). 코너가 화면 안·카메라 앞·700mm 안일 때만.
  - 이음새: 밑그림(draft). 사람이 검토 화면(tools/seam-label/index.html)에서 받아들이거나 고친다.
영상은 바로 세워(180° 돈 카메라) 저장하고 좌표도 바로 세운 960x600 픽셀이다.

  python reality/seam_dataset.py data/scans/<scan_id> --paths <scan>/paths/corner_paths.json --out <폴더>
결과: <out>/images/NNN.jpg, <out>/drafts.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import recon  # noqa: E402
from corner_paths import proj, to_cam  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("scan")
    ap.add_argument("--paths", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-mm", type=float, default=700.0)
    ap.add_argument("--margin", type=int, default=20)
    a = ap.parse_args()
    scan, out = Path(a.scan), Path(a.out)
    (out / "images").mkdir(parents=True, exist_ok=True)
    paths = json.load(open(a.paths))
    frames = recon.load_frames(scan)
    rig = recon.real_rig(scan)
    items = []
    for f in frames:
        h, w = f["rgb"].shape[:2]
        up = lambda p: [round(float(w - 1 - p[0]), 1), round(float(h - 1 - p[1]), 1)]  # noqa: E731
        corners = []
        for name, c in paths.items():
            P = np.array(c["node_mm"])
            Pc = to_cam(rig, f["joints_deg"], P)
            uv = proj(rig, f["joints_deg"], P)
            if uv is None or np.linalg.norm(Pc) > a.max_mm:
                continue
            if not (a.margin < uv[0] < w - a.margin and a.margin < uv[1] < h - a.margin):
                continue
            seams = []
            for k, s in enumerate(c["seams"]):
                A, B = np.array(s["start_mm"]), np.array(s["end_mm"])
                q = [proj(rig, f["joints_deg"], A + (B - A) * t / 8) for t in range(9)]
                if any(p is None for p in q):
                    continue
                seams.append({"id": "S%d" % (k + 1), "draft_px": [up(p) for p in q], "assumed": bool(s.get("assumed")),
                              "start_mm": s["start_mm"], "end_mm": s["end_mm"]})
            corners.append({"id": name, "node_px": up(uv), "dist_mm": round(float(np.linalg.norm(Pc)), 1), "seams": seams})
        if not corners:
            continue
        name = "%03d.jpg" % f["seq"]
        cv2.imwrite(str(out / "images" / name), cv2.rotate(cv2.cvtColor(f["rgb"], cv2.COLOR_RGB2BGR), cv2.ROTATE_180))
        items.append({"image": name, "seq": f["seq"], "ring": f["ring"], "joints_deg": f["joints_deg"], "corners": corners})
    body = {"scan": scan.name, "image_size": [960, 600], "upright": True, "corner_label": "auto (arm pose reprojection)",
            "seam_label": "draft (needs human review)", "items": items}
    (out / "drafts.json").write_text(json.dumps(body, ensure_ascii=False, indent=1))
    n = sum(len(i["corners"]) for i in items)
    print("사진 %d/%d장, 코너 자리 %d개" % (len(items), len(frames), n))
    for c in paths:
        print("  %s: %d장" % (c, sum(any(k["id"] == c for k in i["corners"]) for i in items)))


if __name__ == "__main__":
    main()
