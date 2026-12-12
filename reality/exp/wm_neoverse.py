"""NeoVerse(CVPR 2026, 4D 월드 모델)로 '팔이 이 길로 움직이면 손목 카메라에 무엇이 보일까'를 생성한다(ADR 0025, 시험 6).

NeoVerse는 넣은 영상(여기서는 한 장)으로 먼저 3D 가우시안을 스스로 짓고(WorldMirror 재구성기), 그것을 새 궤적으로 그린
'거친 그림 + 가림 마스크'를 조건으로 Wan2.1-T2V-14B(+ 4걸음 압축 LoRA)가 영상을 생성한다.

입력은 wm_bench.py --export가 내보낸 에피소드다(<export>/<scan>/<ring>/ep.json + frames/000.jpg).
  - 문맥: 실제 첫 영상 한 장(frames/000.jpg). Cosmos 시험과 같은 조건
  - 궤적: 길 위의 카메라 자세(path_world_to_cam). NeoVerse 좌표계로 옮긴다:
      재구성기가 낸 첫 카메라 자세 T0(보통 단위 행렬) @ [우리 첫 카메라에 대한 상대 자세, 이동 × 배율]
      배율 = 재구성기 깊이 ÷ 우리 삼각측량 깊이(frames/000_depth.npy)의 중앙값 비. 재구성기는 길이 단위를 모른다
  - 길이: Wan은 4k+1장. 길(12fps)을 건너뛰어 81장 안, 정답 장이 모두 들어가게 고른다(145 → 73, 97 → 49, 49 → 49)
  - 출력: <out>/neoverse/<scan>/<ring>/NNN.jpg(생성), <out>/neoverse_render/…(생성 전 재구성기 그림, 대조) → wm_bench.py --pred 로 잰다

--context N(여러 장, NeoVerse가 잘하는 조건): 첫 장 + 뺀 고리 밖의 실제 영상 N장(wm_bench.py --export … --context=N이 낸 context/)을
함께 넣는다. 재구성기가 낸 그 시점들의 자세와 우리 자세를 닮음 변환(회전은 카메라 방향들의 평균, 배율·이동은 카메라 중심의 최소제곱)으로
맞춰 길을 옮긴다. 출력 이름은 neoverse_ctxN, neoverse_ctxN_render.
--prior: 재구성기(WorldMirror)에 우리가 아는 카메라 자세(첫 장 기준 c2w)와 초점거리를 사전 정보로 준다(cond_flags = 광선·자세).
출력 이름 끝에 _prior가 붙는다.

Spark의 ~/env_neo(venv, torch는 ~/env_cosmos에서 빌림, transformers 4.57.6, gsplat은 git에서 빌드,
torch_scatter·decord는 쓰는 부분만 대신하는 작은 모듈)에서 NeoVerse 저장소(~/src/wm/NeoVerse) 안에서 돈다.
  cd ~/src/wm/NeoVerse && ~/env_neo/bin/python ~/welding-hitl/reality/exp/wm_neoverse.py ~/welding-hitl/data/wm/s1 ~/welding-hitl/data/wm/neo
맥에서는 돌리지 않는다.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np

W_GEN, H_GEN = 560, 336
PROMPT = ("A wrist-mounted camera on a small robot arm moves slowly above a cluttered office desk. "
          "A smooth video with complete scene content. Inpaint any missing regions naturally to match the surrounding scene.")


def pick_stride(n: int, max_frames: int = 81) -> int:
    """길 n장(12fps)에서 건너뛸 간격: (n-1)이 간격으로 나뉘고, 남는 장 수가 4k+1이고, 81장 안"""
    for st in range(1, n):
        if (n - 1) % st == 0 and ((n - 1) // st) % 4 == 0 and (n - 1) // st + 1 <= max_frames:
            return st
    raise ValueError(f"길 {n}장을 4k+1장으로 고를 수 없다")


def depth_scale(pred_depth: np.ndarray, ours: np.ndarray) -> float:
    """재구성기 깊이 ÷ 우리 깊이(같은 해상도). 우리 깊이가 있는 픽셀만, 중앙값의 비"""
    ok = np.isfinite(ours) & (ours > 1e-4) & np.isfinite(pred_depth) & (pred_depth > 1e-6)
    if ok.sum() < 100:
        raise ValueError("깊이를 견줄 픽셀이 너무 적다")
    return float(np.median(pred_depth[ok]) / np.median(ours[ok]))


def to_neo(c2w: list[np.ndarray], T0: np.ndarray, s: float) -> np.ndarray:
    """우리 c2w 길 → NeoVerse 좌표계 c2w 길"""
    inv0 = np.linalg.inv(c2w[0])
    out = []
    for T in c2w:
        R = inv0 @ T
        R = R.copy()
        R[:3, 3] *= s
        out.append(T0 @ R)
    return np.stack(out).astype(np.float32)


def sim3_align(ours: list[np.ndarray], neo: np.ndarray) -> tuple[float, np.ndarray, np.ndarray, dict]:
    """우리 c2w들 → NeoVerse c2w들의 닮음 변환(s, R, t): neo ≈ [R·R_i, s·R·c_i + t]. 회전은 방향들의 평균(SVD로 투영)"""
    M = sum(n[:3, :3] @ o[:3, :3].T for o, n in zip(ours, neo))
    U, _, Vt = np.linalg.svd(M)
    R = U @ np.diag([1, 1, np.sign(np.linalg.det(U @ Vt))]) @ Vt
    co = np.stack([o[:3, 3] for o in ours]) @ R.T
    cn = np.stack([n[:3, 3] for n in neo])
    a, b = co - co.mean(0), cn - cn.mean(0)
    s = float((a * b).sum() / max((a * a).sum(), 1e-12))
    t = cn.mean(0) - s * co.mean(0)
    rot_err = [float(np.degrees(np.arccos(np.clip((np.trace(n[:3, :3].T @ R @ o[:3, :3]) - 1) / 2, -1, 1)))) for o, n in zip(ours, neo)]
    pos_err = np.linalg.norm(s * co + t - cn, axis=1)
    spread = float(np.linalg.norm(b, axis=1).mean())
    return s, R, t, {"scale": round(s, 4), "rot_err_deg_median": round(float(np.median(rot_err)), 2),
                     "pos_err_rel_median": round(float(np.median(pos_err) / max(spread, 1e-9)), 3)}


def to_neo_sim3(c2w: list[np.ndarray], s: float, R: np.ndarray, t: np.ndarray) -> np.ndarray:
    out = []
    for T in c2w:
        A = np.eye(4)
        A[:3, :3] = R @ T[:3, :3]
        A[:3, 3] = s * (R @ T[:3, 3]) + t
        out.append(A)
    return np.stack(out).astype(np.float32)


def load_pipe(model_dir: str, low_vram: bool):
    import torch  # noqa: PLC0415
    from diffsynth.pipelines.wan_video_neoverse import WanVideoNeoVersePipeline  # noqa: PLC0415

    lora = str(Path(model_dir) / "NeoVerse/loras/Wan21_T2V_14B_lightx2v_cfg_step_distill_lora_rank64.safetensors")
    return WanVideoNeoVersePipeline.from_pretrained(
        local_model_path=model_dir, reconstructor_path=str(Path(model_dir) / "NeoVerse/reconstructor.ckpt"),
        lora_path=lora, lora_alpha=1.0, device="cuda", torch_dtype=torch.bfloat16, enable_vram_management=low_vram)


def run_episode(pipe, first, ours_depth: np.ndarray, c2w: list[np.ndarray], seed: int, alpha_th: float,
                ctx_imgs: list | None = None, ctx_c2w: list[np.ndarray] | None = None, K_gen: np.ndarray | None = None):
    """첫 장(+ 문맥 영상들) + 우리 길 → (생성 장들, 재구성기 그림들, 기록). inference.generate_video의 static 갈래를 그대로 옮겼다"""
    import torch  # noqa: PLC0415
    from torchvision.transforms import functional as F  # noqa: PLC0415
    from diffsynth.utils.auxiliary import homo_matrix_inverse  # noqa: PLC0415

    dev = pipe.device
    imgs = [first] + list(ctx_imgs or [])
    S = len(imgs)
    views = {
        "img": torch.stack([F.to_tensor(im)[None] for im in imgs], dim=1).to(dev),
        "is_target": torch.zeros((1, S), dtype=torch.bool, device=dev),
        "is_static": torch.ones((1, S), dtype=torch.bool, device=dev),
        "timestamp": torch.zeros((1, S), dtype=torch.int64, device=dev),
    }
    cond = [0, 0, 0]
    if K_gen is not None:                                   # 사전 정보: [깊이, 광선(초점거리), 자세]
        inv0 = np.linalg.inv(c2w[0])
        rel = np.stack([inv0 @ T for T in [c2w[0]] + list(ctx_c2w or [])]).astype(np.float32)
        views["camera_poses"] = torch.from_numpy(rel)[None].to(dev)
        views["camera_intrs"] = torch.from_numpy(np.repeat(K_gen[None].astype(np.float32), S, 0))[None].to(dev)
        cond = [0, 1, 1]
    if pipe.vram_management_enabled:
        pipe.reconstructor.to(dev)
    with torch.no_grad(), torch.amp.autocast("cuda", dtype=pipe.torch_dtype):
        pred = pipe.reconstructor(views, cond_flags=cond, is_inference=True, use_motion=False)
    if pipe.vram_management_enabled:
        pipe.reconstructor.cpu()
        torch.cuda.empty_cache()
    pd = pred["depth"][0, 0].float().squeeze().cpu().numpy()
    s = float("nan")
    if ours_depth is not None:
        if pd.shape != ours_depth.shape:
            from PIL import Image  # noqa: PLC0415
            ours_depth = np.asarray(Image.fromarray(ours_depth.astype(np.float32)).resize(pd.shape[::-1], Image.NEAREST))
        s = depth_scale(pd, ours_depth)
    T0 = pred["rendered_extrinsics"][0][0].float().cpu().numpy()
    align = {}
    if S > 1:
        neo = pred["rendered_extrinsics"][0][:S].float().cpu().numpy()
        sa, Ra, ta, align = sim3_align([c2w[0]] + list(ctx_c2w), neo)
        tgt = torch.from_numpy(to_neo_sim3(c2w, sa, Ra, ta)).to(dev)
    else:
        tgt = torch.from_numpy(to_neo(c2w, T0, s)).to(dev)
    K = pred["rendered_intrinsics"][0][:1].repeat(len(tgt), 1, 1)
    ts = pred["rendered_timestamps"][0][:1].repeat(len(tgt))
    with torch.no_grad():
        rgb, depth, alpha = pipe.reconstructor.gs_renderer.rasterizer.forward(
            pred["splats"], render_viewmats=[homo_matrix_inverse(tgt)], render_Ks=[K], render_timestamps=[ts],
            sh_degree=0, width=W_GEN, height=H_GEN)
    mask = (alpha > alpha_th).float()
    rgb[0, 0] = views["img"][0, 0].permute(1, 2, 0)
    mask[0, 0] = 1.0
    t0 = time.time()
    with torch.no_grad():
        frames = pipe(prompt=PROMPT, negative_prompt="", seed=seed, rand_device=dev, height=H_GEN, width=W_GEN,
                      num_frames=len(tgt), cfg_scale=1.0, num_inference_steps=4, tiled=False,
                      source_views=views, target_rgb=rgb, target_depth=depth, target_mask=mask,
                      target_poses=tgt.unsqueeze(0), target_intrs=K.unsqueeze(0))
    torch.cuda.synchronize()
    from PIL import Image  # noqa: PLC0415
    renders = [Image.fromarray((rgb[0, i].clamp(0, 1).float().cpu().numpy() * 255).astype(np.uint8)) for i in range(len(tgt))]
    log = {"context": S - 1, "prior": cond, "align": align, "scale": round(s, 4), "pred_depth_median": round(float(np.median(pd)), 4), "T0_is_identity": bool(np.allclose(T0, np.eye(4), atol=1e-3)),
           "frames": len(tgt), "gen_s": round(time.time() - t0, 1),
           "mask_mean": [round(float(mask[0, i].mean()), 3) for i in range(0, len(tgt), max(1, len(tgt) // 8))]}
    return list(frames), renders, log


def run_chase(pipe, exp: Path, ctx_root: Path, out: Path, a, save_video) -> None:
    """뒤 위 길: 정답 사진이 없다. 첫 장(둘러본 자세) + 그 자세에 가장 가까운 실제 영상 16장(+ 우리 자세 사전 정보)으로
    NeoVerse가 지은 3D(생성 전 그림)와 생성 영상을 길 따라 낸다. 같은 길의 지도 그림(proxy/rgb_NNNN.png)과 나란히 보기 위함"""
    from PIL import Image  # noqa: PLC0415

    for ed in sorted(p.parent for p in exp.glob("*/chase/ep.json")):
        ep = json.loads((ed / "ep.json").read_text())
        W, H = ep["size"]
        full = [np.linalg.inv(np.array(v)) for v in ep["path_world_to_cam"]]
        idx = np.unique(np.round(np.linspace(0, len(full) - 1, 4 * ((len(full) - 1) // 4) + 1)).astype(int))
        c2w = [full[i] for i in idx]
        first = Image.open(ed / "first.jpg").convert("RGB").resize((W_GEN, H_GEN), Image.LANCZOS)
        pool = []                                            # (자세, 그림 경로): 같은 둘러보기에서 내보낸 실제 영상 전부
        for rd in sorted((ctx_root / ep["scan"]).glob("*/ep.json")):
            r = json.loads(rd.read_text())
            for st in r.get("steps", []):
                pool.append((np.linalg.inv(np.array(st["world_to_cam"])), rd.parent / "frames" / f"{st['n']:03d}.jpg"))
            cj = rd.parent / "context" / "context.json"
            if cj.exists():
                for v in json.loads(cj.read_text())["views"]:
                    pool.append((np.linalg.inv(np.array(v["world_to_cam"])), rd.parent / "context" / f"{v['n']:03d}.jpg"))
        c0 = c2w[0][:3, 3]
        pool = [p for p in pool if np.linalg.norm(p[0][:3, 3] - c0) > 1e-4]
        pick = sorted(pool, key=lambda p: float(np.linalg.norm(p[0][:3, 3] - c0)))[: a.context or 16]
        ctx_imgs = [Image.open(f).convert("RGB").resize((W_GEN, H_GEN), Image.LANCZOS) for _, f in pick]
        ctx_c2w = [T for T, _ in pick]
        K_gen = None
        if a.prior:
            K_gen = np.array(ep["K"], float)
            K_gen[0] *= W_GEN / W
            K_gen[1] *= H_GEN / H
        frames, renders, log = run_episode(pipe, first, None, c2w, a.seed, a.alpha, ctx_imgs, ctx_c2w, K_gen)
        dst = out / "chase" / ep["scan"]
        dst.mkdir(parents=True, exist_ok=True)
        for j, i in enumerate(idx):
            frames[j].resize((W, H), Image.BICUBIC).save(dst / f"gen_{i:04d}.jpg", quality=92)
            renders[j].resize((W, H), Image.BICUBIC).save(dst / f"render_{i:04d}.jpg", quality=92)
        save_video(frames, str(dst / "gen.mp4"), fps=12)
        save_video(renders, str(dst / "render.mp4"), fps=12)
        (dst / "log.json").write_text(json.dumps({"path_index": idx.tolist(), "context_files": [str(f) for _, f in pick], **log}, ensure_ascii=False, indent=1))
        print(json.dumps({"scan": ep["scan"], **log}, ensure_ascii=False)[:600], flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("export", help="wm_bench.py --export 폴더")
    ap.add_argument("out", help="생성 영상을 둘 폴더(<out>/neoverse/<scan>/<ring>/NNN.jpg)")
    ap.add_argument("--models", default="models", help="NeoVerse 저장소의 models 폴더(models/NeoVerse → 받은 가중치)")
    ap.add_argument("--rings", default="far,high")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--alpha", type=float, default=0.95, help="재구성기 그림을 믿는 알파 문턱(아래는 생성이 메운다)")
    ap.add_argument("--low-vram", action="store_true")
    ap.add_argument("--prior", action="store_true", help="우리 카메라 자세·초점거리를 재구성기 사전 정보로")
    ap.add_argument("--context", type=int, default=0, help="문맥 영상 장수(0 = 첫 장만). 에피소드에 context/가 있어야 한다")
    ap.add_argument("--chase", default="", help="뒤 위로 올라가는 길(<export>/<scan>/chase)을 그린다. 값 = 문맥 영상을 고를 내보내기(--context로 낸 것)")
    a = ap.parse_args()

    import sys  # noqa: PLC0415

    sys.path.insert(0, str(Path.cwd()))                 # NeoVerse 저장소 안에서 돌린다(diffsynth)
    import torch  # noqa: PLC0415
    from PIL import Image  # noqa: PLC0415
    from diffsynth import save_video  # noqa: PLC0415

    exp, out = Path(a.export), Path(a.out)
    if a.chase:
        pipe = load_pipe(a.models, a.low_vram)
        run_chase(pipe, exp, Path(a.chase), out, a, save_video)
        return
    eps = sorted(p.parent for p in exp.glob("*/*/ep.json") if p.parent.name in a.rings.split(","))
    print(f"에피소드 {len(eps)}개: {[f'{e.parent.name[-10:]}/{e.name}' for e in eps]}", flush=True)
    t0 = time.time()
    pipe = load_pipe(a.models, a.low_vram)
    torch.cuda.synchronize()
    report = {"load_s": round(time.time() - t0, 1), "size": [W_GEN, H_GEN], "steps": 4, "alpha": a.alpha, "episodes": []}
    print(f"모델 올림 {report['load_s']}s, 메모리 {torch.cuda.max_memory_allocated() / 1e9:.1f}GB", flush=True)
    for ed in eps:
        ep = json.loads((ed / "ep.json").read_text())
        W, H = ep["size"]
        full = [np.linalg.inv(np.array(v)) for v in ep["path_world_to_cam"]]
        st = pick_stride(len(full))
        c2w = full[::st]
        first = Image.open(ed / "frames" / "000.jpg").convert("RGB").resize((W_GEN, H_GEN), Image.LANCZOS)
        d = np.load(ed / "frames" / "000_depth.npy")
        dz = np.asarray(Image.fromarray(d.astype(np.float32)).resize((W_GEN, H_GEN), Image.NEAREST))
        ctx_imgs = ctx_c2w = None
        if a.context:
            cj = json.loads((ed / "context" / "context.json").read_text())["views"][: a.context]
            ctx_imgs = [Image.open(ed / "context" / f"{v['n']:03d}.jpg").convert("RGB").resize((W_GEN, H_GEN), Image.LANCZOS) for v in cj]
            ctx_c2w = [np.linalg.inv(np.array(v["world_to_cam"])) for v in cj]
        tag = (f"neoverse_ctx{a.context}" if a.context else "neoverse") + ("_prior" if a.prior else "")
        K_gen = None
        if a.prior:
            K_gen = np.array(ep["K"], float)
            K_gen[0] *= W_GEN / W
            K_gen[1] *= H_GEN / H
        t1 = time.time()
        frames, renders, log = run_episode(pipe, first, dz, c2w, a.seed, a.alpha, ctx_imgs, ctx_c2w, K_gen)
        for name, pics in ((tag, frames), (f"{tag}_render", renders)):
            dst = out / name / ep["scan"] / ep["ring"]
            dst.mkdir(parents=True, exist_ok=True)
            for s in ep["steps"]:
                if s["n"] == 0:
                    continue
                k = ep["path_index_of_step"][s["n"]] // st
                if k < len(pics):
                    pics[k].resize((W, H), Image.BICUBIC).save(dst / f"{s['n']:03d}.jpg", quality=95)
        vd = out / "video"
        vd.mkdir(parents=True, exist_ok=True)
        save_video(frames, str(vd / f"{tag}-{ep['scan'][-10:]}-{ep['ring']}.mp4"), fps=12)
        save_video(renders, str(vd / f"{tag}-{ep['scan'][-10:]}-{ep['ring']}-render.mp4"), fps=12)
        # 빠른 점수: 정답 장을 생성 해상도로 줄여 전체 화면 PSNR. copy = 첫 장 그대로
        quick = []
        ps = lambda x, r: round(float(10 * np.log10(255.0**2 / max(((x - r) ** 2).mean(), 1e-6))), 2)  # noqa: E731
        cp = np.asarray(first, float)
        for s in ep["steps"][1:]:
            k = ep["path_index_of_step"][s["n"]] // st
            f = ed / "frames" / f"{s['n']:03d}.jpg"
            if k >= len(frames) or not f.exists():
                continue
            real = np.asarray(Image.open(f).convert("RGB").resize((W_GEN, H_GEN), Image.BICUBIC), float)
            quick.append({"n": s["n"], "gen": ps(np.asarray(frames[k].resize((W_GEN, H_GEN)), float), real),
                          "render": ps(np.asarray(renders[k], float), real), "copy": ps(cp, real)})
        rec = {"scan": ep["scan"], "ring": ep["ring"], "stride": st, **log, "seconds": round(time.time() - t1, 1),
               "quick": quick, "peak_gb": round(torch.cuda.max_memory_allocated() / 1e9, 1)}
        report["episodes"].append(rec)
        print(json.dumps(rec, ensure_ascii=False), flush=True)
        (out / f"report-{tag}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print("끝", flush=True)


if __name__ == "__main__":
    main()
