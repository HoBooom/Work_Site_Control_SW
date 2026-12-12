"""둘러보기 시점들로 가우시안 스플랫을 학습한다(ADR 0023, B안). Spark에서만 돈다(gsplat, CUDA).

무엇: 장면을 수십만 개의 작은 타원 덩어리(가우시안: 자리·크기·방향·색·불투명도)로 나타내고,
    그것을 시점마다 그려 실제 영상과 같아지도록 값을 고친다. 다 되면 어느 자리에서 봐도 사진처럼 보인다.
A안(photo.py)과 다른 점: A안은 우리 인식이 놓은 면에 사진을 붙인다(형태 = 인식). B안은 형태까지 영상에 맞춰 다시 푼다
    (형태 = 영상을 잘 설명하는 것). 그래서 더 사진 같지만, 인식이 틀린 곳도 그럴듯하게 그린다.

우리가 이미 가진 것을 넣어 준다(시점이 57장뿐이고 다 한쪽에서 봐서, 그냥 풀면 허공에 뜬 조각이 생긴다):
  - 카메라 자세: 시점마다 다듬은 것(ADR 0022). 풀지 않는다.
  - 처음 자리: 지도 점(삼각측량 + 채운 점, 4mm 칸).
  - 깊이: 시점마다 삼각측량에 맞춘 깊이(작업대 픽셀은 작업대 면과 만나는 거리). 그린 깊이가 이것과 같도록 끈다.
  - 구역: 지도 구역(밑동 반경·높이) 밖을 본 픽셀은 '비어 있어야 한다'로 가르친다(먼 방 안을 흉내 내지 않게).
  - 레이저 점 둘레는 빼고 배운다(카메라와 같이 움직이는 빛이다).

단위: 학습은 작업대 좌표 m. 내보낼 때 사이트 좌표 m(.splat: 가우시안 하나 32바이트 = 자리 3×f32, 크기 3×f32, 색·불투명도 4×u8, 방향 4×u8)."""
from __future__ import annotations

import math
import time

import os

import numpy as np

ZONE = (700.0, -30.0, 450.0)   # 밑동에서의 반경, 가장 낮은 높이, 가장 높은 높이(mm): 이 안만 그린다
IN, EMPTY, RGB_ONLY = 1, 2, 3  # 픽셀 구분: 구역 안(색 + 깊이), 비어야 함, 색만(깊이를 모른다)


def redistort_map(rig) -> np.ndarray:
    """원래(휜) 영상의 픽셀 → 휨을 편 영상의 픽셀 (H, W, 2). 휨을 편 그림을 원래 영상 자리로 되돌릴 때 쓴다"""
    W, H = rig.size
    vs, us = np.mgrid[0:H, 0:W]
    r = rig.rays(np.stack([us.ravel(), vs.ravel()], 1).astype(float))
    return (r[:, :2] / r[:, 2:3] * rig.f() + np.array([W / 2.0, H / 2.0])).reshape(H, W, 2)


def undistort_map(rig) -> np.ndarray:
    """휨을 편 영상의 픽셀 → 원래(휜) 영상의 픽셀 (H, W, 2). 휨을 편 영상의 안쪽 값은 rig.K() 그대로(휨만 0)"""
    W, H = rig.size
    vs, us = np.mgrid[0:H, 0:W]
    x = (np.stack([us.ravel(), vs.ravel()], 1).astype(float) - np.array([W / 2.0, H / 2.0])) / rig.f()
    return rig.project(np.concatenate([x, np.ones((len(x), 1))], 1)).reshape(H, W, 2)


