"""Cosmos 3 Edge로 '팔이 이 길로 움직이면 손목 카메라에 무엇이 보일까'를 생성한다(ADR 0025, 시험 3).

입력은 wm_bench.py --export가 내보낸 에피소드다(<export>/<scan>/<ring>/ep.json + frames/000.jpg).
  - 문맥: 실제 첫 영상 한 장(frames/000.jpg)
  - 행동: 길 위의 카메라 자세(path_world_to_cam, 12fps) → Cosmos의 camera_pose 9D 행동
  - 출력: <out>/<variant>/<scan>/<ring>/NNN.jpg (정답 시점 번호, 960×600으로 키움) → wm_bench.py --pred 로 잰다

행동 규약(NVIDIA cosmos-framework inference/camera.py의 기본값을 그대로 따랐다):
  - 자세는 카메라→세계(c2w), OpenCV 축(x 오른쪽, y 아래, z 앞), 길이 m
  - backward_chunk_anchored_16f: 16장 묶음마다 '묶음 앞 장'에 대한 상대 자세 inv(P[a]) @ P[a+1+i]
  - 한 줄 = [이동 3, 회전 행렬의 첫 두 열 6](rot6d)
  - global_asinh: y = asinh((x - offset) / scale) / asinh(1), offset·scale은 9D의 q01·q99(이동은 0 ± 0.2822m)
  diffusers의 Cosmos3OmniPipeline은 raw_actions를 그대로 쓰므로 정규화는 여기서 한다.

변형(행동이 실제로 쓰이는지 보는 대조군):
  true = 실제 길, zero = 제자리(행동 0 = 움직이지 않음), shuffle = 16장 묶음의 순서를 섞은 길

가드레일(cosmos_guardrail, 받으려면 허락이 필요한 모델)은 끈다: enable_safety_checker=False.
Spark의 ~/env_cosmos(diffusers main + torch)에서 돈다. 맥에서는 돌리지 않는다.
"""
from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path

import numpy as np

CHUNK = 16
FPS = 12
TIER = 256
# global_asinh_v1_backward_anchored_gripper_metric.json의 앞 9개(ego 9D)
Q01 = np.array([-0.2822, -0.2822, -0.2822, 0.7098, -0.528, -0.212, -0.5263, 0.7178, -0.2239])
Q99 = np.array([0.2822, 0.2822, 0.2822, 1.0, 0.5213, 0.2033, 0.5299, 1.0, 0.2592])
OFFSET, SCALE = (Q99 + Q01) / 2.0, np.maximum((Q99 - Q01) / 2.0, 1e-8)
PROMPT = "A wrist-mounted camera on a small robot arm moves slowly above a cluttered office desk."


# 규약 시험용(기본은 NVIDIA 추론 기본값). conv: anchored16 | framewise. rot_t: 회전 블록을 전치(행 기준으로 읽는 경우). tscale: 이동 배율
CONV = {"conv": "anchored16", "rot_t": False, "tscale": 1.0}


def pose_vec(T: np.ndarray) -> np.ndarray:
    """4×4 상대 자세 → [이동 3, 회전 첫 두 열 6]"""
    R = T[:3, :3].T if CONV["rot_t"] else T[:3, :3]
    return np.concatenate([T[:3, 3] * CONV["tscale"], R[:, 0], R[:, 1]])


def chunk_actions(c2w: list[np.ndarray], start: int) -> np.ndarray:
    """start 장을 문맥으로 하는 묶음의 16줄 행동(정규화 전). 길이 모자라면 마지막 자세로 채운다"""
    n = len(c2w)
    at = lambda j: c2w[min(j, n - 1)]  # noqa: E731
    if CONV["conv"] == "framewise":
        return np.stack([pose_vec(np.linalg.inv(at(start + i)) @ at(start + 1 + i)) for i in range(CHUNK)])
    inv_a = np.linalg.inv(c2w[start])
    return np.stack([pose_vec(inv_a @ at(start + 1 + i)) for i in range(CHUNK)])


