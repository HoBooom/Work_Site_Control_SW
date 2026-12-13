"""실물 이음새 첫 학습(2026-12-13, 브랜치 scan-upper-view): 사람이 검토한 둘러보기 사진(labels.json) → 이음새 확률 지도.

모델은 가상 학습과 같은 작은 U-Net(sim/train_seam.py SeamUNet, 1.3M). 두 가지로 견준다.
  - scratch: 처음부터
  - sim: 가상 영상 7200장으로 배운 가중치(sim/model/seam_unet.pt)에서 시작
사진이 적고 이웃 시점이 거의 같아, 이어진 사진 번호 묶음으로 4겹 교차 검증한다(검증 사진은 학습에 없다).
잰 것(960x600 픽셀 기준):
  - 선 찾음: 정답 선 위 점의 70% 넘게가 예측 6px 안
  - 선 거리: 정답 선 점 → 가장 가까운 예측 픽셀 평균
  - 헛것: 정답 선에서 15px 넘게 떨어진 예측 픽셀 몫

  python reality/train_real_seam.py data/seam-dataset/<세트> --init sim/model/seam_unet.pt --out <폴더>
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import torch
import torch.nn.functional as F

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sim"))
from train_seam import SeamUNet, loss_fn, norm  # noqa: E402

W, H = 384, 240  # 960x600 → 0.4배, 16으로 나뉨
S = W / 960


def load(d: Path, line_w: int = 3):
    L = json.load(open(d / "labels.json", encoding="utf-8"))["items"]
    X, Y, V, meta = [], [], [], []
    for it in L:
        img = cv2.cvtColor(cv2.imread(str(d / "images" / it["image"])), cv2.COLOR_BGR2RGB)
        X.append(cv2.resize(img, (W, H), interpolation=cv2.INTER_AREA))
        y = np.zeros((H, W), np.uint8)
        v = np.ones((H, W), np.uint8)  # 학습에 쓰는 픽셀(안 끝낸 코너 둘레는 뺀다)
        for s in it["seams"]:
            if s["present"]:
                p0, p1 = (np.array(s["px"]) * S).round().astype(int)
                cv2.line(y, tuple(p0), tuple(p1), 1, line_w, cv2.LINE_AA)
        if not it["complete"]:
            for c in it["corners"]:
                if not c.get("complete", False):  # 코너마다 표시가 있으면 안 끝낸 코너만(2026-12-13)
                    cv2.circle(v, tuple((np.array(c["node_px"]) * S).astype(int)), 40, 0, -1)
        for c in it["corners"]:
            if not c["visible"]:
                cv2.circle(v, tuple((np.array(c["node_px"]) * S).astype(int)), 30, 0, -1)
        X[-1] = X[-1]
        Y.append(y)
        V.append(v)
        meta.append({"seq": it["seq"], "hard": it["hard"], "lines": [s["px"] for s in it["seams"] if s["present"]]})
    return np.stack(X), np.stack(Y), np.stack(V), meta


def augment(x, y, v):
    """GPU: 뒤집기, 0.8~1.25배·±12° 돌림·밀기(아핀), 밝기·대비·색, 흐림·잡음"""
    b = x.shape[0]
    dev = x.device
    ang = (torch.rand(b, device=dev) - 0.5) * math.radians(24)
    sc = torch.exp((torch.rand(b, device=dev) - 0.5) * math.log(1.25) * 2)
    tx, ty = (torch.rand(b, device=dev) - 0.5) * 0.4, (torch.rand(b, device=dev) - 0.5) * 0.4
    fl = torch.where(torch.rand(b, device=dev) < 0.5, -1.0, 1.0)
    th = torch.zeros(b, 2, 3, device=dev)
    th[:, 0, 0] = torch.cos(ang) / sc * fl
    th[:, 0, 1] = -torch.sin(ang) / sc
    th[:, 1, 0] = torch.sin(ang) / sc * fl
    th[:, 1, 1] = torch.cos(ang) / sc
    th[:, 0, 2], th[:, 1, 2] = tx, ty
    g = F.affine_grid(th, x.shape, align_corners=False)
    x = F.grid_sample(x, g, padding_mode="reflection", align_corners=False)
    y = F.grid_sample(y, g, align_corners=False)
    v = F.grid_sample(v, g, align_corners=False)
    gain = 0.6 + 0.8 * torch.rand(b, 1, 1, 1, device=dev)
    bias = 0.2 * (torch.rand(b, 1, 1, 1, device=dev) - 0.5)
    tint = 1 + 0.15 * (torch.rand(b, 3, 1, 1, device=dev) - 0.5)
    x = ((x - 0.5) * gain + 0.5 + bias) * tint
    blur = torch.rand(b, device=dev) < 0.3
    if blur.any():
        x[blur] = F.avg_pool2d(x[blur], 3, 1, 1)
    x = x + 0.02 * torch.randn_like(x) * (torch.rand(b, 1, 1, 1, device=dev) < 0.5)
    return x.clamp(0, 1), (y > 0.5).float(), (v > 0.5).float()


def masked_loss(logit, y, v):
    bce = F.binary_cross_entropy_with_logits(logit, y, pos_weight=torch.tensor(8.0, device=y.device), reduction="none")
    bce = (bce * v).sum() / v.sum().clamp(min=1)
    p = torch.sigmoid(logit) * v
    inter = (p * y).sum((1, 2, 3))
    dice = 1 - (2 * inter + 1) / (p.sum((1, 2, 3)) + (y * v).sum((1, 2, 3)) + 1)
    return bce + dice.mean()


def score(prob, meta, v, thr=0.5):
    """prob: HxW(384x240). 960 기준 픽셀로"""
    pm = (prob > thr) & (v > 0)
    ys, xs = np.nonzero(pm)
    P = np.stack([xs, ys], 1) / S if len(xs) else np.zeros((0, 2))
    found, dists, gt_pts = 0, [], []
    for l in meta["lines"]:
        a, b = np.array(l, float)
        n = max(2, int(np.linalg.norm(b - a) / 2))
        q = a + (b - a) * np.linspace(0, 1, n)[:, None]
        gt_pts.append(q)
        if len(P) == 0:
            dists.append(np.inf)
            continue
        d = np.sqrt(((q[:, None] - P[None]) ** 2).sum(-1)).min(1)
        found += int((d < 6).mean() > 0.7)
        dists.append(float(d.mean()))
    fp = None
    if len(P) and gt_pts:
        G = np.concatenate(gt_pts)
        dd = np.sqrt(((P[:, None] - G[None]) ** 2).sum(-1)).min(1)
        fp = float((dd > 15).mean())
    return found, len(meta["lines"]), dists, fp


def run(X, Y, V, meta, tr, va, init, epochs, dev, log):
    torch.manual_seed(0)
    m = SeamUNet().to(dev)
    if init:
        m.load_state_dict(torch.load(init, map_location=dev))
    opt = torch.optim.AdamW(m.parameters(), lr=1e-3 if not init else 3e-4, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, epochs)
    Xt = torch.from_numpy(X[tr]).permute(0, 3, 1, 2).float().div(255).to(dev)
    Yt = torch.from_numpy(Y[tr])[:, None].float().to(dev)
    Vt = torch.from_numpy(V[tr])[:, None].float().to(dev)
    bs = 8
    for ep in range(epochs):
        m.train()
        idx = torch.randperm(len(tr))
        for _ in range(4):  # 한 걸음 = 학습 사진 4바퀴(사진이 적다)
            for i in range(0, len(idx), bs):
                j = idx[i:i + bs]
                x, y, v = augment(Xt[j].clone(), Yt[j].clone(), Vt[j].clone())
                loss = masked_loss(m(norm(x)), y, v)
                opt.zero_grad()
                loss.backward()
                opt.step()
        sched.step()
    m.eval()
    with torch.no_grad():
        xv = torch.from_numpy(X[va]).permute(0, 3, 1, 2).float().div(255).to(dev)
        pr = torch.sigmoid(m(norm(xv)))[:, 0].cpu().numpy()
    return m, pr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("set")
    ap.add_argument("--init", default=None)
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--folds", type=int, default=4)
    ap.add_argument("--out", required=True)
    ap.add_argument("--final-only", action="store_true", help="교차 검증 없이 전부로 한 번 학습해 가중치만")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    X, Y, V, meta = load(Path(a.set))
    n = len(X)
    folds = np.array_split(np.arange(n), a.folds)  # 사진 번호 순서로 이어진 묶음
    res = {}
    if a.final_only:
        m, _ = run(X, Y, V, meta, np.arange(n), np.arange(1), a.init, a.epochs, dev, print)
        torch.save(m.state_dict(), out / "real_seam_unet.pt")
        print("saved", out / "real_seam_unet.pt")
        return
    for name, init in (("scratch", None), ("sim", a.init)):
        if name == "sim" and not init:
            continue
        t0 = time.time()
        probs = np.zeros((n, H, W), np.float32)
        for k, va in enumerate(folds):
            tr = np.setdiff1d(np.arange(n), va)
            _, pr = run(X, Y, V, meta, tr, va, init, a.epochs, dev, print)
            probs[va] = pr
        rows = []
        for i in range(n):
            f, t, d, fp = score(probs[i], meta[i], V[i])
            rows.append({"seq": meta[i]["seq"], "hard": meta[i]["hard"], "found": f, "lines": t, "dist": d, "fp": fp})
        def summ(rr):
            ds = [x for r in rr for x in r["dist"]]
            fin = [x for x in ds if np.isfinite(x)]
            fps = [r["fp"] for r in rr if r["fp"] is not None]
            return {"images": len(rr), "lines": sum(r["lines"] for r in rr), "found": sum(r["found"] for r in rr),
                    "found_pct": round(100 * sum(r["found"] for r in rr) / max(1, sum(r["lines"] for r in rr)), 1),
                    "dist_median_px": round(float(np.median(fin)), 1) if fin else None,
                    "no_pred_lines": len(ds) - len(fin), "false_px_pct": round(100 * float(np.mean(fps)), 1) if fps else None}
        res[name] = {"all": summ(rows), "normal": summ([r for r in rows if not r["hard"]]),
                     "hard": summ([r for r in rows if r["hard"]]), "seconds": round(time.time() - t0, 1), "rows": rows}
        np.save(out / ("probs_%s.npy" % name), probs)
        print(name, json.dumps({k: res[name][k] for k in ("all", "normal", "hard", "seconds")}, ensure_ascii=False), flush=True)
    # 마지막으로 전부로 한 번 학습해 가중치를 남긴다(가장 나은 시작점으로)
    best = max(res, key=lambda k: res[k]["all"]["found_pct"])
    m, _ = run(X, Y, V, meta, np.arange(n), np.arange(1), a.init if best == "sim" else None, a.epochs, dev, print)
    torch.save(m.state_dict(), out / "real_seam_unet.pt")
    json.dump({"set": Path(a.set).name, "input": [1, 3, H, W], "folds": a.folds, "epochs": a.epochs, "best_init": best,
               "results": res}, open(out / "real_seam_unet.json", "w"), ensure_ascii=False, indent=1)
    print("best", best)


if __name__ == "__main__":
    main()
