"""ArtiFixer 1.3B 시험(ADR 0025 ⑤): 우리 지도 그림(뺀 고리 없이 배운 스플랫)을 ArtiFixer가 고치게 하고, wm_bench.py --pred가 읽는 꼴로 꺼낸다.

입력은 wm_bench.py --export … --artifixer가 만든 장면이다(<export>/<scan>/<ring>/artifixer/split.json, 실제 사진 = 참조, 지도 그림·불투명도 = 고칠 것).
  1) 설명 임베딩: 아래 PROMPT를 Wan2.1-T2V-1.3B의 UMT5로 바꿔 caption.h5에 쓴다(ArtiFixer 기본은 Qwen3-VL로 설명을 짓지만 받지 않았다).
  2) 추론: model_eval.run_inference(kv_cache, 4걸음, 7/21/7, camera_pose_alignment mean), 고칠 시점 = 뺀 고리 전부.
  3) 꺼내기: 고친 장을 <out>/<scan>/<ring>/NNN.jpg(정답 시점 번호, 960×600)로.

Spark에서(~/env_af):
  ~/env_af/bin/python reality/exp/wm_artifixer.py data/wm/s2 data/wm/artifixer
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image

W, H = 960, 600
WEIGHTS = Path.home() / "src/wm/weights"
BASE = WEIGHTS / "Wan2.1-T2V-1.3B-Diffusers"
CKPT = WEIGHTS / "ArtiFixer/artifixer-1.3b.pt"
CODE = Path.home() / "src/wm/ArtiFixer"
PROMPT = (
    "A close-up view from a small camera on the wrist of a desktop robot arm, looking down at a light wooden office "
    "desk with a white sheet of paper, a short metal joint pin standing upright, a dark desk partition panel and a "
    "black cable tray. Soft indoor light, realistic photo."
)


def write_caption(scene: Path, n_frames: int, fps: float = 12.0) -> None:
    import h5py
    import numpy as np
    import torch

    sys.path.insert(0, str(CODE))
    from data_processing.captioning.generate_captions import generate_text_embedding, get_text_encoder_and_tokenizer

    enc, tok = get_text_encoder_and_tokenizer(str(BASE))
    with torch.inference_mode():
        emb = generate_text_embedding(PROMPT, enc, tok, 512)
    with h5py.File(scene / "caption.h5", "w") as hf:
        d = hf.create_dataset("caption_0", data=emb)
        d.attrs["caption"] = PROMPT
        d.attrs["image_indices"] = np.arange(n_frames)
        d.attrs["fps"] = float(fps)
    del enc
    torch.cuda.empty_cache()


def run(scene: Path, save: Path, log: Path, views: int) -> float:
    cmd = [
        sys.executable, "-m", "model_eval.run_inference",
        "--evalset", "reconstructed_colmap",
        "--checkpoint", str(CKPT), "--model_id", str(BASE),
        "--save_dir", str(save), "--render_name", "af13",
        "--split_path", str(scene / "split.json"), "--render_trajectory", "trajectory",
        "--inference_pipeline", "kv_cache", "--num_inference_steps", "4",
        "--frames_per_block", "7", "--local_attn_size", "21", "--sink_size", "7",
        "--camera_pose_alignment", "mean", "--seed", "42", "--num_views", str(views),
    ]
    t = time.time()
    with open(log, "w") as f:
        p = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, cwd=str(CODE), env={**os.environ, "HF_HUB_OFFLINE": "1"})
    if p.returncode:
        raise SystemExit(f"추론 실패({p.returncode}): {log}")
    return time.time() - t


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("export")
    ap.add_argument("out")
    ap.add_argument("--views", type=int, default=12, help="참조로 쓸 실제 사진 수(ArtiFixer 기본 12)")
    a = ap.parse_args()
    export, out = Path(a.export).resolve(), Path(a.out).resolve()
    report = []
    for split in sorted(export.glob("*/*/artifixer/split.json")):
        scene = split.parent
        ring, scan = scene.parent.name, scene.parent.parent.name
        tr = json.loads((scene / "transforms.json").read_text())
        if not (scene / "caption.h5").exists():
            write_caption(scene, len(tr["frames"]))
        save = out / "_work" / scan / ring
        save.mkdir(parents=True, exist_ok=True)
        sec = run(scene, save, save / "run.log", a.views)
        steps = json.loads((scene / "steps.json").read_text())
        pngs = {int(p.stem): p for p in save.rglob("frames/batch_*/*/*.png") if p.parent.name in ("pred", "output", "prediction")}
        if not pngs:   # 이름이 다르면 가장 많은 장을 가진 폴더를 고른다
            dirs = {}
            for p in save.rglob("frames/batch_*/*/*.png"):
                dirs.setdefault(p.parent, []).append(p)
            raise SystemExit(f"고친 장 폴더를 못 찾음: {sorted((str(d), len(v)) for d, v in dirs.items())}")
        dst = out / scan / ring
        dst.mkdir(parents=True, exist_ok=True)
        done = 0
        for n, k in enumerate(steps["target_k"]):
            if n and k in pngs:
                Image.open(pngs[k]).convert("RGB").resize((W, H), Image.BICUBIC).save(dst / f"{n:03d}.jpg", quality=95)
                done += 1
        report.append({"scan": scan, "ring": ring, "targets": len(steps["target_k"]), "written": done, "seconds": round(sec, 1)})
        print(json.dumps(report[-1], ensure_ascii=False), flush=True)
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
