"""이음선 인식 모델 학습(ADR 0015): 작은 U-Net이 손목 카메라 영상에서 이음선 확률 지도를 낸다. Spark(GPU)에서 돈다.

    ~/env_isaaclab/bin/python sim/train_seam.py --data data/seam --out sim/model/seam_unet --epochs 30

출력: {out}.onnx(입력 1×3×240×320, 출력 1×1×240×320 logit), {out}.json(버전·정규화 값·검증 결과), {out}.pt(가중치), {out}.npz(같은 가중치, numpy용).
검증: 따로 떼어 둔 자료(10%)의 IoU, 그리고 경로 오차(예측 마스크에서 뽑은 경로 ↔ 정답 마스크 경로, 픽셀). 외란이 있는 것과 없는 것을 나눠 적는다.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

MEAN = [0.485, 0.456, 0.406]
STD = [0.229, 0.224, 0.225]


def block(cin, cout):
    return nn.Sequential(nn.Conv2d(cin, cout, 3, padding=1, bias=False), nn.BatchNorm2d(cout), nn.ReLU(inplace=True),
                         nn.Conv2d(cout, cout, 3, padding=1, bias=False), nn.BatchNorm2d(cout), nn.ReLU(inplace=True))


class SeamUNet(nn.Module):
    """채널 16-32-64-128(+바닥 128). 약 1.3M 매개변수: MIC(Orin Nano) TensorRT FP16에서 6ms 안팎"""

    def __init__(self, ch=(16, 32, 64, 128)):
        super().__init__()
        self.downs = nn.ModuleList()
        c = 3
        for k in ch:
            self.downs.append(block(c, k))
            c = k
        self.mid = block(c, c)
        self.ups = nn.ModuleList()
        self.fuse = nn.ModuleList()
        for k in reversed(ch):
            self.ups.append(nn.ConvTranspose2d(c, k, 2, stride=2))
            self.fuse.append(block(2 * k, k))
            c = k
        self.head = nn.Conv2d(c, 1, 1)

    def forward(self, x):
        skips = []
        for d in self.downs:
            x = d(x)
            skips.append(x)
            x = F.max_pool2d(x, 2)
        x = self.mid(x)
        for up, fuse, s in zip(self.ups, self.fuse, reversed(skips)):
            x = fuse(torch.cat([up(x), s], 1))
        return self.head(x)


def load(data: Path):
    imgs, masks, metas = [], [], []
    for f in sorted(data.glob("shard-*.npz")):
        z = np.load(f)
        imgs.append(z["images"])
        masks.append(z["masks"])
        metas += [json.loads(m) for m in z["meta"]]
    return np.concatenate(imgs), np.concatenate(masks), metas


def augment(x: torch.Tensor, y: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
    """GPU에서: 좌우·상하 뒤집기, 밝기·대비·색 흔들기"""
    b = x.shape[0]
    flip = torch.rand(b, device=x.device) < 0.5
    x[flip], y[flip] = x[flip].flip(-1), y[flip].flip(-1)
    flip = torch.rand(b, device=x.device) < 0.5
    x[flip], y[flip] = x[flip].flip(-2), y[flip].flip(-2)
    gain = (0.7 + 0.6 * torch.rand(b, 1, 1, 1, device=x.device))
    bias = 0.15 * (torch.rand(b, 1, 1, 1, device=x.device) - 0.5)
    tint = 1 + 0.1 * (torch.rand(b, 3, 1, 1, device=x.device) - 0.5)
    x = ((x - 0.5) * gain + 0.5 + bias) * tint
    return x.clamp(0, 1), y


def norm(x: torch.Tensor) -> torch.Tensor:
    m = torch.tensor(MEAN, device=x.device).view(1, 3, 1, 1)
    s = torch.tensor(STD, device=x.device).view(1, 3, 1, 1)
    return (x - m) / s


def loss_fn(logit, y):
    bce = F.binary_cross_entropy_with_logits(logit, y, pos_weight=torch.tensor(8.0, device=y.device))
    p = torch.sigmoid(logit)
    inter = (p * y).sum((1, 2, 3))
    dice = 1 - (2 * inter + 1) / (p.sum((1, 2, 3)) + y.sum((1, 2, 3)) + 1)
    return bce + dice.mean()


def path_px(mask: np.ndarray):
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from perception import path_from_prob

    path, _ = path_from_prob(mask.astype(np.float32), min_px=15, bins=16)
    return np.array(path) if path else None


def path_error(pred: np.ndarray, gt: np.ndarray) -> float | None:
    """두 경로 사이 평균 거리(픽셀, 320×240 기준): 정답 경로의 점마다 예측 경로까지 가장 가까운 거리"""
    a, b = path_px(pred), path_px(gt)
    if a is None or b is None:
        return None
    d = np.linalg.norm(b[:, None, :] - a[None], axis=-1).min(1)
    return float(d.mean())


def evaluate(model, X, Y, metas, idx, device, bs=64):
    model.eval()
    ious, errs, groups = [], [], {"clean": [], "disturbed": []}
    miss = fp = 0
    with torch.no_grad():
        for i in range(0, len(idx), bs):
            j = idx[i:i + bs]
            x = torch.from_numpy(X[j]).to(device).permute(0, 3, 1, 2).float() / 255
            p = (torch.sigmoid(model(norm(x))) > 0.5).cpu().numpy()[:, 0]
            for k, jj in enumerate(j):
                g = Y[jj] > 0
                inter, union = (p[k] & g).sum(), (p[k] | g).sum()
                if g.sum() == 0:
                    fp += int(p[k].sum() > 40)
                    continue
                miss += int(p[k].sum() < 15)
                iou = inter / max(union, 1)
                ious.append(iou)
                e = path_error(p[k], g)
                if e is not None:
                    errs.append(e)
                m = metas[jj]
                dist = m.get("smoke", 0) > 0.05 or m.get("glare", 0) > 0.05 or m.get("blur", 0) > 0.3
                groups["disturbed" if dist else "clean"].append((iou, e))
    neg = sum(1 for jj in idx if Y[jj].sum() == 0)
    summary = lambda rows: {"n": len(rows), "iou": round(float(np.mean([r[0] for r in rows])), 4) if rows else None,  # noqa: E731
                            "path_err_px": round(float(np.mean([r[1] for r in rows if r[1] is not None])), 3) if rows else None}
    return {"iou": round(float(np.mean(ious)), 4), "path_err_px": round(float(np.mean(errs)), 3),
            "path_err_px_p90": round(float(np.percentile(errs, 90)), 3), "miss_rate": round(miss / max(1, len(ious)), 4),
            "false_alarm_rate": round(fp / max(1, neg), 4), "clean": summary(groups["clean"]), "disturbed": summary(groups["disturbed"]),
            "n": len(idx), "negatives": neg}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True, help="출력 경로(확장자 없이)")
    ap.add_argument("--epochs", type=int, default=30)
    ap.add_argument("--bs", type=int, default=32)
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--version", default="seam-unet-0.1.0")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    torch.manual_seed(a.seed)
    rng = np.random.default_rng(a.seed)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    X, Y, metas = load(Path(a.data))
    idx = rng.permutation(len(X))
    n_val = max(1, len(X) // 10)
    val, train = idx[:n_val], idx[n_val:]
    print(f"자료 {len(X)}장(학습 {len(train)}, 검증 {len(val)}), 장치 {device}", flush=True)
    Xt = torch.from_numpy(X).to(device)  # GPU에 통째로(8000×240×320×3 ≈ 1.8GB)
    Yt = torch.from_numpy(Y).to(device)
    model = SeamUNet().to(device)
    params = sum(p.numel() for p in model.parameters())
    opt = torch.optim.AdamW(model.parameters(), lr=a.lr, weight_decay=1e-4)
    steps = a.epochs * (len(train) // a.bs)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=a.lr, total_steps=steps)
    t0 = time.time()
    best, history = None, []
    for ep in range(a.epochs):
        model.train()
        perm = torch.from_numpy(rng.permutation(train)).to(device)
        tot = 0.0
        for i in range(len(train) // a.bs):
            j = perm[i * a.bs:(i + 1) * a.bs]
            x = Xt[j].permute(0, 3, 1, 2).float() / 255
            y = Yt[j].unsqueeze(1).float()
            x, y = augment(x, y)
            loss = loss_fn(model(norm(x)), y)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step()
            sched.step()
            tot += float(loss)
        ev = evaluate(model, X, Y, metas, val[:600], device) if (ep % 5 == 4 or ep == a.epochs - 1) else None
        history.append({"epoch": ep + 1, "loss": round(tot / max(1, len(train) // a.bs), 4), **({"iou": ev["iou"], "path_err_px": ev["path_err_px"]} if ev else {})})
        print(json.dumps(history[-1]), f"{time.time() - t0:.0f}s", flush=True)
        if ev and (best is None or ev["iou"] > best[0]):
            best = (ev["iou"], {k: v.detach().clone() for k, v in model.state_dict().items()})
    model.load_state_dict(best[1])
    final = evaluate(model, X, Y, metas, val, device)
    print("검증:", json.dumps(final, ensure_ascii=False), flush=True)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), out.with_suffix(".pt"))
    # 같은 가중치를 numpy로(onnxruntime이 없는 맥에서 perception.NumpyUNet이 읽는다)
    np.savez(out.with_suffix(".npz"), **{k: v.cpu().numpy() for k, v in model.state_dict().items() if not k.endswith("num_batches_tracked")})
    model.eval().cpu()
    h, w = X.shape[1:3]
    torch.onnx.export(model, torch.zeros(1, 3, h, w), str(out.with_suffix(".onnx")), input_names=["image"], output_names=["logit"],
                      opset_version=17, dynamo=False)
    info = {"model_version": a.version, "input": [1, 3, int(h), int(w)], "mean": MEAN, "std": STD, "params": int(params),
            "train": len(train), "val": len(val), "epochs": a.epochs, "seconds": round(time.time() - t0, 1),
            "device": torch.cuda.get_device_name(0) if device == "cuda" else "cpu", "val_metrics": final, "history": history,
            "data": json.loads((Path(a.data) / "info.json").read_text()) if (Path(a.data) / "info.json").exists() else None,
            "note": "sim/train_seam.py, ADR 0015. 출력은 logit(시그모이드 전)"}
    out.with_suffix(".json").write_text(json.dumps(info, indent=1, ensure_ascii=False), encoding="utf-8")
    print("저장:", out.with_suffix(".onnx"), f"매개변수 {params:,}")


if __name__ == "__main__":
    main()