def _remap(img: np.ndarray, m: np.ndarray, nearest: bool = False) -> np.ndarray:
    try:
        import cv2  # noqa: PLC0415
        return cv2.remap(img, m[..., 0].astype(np.float32), m[..., 1].astype(np.float32), cv2.INTER_NEAREST if nearest else cv2.INTER_LINEAR,
                         borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    except ImportError:
        from scipy import ndimage  # noqa: PLC0415
        o = 0 if nearest else 1
        if img.ndim == 2:
            return ndimage.map_coordinates(img, [m[..., 1], m[..., 0]], order=o, mode="constant")
        return np.stack([ndimage.map_coordinates(img[..., c], [m[..., 1], m[..., 0]], order=o, mode="constant") for c in range(img.shape[2])], -1)


def objects_only(data: dict) -> dict:
    """혼합 장면용 학습 자료(ADR 0024): 작업대 면으로 붙은 픽셀을 '비어야 함'으로 바꾼다. 작업대는 사진 평면이 그리므로
    스플랫은 작업대 위로 솟은 것(물체)만 맡는다. 작업대 픽셀에서 투명해야 하니 물체 둘레에 치마처럼 번지는 것도 없어진다"""
    out = dict(data)
    c = data["cls"].copy()
    c[(c == IN) & data["snap"]] = EMPTY
    out["cls"] = c
    out["depth"] = np.where(data["snap"], 0.0, data["depth"]).astype(np.float32)
    return out


def prepare(rig, frames: list[dict], Zs: dict, S, zone=ZONE, fill_max_mm: float = 450.0, laser_r: float = 34.0) -> dict:
    """학습 자료. 시점마다: 휨을 편 영상, 깊이(m), 픽셀 구분, 세계(작업대 m)→카메라 4×4.
    Zs: 시점 번호 → (깊이 mm, 쓸 픽셀, 작업대로 붙은 픽셀, 카메라→작업대 4×4 mm)"""
    W, H = rig.size
    um = undistort_map(rig)
    inside = (um[..., 0] >= 0) & (um[..., 0] <= W - 1) & (um[..., 1] >= 0) & (um[..., 1] <= H - 1)
    vs, us = np.mgrid[0:H, 0:W]
    rays = rig.rays(np.stack([us.ravel(), vs.ravel()], 1).astype(float))   # 원래 영상 픽셀의 빛줄기(z=1)
    out = {"idx": [], "rgb": [], "depth": [], "cls": [], "cls_raw": [], "snap": [], "viewmat": [], "K": rig.K(), "size": (W, H)}
    for i, f in enumerate(frames):
        if i not in Zs:
            continue
        Z, valid, snap, AT = Zs[i]
        d = rays @ AT[:3, :3].T
        t = Z.ravel().astype(float)
        sn = snap.ravel() & (d[:, 2] < -1e-3)
        t[sn] = -AT[2, 3] / d[sn, 2]
        P = AT[:3, 3] + d * t[:, None]
        if sn.any():
            t[sn] = (S(P[sn, :2]) - AT[2, 3]) / d[sn, 2]
            P = AT[:3, 3] + d * t[:, None]
        h = P[:, 2] - S(np.nan_to_num(P[:, :2]))
        known = valid.ravel() & np.isfinite(t) & (t > 0)
        inz = known & (np.hypot(P[:, 0], P[:, 1]) < zone[0]) & (h > zone[1]) & (h < zone[2])
        far = (np.isfinite(Z.ravel()) & (Z.ravel() >= fill_max_mm)) | (known & ~inz)
        cls = np.full(H * W, RGB_ONLY, np.uint8)
        cls[inz] = IN
        cls[far] = EMPTY
        lp = f.get("laser_px") if f.get("laser") != "off" else None
        if lp is not None:
            cls[np.hypot(us.ravel() - lp[0], vs.ravel() - lp[1]) < laser_r] = 0
        out["cls_raw"].append(cls.reshape(H, W).copy())      # 휨을 펴기 전(원래 영상)의 구분: A안과 같은 픽셀에서 견줄 때 쓴다
        cls_u = _remap(cls.reshape(H, W), um, nearest=True)
        cls_u[~inside] = 0
        dep_u = _remap(np.where(inz, t, 0.0).reshape(H, W).astype(np.float32), um, nearest=True) / 1000.0
        Tm = AT.copy()
        Tm[:3, 3] /= 1000.0
        out["idx"].append(i)
        out["rgb"].append(_remap(f["rgb"], um))
        out["depth"].append(dep_u)
        out["cls"].append(cls_u)
        out["snap"].append(_remap((sn & inz).reshape(H, W).astype(np.uint8), um, nearest=True) > 0)   # 작업대 면으로 붙인 픽셀(깊이가 면에서 온다: 믿을 만하다)
        out["viewmat"].append(np.linalg.inv(Tm))
    for k in ("rgb", "depth", "cls", "cls_raw", "snap", "viewmat"):
        out[k] = np.stack(out[k])
    return out


def _ssim(a, b, win):
    """두 영상 (1, 3, H, W)의 SSIM 지도 평균. win: 11×11 가우시안 창"""
    import torch.nn.functional as F  # noqa: PLC0415
    C1, C2 = 0.01 ** 2, 0.03 ** 2
    mu_a, mu_b = F.conv2d(a, win, padding=5, groups=3), F.conv2d(b, win, padding=5, groups=3)
    va = F.conv2d(a * a, win, padding=5, groups=3) - mu_a ** 2
    vb = F.conv2d(b * b, win, padding=5, groups=3) - mu_b ** 2
    cov = F.conv2d(a * b, win, padding=5, groups=3) - mu_a * mu_b
    return ((2 * mu_a * mu_b + C1) * (2 * cov + C2)) / ((mu_a ** 2 + mu_b ** 2 + C1) * (va + vb + C2))


def _window(dev):
    import torch  # noqa: PLC0415
    g = torch.exp(-(torch.arange(11, dtype=torch.float32) - 5) ** 2 / (2 * 1.5 ** 2))
    g = (g / g.sum())[:, None]
    return (g @ g.T)[None, None].repeat(3, 1, 1, 1).to(dev)


def train(data: dict, P_mm: np.ndarray, C: np.ndarray, steps: int = 3000, hold: set | None = None, cap: int = 200_000,
          depth_w: float = 0.5, ssim_w: float = 0.2, needle_w: float = 1.0, big_mm: float = 30.0, exposure: bool = True,
          seed: int = 0, eval_at: tuple = (), log=print, stop=None, init: str = "map", densify: bool = True, near: float = 0.02,
          scene_by: str = "extent", depth_obj_w: float = 1.0, flat_w: float = 0.0, fade: bool = False,
          init_g: dict | None = None, eval_seen: dict | None = None) -> tuple[dict, dict] | None:
    """학습. data: prepare()의 것. P_mm, C: 처음 자리(작업대 mm)와 색(0~255). hold: 배우지 않고 남겨 둘 시점 번호(frames의 번호).
    exposure: 시점마다 밝기 배율을 함께 푼다(카메라 자동 노출이 시점마다 달라, 안 풀면 흰 종이에 얼룩이 진다).
    needle_w: 바늘 모양(한 축만 긴 것)을 누르는 세기. 납작한 원반은 그대로 둔다(면은 원반으로 덮는 것이 맞다). big_mm: 이보다 큰 것을 누른다.
    stop: 부르면 참·거짓을 주는 것. 참이면 그만두고 None을 돌려준다(새 둘러보기가 시작됐을 때).
    2026년 조사에서 고른 손질(ADR 0024. 기본값은 예전 그대로):
      init="dense"   처음 자리를 지도 점 대신 시점마다의 깊이에서(2.5mm 칸마다 가장 가까이서 본 것 하나, 면에 누운 원반)
      densify=False  쪼개고 늘리기를 끈다(처음 자리가 이미 촘촘하다. 걸음마다 빨라지고 허공에 생기는 조각이 준다)
      near           가까운 면 자르기(m). 카메라가 작업대 50~215mm 위라 20mm는 가까운 물체를 깎을 수 있다
      scene_by="depth"  장면 크기를 점 퍼짐 대신 깊이 중앙값으로(NBGS: 좁은 기선에서는 카메라·점 퍼짐이 길이의 잣대가 못 된다)
      depth_obj_w    작업대 면에서 온 깊이가 아닌 픽셀(물체: 채운 깊이)의 깊이 무게. 1보다 작으면 약하게 끈다
      flat_w         가장 얇은 축을 더 얇게(면에 눕힌다)
      fade           끝난 뒤 본 시점이 적거나 한 방향에서만 본 가우시안을 흐린다(support())
    돌려주는 값: 가우시안들 {"means" m, "scales" m, "quats" wxyz, "opacities", "colors" 0~1}(numpy), 보고"""
    import torch  # noqa: PLC0415
    from gsplat import DefaultStrategy, rasterization  # noqa: PLC0415
    from scipy.spatial import cKDTree  # noqa: PLC0415

    t0 = time.time()
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    dev = "cuda"
    W, H = data["size"]
    use = [k for k, i in enumerate(data["idx"]) if not (hold and i in hold)]
    rgb = torch.from_numpy(data["rgb"]).to(dev)                 # uint8 그대로 올려 두고 쓸 때만 실수로
    dep = torch.from_numpy(data["depth"]).to(dev)
    cls = torch.from_numpy(data["cls"]).to(dev)
    snp = torch.from_numpy(data["snap"]).to(dev) if "snap" in data else None
    vm = torch.from_numpy(data["viewmat"]).float().to(dev)
    K = torch.from_numpy(data["K"]).float().to(dev)[None]
    win = _window(dev)

    if init_g is not None:      # 바깥에서 준 가우시안들로 시작(한 번에 내는 모델의 결과: 자리 m, 크기 m, 방향 wxyz, 불투명도, 색 0~1)
        P, C, sc0, q0 = init_g["means"].astype(float), init_g["colors"] * 255.0, np.clip(init_g["scales"], 1e-5, 0.05), init_g["quats"]
        op0 = np.clip(init_g["opacities"], 0.02, 0.98)
    elif init == "dense":
        # 시연용으로 촘촘히(ADR 0025 영상): SPLAT_DENSE_VOXEL_MM · SPLAT_DENSE_STRIDE로 처음 원반의 칸과 픽셀 건너뛰기를 바꾼다
        P, C, sc0, q0 = dense_init(data, use, cap=cap, stride=int(os.environ.get("SPLAT_DENSE_STRIDE", "3")),
                                   voxel_mm=float(os.environ.get("SPLAT_DENSE_VOXEL_MM", "2.5")))
        op0 = 0.6
    else:
        P = np.asarray(P_mm, float) / 1000.0
        if len(P) > cap:
            keep = rng.choice(len(P), cap, replace=False)
            P, C = P[keep], C[keep]
        dist = cKDTree(P).query(P, k=4)[0][:, 1:].mean(1)
        sc0 = np.repeat(np.clip(dist, 5e-4, 0.02)[:, None], 3, 1)
        q0 = torch.nn.functional.normalize(torch.randn(len(P), 4), dim=1).numpy()
        op0 = 0.3
    scene = float(np.percentile(np.linalg.norm(P - P.mean(0), axis=1), 95))
    if scene_by == "depth":
        dd = data["depth"][use]
        scene = float(np.median(dd[dd > 0]))
    col = np.clip(np.asarray(C, float) / 255.0, 0.01, 0.99)
    par = torch.nn.ParameterDict({
        "means": torch.nn.Parameter(torch.tensor(P, dtype=torch.float32)),
        "scales": torch.nn.Parameter(torch.log(torch.tensor(sc0, dtype=torch.float32))),
        "quats": torch.nn.Parameter(torch.tensor(q0, dtype=torch.float32)),
        "opacities": torch.nn.Parameter(torch.logit(torch.as_tensor(np.broadcast_to(op0, (len(P),)).copy(), dtype=torch.float32))),
        "colors": torch.nn.Parameter(torch.logit(torch.tensor(col, dtype=torch.float32))),
    }).to(dev)
    lrs = {"means": 1.6e-4 * scene, "scales": 5e-3, "quats": 1e-3, "opacities": 5e-2, "colors": 5e-3}
    opt = {k: torch.optim.Adam([{"params": par[k], "lr": lr, "name": k}], eps=1e-15) for k, lr in lrs.items()}
    sched = torch.optim.lr_scheduler.ExponentialLR(opt["means"], gamma=0.01 ** (1.0 / steps))
    gain = torch.zeros(len(data["idx"]), device=dev, requires_grad=True)     # 시점마다 밝기 배율의 로그
    gopt = torch.optim.Adam([gain], lr=5e-3)
    strat = DefaultStrategy(prune_opa=0.01, grow_grad2d=0.0002, grow_scale3d=0.01, prune_scale3d=0.1, refine_start_iter=200,
                            refine_stop_iter=int(0.7 * steps), reset_every=10 ** 9, refine_every=100, verbose=False)
    strat.check_sanity(par, opt)
    state = strat.initialize_state(scene_scale=scene)
    curve = []

    two_d = raster_kind() == "2dgs"
    if two_d:
        from gsplat import rasterization_2dgs  # noqa: PLC0415

    def draw(k: int, bg):
        a_ = (par["means"], par["quats"], torch.exp(par["scales"]), torch.sigmoid(par["opacities"]), torch.sigmoid(par["colors"]), vm[k:k + 1], K, W, H)
        if two_d:  # 2DGS(면에 누운 원판만: 셋째 크기 축을 쓰지 않는다). 돌려주는 것이 일곱이라 앞의 둘과 끝의 정보만 쓴다
            a_ = (*a_[:4], a_[4][None], *a_[5:])  # 2DGS는 색에 카메라 축이 있어야 한다(없으면 깊이를 붙이다 죽는다)
            r_ = rasterization_2dgs(*a_, render_mode="RGB+ED", packed=False, near_plane=near, far_plane=5.0)
            out, alpha, info = r_[0], r_[1], r_[-1]
        else:
            out, alpha, info = rasterization(*a_, render_mode="RGB+ED", packed=False, near_plane=near, far_plane=5.0)
        img = out[0, ..., :3] * torch.exp(gain[k]) + (1 - alpha[0]) * bg
        return img, out[0, ..., 3], alpha[0, ..., 0], info

    for step in range(steps):
        if stop is not None and step % 50 == 0 and stop():
            return None
        k = use[int(rng.integers(len(use)))]
        bg = torch.rand(3, device=dev)
        img, d, alpha, info = draw(k, bg)
        if densify:
            strat.step_pre_backward(par, opt, state, step, info)
        c = cls[k]
        gt = rgb[k].float() / 255.0
        gt = torch.where((c == EMPTY)[..., None], bg.expand_as(gt), gt)      # 구역 밖을 본 픽셀: 아무것도 없어야 한다(배경색 그대로)
        m = (c > 0)[..., None].float()
        l1 = ((img - gt).abs() * m).sum() / (m.sum() * 3 + 1e-6)
        loss = l1
        if ssim_w > 0:
            # .contiguous(): 축만 바꾼 채 넣으면 합성곱이 느린 길로 간다(걸음마다 44ms → 6ms, Spark GB10에서 잼)
            s = _ssim((img * m).permute(2, 0, 1)[None].contiguous(), (gt * m).permute(2, 0, 1)[None].contiguous(), win).mean()
            loss = (1 - ssim_w) * l1 + ssim_w * (1 - s)
        md = (c == IN) & (dep[k] > 0)
        if depth_w > 0 and md.any():
            e = (d[md] - dep[k][md]).abs() / dep[k][md]
            if depth_obj_w != 1.0 and snp is not None:
                wd = torch.where(snp[k][md], 1.0, depth_obj_w)
                e = (e * wd).sum() / (wd.sum() + 1e-6)
            else:
                e = e.mean()
            loss = loss + depth_w * e
        sc = torch.sort(torch.exp(par["scales"]), dim=1).values                # 작은 축, 가운데 축, 큰 축
        loss = loss + needle_w * torch.relu(sc[:, 2] / sc[:, 1] - 3.0).mean() * 0.01 + torch.relu(sc[:, 2] - big_mm / 1000.0).mean()
        if flat_w > 0:
            loss = loss + flat_w * sc[:, 0].mean()
        loss.backward()
        for o in opt.values():
            o.step()
            o.zero_grad(set_to_none=True)
        if exposure:
            gopt.step()
            with torch.no_grad():
                gain -= gain[use].mean()                                       # 배율의 평균은 1로(색 전체가 떠내려가지 않게)
        gopt.zero_grad(set_to_none=True)
        sched.step()
        if densify:
            strat.step_post_backward(par, opt, state, step, info, packed=False)
        if (step + 1) in eval_at:
            torch.cuda.synchronize()
            te = time.time()
            curve.append({"step": step + 1, "seconds": round(time.time() - t0, 1), "count": int(len(par["means"])),
                          **evaluate(_numpy(par), data, hold or set(), near=near, seen=eval_seen)})
            log("스플랫", curve[-1])
            t0 += time.time() - te          # 중간 검증에 쓴 시간은 학습 시간에서 뺀다
    torch.cuda.synchronize()
    g = _numpy(par)
    keep = g["opacities"] > 0.02
    g = {k: v[keep] for k, v in g.items()}
    faded = None
    if fade:
        # 처음에는 '세 시점·3° 넘게'로 했더니 36%가 걸려 남겨 둔 시점에 구멍이 13% 났다(PSNR −3dB). 가우시안이 면에서 조금만 떠도
        # '가렸다'로 세기 때문이다. 그래서 넉넉한 허용(8mm·5%)으로 '두 시점도 못 본 것'만 지운다
        n, spread = support(g, data, use, tol_mm=8.0, tol_rel=0.05)
        w = (n >= 2).astype(float)
        g["opacities"] = g["opacities"] * w
        keep2 = g["opacities"] > 0.02
        faded = {"dropped": int((~keep2).sum()), "weak_pct": round(100 * float((w < 0.999).mean()), 1)}
        g = {k: v[keep2] for k, v in g.items()}
    gv = np.exp(gain.detach().cpu().numpy()[use])
    rep = {"steps": steps, "views": len(use), "count": int(len(g["means"])), "init": int(len(P)), "scene_m": round(scene, 4), "faded": faded, "seconds": round(time.time() - t0, 1),
           "gain_min": round(float(gv.min()), 3), "gain_max": round(float(gv.max()), 3), "curve": curve}
    return g, rep


def raster_kind() -> str:
    """그리는 엔진: 3dgs(기본) · 2dgs(SPLAT_RASTER=2dgs, 견주기 실험용)"""
    return "2dgs" if os.environ.get("SPLAT_RASTER", "3dgs").lower() == "2dgs" else "3dgs"


def _numpy(par) -> dict:
    import torch  # noqa: PLC0415
    with torch.no_grad():
        return {"means": par["means"].detach().cpu().numpy(), "scales": torch.exp(par["scales"]).detach().cpu().numpy(),
                "quats": torch.nn.functional.normalize(par["quats"], dim=1).detach().cpu().numpy(),
                "opacities": torch.sigmoid(par["opacities"]).detach().cpu().numpy(), "colors": torch.sigmoid(par["colors"]).detach().cpu().numpy()}


def render(g: dict, viewmat: np.ndarray, K: np.ndarray, size: tuple[int, int], bg=(0.0, 0.0, 0.0), near: float = 0.02) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """가우시안들을 한 시점에서 그린다. 돌려주는 값: 색 (H, W, 3) uint8, 깊이 (H, W) m, 불투명도 (H, W)"""
    import torch  # noqa: PLC0415
    from gsplat import rasterization, rasterization_2dgs  # noqa: PLC0415
    dev = "cuda"
    t = {k: torch.from_numpy(np.ascontiguousarray(v)).float().to(dev) for k, v in g.items()}
    with torch.no_grad():
        a_ = (t["means"], t["quats"], t["scales"], t["opacities"], t["colors"],
              torch.from_numpy(viewmat).float().to(dev)[None], torch.from_numpy(K).float().to(dev)[None], size[0], size[1])
        if raster_kind() == "2dgs":
            a_ = (*a_[:4], a_[4][None], *a_[5:])
            r_ = rasterization_2dgs(*a_, render_mode="RGB+ED", packed=False, near_plane=near, far_plane=5.0)
            out, alpha = r_[0], r_[1]
        else:
            out, alpha, _ = rasterization(*a_, render_mode="RGB+ED", packed=False, near_plane=near, far_plane=5.0)
        img = out[0, ..., :3] + (1 - alpha[0]) * torch.tensor(bg, device=dev)
    return (img.clamp(0, 1) * 255).byte().cpu().numpy(), out[0, ..., 3].cpu().numpy(), alpha[0, ..., 0].cpu().numpy()


def psnr_gain(img: np.ndarray, real: np.ndarray, m: np.ndarray) -> float:
    """그린 것과 실제 영상의 PSNR(픽셀 m에서). 밝기 배율 하나는 맞춘 뒤 잰다(자동 노출 몫. A안 검증과 같은 방식)"""
    a, b = img[m].astype(float), real[m].astype(float)
    a = np.clip(a * np.median(b.mean(-1) / np.maximum(a.mean(-1), 1.0)), 0, 255)
    return 10 * math.log10(255.0 ** 2 / max(float(((a - b) ** 2).mean()), 1e-9))


def seen_masks(data: dict, hold: set, min_views: int = 2, stride: int = 4) -> dict:
    """남겨 둔 시점마다 '배운 시점들이 본 자리'인 픽셀. 시점을 통째로 빼면 아무도 안 본 자리가 생긴다: 거기는 어떤 방법도 그릴 수 없으니
    (화면에서는 안개·깔개가 맡는다) 넘어가기 화질은 본 자리에서만 잰다. 돌려주는 값: 시점 자리(k) → (H, W) bool"""
    W, H = data["size"]
    K = data["K"]
    use = [k for k, i in enumerate(data["idx"]) if i not in hold]
    vs, us = np.mgrid[0:H:stride, 0:W:stride]
    out = {}
    for k, i in enumerate(data["idx"]):
        if i not in hold:
            continue
        z = data["depth"][k][vs, us].astype(float)
        Tcw = np.linalg.inv(data["viewmat"][k])
        X = np.stack([(us - K[0, 2]) / K[0, 0] * z, (vs - K[1, 2]) / K[1, 1] * z, z], -1).reshape(-1, 3) @ Tcw[:3, :3].T + Tcw[:3, 3]
        n, _ = support({"means": X}, data, use)
        m = ((n >= min_views) & (z.ravel() > 0)).reshape(z.shape)
        out[k] = np.repeat(np.repeat(m, stride, 0), stride, 1)[:H, :W]
    return out


def evaluate(g: dict, data: dict, hold: set, near: float = 0.02, seen: dict | None = None) -> dict:
    """남겨 둔 시점을 그려 실제 영상과 견준다. 구역 안 픽셀의 PSNR·SSIM, 깊이 오차(mm, 중앙값), 구멍(구역 안인데 불투명도 0.5 아래인 픽셀 몫 %).
    seen(seen_masks)을 주면 배운 시점들이 본 자리에서만 잰 값도 낸다(seen_psnr·seen_ssim·seen_hole_pct, 본 자리의 몫 seen_pct)"""
    import torch  # noqa: PLC0415
    ps, de, ss, ho, sp, sss, sh, spc = [], [], [], [], [], [], [], []
    win = _window("cuda")
    for k, i in enumerate(data["idx"]):
        if i not in hold:
            continue
        img, d, al = render(g, data["viewmat"][k], data["K"], data["size"], near=near)
        m = data["cls"][k] == IN
        if m.sum() < 1000:
            continue
        ps.append(psnr_gain(img, data["rgb"][k], m))
        a, b = img.astype(np.float32), data["rgb"][k].astype(np.float32)
        a = np.clip(a * np.median(b[m].mean(-1) / np.maximum(a[m].mean(-1), 1.0)), 0, 255)
        ta, tb = (torch.from_numpy(x / 255.0).cuda().permute(2, 0, 1)[None].contiguous() for x in (a, b))
        smap = _ssim(ta, tb, win).mean(1)[0]
        ss.append(float(smap[torch.from_numpy(m).cuda()].mean()))
        ho.append(100.0 * float((al[m] < 0.5).mean()))
        if seen is not None and k in seen:
            ms = m & seen[k]
            spc.append(100.0 * float(ms.sum()) / float(m.sum()))
            if ms.sum() > 1000:
                sp.append(psnr_gain(img, data["rgb"][k], ms))
                sss.append(float(smap[torch.from_numpy(ms).cuda()].mean()))
                sh.append(100.0 * float((al[ms] < 0.5).mean()))
        md = m & (data["depth"][k] > 0)
        de.append(float(np.median(np.abs(d[md] - data["depth"][k][md]))) * 1000.0)
    return {"held_psnr": round(float(np.mean(ps)), 2) if ps else None, "held_ssim": round(float(np.mean(ss)), 3) if ss else None,
            "held_depth_mm": round(float(np.mean(de)), 2) if de else None, "held_hole_pct": round(float(np.mean(ho)), 2) if ho else None, "held": len(ps),
            **({"seen_psnr": round(float(np.mean(sp)), 2) if sp else None, "seen_ssim": round(float(np.mean(sss)), 3) if sss else None,
                "seen_hole_pct": round(float(np.mean(sh)), 2) if sh else None, "seen_pct": round(float(np.mean(spc)), 1) if spc else None} if seen is not None else {})}


def dense_init(data: dict, use: list[int], stride: int = 3, voxel_mm: float = 2.5, cap: int = 200_000):
    """처음 자리를 시점마다의 깊이에서 만든다. 픽셀을 3D로 올리고, 2.5mm 칸마다 가장 가까이서(가장 선명하게) 본 것 하나만 남기고,
    이웃 픽셀로 면의 방향을 구해 그 면에 누운 원반으로 놓는다. 돌려주는 값: 자리 m, 색 0~255, 크기 m (N, 3), 방향 wxyz"""
    W, H = data["size"]
    K = data["K"]
    f, cx, cy = float(K[0, 0]), float(K[0, 2]), float(K[1, 2])
    vs, us = np.mgrid[0:H:stride, 0:W:stride]
    Ps, Ns, Cs, Rs = [], [], [], []
    for k in use:
        z = data["depth"][k][vs, us].astype(float)
        ok = (data["cls"][k][vs, us] == IN) & (z > 0)
        X = np.stack([(us - cx) / f * z, (vs - cy) / f * z, z], -1)
        dx, dy = np.zeros_like(X), np.zeros_like(X)
        dx[:, 1:-1], dy[1:-1] = X[:, 2:] - X[:, :-2], X[2:] - X[:-2]
        okn = ok.copy()
        okn[:, 1:-1] &= ok[:, 2:] & ok[:, :-2]
        okn[1:-1] &= ok[2:] & ok[:-2]
        okn[[0, -1]] = False
        okn[:, [0, -1]] = False
        okn &= (np.abs(dx[..., 2]) < 0.1 * z) & (np.abs(dy[..., 2]) < 0.1 * z)   # 깊이가 끊긴 곳은 면 방향을 믿지 않는다
        n = np.cross(dx, dy)
        n /= np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-12)
        n[n[..., 2] > 0] *= -1
        n[~okn] = (0.0, 0.0, -1.0)                                               # 모르면 카메라를 보는 쪽
        Tcw = np.linalg.inv(data["viewmat"][k])
        Ps.append(X[ok] @ Tcw[:3, :3].T + Tcw[:3, 3])
        Ns.append(n[ok] @ Tcw[:3, :3].T)
        Cs.append(data["rgb"][k][vs, us][ok])
        Rs.append(z[ok] / f * stride)
    P, N, C, R = np.concatenate(Ps), np.concatenate(Ns), np.concatenate(Cs), np.concatenate(Rs)
    order = np.argsort(R, kind="stable")
    key = np.floor(P[order] / (voxel_mm / 1000.0)).astype(np.int64)
    _, first = np.unique(key, axis=0, return_index=True)
    sel = order[first]
    if len(sel) > cap:
        sel = sel[np.random.default_rng(0).choice(len(sel), cap, replace=False)]
    P, N, C, R = P[sel], N[sel], C[sel], R[sel]
    r = np.maximum(R, voxel_mm / 2000.0) * 0.8
    scales = np.stack([r, r, 0.25 * r], 1)
    # 방향: 원반의 얇은 축(로컬 z)이 면의 법선을 보게
    zax = N
    ref = np.where(np.abs(zax[:, 2:3]) < 0.9, [[0.0, 0.0, 1.0]], [[1.0, 0.0, 0.0]])
    xax = np.cross(ref, zax)
    xax /= np.maximum(np.linalg.norm(xax, axis=1, keepdims=True), 1e-12)
    yax = np.cross(zax, xax)
    Rm = np.stack([xax, yax, zax], -1)                                           # 열이 축
    w = np.sqrt(np.maximum(0.0, 1 + Rm[:, 0, 0] + Rm[:, 1, 1] + Rm[:, 2, 2])) / 2
    x = np.sqrt(np.maximum(0.0, 1 + Rm[:, 0, 0] - Rm[:, 1, 1] - Rm[:, 2, 2])) / 2
    y = np.sqrt(np.maximum(0.0, 1 - Rm[:, 0, 0] + Rm[:, 1, 1] - Rm[:, 2, 2])) / 2
    zq = np.sqrt(np.maximum(0.0, 1 - Rm[:, 0, 0] - Rm[:, 1, 1] + Rm[:, 2, 2])) / 2
    x, y, zq = np.copysign(x, Rm[:, 2, 1] - Rm[:, 1, 2]), np.copysign(y, Rm[:, 0, 2] - Rm[:, 2, 0]), np.copysign(zq, Rm[:, 1, 0] - Rm[:, 0, 1])
    q = np.stack([w, x, y, zq], 1)
    return P, C, scales, q / np.maximum(np.linalg.norm(q, axis=1, keepdims=True), 1e-12)


