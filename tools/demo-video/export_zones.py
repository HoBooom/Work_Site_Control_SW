"""데모 영상용: 둘러보기 시점마다 코너 A~E의 마디·이음새 끝 픽셀(바로 세운 영상)과 모델 확률 지도를 낸다(Spark, 2026-12-14).
  python tools/demo-video/export_zones.py <scan> --fit <fit3d.json> --weights <pt> --out <dir>
C는 가르친 경로(마디 352,-188,24, 94°/26mm, 197°/20mm)로 그린다(자동 인식이 22mm 어긋나 사용자가 가르친 경로를 쓰기로 함).
"""
import argparse, json, sys
from pathlib import Path
import cv2, numpy as np, torch
sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "reality")]
import recon
from corner_fit3d import View, SeamUNet, norm

ap = argparse.ArgumentParser()
ap.add_argument("scan"); ap.add_argument("--fit", required=True); ap.add_argument("--weights", required=True); ap.add_argument("--out", required=True)
a = ap.parse_args()
out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
F = json.load(open(a.fit))["corners"]
N = np.array([352., -188., 24.])
F["C"] = {"node_mm": N.tolist(), "taught": True, "arms": [{"end_mm": (N + [L * np.cos(np.radians(t)), L * np.sin(np.radians(t)), 0]).tolist(), "length_mm": L} for t, L in ((94, 26), (197, 20))]}
frames = recon.load_frames(Path(a.scan))
rig = recon.real_rig(Path(a.scan))
dev = "cuda" if torch.cuda.is_available() else "cpu"
m = SeamUNet().to(dev); m.load_state_dict(torch.load(a.weights, map_location=dev)); m.eval()
h, w = frames[0]["rgb"].shape[:2]
res = {"corners": {k: {"node_mm": v["node_mm"], "arms": [{"end_mm": x["end_mm"], "length_mm": x["length_mm"]} for x in v["arms"]], "taught": v.get("taught", False)} for k, v in F.items()}, "views": []}
for f in frames:
    img = cv2.rotate(cv2.cvtColor(f["rgb"], cv2.COLOR_RGB2BGR), cv2.ROTATE_180)
    x = cv2.cvtColor(cv2.resize(img, (384, 240), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)
    with torch.no_grad():
        pr = torch.sigmoid(m(norm(torch.from_numpy(x).permute(2, 0, 1)[None].float().div(255).to(dev))))[0, 0].cpu().numpy()
    seq = int(f["seq"])
    cv2.imwrite(str(out / ("prob_%03d.png" % seq)), (cv2.resize(pr, (w, h)) * 255).astype(np.uint8))
    v = View(rig, f, cv2.resize(pr, (w, h)))
    vz = {"seq": seq, "ring": f["ring"], "corners": {}}
    for k, c in F.items():
        pts = v.px(np.array([c["node_mm"]] + [x["end_mm"] for x in c["arms"]]))
        if np.all(np.isfinite(pts)):
            vz["corners"][k] = [[round(float(p[0]), 1), round(float(p[1]), 1)] for p in pts]
    res["views"].append(vz)
json.dump(res, open(out / "zones.json", "w"), indent=1)
print("views", len(res["views"]), "→", out)
