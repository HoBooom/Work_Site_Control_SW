"""생성 영상이 행동을 따라 움직이는지: 정답 장 사이(8장 간격)의 화면 전체 이동(위상 상관, 생성 해상도 px)을 실제와 견준다"""
import glob, json, sys
from pathlib import Path
import cv2, numpy as np
root = Path(sys.argv[1]); exp = Path(sys.argv[2])
def shift(a, b):
    a = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY).astype(np.float32); b = cv2.cvtColor(b, cv2.COLOR_RGB2GRAY).astype(np.float32)
    win = cv2.createHanningWindow(a.shape[::-1], cv2.CV_32F)
    (dx, dy), r = cv2.phaseCorrelate(a, b, win)
    return dx, dy
out = {}
for tag in sorted(p.name for p in root.iterdir() if p.is_dir()):
    for v in sorted(glob.glob(str(root / tag / "video" / "*" / "*.mp4"))):
        var = Path(v).parent.name; key = Path(v).stem   # 9-184019-1-far
        cap = cv2.VideoCapture(v); fr = []
        while True:
            ok, f = cap.read()
            if not ok: break
            fr.append(cv2.cvtColor(f, cv2.COLOR_BGR2RGB))
        H, W = fr[0].shape[:2]
        scan = [d for d in exp.iterdir() if d.name.endswith(key.rsplit("-", 1)[0])][0]
        real = [cv2.resize(cv2.cvtColor(cv2.imread(str(scan / "far" / "frames" / f"{n:03d}.jpg")), cv2.COLOR_BGR2RGB), (W, H)) for n in range(7)]
        g = [shift(fr[8 * n], fr[8 * n + 8]) for n in range(6) if 8 * n + 8 < len(fr)]
        r = [shift(real[n], real[n + 1]) for n in range(len(g))]
        cos = [float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-6)) for a, b in zip(g, r)]
        out.setdefault(tag, []).append({"ep": key, "var": var, "gen_dx": [round(x[0], 1) for x in g], "real_dx": [round(x[0], 1) for x in r],
                                        "gen_dy": [round(x[1], 1) for x in g], "real_dy": [round(x[1], 1) for x in r], "cos_mean": round(float(np.mean(cos)), 2),
                                        "gen_mag": round(float(np.mean([np.hypot(*x) for x in g])), 1), "real_mag": round(float(np.mean([np.hypot(*x) for x in r])), 1)})
for tag, rows in out.items():
    print("==", tag)
    for x in rows: print(f"  {x['ep']:>14} {x['var']:8} cos {x['cos_mean']:+.2f}  |gen| {x['gen_mag']:5.1f}px  |real| {x['real_mag']:5.1f}px  gen_dx {x['gen_dx']}  real_dx {x['real_dx']}")
json.dump(out, open(root / "motion.json", "w"), indent=1)