def support(g: dict, data: dict, use: list[int], tol_mm: float = 4.0, tol_rel: float = 0.03) -> tuple[np.ndarray, np.ndarray]:
    """가우시안마다 '몇 시점이, 얼마나 벌어진 방향에서 봤나'(EGSplat의 각도 지지 생각을 우리 자세·깊이로 바로 센다).
    본다 = 그 시점의 영상 안에 들고, 그 픽셀의 깊이와 같은 거리(가리지 않았다). 돌려주는 값: 본 시점 수, 보는 방향의 벌어짐(deg)"""
    W, H = data["size"]
    K = data["K"]
    P = g["means"].astype(float)
    n, s = np.zeros(len(P)), np.zeros((len(P), 3))
    for k in use:
        T = data["viewmat"][k]
        Xc = P @ T[:3, :3].T + T[:3, 3]
        z = Xc[:, 2]
        u = np.round(Xc[:, 0] / np.maximum(z, 1e-6) * K[0, 0] + K[0, 2]).astype(int)
        v = np.round(Xc[:, 1] / np.maximum(z, 1e-6) * K[1, 1] + K[1, 2]).astype(int)
        inb = (z > 0.01) & (u >= 0) & (u < W) & (v >= 0) & (v < H)
        d = np.zeros(len(P))
        d[inb] = data["depth"][k][v[inb], u[inb]]
        see = inb & (d > 0) & (np.abs(z - d) < np.maximum(tol_mm / 1000.0, tol_rel * z))
        c = -T[:3, :3].T @ T[:3, 3]
        dirs = c - P[see]
        s[see] += dirs / np.maximum(np.linalg.norm(dirs, axis=1, keepdims=True), 1e-9)
        n[see] += 1
    Rbar = np.linalg.norm(s, axis=1) / np.maximum(n, 1)
    return n, np.degrees(np.arccos(np.clip(Rbar, -1, 1)))