def normalize(a: np.ndarray) -> np.ndarray:
    return np.arcsinh((a - OFFSET) / SCALE) / math.asinh(1.0)


def variant_path(c2w: list[np.ndarray], variant: str, seed: int = 0) -> list[np.ndarray]:
    """대조군 길. zero: 첫 자세에 머문다. reverse: 한 걸음마다 거꾸로(같은 양, 반대 방향). shuffle: 한 걸음들의 순서를 섞어 다시 잇는다"""
    if variant == "true":
        return c2w
    if variant == "zero":
        return [c2w[0]] * len(c2w)
    if variant == "reverse":
        out = [c2w[0]]
        for i in range(len(c2w) - 1):
            out.append(out[-1] @ np.linalg.inv(np.linalg.inv(c2w[i]) @ c2w[i + 1]))
        return out
    if variant == "shuffle":
        steps = [np.linalg.inv(c2w[i]) @ c2w[i + 1] for i in range(len(c2w) - 1)]
        rng = np.random.default_rng(seed)
        rng.shuffle(steps)
        out = [c2w[0]]
        for d in steps:
            out.append(out[-1] @ d)
        return out
    raise ValueError(variant)


def load_pipe(weights: str):
    import torch  # noqa: PLC0415
    from diffusers import Cosmos3OmniPipeline  # noqa: PLC0415
    from diffusers.schedulers.scheduling_unipc_multistep import UniPCMultistepScheduler  # noqa: PLC0415

    pipe = Cosmos3OmniPipeline.from_pretrained(weights, torch_dtype=torch.bfloat16, enable_safety_checker=False)
    pipe.to("cuda")
    pipe.scheduler = UniPCMultistepScheduler.from_config(pipe.scheduler.config, flow_shift=10.0, use_karras_sigmas=False)
    return pipe


