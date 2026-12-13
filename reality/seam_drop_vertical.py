"""이음새 학습 레이블에서 세로(기둥) 선을 뺀다(2026-12-13, 브랜치 scan-upper-view).
기둥 선이 섞이면 모델이 브래킷마다 Y자 세 갈래를 외워 가로 이음새가 짧아졌다(사용자 판단).
선마다: 그 사진의 팔 자세로 코너(밑그림 start_mm)와 코너 + 30mm 위를 되투영한 화면 방향과 25° 안이면 세로.
  python reality/seam_drop_vertical.py <세트>/labels.json <세트>/drafts.json <새 labels.json>
"""
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import recon  # noqa: E402
from corner_paths import proj  # noqa: E402

W, H, TOL = 960, 600, 25.0


def main():
    lab, dr, dst = sys.argv[1:4]
    rig = recon.real_rig()
    L = json.load(open(lab, encoding="utf-8"))
    D = {it["image"]: it for it in json.load(open(dr, encoding="utf-8"))["items"]}
    up = lambda p: np.array([W - 1 - p[0], H - 1 - p[1]])  # noqa: E731
    stat, out = [], []
    for it in L["items"]:
        cn = {c["id"]: np.array(c["seams"][0]["start_mm"]) for c in D[it["image"]]["corners"] if c["seams"]}
        keep = []
        for s in it["seams"]:
            if not s["present"]:
                keep.append(s)
                continue
            P = cn[s["corner"]]
            vd = up(proj(rig, it["joints_deg"], P + [0, 0, 30.0])) - up(proj(rig, it["joints_deg"], P))
            ld = np.subtract(s["px"][1], s["px"][0])
            ang = float(np.degrees(np.arccos(abs(ld @ vd) / (np.linalg.norm(ld) * np.linalg.norm(vd) + 1e-9))))
            stat.append((s["name"], ang < TOL))
            if ang >= TOL:
                keep.append(s)
        out.append(dict(it, seams=keep))
    json.dump(dict(L, items=out, note=L["note"] + "; vertical (post) lines removed"), open(dst, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("선 %d, 세로로 뺀 것 %d" % (len(stat), sum(v for _, v in stat)), dict(Counter(stat)))


if __name__ == "__main__":
    main()