def _quat_mul(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """wxyz 사원수 곱 a ⊗ b (a 하나, b 여럿)"""
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b[:, 0], b[:, 1], b[:, 2], b[:, 3]
    return np.stack([w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2, w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
                     w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2], 1)


def _quat_from_R(R: np.ndarray) -> np.ndarray:
    w = math.sqrt(max(0.0, 1 + R[0, 0] + R[1, 1] + R[2, 2])) / 2
    if w > 1e-6:
        return np.array([w, (R[2, 1] - R[1, 2]) / (4 * w), (R[0, 2] - R[2, 0]) / (4 * w), (R[1, 0] - R[0, 1]) / (4 * w)])
    x = math.sqrt(max(0.0, 1 + R[0, 0] - R[1, 1] - R[2, 2])) / 2
    y = math.sqrt(max(0.0, 1 - R[0, 0] + R[1, 1] - R[2, 2])) / 2
    z = math.sqrt(max(0.0, 1 - R[0, 0] - R[1, 1] + R[2, 2])) / 2
    return np.array([0.0, x, math.copysign(y, R[0, 1]), math.copysign(z, R[0, 2])])


def to_site(g: dict, place) -> dict:
    """작업대 좌표 m의 가우시안들 → 사이트 좌표 m(웹이 그리는 좌표)"""
    out = dict(g)
    out["means"] = place.to_site(g["means"] * 1000.0) / 1000.0
    out["quats"] = _quat_mul(_quat_from_R(np.asarray(place.R, float)), g["quats"])
    return out


def clip_zone(g: dict, zone=ZONE, pad: float = 20.0) -> dict:
    """지도 구역 밖으로 나간 가우시안을 버린다(작업대 좌표 m)"""
    p = g["means"] * 1000.0
    keep = (np.hypot(p[:, 0], p[:, 1]) < zone[0] + pad) & (p[:, 2] > zone[1] - pad) & (p[:, 2] < zone[2] + pad)
    return {k: v[keep] for k, v in g.items()}


def pack(g: dict, cap: int | None = None, unit: float = 1.0) -> bytes:
    """.splat 형식(가우시안 하나 32바이트). 크고 불투명한 것부터 적는다(cap으로 자르면 작고 옅은 것이 빠진다).
    unit: 길이에 곱할 값(계약은 mm라 1000)"""
    order = np.argsort(-(g["scales"].prod(1) * g["opacities"]))
    if cap is not None:
        order = order[:cap]
    n = len(order)
    buf = np.zeros(n, dtype=[("p", "<f4", 3), ("s", "<f4", 3), ("c", "u1", 4), ("q", "u1", 4)])
    buf["p"] = g["means"][order] * unit
    buf["s"] = g["scales"][order] * unit
    buf["c"][:, :3] = np.clip(g["colors"][order] * 255.0, 0, 255)
    buf["c"][:, 3] = np.clip(g["opacities"][order] * 255.0, 0, 255)
    q = g["quats"][order]
    q = q / np.maximum(np.linalg.norm(q, axis=1, keepdims=True), 1e-9)
    buf["q"] = np.clip(q * 128.0 + 128.0, 0, 255)
    return buf.tobytes()


def encode(g: dict, place, rep: dict, cap: int = 150_000) -> dict:
    """가우시안들(작업대 m) → world/splat의 몸통(world-splat.schema.json). 사이트 좌표 mm"""
    import base64  # noqa: PLC0415
    b = pack(to_site(g, place), cap=cap, unit=1000.0)
    out = {"format": "splat32", "count": len(b) // 32, "data": base64.b64encode(b).decode("ascii"), "steps": int(rep.get("steps", 0)),
           "views": int(rep.get("views", 0)), "seconds": float(rep.get("seconds", 0.0))}
    return out