def rollout(pipe, first, c2w: list[np.ndarray], steps: int, seed: int) -> tuple[list, list[dict]]:
    """첫 영상 + 길 → 생성 영상(길의 장마다 한 장, 첫 장은 문맥). 묶음마다 앞 묶음의 마지막 생성 장을 문맥으로 잇는다"""
    import torch  # noqa: PLC0415
    from diffusers import CosmosActionCondition  # noqa: PLC0415

    frames = [first]
    cur = first
    log = []
    for c, start in enumerate(range(0, len(c2w) - 1, CHUNK)):
        raw = chunk_actions(c2w, start)
        act = normalize(raw)
        t0 = time.time()
        res = pipe(
            prompt=PROMPT,
            action=CosmosActionCondition(
                mode="forward_dynamics", chunk_size=CHUNK, domain_name="camera_pose", resolution_tier=TIER,
                raw_actions=torch.tensor(act, dtype=torch.float32), image=cur, view_point="wrist_view",
            ),
            fps=FPS, num_inference_steps=steps, guidance_scale=1.0,
            generator=torch.Generator(device="cuda").manual_seed(seed + c), use_system_prompt=False,
        )
        vid = list(res.video)
        torch.cuda.synchronize()
        log.append({"chunk": c, "start": start, "seconds": round(time.time() - t0, 2), "frames": len(vid),
                    "size": list(vid[0].size), "act_abs_max": round(float(np.abs(act).max()), 3),
                    "move_m": round(float(np.linalg.norm(raw[-1, :3])), 4)})
        frames.extend(vid[1:])
        cur = vid[-1]
    return frames[: len(c2w)], log


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("export", help="wm_bench.py --export 폴더")
    ap.add_argument("out", help="생성 영상을 둘 폴더(<out>/<variant>/<scan>/<ring>/NNN.jpg)")
    ap.add_argument("--weights", default=str(Path.home() / "src/wm/weights/Cosmos3-Edge"))
    ap.add_argument("--rings", default="far,high")
    ap.add_argument("--variants", default="true,zero,shuffle")
    ap.add_argument("--steps", type=int, default=30)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--conv", default="anchored16", choices=["anchored16", "framewise"])
    ap.add_argument("--rot-t", action="store_true")
    ap.add_argument("--tscale", type=float, default=1.0)
    ap.add_argument("--limit", type=int, default=0, help="길의 앞 몇 장만(0 = 전부). 시험 삼아 한 묶음만 돌릴 때 17")
    a = ap.parse_args()
    from PIL import Image  # noqa: PLC0415

    import torch  # noqa: PLC0415

    CONV.update(conv=a.conv, rot_t=a.rot_t, tscale=a.tscale)
    exp, out = Path(a.export), Path(a.out)
    eps = sorted(p.parent for p in exp.glob("*/*/ep.json") if p.parent.name in a.rings.split(","))
    print(f"에피소드 {len(eps)}개: {[f'{e.parent.name[-10:]}/{e.name}' for e in eps]}", flush=True)
    t0 = time.time()
    pipe = load_pipe(a.weights)
    torch.cuda.synchronize()
    report = {"load_s": round(time.time() - t0, 1), "steps": a.steps, "tier": TIER, "chunk": CHUNK, "episodes": []}
    print(f"모델 올림 {report['load_s']}s, 메모리 {torch.cuda.max_memory_allocated() / 1e9:.1f}GB", flush=True)
    for ed in eps:
        ep = json.loads((ed / "ep.json").read_text())
        W, H = ep["size"]
        c2w = [np.linalg.inv(np.array(v)) for v in ep["path_world_to_cam"]]
        if a.limit:
            c2w = c2w[: a.limit]
        first = Image.open(ed / "frames" / "000.jpg").convert("RGB")
        for var in a.variants.split(","):
            path = variant_path(c2w, var, a.seed)
            t1 = time.time()
            frames, log = rollout(pipe, first, path, a.steps, a.seed)
            dst = out / var / ep["scan"] / ep["ring"]
            dst.mkdir(parents=True, exist_ok=True)
            for s in ep["steps"]:
                k = ep["path_index_of_step"][s["n"]] if s["n"] < len(ep["path_index_of_step"]) else None
                if k is None or k >= len(frames) or s["n"] == 0:
                    continue
                frames[k].resize((W, H), Image.BICUBIC).save(dst / f"{s['n']:03d}.jpg", quality=95)
            # 길 전체 영상(보는 용도)
            vd = out / "video" / var
            vd.mkdir(parents=True, exist_ok=True)
            from diffusers.utils import export_to_video  # noqa: PLC0415
            gw, gh = frames[-1].size
            export_to_video([f.resize((gw, gh), Image.BICUBIC) for f in frames], str(vd / f"{ep['scan'][-10:]}-{ep['ring']}.mp4"),
                            fps=FPS, macro_block_size=1)
            # 빠른 점수: 정답 장(frames/NNN.jpg)을 생성 해상도로 줄여 전체 화면 PSNR. copy = 첫 장을 그대로 냈을 때
            gw, gh = frames[-1].size
            quick = []
            for s in ep["steps"][1:]:
                k = ep["path_index_of_step"][s["n"]]
                f = ed / "frames" / f"{s['n']:03d}.jpg"
                if k >= len(frames) or not f.exists():
                    continue
                real = np.asarray(Image.open(f).convert("RGB").resize((gw, gh), Image.BICUBIC), float)
                gen = np.asarray(frames[k].resize((gw, gh), Image.BICUBIC), float)
                cp = np.asarray(first.resize((gw, gh), Image.BICUBIC), float)
                ps = lambda x: round(float(10 * np.log10(255.0**2 / max(((x - real) ** 2).mean(), 1e-6))), 2)  # noqa: E731
                quick.append({"n": s["n"], "gen": ps(gen), "copy": ps(cp)})
            rec = {"scan": ep["scan"], "ring": ep["ring"], "variant": var, "conv": dict(CONV), "quick": quick,
                   "frames": len(frames), "seconds": round(time.time() - t1, 1),
                   "chunks": log, "peak_gb": round(torch.cuda.max_memory_allocated() / 1e9, 1)}
            report["episodes"].append(rec)
            print(json.dumps(rec, ensure_ascii=False), flush=True)
            (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print("끝", flush=True)


if __name__ == "__main__":
    main()
