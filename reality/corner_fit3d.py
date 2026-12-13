"""코너 이음새를 여러 시점에서 한 번에 3D로 맞춘다(2026-12-13, 브랜치 scan-upper-view).

corner_seams_model.py는 시점마다 따로 가지를 찾아 한 시점에서 놓치면 그 시점은 실패였고, 세로(기둥) 가지를
화면 방향으로 빼다가 가로 가지를 잘못 빼기도 했다. 여기서는 코너 모양을 3D로 하나 두고 모든 시점의 이음새 확률 지도에 그려 맞춘다.

  모양: 마디 N(3D) + 코너 높이의 수평면 위 가지들(방위각 θ, 길이 L). 가지는 수평면 위에만 있으니 기둥은 처음부터 빠진다.
  1. 코너가 화면 안·카메라 700mm 안에 보이는 시점을 모두 고른다(가까운·가운데 고리, 많아야 --max-views).
  2. 시점마다 이음새 확률 지도(학습한 U-Net, 바로 세운 960x600).
  3. 마디 후보(x·y ±--search mm, z ±--search-z mm 격자)마다 θ를 2°씩 돌며 N + r·(cosθ, sinθ, 0)(r = 6~40mm)를
     모든 시점에 되투영해 확률을 읽는다. 시점마다 그 선분이 화면에서 15px보다 짧으면 넣지 않는다(정면으로 보이는 가지).
     점수(θ) = 시점들의 평균 확률. 마디 점수 = 35° 넘게 떨어진 위 두 봉우리의 합.
  4. 가장 좋은 마디에서 봉우리(위에서 가장 센 것의 --peak-frac 넘는 것, 셋까지) = 가지.
     가지 길이 = r를 0~70mm로 늘리며 평균 확률이 봉우리 평균의 절반 밑으로 떨어지기 전까지.
  5. 시점마다 이 3D 모양을 되투영해 그린다(어느 시점이 받쳤는지 숫자로).

  python reality/corner_fit3d.py data/scans/<id> --weights <pt> --corners "A:x,y,z;..." --out <폴더>
결과: <out>/<코너>_fit.jpg(받친 시점 여섯), <out>/corners_<...>_fit.jpg, <out>/fit3d.json(마디·가지 mm, 시점마다 받침)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import torch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "sim")]
import recon  # noqa: E402
from corner_paths import proj, to_cam  # noqa: E402
from train_seam import SeamUNet, norm  # noqa: E402

COL = [(255, 200, 0), (0, 140, 255), (120, 255, 120), (255, 120, 255)]
TH = np.radians(np.arange(0, 360, 2.0))
VERT_TOL = 20.0  # 화면에서 기둥 방향과 이만큼 안이면 그 시점은 그 가지를 판단하지 않는다


class View:
    def __init__(self, rig, f, prob):
        self.f, self.prob = f, prob
        self.h, self.w = prob.shape
        T = np.linalg.inv(rig.pose(dict(f["joints_deg"])))
        self.R, self.t, self.rig = T[:3, :3], T[:3, 3], rig

    def px(self, P):
        """(..., 3) mm → 바로 세운 픽셀 (..., 2), 카메라 뒤는 nan"""
        sh = P.shape[:-1]
        Pc = P.reshape(-1, 3) @ self.R.T + self.t
        uv = np.full((len(Pc), 2), np.nan)
        ok = Pc[:, 2] > 1.0
        if ok.any():
            uv[ok] = self.rig.project(Pc[ok])
        uv = np.stack([self.w - 1 - uv[:, 0], self.h - 1 - uv[:, 1]], 1)
        return uv.reshape(sh + (2,))

    def sample(self, uv):
        x, y = uv[..., 0], uv[..., 1]
        ok = np.isfinite(x) & (x >= 0) & (x < self.w - 1) & (y >= 0) & (y < self.h - 1)
        out = np.full(x.shape, np.nan)
        out[ok] = self.prob[y[ok].astype(int), x[ok].astype(int)]
        return out


def arm_points(N, r):
    """마디 N(3), 거리 r(R) → 방위각 TH마다 점 (T, R, 3)"""
    d = np.stack([np.cos(TH), np.sin(TH), np.zeros_like(TH)], 1)
    return N[None, None, :] + d[:, None, :] * r[None, :, None]


def theta_profile(views, N, r=np.arange(6.0, 41.0, 2.0)):
    """θ마다 시점 평균 확률과 받친 시점 수"""
    Pts = arm_points(N, r)
    acc, cnt, per = np.zeros(len(TH)), np.zeros(len(TH)), []
    for v in views:
        uv = v.px(Pts)
        seg = np.linalg.norm(uv[:, -1] - uv[:, 0], axis=1)
        s = np.nanmean(v.sample(uv), axis=1)
        # 이 시점에서 가로 가지가 기둥(위로 뻗은 선)과 화면에서 겹쳐 보이면 그 θ는 이 시점이 가릴 수 없다 → 넣지 않는다
        up_ = v.px(np.array([N, N + [0, 0, 30.0]]))
        vd = up_[1] - up_[0]
        hd = uv[:, -1] - uv[:, 0]
        cos = np.abs(hd @ vd) / (np.linalg.norm(hd, axis=1) * np.linalg.norm(vd) + 1e-9)
        ok = np.isfinite(s) & (seg > 15.0) & (cos < np.cos(np.radians(VERT_TOL)))
        acc[ok] += s[ok]
        cnt[ok] += 1
        per.append(np.where(ok, s, np.nan))
    prof = np.where(cnt >= 2, acc / np.maximum(cnt, 1), 0.0)
    return np.convolve(np.r_[prof[-2:], prof, prof[:2]], np.ones(5) / 5, "same")[2:-2], cnt, np.array(per)


def peaks(prof, frac, sep=35.0, k=3):
    out = []
    for i in np.argsort(-prof):
        if prof[i] <= 0 or (out and prof[i] < frac * prof[out[0]]):
            break
        if all(abs((np.degrees(TH[i] - TH[j]) + 180) % 360 - 180) > sep for j in out):
            out.append(i)
        if len(out) == k:
            break
    return out


def node_score(views, N):
    prof = theta_profile(views, N)[0]
    p = peaks(prof, 0.0, k=2)
    return float(sum(prof[i] for i in p)), prof


def arm_length(views, N, th, peak):
    r = np.arange(4.0, 71.0, 2.0)
    d = np.array([np.cos(th), np.sin(th), 0.0])
    P = N[None] + r[:, None] * d[None]
    vals = []
    for v in views:
        uv = v.px(P)
        if np.linalg.norm(uv[-1] - uv[0]) < 20:
            continue
        vals.append(v.sample(uv))
    if not vals:
        return 0.0
    m = np.nan_to_num(np.nanmean(np.array(vals), axis=0))
    m = np.convolve(np.r_[m[:1], m, m[-1:]], np.ones(3) / 3, "valid")
    # 마디가 브래킷 안쪽으로 몇 mm 어긋나면 가지 처음 몇 mm가 낮다(B·C 4mm, 2026-12-13):
    # 처음부터 세지 않고 가장 센 자리에서 바깥으로, 그 값의 40% 밑으로 떨어지기 전까지
    k = int(np.argmax(m[: len(m) * 2 // 3]))
    if m[k] <= 0:
        return 0.0
    e = k
    while e + 1 < len(m) and m[e + 1] >= 0.4 * m[k]:
        e += 1
    return float(r[e])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scan")
    ap.add_argument("--weights", required=True)
    ap.add_argument("--corners", required=True)
    ap.add_argument("--rings", default="near,mid")
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-views", type=int, default=14)
    ap.add_argument("--search", type=float, default=10.0)
    ap.add_argument("--search-z", type=float, default=5.0)
    ap.add_argument("--peak-frac", type=float, default=0.45)
    ap.add_argument("--extra", default="", help="더 찍은 사진 폴더(camera-snaps의 jpg + json joints_deg). 코너 둘레를 가까이서 찍은 것(close_shots.py)")
    a = ap.parse_args()
    scan, out = Path(a.scan), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    frames = [f for f in recon.load_frames(scan) if f["ring"] in set(a.rings.split(","))]
    if a.extra:  # 가까이서 더 찍은 사진(2026-12-13): 둘러보기 사진과 같은 꼴(원래 방향 RGB, 관절 각 dict)
        for k, js in enumerate(sorted(Path(a.extra).glob("*.json"))):
            m = json.load(open(js))
            img = cv2.imread(str(js.with_suffix(".jpg")))
            if img is None or not m.get("joints_deg"):
                continue
            frames.append({"rgb": cv2.cvtColor(img, cv2.COLOR_BGR2RGB), "joints_deg": m["joints_deg"], "seq": 900 + k, "ring": "close"})
    rig = recon.real_rig(scan)
    h, w = frames[0]["rgb"].shape[:2]
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    m = SeamUNet().to(dev)
    m.load_state_dict(torch.load(a.weights, map_location=dev))
    m.eval()
    probs, imgs = {}, {}

    def prob_of(i):
        if i not in probs:
            img = cv2.rotate(cv2.cvtColor(frames[i]["rgb"], cv2.COLOR_RGB2BGR), cv2.ROTATE_180)
            x = cv2.cvtColor(cv2.resize(img, (384, 240), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)
            with torch.no_grad():
                pr = torch.sigmoid(m(norm(torch.from_numpy(x).permute(2, 0, 1)[None].float().div(255).to(dev))))[0, 0].cpu().numpy()
            probs[i], imgs[i] = cv2.resize(pr, (w, h)), img
        return probs[i]

    res, rows = {}, []
    for part in a.corners.split(";"):
        name, xyz = part.split(":")
        P0 = np.array([float(v) for v in xyz.split(",")])
        cand = []
        for i, f in enumerate(frames):
            uv = proj(rig, f["joints_deg"], P0)
            if uv is None or not (40 < uv[0] < w - 40 and 40 < uv[1] < h - 40):
                continue
            dist = float(np.linalg.norm(to_cam(rig, f["joints_deg"], P0)))
            if dist < 700:
                cand.append((dist + 0.5 * np.hypot(uv[0] - w / 2, uv[1] - h / 2), i))
        cand.sort()
        idx = [i for _, i in cand[: a.max_views]]
        views = [View(rig, frames[i], prob_of(i)) for i in idx]
        # 마디 찾기: 굵게(5mm) → 가늘게(1.5mm)
        best, bestN = -1.0, P0
        for step, span, spz in ((5.0, a.search, a.search_z), (1.5, 4.5, 3.0)):
            c = bestN.copy()
            for dx in np.arange(-span, span + 1e-6, step):
                for dy in np.arange(-span, span + 1e-6, step):
                    for dz in np.arange(-spz, spz + 1e-6, step):
                        N = c + [dx, dy, dz]
                        s, _ = node_score(views, N)
                        if s > best:
                            best, bestN = s, N
        prof, cnt, per = theta_profile(views, bestN)
        arms = []
        for j in peaks(prof, a.peak_frac):
            L = arm_length(views, bestN, TH[j], prof[j])
            d = np.array([np.cos(TH[j]), np.sin(TH[j]), 0.0])
            sup = [int(frames[idx[k]]["seq"]) for k in range(len(views)) if np.isfinite(per[k, j]) and per[k, j] > 0.3]
            arms.append({"dir_deg": round(float(np.degrees(TH[j])), 1), "score": round(float(prof[j]), 3), "length_mm": L,
                         "end_mm": [round(float(v), 1) for v in bestN + d * L], "views_seen": int(cnt[j]), "views_support": sup})
        res[name] = {"guess_mm": P0.tolist(), "node_mm": [round(float(v), 1) for v in bestN], "moved_mm": round(float(np.linalg.norm(bestN - P0)), 1),
                     "node_score": round(best, 3), "views": [int(frames[i]["seq"]) for i in idx], "arms": arms}
        print(name, "마디", res[name]["node_mm"], "옮김", res[name]["moved_mm"], "시점", len(views),
              [(x["dir_deg"], x["length_mm"], x["score"], len(x["views_support"])) for x in arms], flush=True)
        # 그림: 받친 시점 여섯
        tiles = []
        for k in sorted(range(len(views)), key=lambda k: -np.nansum([per[k, int(round(x["dir_deg"] / 2)) % len(TH)] for x in arms]))[:6]:
            v, img = views[k], imgs[idx[k]].copy()
            n = v.px(bestN[None])[0]
            for c_, x in enumerate(arms):
                e = v.px(np.array(x["end_mm"])[None])[0]
                if np.all(np.isfinite([*n, *e])):
                    cv2.arrowedLine(img, tuple(int(q) for q in n), tuple(int(q) for q in e), COL[c_ % 4], 4, cv2.LINE_AA, tipLength=0.15)
                    cv2.putText(img, "%d" % (c_ + 1), (int(e[0]) + 6, int(e[1]) + 6), 0, 0.9, COL[c_ % 4], 2, cv2.LINE_AA)
            if np.all(np.isfinite(n)):
                cv2.circle(img, tuple(int(q) for q in n), 7, (0, 0, 255), -1, cv2.LINE_AA)
            cv2.putText(img, "%s 3D fit  view %d" % (name, frames[idx[k]]["seq"]), (16, 40), 0, 1.0, (255, 255, 255), 2, cv2.LINE_AA)
            tiles.append(cv2.resize(img, (640, 400)))
        while len(tiles) < 6:
            tiles.append(np.zeros((400, 640, 3), np.uint8))
        grid = np.vstack([np.hstack(tiles[:3]), np.hstack(tiles[3:6])])
        cv2.imwrite(str(out / ("%s_fit.jpg" % name)), grid)
        pt = []
        for k in range(min(6, len(views))):
            ov = imgs[idx[k]].copy()
            ov[views[k].prob > 0.5] = (0, 0, 255)
            pt.append(cv2.resize(ov, (480, 300)))
        while len(pt) < 6:
            pt.append(np.zeros((300, 480, 3), np.uint8))
        cv2.imwrite(str(out / ("%s_prob.jpg" % name)), np.vstack([np.hstack(pt[:3]), np.hstack(pt[3:6])]))
        rows.append(np.hstack(tiles[:3]))
    cv2.imwrite(str(out / ("corners_%s_fit.jpg" % "_".join(res))), np.vstack(rows))
    json.dump({"scan": scan.name, "weights": a.weights, "corners": res}, open(out / "fit3d.json", "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
