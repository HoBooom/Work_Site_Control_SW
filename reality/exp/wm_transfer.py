"""Cosmos3-Nano-Sim-Transfer 시험(ADR 0025 ④): 지도를 길 따라 그린 영상(proxy)을 '흐림'·'윤곽' 조건으로 넣어 사진처럼 다시 그리게 하고, wm_bench.py --pred가 읽는 꼴로 정답 시점 장을 꺼낸다.

입력은 wm_bench.py --export가 내보낸 에피소드다(<export>/<scan>/<ring>/ep.json + proxy/rgb_NNNN.jpg, 길 위 12fps).
  - 960×600(16:10)은 지원 화면비(16:9)가 아니라서 좌우를 회색으로 채워 16:9로 만든 뒤 넣고, 나온 영상에서 같은 몫을 잘라 되돌린다(늘이지 않는다).
  - 장 수는 그대로(4k+1), 24fps로 적는다(학습 기본. 길 위 장과 1:1).
  - 가드레일은 끈다(--no-guardrails). VAE·글 토크나이저는 받은 HF 묶음 안의 것(프레임워크 5dc2d8b는 설정 덮어쓰기를 막는다).
출력: <out>/<control>/<scan>/<ring>/NNN.jpg (정답 시점 번호, 960×600) → wm_bench.py --pred transfer_blur=<out>/blur

Spark에서(cosmos-framework 환경):
  ~/src/wm/cosmos-framework/.venv/bin/python reality/exp/wm_transfer.py data/wm/s1 data/wm/transfer --controls blur,edge
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

W, H = 960, 600
PAD_W = round(H * 16 / 9)  # 1067: 16:9로 채운 폭
GREY = (128, 128, 128)
FPS = 24
PROMPT = (
    "A close-up video from a small camera mounted on the wrist of a desktop robot arm, slowly panning around a "
    "light wooden office desk. On the desk: a white sheet of paper, a short metal joint pin standing upright, "
    "a dark desk partition panel, a black cable tray and a few small office items. Soft indoor ceiling light, "
    "realistic photo, sharp focus, natural colors, no people, no hands."
)
WEIGHTS = Path.home() / "src/wm/weights"
# Spark(GB10)는 메모리를 CPU와 함께 써서 NVML이 GPU 메모리 크기를 주지 않는다(NVMLError_NotSupported).
# 프레임워크 코드는 고치지 않고, 띄울 때 그 물음만 torch.cuda.mem_get_info()의 전체 크기로 바꿔 끼운다.
LAUNCH = """
import sys, torch
total = lambda: int(torch.cuda.mem_get_info()[1])
import cosmos_framework.inference.preprocessing.omni_requests as o, cosmos_framework.inference.args as a, cosmos_framework.inference.inferencer as i
o._get_device_memory_bytes = a._get_device_memory_bytes = i._get_device_memory_bytes = total
sys.argv[0] = "cosmos_framework.scripts.inference"
from cosmos_framework.inference.runner import main
main()
"""


def pad_frame(img: Image.Image) -> Image.Image:
    canvas = Image.new("RGB", (PAD_W, H), GREY)
    canvas.paste(img.convert("RGB").resize((W, H)), ((PAD_W - W) // 2, 0))
    return canvas


def unpad_frame(img: Image.Image) -> Image.Image:
    w, h = img.size
    x0 = (PAD_W - W) / 2 / PAD_W * w
    return img.crop((round(x0), 0, round(w - x0), h)).resize((W, H), Image.BICUBIC)


def write_video(frames: list[Image.Image], path: Path, fps: int = FPS) -> None:
    import imageio.v3 as iio

    iio.imwrite(path, np.stack([np.asarray(f) for f in frames]), fps=fps, codec="libx264", quality=9)


def read_video(path: Path) -> list[Image.Image]:
    import imageio.v3 as iio

    return [Image.fromarray(f) for f in iio.imread(path)]


def request(name: str, video: Path, control: str, n: int, defaults: dict) -> dict:
    r = {
        **defaults,
        "name": name,
        "model_mode": "video2video",
        "prompt": PROMPT,
        "fps": float(FPS),
        "num_frames": n,
        "num_video_frames_per_chunk": n,
        "max_frames": n,
        "aspect_ratio": "16,9",
        "seed": 2025,
        "vision_path": str(video),
    }
    if control == "blur":
        r["blur"] = {"preset_blur_strength": "medium"}
    elif control == "edge":
        r["edge"] = {"preset_edge_threshold": "medium"}
    else:
        raise ValueError(control)
    return r


def run_cli(req: Path, out: Path, log: Path) -> float:
    ck = WEIGHTS / "Cosmos3-Nano-Sim-Transfer"   # HF 묶음 그대로(안의 vae/·text_tokenizer/를 쓴다. 이 판의 프레임워크는 설정 덮어쓰기를 받지 않는다)
    cmd = [
        sys.executable, "-c", LAUNCH,
        "-i", str(req), "-o", str(out),
        "--checkpoint-path", str(ck), "--credential-path", "",
        "--defaults-file", str(Path(__file__).resolve().parent / "wm_transfer_args.json"),
        "--autoregressive=True",
        "--cp-size", "1", "--cfgp-size", "1", "--dp-shard-size", "1", "--dp-replicate-size", "1",
        "--seed", "2025", "--num-outputs", "1", "--max-num-seqs", "1",
        "--num-steps", "4", "--guidance", "1", "--control-guidance", "1",
        "--kv-cache-inference-size", "0", "--attention-sink-size", "0",
        "--no-use-torch-compile", "--no-use-cuda-graphs", "--no-condition-stream-encode",
        "--no-diffusion-cache", "--prompt-upsampling=False", "--no-guardrails",
    ]
    t = time.time()
    with open(log, "w") as f:
        p = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, cwd=str(Path.home() / "src/wm/cosmos-framework"),
                           env={**os.environ, "HF_HUB_OFFLINE": "1"})
    if p.returncode:
        raise SystemExit(f"추론 실패({p.returncode}): {log}")
    return time.time() - t


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("export", help="wm_bench.py --export 폴더")
    ap.add_argument("out", help="결과 폴더(<out>/<control>/<scan>/<ring>/NNN.jpg)")
    ap.add_argument("--controls", default="blur", help="쉼표로: blur, edge")
    ap.add_argument("--rings", default="far,high")
    ap.add_argument("--limit", type=int, default=0, help="에피소드 수 제한(0 = 전부)")
    a = ap.parse_args()
    export, out = Path(a.export).resolve(), Path(a.out).resolve()
    defaults = json.loads((Path(__file__).resolve().parent / "wm_transfer_args.json").read_text())
    eps = sorted(p.parent for p in export.glob("*/*/ep.json") if p.parent.name in a.rings.split(","))
    if a.limit:
        eps = eps[: a.limit]
    report = []
    for ed in eps:
        ep = json.loads((ed / "ep.json").read_text())
        scan, ring = ep["scan"], ep["ring"]
        proxy = sorted((ed / "proxy").glob("rgb_*.jpg"))
        n = len(proxy) - (len(proxy) - 1) % 4  # 4k+1
        work = out / "_work" / scan / ring
        work.mkdir(parents=True, exist_ok=True)
        src = work / "proxy16x9.mp4"
        write_video([pad_frame(Image.open(p)) for p in proxy[:n]], src)
        for c in a.controls.split(","):
            req = work / f"{c}.json"
            req.write_text(json.dumps(request(f"{scan}_{ring}_{c}", src, c, n, defaults), indent=1))
            gen_dir = work / f"gen_{c}"
            sec = run_cli(req, gen_dir, work / f"{c}.log")
            vids = sorted(gen_dir.rglob("vision.mp4"))
            if not vids:
                raise SystemExit(f"vision.mp4 없음: {gen_dir}")
            frames = read_video(vids[0])
            dst = out / c / scan / ring
            dst.mkdir(parents=True, exist_ok=True)
            done = 0
            for s, k in enumerate(ep["path_index_of_step"]):
                if s == 0 or k is None or k >= len(frames):
                    continue
                unpad_frame(frames[k]).save(dst / f"{s:03d}.jpg", quality=95)
                done += 1
            # 견주기용: 같은 자리의 지도 그림(proxy)도 같은 길로 꺼내 둔다(16:9 왕복을 거친 것)
            report.append({"scan": scan, "ring": ring, "control": c, "frames_in": n, "frames_out": len(frames),
                           "gen_size": frames[0].size, "steps_written": done, "seconds": round(sec, 1)})
            print(json.dumps(report[-1], ensure_ascii=False), flush=True)
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
