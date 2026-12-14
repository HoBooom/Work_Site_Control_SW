"""바깥에서 폰으로 돌며 찍은 사진으로 스플랫을 만들고 우리 지도 좌표에 맞춘다(ADR 0040: 사전 스캔 바탕).

  (맥)   reality/exp/phone_sfm.py data/phone/<name>                         사진마다 카메라 자세
  (Spark) python reality/exp/phone_splat.py train  data/phone/<name>        스플랫 학습(표준 3DGS: 드문 점에서 시작, 쪼개고 늘리기, 각도에 따른 색)
  (Spark) python reality/exp/phone_splat.py align  data/phone/<name> --map data/rebuild/<scan>.npz    프레임으로 우리 작업대 좌표에 맞춤
  (Spark) python reality/exp/phone_splat.py render data/phone/<name> --path data/wm/orbit/splat_path.json --out <dir>
  (맥)   python reality/exp/phone_splat.py video  <dir> --map data/rebuild/<scan>.npz --out x.mp4      우리 인식(각재·마디)을 얹어 영상으로

우리 스플랫(reality/splat.py)과 다른 점: 사진이 사방에서 찍혀 있어 표준 방식 그대로 쓴다(깊이 정답 없음, 쪼개고 늘리기 켬, 구면 조화 3차로 각도에 따른 색).
맞추기: 폰 좌표는 길이도 방향도 제멋대로다. 작업대 면(가장 큰 평면) → 위 방향과 높이 0, 프레임 위 가로대(높은 곳의 가장 긴 직선)와 기둥 셋 →
길이 배율과 수평 돌림·옮김. 기준은 우리 지도가 찾은 프레임(frame_fit)이다.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
sys.path.insert(0, str(HERE))


def load_sfm(root: Path, scale: float):
    """카메라 안쪽 값(줄인 크기 기준), 사진 이름, 세계→카메라, 드문 점"""
    sj = json.loads((root / "sfm.json").read_text())
    cam = sj["camera"]
    f, cx, cy = cam["params"][:3]
    k1 = cam["params"][3] if len(cam["params"]) > 3 else 0.0
    W, H = int(round(cam["width"] * scale)), int(round(cam["height"] * scale))
    K = np.array([[f * scale, 0, cx * scale], [0, f * scale, cy * scale], [0, 0, 1.0]])
    names = [v["name"] for v in sj["views"]]
    w2c = np.array([v["world_to_cam"] for v in sj["views"]], float)
    z = np.load(root / "sfm_points.npz")
    return K, (W, H), k1, names, w2c, z["P"].astype(float), z["C"]


def cmd_train(a) -> None:
    import cv2  # noqa: PLC0415
    import torch  # noqa: PLC0415
    from gsplat import DefaultStrategy, rasterization  # noqa: PLC0415
    from scipy.spatial import cKDTree  # noqa: PLC0415

    import splat as SP  # noqa: PLC0415

    root = Path(a.dir)
    K, (W, H), k1, names, w2c, P, C = load_sfm(root, a.scale)
    dev = "cuda"
    # 사진: 줄이고 렌즈 휨을 편다(SIMPLE_RADIAL k1)
    Kcv, dist = K.copy(), np.array([k1, 0, 0, 0], float)
    imgs = []
    for n in names:
        im = cv2.imread(str(root / "images" / n))
        im = cv2.resize(im, (W, H), interpolation=cv2.INTER_AREA)
        im = cv2.undistort(im, Kcv, dist)
        imgs.append(torch.from_numpy(cv2.cvtColor(im, cv2.COLOR_BGR2RGB)))
    rgb = torch.stack(imgs).to(dev)                                   # (N, H, W, 3) uint8
    vm = torch.tensor(w2c, dtype=torch.float32, device=dev)
    Kt = torch.tensor(K, dtype=torch.float32, device=dev)[None]
    centers = -np.einsum("nij,ni->nj", w2c[:, :3, :3], w2c[:, :3, 3])
    scene = float(np.linalg.norm(centers - centers.mean(0), axis=1).max()) * 1.1
    # 처음: 드문 점. 크기는 이웃 셋까지의 평균 거리
    d, _ = cKDTree(P).query(P, k=4)
    sc0 = np.clip(d[:, 1:].mean(1), 1e-7, None)
    sh_deg = 3
    sh0 = (np.asarray(C, float) / 255.0 - 0.5) / 0.28209479177387814
    par = torch.nn.ParameterDict({
        "means": torch.nn.Parameter(torch.tensor(P, dtype=torch.float32)),
        "scales": torch.nn.Parameter(torch.log(torch.tensor(sc0, dtype=torch.float32))[:, None].repeat(1, 3)),
        "quats": torch.nn.Parameter(torch.nn.functional.normalize(torch.randn(len(P), 4), dim=1)),
        "opacities": torch.nn.Parameter(torch.logit(torch.full((len(P),), 0.1))),
        "sh0": torch.nn.Parameter(torch.tensor(sh0, dtype=torch.float32)[:, None, :]),
        "shN": torch.nn.Parameter(torch.zeros(len(P), (sh_deg + 1) ** 2 - 1, 3)),
    }).to(dev)
    lrs = {"means": 1.6e-4 * scene, "scales": 5e-3, "quats": 1e-3, "opacities": 5e-2, "sh0": 2.5e-3, "shN": 2.5e-3 / 20}
    opt = {k: torch.optim.Adam([{"params": par[k], "lr": lr, "name": k}], eps=1e-15) for k, lr in lrs.items()}
    sched = torch.optim.lr_scheduler.ExponentialLR(opt["means"], gamma=0.01 ** (1.0 / a.steps))
    strat = DefaultStrategy(refine_start_iter=500, refine_stop_iter=int(0.6 * a.steps), reset_every=3000, refine_every=100, verbose=False)
    strat.check_sanity(par, opt)
    state = strat.initialize_state(scene_scale=scene)
    win = SP._window(dev)
    hold = set(range(4, len(names), 8))                                # 여덟마다 하나는 남겨 두고 끝에 견준다
    use = [i for i in range(len(names)) if i not in hold]
    rng = np.random.default_rng(0)
    t0 = time.time()

    def draw(k: int, deg: int):
        colors = torch.cat([par["sh0"], par["shN"]], 1)
        out, alpha, info = rasterization(par["means"], par["quats"], torch.exp(par["scales"]), torch.sigmoid(par["opacities"]), colors,
                                         vm[k:k + 1], Kt, W, H, sh_degree=deg, packed=False, near_plane=0.01 * scene, far_plane=100 * scene)
        return out[0].clamp(0, 1), alpha[0], info

    for step in range(a.steps):
        k = int(rng.choice(use))
        img, _, info = draw(k, min(sh_deg, step // 1000))
        strat.step_pre_backward(par, opt, state, step, info)
        gt = rgb[k].float() / 255.0
        l1 = (img - gt).abs().mean()
        s = SP._ssim(img.permute(2, 0, 1)[None].contiguous(), gt.permute(2, 0, 1)[None].contiguous(), win).mean()
        loss = 0.8 * l1 + 0.2 * (1 - s)
        loss.backward()
        strat.step_post_backward(par, opt, state, step, info, packed=False)
        for o in opt.values():
            o.step()
            o.zero_grad(set_to_none=True)
        sched.step()
        if step % 1000 == 0:
            print(f"{step}/{a.steps} 가우시안 {len(par['means']):,} l1 {float(l1):.4f} {time.time() - t0:.0f}s", flush=True)
    train_s = time.time() - t0
    ps = []
    with torch.no_grad():
        for k in sorted(hold):
            img, _, _ = draw(k, sh_deg)
            mse = float(((img - rgb[k].float() / 255.0) ** 2).mean())
            ps.append(10 * math.log10(1.0 / max(mse, 1e-10)))
        g = {k: v.detach().cpu().numpy() for k, v in par.items()}
    np.savez_compressed(root / "gauss.npz", **g, K=K, size=np.array([W, H]), scene=scene)
    rep = {"views": len(names), "train_views": len(use), "steps": a.steps, "count": int(len(g["means"])), "train_s": round(train_s, 1),
           "held": len(ps), "held_psnr": round(float(np.mean(ps)), 2), "size": [W, H], "sh_degree": sh_deg}
    (root / "train.json").write_text(json.dumps(rep))
    print(json.dumps(rep, ensure_ascii=False))


# ── 우리 작업대 좌표에 맞추기 ──
def fit_plane(P: np.ndarray, thr: float, iters: int = 600, seed: int = 0):
    rng = np.random.default_rng(seed)
    best = None
    for _ in range(iters):
        a, b, c = P[rng.choice(len(P), 3, replace=False)]
        n = np.cross(b - a, c - a)
        ln = np.linalg.norm(n)
        if ln < 1e-12:
            continue
        n /= ln
        k = int((np.abs((P - a) @ n) < thr).sum())
        if best is None or k > best[0]:
            best = (k, a, n)
    _, a, n = best
    inl = np.abs((P - a) @ n) < thr
    c = P[inl].mean(0)
    _, _, Vt = np.linalg.svd(P[inl] - c, full_matrices=False)
    return c, Vt[2], float(inl.mean())


def cmd_align(a) -> None:
    import frame_fit as FF  # noqa: PLC0415

    root = Path(a.dir)
    g = np.load(root / "gauss.npz")
    op = 1 / (1 + np.exp(-g["opacities"]))
    P = g["means"][op > 0.5].astype(float)
    sj = json.loads((root / "sfm.json").read_text())
    w2c = np.array([v["world_to_cam"] for v in sj["views"]], float)
    cen = -np.einsum("nij,ni->nj", w2c[:, :3, :3], w2c[:, :3, 3])
    fwd = w2c[:, 2, :3]
    # 카메라들이 바라보는 가운데(모든 광축에 가장 가까운 점)
    A = np.zeros((3, 3))
    b = np.zeros(3)
    for c, d in zip(cen, fwd):
        M = np.eye(3) - np.outer(d, d)
        A += M
        b += M @ c
    mid = np.linalg.solve(A, b)
    rad = float(np.median(np.linalg.norm(cen - mid, axis=1)))          # 카메라까지 거리(폰 단위)
    near = P[np.linalg.norm(P - mid, axis=1) < 1.2 * rad]
    c0, n, share = fit_plane(near, thr=0.006 * rad)
    if (cen.mean(0) - c0) @ n < 0:                                     # 위 = 카메라들이 있는 쪽
        n = -n
    ex = np.cross(n, [1.0, 0.0, 0.0])
    ex /= np.linalg.norm(ex)
    ey = np.cross(n, ex)
    R0 = np.stack([ex, ey, n])                                         # 폰 → 임시 좌표(작업대 면이 z = 0)
    Q = (near - c0) @ R0.T
    # 길이 배율의 첫 어림: 위 가로대 높이. 높이 분포에서 작업대 위의 가장 큰 봉우리(긴 가로대가 한 높이에 있다)
    h = Q[:, 2]
    hi = h[h > 0.15 * np.percentile(h, 99.5)]
    hist, e = np.histogram(hi, bins=80)
    top_u = float(0.5 * (e[np.argmax(hist)] + e[np.argmax(hist) + 1]))
    ref = FF.fit(np.load(a.map)["P"].astype(float))                    # 우리 지도의 프레임(작업대 mm)
    if ref is None or sum(1 for b_ in ref["bars"] if b_["kind"] == "post") < 3:
        raise SystemExit("로봇 지도에서 프레임(기둥 셋)을 찾지 못했다: 팔 기준으로 맞춘다(prescan_arm.py align)")
    posts_ref = np.array([b_["a_mm"][:2] for b_ in ref["bars"] if b_["kind"] == "post"], float)
    s = (ref["fit"]["top_mm"] - 10.0) / top_u                          # mm ÷ 폰 단위
    span_ref = float(np.linalg.norm(posts_ref[-1] - posts_ref[0]))
    ratio_ref = float(np.linalg.norm(posts_ref[1] - posts_ref[0])) / span_ref      # 가운데 기둥의 자리(0~1)

    def measure(s_):
        """배율 s_에서 위 가로대 선과 기둥 셋(선 방향 자리). 봉우리가 넷 넘으면 우리 프레임의 간격 무늬에 가장 맞는 셋"""
        import itertools  # noqa: PLC0415
        Qm = Q * s_
        tall = Qm[(Qm[:, 2] > 200) & (Qm[:, 2] < 340)]
        c_, u_, n_, _ = FF._line(tall[tall[:, 2] > np.percentile(tall[:, 2], 40)][:, :2])
        sc_, t_ = (Qm[:, :2] - c_) @ u_, (Qm[:, :2] - c_) @ n_
        band = (np.abs(t_) < 20) & (Qm[:, 2] > 240) & (Qm[:, 2] < 340)
        lo, hi_ = np.percentile(sc_[band], [1, 99])
        zone = (np.abs(t_) < 25) & (Qm[:, 2] > 60) & (Qm[:, 2] < 230)
        pk = sorted(FF._peaks(sc_[zone], lo, hi_, rel=0.25))
        if len(pk) < 3:
            raise SystemExit(f"기둥을 셋 찾지 못했다({len(pk)}개): {pk}")
        def score(tr):
            r = (tr[1] - tr[0]) / (tr[2] - tr[0])
            return min(abs(r - ratio_ref), abs(r - (1 - ratio_ref))) - 1e-4 * (tr[2] - tr[0])
        tr = min(itertools.combinations(pk, 3), key=score)
        return c_, u_, n_, np.array(tr), float(np.median(t_[zone])), pk

    for _ in range(3):                                                 # 기둥 사이 거리로 배율을 다시
        posts = measure(s)[3]
        s *= span_ref / float(posts[-1] - posts[0])
    c, u, nn, posts, tmid, peaks = measure(s)
    Qmm = Q * s
    cand = []
    gaps_ref = np.diff(np.array([0.0, np.linalg.norm(posts_ref[1] - posts_ref[0]), np.linalg.norm(posts_ref[2] - posts_ref[0])]))
    for flip in (False, True):                                         # 가로대 방향 둘 가운데 기둥 간격 무늬가 맞는 쪽
        pp = posts[::-1] if flip else posts
        gaps = np.abs(np.diff(pp))
        src = np.array([c + u * p + nn * tmid for p in pp])
        cand.append((float(np.abs(gaps - gaps_ref).sum()), src))
    err_gap, src = min(cand, key=lambda x: x[0])
    # 2D 돌림·옮김(뒤집기 없음): 기둥 셋(일직선)
    ms, md = src.mean(0), posts_ref.mean(0)
    Hm = (src - ms).T @ (posts_ref - md)
    U, _, Vt = np.linalg.svd(Hm)
    R2 = Vt.T @ np.diag([1.0, np.linalg.det(Vt.T @ U.T)]) @ U.T
    t2 = md - R2 @ ms
    resid = np.linalg.norm((src @ R2.T + t2) - posts_ref, axis=1)
    # 폰 좌표 p → 작업대 mm: R3 (s · R0 (p − c0)) + t3
    R3 = np.eye(3)
    R3[:2, :2] = R2
    t3 = np.array([t2[0], t2[1], 0.0])
    Rt = R3 @ R0
    out = {"by": "frame", "scale_mm_per_unit": s, "R": Rt.tolist(), "c0": c0.tolist(), "t_mm": t3.tolist(), "plane_share": round(share, 3),
           "post_resid_mm": [round(float(v), 1) for v in resid], "gap_err_mm": round(err_gap, 1), "top_u": top_u,
           "posts_mm_along_bar": [round(float(v), 1) for v in (posts - posts[0])], "ref_post_span_mm": round(span_ref, 1),
           "peaks_mm": [round(float(v), 1) for v in peaks]}
    (root / "align.json").write_text(json.dumps(out))
    print(json.dumps({k: v for k, v in out.items() if k not in ("R", "c0")}, ensure_ascii=False))


def to_table_m(P: np.ndarray, al: dict) -> np.ndarray:
    return ((P - np.array(al["c0"])) @ np.array(al["R"]).T * al["scale_mm_per_unit"] + np.array(al["t_mm"])) / 1000.0


def cmd_render(a) -> None:
    import torch  # noqa: PLC0415
    from gsplat import rasterization  # noqa: PLC0415
    from PIL import Image  # noqa: PLC0415

    root, out = Path(a.dir), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    g = np.load(root / "gauss.npz")
    al = json.loads((root / "align.json").read_text())
    pj = json.loads(Path(a.path).read_text())
    Kp, (W, H) = np.array(pj["K"], float), pj["size"]
    s, Rt, c0, t = al["scale_mm_per_unit"] / 1000.0, np.array(al["R"]), np.array(al["c0"]), np.array(al["t_mm"]) / 1000.0
    Pt = to_table_m(g["means"].astype(float), al)
    keep = (np.hypot(Pt[:, 0] - a.center[0], Pt[:, 1] - a.center[1]) < a.radius) & (Pt[:, 2] > -0.06) & (Pt[:, 2] < a.height)
    # 옅은 것과 큰 것(구역 가장자리의 방 배경)은 그리지 않는다: 멀리서 보면 검은 얼룩으로 뜬다
    keep &= (1 / (1 + np.exp(-g["opacities"].astype(float))) > 0.1) & (np.exp(g["scales"].astype(float)).max(1) * s < 0.04)
    dev = "cuda"
    T = {k: torch.tensor(g[k][keep], dtype=torch.float32, device=dev) for k in ("means", "quats", "scales", "opacities", "sh0", "shN")}
    colors = torch.cat([T["sh0"], T["shN"]], 1)
    bg = torch.tensor([0.90, 0.905, 0.915], device=dev)
    for k, w2c in enumerate(pj["path_world_to_cam"]):
        c2w = np.linalg.inv(np.array(w2c, float))                      # 작업대 m
        # 같은 카메라를 폰 좌표로: 자리 = Rtᵀ (c − t) / s + c0, 방향 = Rtᵀ R
        Cp = np.eye(4)
        Cp[:3, :3] = Rt.T @ c2w[:3, :3]
        Cp[:3, 3] = Rt.T @ (c2w[:3, 3] - t) / s + c0
        vm = torch.tensor(np.linalg.inv(Cp), dtype=torch.float32, device=dev)[None]
        with torch.no_grad():
            img, alpha, _ = rasterization(T["means"], T["quats"], torch.exp(T["scales"]), torch.sigmoid(T["opacities"]), colors, vm,
                                          torch.tensor(Kp, dtype=torch.float32, device=dev)[None], W, H, sh_degree=3, packed=False,
                                          near_plane=0.02 / s, far_plane=8.0 / s)
            im = (img[0] + (1 - alpha[0]) * bg).clamp(0, 1)
        Image.fromarray((im * 255).byte().cpu().numpy()).save(out / f"{k:04d}.jpg", quality=93)
    (out / "render.json").write_text(json.dumps({"count": int(keep.sum()), "frames": len(pj["path_world_to_cam"]), "size": [W, H]}))
    print(f"그렸다: {out} {len(pj['path_world_to_cam'])}장, 가우시안 {int(keep.sum()):,}")


def cmd_export(a) -> None:
    """대시보드 바탕으로 낼 world/splat 몸통(splat32, 사이트 mm). 크기 제한 없음. 각도에 따른 색은 버리고 바탕색만 싣는다(형식이 색 하나다)"""
    import splat as SP  # noqa: PLC0415
    from world import BasePlace  # noqa: PLC0415

    root = Path(a.dir)
    g = np.load(root / "gauss.npz")
    al = json.loads((root / "align.json").read_text())
    tr = json.loads((root / "train.json").read_text())
    s_m, Rt = al["scale_mm_per_unit"] / 1000.0, np.array(al["R"])
    Pt = to_table_m(g["means"].astype(float), al)
    keep = (np.hypot(Pt[:, 0] - a.center[0], Pt[:, 1] - a.center[1]) < a.radius) & (Pt[:, 2] > -0.06) & (Pt[:, 2] < a.height)
    arm_meta = None
    if a.no_arm and (root / "arm_fit.json").exists():
        # 스캔에 찍힌 팔을 지운다(ADR 0041): 화면이 그 자리에 움직이는 팔 모델을 세운다
        from scipy.spatial import cKDTree  # noqa: PLC0415

        import prescan_arm as PA  # noqa: PLC0415
        L = dict(np.load(a.links))
        fit = json.loads((root / "arm_fit.json").read_text())
        Sh = np.eye(4)
        Sh[:2, 3] = np.array(fit.get("base_shift_mm", [0.0, 0.0])) / 1000.0
        M0 = PA.arm_points(L, [Sh @ T for T in PA.fk(L, fit["joints_deg"])])
        d_, j_ = cKDTree(M0).query(Pt)
        rgb = np.clip(0.5 + 0.28209479177387814 * g["sh0"][:, 0, :].astype(float), 0, 1)
        armz = (np.hypot(Pt[:, 0], Pt[:, 1]) < 0.45) & (Pt[:, 2] < 0.55)
        is_arm = armz & (d_ < PA.NEAR_M) & ~((L["L"][j_] == 0) & (Pt[:, 2] < 0.004))
        ghost = armz & ~is_arm & PA.blue(rgb) & (Pt[:, 2] > 0.01)
        body_rgb = np.median(rgb[is_arm & PA.blue(rgb)], axis=0)
        arm_meta = {"removed": int((keep & (is_arm | ghost)).sum()), "body_rgb": [round(float(v), 3) for v in body_rgb], "joints_deg": fit["joints_deg"]}
        keep &= ~(is_arm | ghost)
    q = g["quats"][keep].astype(float)
    q /= np.maximum(np.linalg.norm(q, axis=1, keepdims=True), 1e-9)
    gt = {"means": Pt[keep], "scales": np.exp(g["scales"][keep].astype(float)) * s_m,
          "quats": SP._quat_mul(SP._quat_from_R(Rt), q), "opacities": 1 / (1 + np.exp(-g["opacities"][keep].astype(float))),
          "colors": np.clip(0.5 + 0.28209479177387814 * g["sh0"][keep][:, 0, :].astype(float), 0, 1)}
    # 옅은 것과 큰 것은 싣지 않는다: 구역 가장자리의 큼직한 가우시안(방 배경)이 화면에서 검은 연기처럼 떴다(첫 판)
    ok = (gt["opacities"] > a.min_opacity) & (gt["scales"].max(1) < a.max_scale_mm / 1000.0)
    gt = {k: v[ok] for k, v in gt.items()}
    body = SP.encode(gt, BasePlace.load(a.site, a.cell), {"steps": tr["steps"], "views": tr["views"], "seconds": tr["train_s"]}, cap=10 ** 9)
    body.update(v=1, ts=int(time.time() * 1000), map_id="prescan", source="phone", note="바깥에서 폰으로 찍은 사전 스캔(ADR 0040)",
                align={k: al.get(k) for k in ("by", "scale_mm_per_unit", "post_resid_mm", "blue_within_10mm_pct")})
    if arm_meta:
        body["arm"] = arm_meta
    Path(a.out).write_text(json.dumps(body))
    print(f"냈다: {a.out} 가우시안 {body['count']:,}개 {len(body['data']) / 1e6:.1f}MB")


def overlay_frame(dr, V: np.ndarray, Kp: np.ndarray, fr: dict, width: int = 3, dot: int = 9) -> None:
    """로봇 지도가 찾은 각재(테두리 선)와 마디(점)를 카메라 V(세계→카메라, 작업대 m)로 비쳐 그린다"""
    w = fr["profile_mm"] / 2000.0

    def proj(p):
        q = V[:3, :3] @ p + V[:3, 3]
        return None if q[2] < 0.05 else (Kp[0, 0] * q[0] / q[2] + Kp[0, 2], Kp[1, 1] * q[1] / q[2] + Kp[1, 2])
    for b_ in fr["bars"]:
        a_, c_ = np.array(b_["a_mm"]) / 1000.0, np.array(b_["b_mm"]) / 1000.0
        d = (c_ - a_) / np.linalg.norm(c_ - a_)
        x = np.cross(d, [0, 0, 1.0]) if abs(d[2]) < 0.9 else np.cross(d, [1.0, 0, 0])
        x /= np.linalg.norm(x)
        y = np.cross(d, x)
        pp = [proj(p + sx * w * x + sy * w * y) for p in (a_, c_) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        if any(p is None for p in pp):
            continue
        for i0, i1 in ((0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7)):
            dr.line([pp[i0], pp[i1]], fill=(62, 106, 225, 235), width=width)
    for j in fr["joints"]:
        p = proj(np.array(j["at_mm"]) / 1000.0)
        if p is not None:
            dr.ellipse([p[0] - dot, p[1] - dot, p[0] + dot, p[1] + dot], fill=(255, 122, 26, 255), outline=(255, 255, 255, 255), width=2)


def orbit_path(center, dist: float, el_deg: float, n: int, size, focal: float, fps: int = 24, az0_deg: float = -140.0) -> dict:
    """가운데 둘레를 한 바퀴 도는 카메라 길(작업대 m, 세계→카메라)"""
    W, H = size
    out = []
    for i in range(n):
        az, el = math.radians(az0_deg + 360.0 * i / n), math.radians(el_deg)
        eye = np.asarray(center, float) + dist * np.array([math.cos(az) * math.cos(el), math.sin(az) * math.cos(el), math.sin(el)])
        f = (np.asarray(center, float) - eye) / dist
        r = np.cross(f, [0.0, 0.0, 1.0])
        r /= np.linalg.norm(r)
        T = np.eye(4)
        T[:3, 0], T[:3, 1], T[:3, 2], T[:3, 3] = r, np.cross(f, r), f, eye
        out.append(np.linalg.inv(T).tolist())
    return {"size": [W, H], "K": [[focal, 0, W / 2], [0, focal, H / 2], [0, 0, 1]], "fps": fps, "path_world_to_cam": out}


def cmd_video(a) -> None:
    """맥에서: 그린 화면 위에 우리 지도가 찾은 각재(테두리 선)와 마디(점)를 얹어 영상으로"""
    import subprocess  # noqa: PLC0415

    from PIL import Image, ImageDraw, ImageFont  # noqa: PLC0415

    import frame_fit as FF  # noqa: PLC0415

    out = Path(a.dir)
    pj = json.loads(Path(a.path).read_text())
    Kp = np.array(pj["K"], float)
    fr = FF.fit(np.load(a.map)["P"].astype(float))
    font = "/System/Library/Fonts/Supplemental/AppleGothic.ttf"
    big, small = ImageFont.truetype(font, 40), ImageFont.truetype(font, 26)
    tmp = out / "video"
    tmp.mkdir(exist_ok=True)
    w = fr["profile_mm"] / 2000.0

    def box(a_, b_):
        a_, b_ = np.array(a_) / 1000.0, np.array(b_) / 1000.0
        d = (b_ - a_) / np.linalg.norm(b_ - a_)
        x = np.cross(d, [0, 0, 1.0]) if abs(d[2]) < 0.9 else np.cross(d, [1.0, 0, 0])
        x /= np.linalg.norm(x)
        y = np.cross(d, x)
        cs = [p + sx * w * x + sy * w * y for p in (a_, b_) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        return cs, [(0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7)]

    n = len(pj["path_world_to_cam"])
    for k in range(n):
        im = Image.open(out / f"{k:04d}.jpg").convert("RGB")
        dr = ImageDraw.Draw(im, "RGBA")
        V = np.array(pj["path_world_to_cam"][k], float)

        def proj(p):
            q = V[:3, :3] @ p + V[:3, 3]
            return None if q[2] < 0.05 else (Kp[0, 0] * q[0] / q[2] + Kp[0, 2], Kp[1, 1] * q[1] / q[2] + Kp[1, 2])
        if not a.plain:
            for b_ in fr["bars"]:
                cs, ed = box(b_["a_mm"], b_["b_mm"])
                pp = [proj(c) for c in cs]
                if any(p is None for p in pp):
                    continue
                for i0, i1 in ed:
                    dr.line([pp[i0], pp[i1]], fill=(62, 106, 225, 235), width=3)
            for j in fr["joints"]:
                p = proj(np.array(j["at_mm"]) / 1000.0)
                if p is not None:
                    dr.ellipse([p[0] - 9, p[1] - 9, p[0] + 9, p[1] + 9], fill=(255, 122, 26, 255), outline=(255, 255, 255, 255), width=2)
        bw = max(dr.textlength(a.title, font=big), dr.textlength(a.sub, font=small)) + 44
        dr.rounded_rectangle([24, 24, 24 + bw, 24 + 112], radius=14, fill=(255, 244, 214, 255))
        dr.text((44, 34), a.title, font=big, fill=(20, 30, 60))
        dr.text((46, 88), a.sub, font=small, fill=(70, 76, 88))
        im.save(tmp / f"{k:04d}.jpg", quality=93)
    lst = tmp / "list.txt"
    fps = pj.get("fps", 24)
    lst.write_text("".join(f"file '{(tmp / f'{k:04d}.jpg').resolve()}'\nduration {1 / fps:.5f}\n" for k in range(n)))
    enc = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    codec = ["-c:v", "libx264", "-crf", "18"] if "libx264" in enc else ["-c:v", "h264_videotoolbox", "-b:v", "14M"]
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-vf", f"fps={fps},format=yuv420p",
                    *codec, "-movflags", "+faststart", str(a.out)], check=True)
    print(f"영상 {a.out}: {n / fps:.1f}초")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("train")
    t.add_argument("dir")
    t.add_argument("--steps", type=int, default=15000)
    t.add_argument("--scale", type=float, default=2 / 3, help="사진을 이만큼 줄여 배운다(1080×1920 → 720×1280)")
    al = sub.add_parser("align")
    al.add_argument("dir")
    al.add_argument("--map", required=True)
    r = sub.add_parser("render")
    r.add_argument("dir")
    r.add_argument("--path", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--center", type=float, nargs=2, default=[0.26, 0.03], help="남길 구역의 가운데(작업대 m)")
    r.add_argument("--radius", type=float, default=0.85)
    r.add_argument("--height", type=float, default=0.75)
    e = sub.add_parser("export")
    e.add_argument("dir")
    e.add_argument("--out", required=True)
    e.add_argument("--site", default="ship-block")
    e.add_argument("--cell", default="spider-1")
    e.add_argument("--center", type=float, nargs=2, default=[0.26, 0.03])
    e.add_argument("--radius", type=float, default=0.85)
    e.add_argument("--height", type=float, default=0.7)
    e.add_argument("--min-opacity", type=float, default=0.1, help="이보다 옅은 가우시안은 싣지 않는다")
    e.add_argument("--max-scale-mm", type=float, default=40.0, help="가장 긴 축이 이보다 큰 가우시안은 싣지 않는다")
    e.add_argument("--no-arm", action="store_true", help="스캔에 찍힌 팔을 지운다(arm_fit.json이 있어야 한다). 화면이 팔 모델을 세운다")
    e.add_argument("--links", default=str(ROOT / "data" / "phone" / "arm_links.npz"))
    v = sub.add_parser("video")
    v.add_argument("dir")
    v.add_argument("--path", required=True)
    v.add_argument("--map", required=True)
    v.add_argument("--out", required=True)
    v.add_argument("--title", default="사전 스캔 스플랫 + 로봇이 찾은 프레임")
    v.add_argument("--sub", default="")
    v.add_argument("--plain", action="store_true", help="각재·마디를 얹지 않는다")
    a = ap.parse_args()
    {"train": cmd_train, "align": cmd_align, "render": cmd_render, "export": cmd_export, "video": cmd_video}[a.cmd](a)


if __name__ == "__main__":
    main()
