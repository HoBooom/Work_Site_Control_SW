"""모델 빠르게 하기 실험(2026-12-13)의 그림. 맥에서: ./x 없이 $PY reality/exp/devfig_opt.py
입력: data/rebuild/opt/{mono,det,seg,roma,peak,profile,trt_vit,maps}.json(Spark에서 rsync)
출력: reality/docs/img/v31/opt-models.png · opt-where.png · data.json
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
D = ROOT / "data" / "rebuild" / "opt"
OUT = ROOT / "reality" / "docs" / "img" / "v31"
plt.rcParams["font.family"] = ["AppleGothic", "sans-serif"]
plt.rcParams["axes.unicode_minus"] = False

NAMES = {"mono": "깊이(MoGe-2)", "det": "물체 찾기(MM-G-DINO)", "seg": "윤곽(SAM 2.1)", "roma": "대응점(RoMa v2)"}
# 모델마다 보여 줄 판: (표 이름, 열쇠). 같은 결과를 내는 것(품질 그대로)과 품질이 바뀌는 것을 나눈다
PICK = {
    "mono": [("지금", "ref"), ("PyTorch 최선\n(fp16 무게+복사 줄임)", "halfw+lowcopy"), ("TensorRT fp16", "halfw+lowcopy+trt"),
             ("TensorRT fp8", "halfw+lowcopy+tfp8"), ("TensorRT NVFP4", "halfw+lowcopy+tnvfp4"), ("작은 입력(res5)", "vitl+halfw+lowcopy+res5")],
    "det": [("지금", "ref"), ("PyTorch 최선\n(어텐션 고침+compile)", "msda16+halfw+compile"), ("TensorRT", None), ("TensorRT fp8", None),
            ("TensorRT NVFP4", None), ("작은 모델(base)", "base+msda16+halfw")],
    "seg": [("지금", "ref"), ("PyTorch 최선\n(fp16 무게)", "halfw"), ("TensorRT fp16", "halfw+trt"), ("TensorRT fp8", "halfw+tfp8"),
            ("TensorRT NVFP4", "halfw+tnvfp4"), ("작은 모델(tiny)", "tiny+halfw")],
    "roma": [("지금", "ref"), ("PyTorch 최선\n(compile)", "base+compile"), ("TensorRT bf16", "trt"), ("TensorRT fp8", "tfp8"),
             ("TensorRT NVFP4", "tnvfp4"), ("빠른 설정+compile", "fast+compile")],
}


def quality(m, r):
    if m == "mono":
        return f"깊이 {r['depth_rel_err_pct']}%" if "depth_rel_err_pct" in r else ""
    if m == "det":
        return f"상자 {r['ref_boxes_found_pct']:.0f}%" if "ref_boxes_found_pct" in r else ""
    if m == "seg":
        return f"IoU {r['mask_iou_mean']:.3f}" if "mask_iou_mean" in r else ""
    if m == "roma":
        return f"{r['endpoint_px_median']}px" if "endpoint_px_median" in r else ""
    return ""


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    tab = {m: json.loads((D / f"{m}.json").read_text()) for m in NAMES}
    fig, axs = plt.subplots(1, 4, figsize=(18, 5.2))
    sheet = {}
    for ax, m in zip(axs, NAMES):
        labels, vals, cols, notes = [], [], [], []
        for lab, key in PICK[m]:
            r = tab[m].get(key) if key else None
            labels.append(lab)
            if not r or "per_unit_s" not in r:
                vals.append(0)
                cols.append("#bbbbbb")
                notes.append("엔진 못 만듦")
                continue
            vals.append(r["per_unit_s"] * 1000)
            q = quality(m, r)
            bad = (m == "mono" and r.get("depth_rel_err_pct", 0) > 1) or (m == "det" and r.get("ref_boxes_found_pct", 100) < 95) or \
                  (m == "seg" and r.get("mask_iou_mean", 1) < 0.98) or (m == "roma" and r.get("endpoint_px_median", 0) > 0.3)
            cols.append("#4a7ab8" if key == "ref" else ("#d0884a" if bad else ("#3f9a5a" if "TensorRT" not in lab else "#7a5aa8")))
            notes.append(q)
        y = range(len(labels))[::-1]
        ax.barh(list(y), vals, color=cols)
        for yi, v, n in zip(y, vals, notes):
            ax.text(v + 5, yi, (f"{v:.0f}ms  " if v else "") + n, va="center", fontsize=8.5)
        ax.set_yticks(list(y))
        ax.set_yticklabels(labels, fontsize=8.5)
        ax.set_title(NAMES[m], fontsize=11)
        ax.set_xlabel("한 장(쌍)에 ms" if m != "roma" else "한 쌍에 ms", fontsize=9)
        ax.set_xlim(0, max(vals) * 1.55)
        sheet[m] = {lab.replace("\n", " "): tab[m].get(key) if key else None for lab, key in PICK[m]}
    fig.suptitle("모델마다 한 장에 걸린 시간 — 파랑 지금 · 초록 PyTorch(결과 그대로) · 보라 TensorRT(결과 그대로) · 주황 결과가 바뀜 · 회색 엔진 못 만듦", fontsize=11)
    fig.tight_layout()
    fig.savefig(OUT / "opt-models.png", dpi=110)

    # GPU 시간이 어디에 쓰이나(프로파일) + ViT 몸통만 정밀도별
    prof = json.loads((D / "profile.json").read_text())
    vit = json.loads((D / "trt_vit.json").read_text())
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(15, 4.8), gridspec_kw={"width_ratios": [1.25, 1]})
    cats = ["gemm", "attention", "conv", "copy_cast", "elementwise", "sample", "norm_softmax", "other"]
    ko = {"gemm": "행렬곱", "attention": "어텐션", "conv": "합성곱", "copy_cast": "복사·형 변환", "elementwise": "원소별", "sample": "격자 샘플",
          "norm_softmax": "정규화·softmax", "other": "기타"}
    colors = ["#3f6fb0", "#6b9bd8", "#9fc0e8", "#d0884a", "#e3b07a", "#b85a5a", "#9a9a9a", "#cfcfcf"]
    left = [0.0] * 4
    ms = list(NAMES)
    for c, col in zip(cats, colors):
        v = [prof[m]["share_pct"].get(c, 0) for m in ms]
        a1.barh([NAMES[m] for m in ms][::-1], v[::-1], left=left[::-1], color=col, label=ko[c])
        left = [a + b for a, b in zip(left, v)]
    a1.set_xlim(0, 100)
    a1.set_xlabel("GPU 시간 몫(%) — 파랑 계열만 정밀도를 낮추면 빨라진다", fontsize=9)
    a1.legend(fontsize=8, ncol=4, loc="lower center", bbox_to_anchor=(0.5, -0.42))
    a1.set_title("모델마다 GPU 시간이 어디에 쓰이나(프로파일)", fontsize=11)
    keys = ["pytorch fp32", "pytorch fp16", "inductor fp16", "tensorrt fp16", "tensorrt bf16", "tensorrt fp8", "tensorrt nvfp4", "tensorrt int8"]
    lab, val, note, col = [], [], [], []
    for k in keys:
        r = vit.get(k, {})
        lab.append(k.replace("pytorch", "PyTorch").replace("inductor", "compile").replace("tensorrt", "TensorRT"))
        if "ms" in r:
            val.append(r["ms"])
            note.append(f"{r['ms']:.0f}ms · 오차 {r['rel_err_vs_fp32'] * 100:.1f}%")
            col.append("#d0884a" if r["rel_err_vs_fp32"] > 0.05 else ("#7a5aa8" if "tensorrt" in k else "#3f9a5a"))
        else:
            val.append(0)
            note.append("엔진 못 만듦")
            col.append("#bbbbbb")
    y = list(range(len(lab)))[::-1]
    a2.barh(y, val, color=col)
    for yi, v, n in zip(y, val, note):
        a2.text(v + 4, yi, n, va="center", fontsize=8.5)
    a2.set_yticks(y)
    a2.set_yticklabels(lab, fontsize=9)
    a2.set_xlim(0, 420)
    a2.set_xlabel("한 번에 ms (입력 1×3×658×1064, 토큰 3,572)", fontsize=9)
    a2.set_title("TensorRT에 가장 유리한 곳만: 깊이 모델의 ViT-L 몸통", fontsize=11)
    fig.tight_layout()
    fig.savefig(OUT / "opt-where.png", dpi=110)

    data = {"peak": json.loads((D / "peak.json").read_text()), "profile": {m: {k: v for k, v in prof[m].items() if k != "top"} for m in ms},
            "models": sheet, "vit": vit}
    data["maps"] = {}
    for f in sorted(D.glob("maps*.json")):  # 지도로 견준 판들(처음부터 다시 만든 지도)
        data["maps"].update(json.loads(f.read_text()))
    (OUT / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=1))
    print("남김:", OUT)


if __name__ == "__main__":
    main()
