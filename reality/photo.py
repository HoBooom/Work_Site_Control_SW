"""실제 사진을 인식한 형태 위에 입힌다: 둘러보기 시점들 → 위에서 본 사진 지도 한 장(ADR 0023, A안).

무엇: 지도의 '윗면'(책상 = 높이 0, 물체 = 높이 격자의 꼭대기)의 칸마다, 그 칸을 본 시점들의 실제 픽셀 색을 모아 섞는다.
    웹은 이 한 장을 책상 면과 물체 덩어리에 위에서 내려 비추듯(x, y로) 입힌다.
왜 이렇게: 보이는 것이 모두 '우리 인식이 놓은 자리'에 있다. 인식이 틀리면 사진이 어긋나 보인다(화면이 인식보다 더 아는 척하지 않는다).

한 칸의 색을 정하는 순서:
  1. 칸의 3D 점 = (x, y, 작업대 휨 S(x, y) + 윗면 높이)를 시점마다 카메라에 비춘다(렌즈 휨 포함).
  2. 그 픽셀이 정말 이 점을 보고 있나: 그 시점의 깊이(삼각측량에 맞춘 것)와 견준다. 앞에 다른 것이 가리면 버린다.
  3. 무게 = 가까울수록(해상도) × 정면일수록 × 영상 가장자리에서 멀수록. 레이저 점 둘레는 뺀다(카메라와 같이 움직이는 빛).
  4. 시점마다 밝기를 맞추고(자동 노출), 평균에서 크게 벗어난 표본(반사·가림)을 버린 뒤, 무게를 세게 준 평균.

numpy·scipy만 쓴다(맥 Mock에서도 돈다). 시점마다 그 시점이 본 바닥 네모 안의 칸만 계산한다."""
from __future__ import annotations

import base64
import io
import math
import time

import numpy as np

RES_MM = 1.0          # 사진 지도 한 픽셀의 길이. 0.5·0.75·1.0mm로 재 보니 남겨 둔 시점 PSNR이 같고(25.1dB) 시간은 18.9·8.4·4.0초였다
FILL_DESK_MM = 15.0   # 아무 시점도 못 본 책상 칸: 이 거리 안의 본 칸 색으로 메운다(물체 뒤 그늘)
FILL_OBJ_MM = 40.0    # 아무 시점도 못 본 물체 윗면 칸: 같은 물체의 본 칸 색으로 메운다(팔 반대쪽으로 넘어간 등)
FEATHER_MM = 6.0      # 사진 지도 가장자리를 이만큼에 걸쳐 흐리게 지운다(책상에 네모난 테가 안 보이게)
BOX_MM = (-80.0, 540.0, -540.0, 540.0)  # 작업대 좌표의 x0, x1, y0, y1(밑동 = 원점, x = 팔 앞쪽)
POWER = 4.0           # 무게를 이만큼 거듭제곱한다: 가장 잘 본 시점이 이기되 경계는 이어진다
REJECT = 42.0         # 첫 평균에서 이만큼(0~255) 넘게 다른 표본은 버린다(반사·레이저·가림)


def surface_heights(objs: list[dict], box=BOX_MM, res: float = RES_MM, flat_mm: float = 10.0) -> np.ndarray:
    """지도의 윗면 높이(작업대에서, mm)를 사진 지도 칸마다. 책상 = 0, 화면에 덩어리로 내는 물체 = 그 높이 격자.
    objs: recon_map의 물체들(grid = {"x0", "y0", "cell", "h"}, 작업대 좌표). 납작한 것(종이)은 책상으로 친다"""
    from scipy import ndimage  # noqa: PLC0415
    x0, x1, y0, y1 = box
    W, H = int(round((x1 - x0) / res)), int(round((y1 - y0) / res))
    Hm = np.zeros((H, W), np.float32)
    xs = x0 + (np.arange(W) + 0.5) * res
    ys = y0 + (np.arange(H) + 0.5) * res
    for o in objs:
        g = o.get("grid")
        if g is None or (o.get("height", 0.0) < flat_mm and o.get("kind") != "target"):
            continue
        h, c = np.asarray(g["h"], float), float(g["cell"])
        ci = np.flatnonzero((xs >= g["x0"]) & (xs < g["x0"] + c * h.shape[1]))
        ri = np.flatnonzero((ys >= g["y0"]) & (ys < g["y0"] + c * h.shape[0]))
        if not len(ci) or not len(ri):
            continue
        fx = (xs[ci] - g["x0"]) / c - 0.5
        fy = (ys[ri] - g["y0"]) / c - 0.5
        yy, xx = np.meshgrid(fy, fx, indexing="ij")
        top = ndimage.map_coordinates(h, [yy, xx], order=1, mode="nearest")
        inside = ndimage.map_coordinates((h > 0).astype(float), [yy, xx], order=0, mode="constant") > 0.5
        sub = Hm[np.ix_(ri, ci)]
        Hm[np.ix_(ri, ci)] = np.where(inside, np.maximum(sub, top), sub)
    return Hm


def _footprint(rig, AT: np.ndarray, box, reach: float = 900.0, pad: float = 30.0):
    """이 시점이 볼 수 있는 바닥의 네모(작업대 좌표 x0, x1, y0, y1). 영상 테두리의 빛줄기를 바닥(z=0)에 떨어뜨린다"""
    W, H = rig.size
    n = 12
    b = np.concatenate([np.stack([np.linspace(0, W - 1, n), np.zeros(n)], 1), np.stack([np.linspace(0, W - 1, n), np.full(n, H - 1.0)], 1),
                        np.stack([np.zeros(n), np.linspace(0, H - 1, n)], 1), np.stack([np.full(n, W - 1.0), np.linspace(0, H - 1, n)], 1)])
    d = rig.rays(b) @ AT[:3, :3].T
    t = np.where(d[:, 2] < -1e-3, -AT[2, 3] / np.minimum(d[:, 2], -1e-3), reach)
    t = np.clip(t, 0, reach)
    P = AT[:3, 3] + d * t[:, None]
    P = np.vstack([P, AT[:3, 3][None]])
    return (max(box[0], P[:, 0].min() - pad), min(box[1], P[:, 0].max() + pad), max(box[2], P[:, 1].min() - pad), min(box[3], P[:, 1].max() + pad))


def _sample(img: np.ndarray, u: np.ndarray, v: np.ndarray, order: int) -> np.ndarray:
    from scipy import ndimage  # noqa: PLC0415
    if img.ndim == 2:
        return ndimage.map_coordinates(img, [v, u], order=order, mode="nearest")
    return np.stack([ndimage.map_coordinates(img[..., c], [v, u], order=order, mode="nearest") for c in range(img.shape[2])], -1)


def _view_samples(rig, f: dict, Z: np.ndarray, valid: np.ndarray, snap: np.ndarray, AT: np.ndarray, S, Hm: np.ndarray, box, res: float,
                  laser_r: float = 30.0, border: float = 40.0):
    """한 시점이 사진 지도에 주는 표본. 돌려주는 값: (행 조각, 열 조각, 색 (h, w, 3) float32, 무게 (h, w) float32) 또는 None"""
    x0, x1, y0, y1 = box
    fx0, fx1, fy0, fy1 = _footprint(rig, AT, box)
    c0, c1 = int(math.floor((fx0 - x0) / res)), int(math.ceil((fx1 - x0) / res))
    r0, r1 = int(math.floor((fy0 - y0) / res)), int(math.ceil((fy1 - y0) / res))
    c0, r0, c1, r1 = max(c0, 0), max(r0, 0), min(c1, Hm.shape[1]), min(r1, Hm.shape[0])
    if c1 - c0 < 2 or r1 - r0 < 2:
        return None
    xs = x0 + (np.arange(c0, c1) + 0.5) * res
    ys = y0 + (np.arange(r0, r1) + 0.5) * res
    X, Y = np.meshgrid(xs, ys)
    hm = Hm[r0:r1, c0:c1]
    P = np.stack([X.ravel(), Y.ravel(), S(np.stack([X.ravel(), Y.ravel()], 1)) + hm.ravel()], 1)
    Pc = (P - AT[:3, 3]) @ AT[:3, :3]
    zc = Pc[:, 2]
    ok = zc > 30.0
    px = np.full((len(P), 2), -1.0)
    px[ok] = rig.project(Pc[ok])
    W, H = rig.size
    ok &= (px[:, 0] >= 1) & (px[:, 0] <= W - 2) & (px[:, 1] >= 1) & (px[:, 1] <= H - 2)
    if ok.sum() < 50:
        return None
    u, v = px[ok, 0], px[ok, 1]
    ui, vi = np.round(u).astype(int), np.round(v).astype(int)
    zs = Z[vi, ui].astype(float)
    z = zc[ok]
    flat = hm.ravel()[ok] < 3.0
    # 이 픽셀이 정말 이 칸을 보나: 책상 칸은 '작업대로 붙은 픽셀'이거나 깊이가 맞을 때, 물체 칸은 깊이가 맞을 때만
    agree = np.isfinite(zs) & (np.abs(zs - z) < np.maximum(4.0, 0.025 * z))
    see = valid[vi, ui] & ((flat & snap[vi, ui]) | (agree & ~(snap[vi, ui] & ~flat)))
    if see.sum() < 50:
        return None
    dist = np.linalg.norm(Pc[ok], axis=1)
    cos = np.clip((AT[2, 3] - P[ok, 2]) / np.maximum(dist, 1e-6), 0.05, 1.0)        # 윗면(위를 본다)을 얼마나 정면에서 보나
    edge = np.clip(np.minimum.reduce([u, v, W - 1 - u, H - 1 - v]) / border, 0.0, 1.0)
    w = (rig.f() / z) ** 2 * cos * edge
    lp = f.get("laser_px") if f.get("laser") != "off" else None
    if lp is not None:
        w = np.where(np.hypot(u - lp[0], v - lp[1]) > laser_r, w, 0.0)
    w = np.where(see, w, 0.0)
    col = np.zeros((len(P), 3), np.float32)
    col[ok] = _sample(f["rgb"].astype(np.float32), u, v, 1)
    wt = np.zeros(len(P), np.float32)
    wt[ok] = w
    shape = (r1 - r0, c1 - c0)
    return slice(r0, r1), slice(c0, c1), col.reshape(*shape, 3), wt.reshape(shape)


def build(rig, frames: list[dict], Zs: dict, S, Hm: np.ndarray, box=BOX_MM, res: float = RES_MM, power: float = POWER,
          reject: float = REJECT, skip: set | None = None, fill: bool = True) -> dict:
    """사진 지도. frames: 시점들(rgb, laser_px), Zs: 시점 번호 → (깊이, 쓸 픽셀, 작업대로 붙은 픽셀, 카메라→작업대 4×4).
    skip: 쓰지 않을 시점 번호(검증용으로 남겨 둘 때). fill: 못 본 칸을 가까운 본 칸 색으로 메운다(검증 때는 끈다).
    돌려주는 값: {"rgb" (H, W, 3) uint8, "alpha" (H, W) uint8, "filled" (H, W) bool, "x0", "y0", "res", "gains", "views" (칸마다 본 시점 수), "stats"}"""
    t0 = time.time()
    samples = []
    for i, f in enumerate(frames):
        if i not in Zs or (skip and i in skip):
            continue
        Z, valid, snap, AT = Zs[i]
        s = _view_samples(rig, f, Z, valid, snap, AT, S, Hm, box, res)
        if s is not None:
            samples.append((i, *s))
    Hh, Ww = Hm.shape
    if not samples:
        return {"rgb": np.zeros((Hh, Ww, 3), np.uint8), "alpha": np.zeros((Hh, Ww), np.uint8), "filled": np.zeros((Hh, Ww), bool),
                "x0": box[0], "y0": box[2], "res": res, "gains": {}, "views": np.zeros((Hh, Ww), np.uint8), "stats": {"views": 0}}

    def blend(gains: dict, ref: np.ndarray | None, pw: float):
        acc = np.zeros((Hh, Ww, 3), np.float64)
        wsum = np.zeros((Hh, Ww), np.float64)
        n = np.zeros((Hh, Ww), np.uint8)
        for i, rs, cs, col, w in samples:
            c = col * gains.get(i, 1.0)
            ww = w.astype(np.float64)
            if ref is not None:
                ww = np.where(np.abs(c - ref[rs, cs]).max(-1) <= reject, ww, 0.0)
            if pw != 1.0:
                ww = ww ** pw
            acc[rs, cs] += c * ww[..., None]
            wsum[rs, cs] += ww
            n[rs, cs] += (ww > 0).astype(np.uint8)
        return acc / np.maximum(wsum, 1e-30)[..., None], wsum > 0, n

    # 1. 그냥 섞기 → 2. 시점마다 밝기 맞추기(자동 노출) → 3. 튀는 표본을 버리고, 잘 본 시점에 무게를 세게 줘서 다시
    m1, has1, _ = blend({}, None, 1.0)
    lum1 = m1.mean(-1)
    gains = {}
    for i, rs, cs, col, w in samples:
        l = col.mean(-1)
        m = (w > 0) & has1[rs, cs] & (lum1[rs, cs] > 30) & (lum1[rs, cs] < 235) & (l > 30) & (l < 235)
        gains[i] = float(np.clip(np.median(lum1[rs, cs][m] / l[m]), 0.7, 1.4)) if m.sum() > 500 else 1.0
    m2, _, _ = blend(gains, None, 1.0)
    out, has, n = blend(gains, m2, power)
    miss = ~has & has1                      # 튀는 표본을 다 버려 빈 칸: 버리기 전 평균으로 메운다
    out[miss] = m2[miss]
    seen = has | has1
    rgb = np.clip(out, 0, 255).astype(np.uint8)
    filled = np.zeros_like(seen)
    if fill:
        rgb, filled = fill_holes(rgb, seen, Hm, res)
    alpha = (seen | filled).astype(np.uint8) * 255
    stats = {"views": len(samples), "size": [Ww, Hh], "res_mm": res, "seen_pct": round(100.0 * float(seen.mean()), 1),
             "filled_pct": round(100.0 * float(filled.mean()), 1), "seen3_pct": round(100.0 * float((n >= 3).mean()), 1),
             "views_per_cell_median": int(np.median(n[n > 0])) if (n > 0).any() else 0,
             "gain_min": round(min(gains.values()), 3), "gain_max": round(max(gains.values()), 3), "seconds": round(time.time() - t0, 1)}
    return {"rgb": rgb, "alpha": alpha, "filled": filled, "x0": box[0], "y0": box[2], "res": res, "gains": gains, "views": n, "stats": stats}


def fill_holes(rgb: np.ndarray, seen: np.ndarray, Hm: np.ndarray, res: float, desk_mm: float = FILL_DESK_MM,
               obj_mm: float = FILL_OBJ_MM) -> tuple[np.ndarray, np.ndarray]:
    """아무 시점도 못 본 칸을 가장 가까운 '본 칸'의 색으로 메운다. 책상은 책상끼리, 물체 윗면은 물체끼리, 거리 한도 안에서만.
    돌려주는 값: 메운 색, 메운 칸(본 것이 아니라 메운 것임을 따로 센다)"""
    from scipy import ndimage  # noqa: PLC0415
    out, filled = rgb.copy(), np.zeros_like(seen)
    obj = Hm >= 3.0
    for cls, lim in ((~obj, desk_mm), (obj, obj_mm)):
        src = seen & cls
        if not src.any():
            continue
        d, idx = ndimage.distance_transform_edt(~src, return_indices=True)
        m = cls & ~seen & (d * res <= lim)
        out[m] = rgb[idx[0][m], idx[1][m]]
        filled |= m
    return out, filled


SUPPORT_NONE, SUPPORT_GENERATED, SUPPORT_FILLED, SUPPORT_FEW, SUPPORT_SEEN = 0, 64, 128, 192, 255


def support_grid(photo: dict) -> np.ndarray:
    """칸마다 그 면이 어디서 왔나(world/photo의 support_png, ADR 0025). 본 시점 수가 기준이다:
    세 시점 넘게 = 본 곳, 한두 시점 = 조금 본 곳, 메운 칸 = 본 것이 아님, 생성한 칸(photo["generated"]) = 본 것이 아님, 나머지 = 못 본 곳"""
    n = photo["views"]
    g = np.full(n.shape, SUPPORT_NONE, np.uint8)
    g[photo["filled"]] = SUPPORT_FILLED
    if "generated" in photo:
        g[photo["generated"] & (n == 0)] = SUPPORT_GENERATED
    g[(n >= 1) & (n < 3)] = SUPPORT_FEW
    g[n >= 3] = SUPPORT_SEEN
    return g


def crop(photo: dict, pad: int = 4) -> dict:
    """빈 테두리를 잘라 낸다(메시지를 줄인다)"""
    a = photo["alpha"] > 0
    if not a.any():
        return photo
    rr, cc = np.flatnonzero(a.any(1)), np.flatnonzero(a.any(0))
    r0, r1 = max(rr[0] - pad, 0), min(rr[-1] + 1 + pad, a.shape[0])
    c0, c1 = max(cc[0] - pad, 0), min(cc[-1] + 1 + pad, a.shape[1])
    out = dict(photo, rgb=photo["rgb"][r0:r1, c0:c1], alpha=photo["alpha"][r0:r1, c0:c1], views=photo["views"][r0:r1, c0:c1],
               filled=photo["filled"][r0:r1, c0:c1], x0=photo["x0"] + c0 * photo["res"], y0=photo["y0"] + r0 * photo["res"])
    if "generated" in photo:
        out["generated"] = photo["generated"][r0:r1, c0:c1]
    return out


def encode(photo: dict, place, quality: int = 82, feather_mm: float = FEATHER_MM) -> dict:
    """사진 지도 → world/photo의 몸통(world-photo.schema.json). 색은 JPEG, 불투명도는 따로 PNG(회색 8비트: 가장자리가 흐려진다).
    좌표는 사이트 좌표 mm: 픽셀 (c, r)의 가운데 = origin + (c + 0.5)·u + (r + 0.5)·v, 높이는 지도의 윗면"""
    from PIL import Image  # noqa: PLC0415
    p = crop(photo)
    rgb = p["rgb"].copy()
    hole = p["alpha"] == 0
    if hole.any() and (~hole).any():        # 빈 곳은 둘레 색으로 번지게 채워 둔다(JPEG 경계에 검은 테가 안 생기게)
        from scipy import ndimage  # noqa: PLC0415
        idx = ndimage.distance_transform_edt(hole, return_distances=False, return_indices=True)
        rgb = rgb[idx[0], idx[1]]
    b = io.BytesIO()
    Image.fromarray(rgb).save(b, "JPEG", quality=quality)
    m = io.BytesIO()
    a = p["alpha"].astype(np.float32) / 255.0
    if feather_mm > 0 and hole.any():
        from scipy import ndimage  # noqa: PLC0415
        a = np.clip(ndimage.distance_transform_edt(~hole) * p["res"] / feather_mm, 0.0, 1.0)
    Image.fromarray((a * 255).astype(np.uint8), "L").save(m, "PNG", optimize=True)
    sp = io.BytesIO()
    sg = support_grid(p)
    Image.fromarray(sg, "L").save(sp, "PNG", optimize=True)
    res = p["res"]
    o, u, v = place.to_site(np.array([[p["x0"], p["y0"], 0.0], [p["x0"] + res, p["y0"], 0.0], [p["x0"], p["y0"] + res, 0.0]]))
    st = photo.get("stats", {})
    return {"origin_mm": [round(float(x), 1) for x in o], "u_mm": [round(float(x), 4) for x in u - o], "v_mm": [round(float(x), 4) for x in v - o],
            "width": int(rgb.shape[1]), "height": int(rgb.shape[0]), "jpeg": base64.b64encode(b.getvalue()).decode("ascii"),
            "mask_png": base64.b64encode(m.getvalue()).decode("ascii"), "views": int(st.get("views", 0)),
            "seen_pct": float(st.get("seen_pct", 0.0)), "filled_pct": float(st.get("filled_pct", 0.0)), "seconds": float(st.get("seconds", 0.0)),
            "support_png": base64.b64encode(sp.getvalue()).decode("ascii"), "seen3_pct": round(100.0 * float((sg == SUPPORT_SEEN).mean()), 1),
            "generated_pct": round(100.0 * float((sg == SUPPORT_GENERATED).mean()), 1)}


def render_view(photo: dict, rig, Z: np.ndarray, valid: np.ndarray, snap: np.ndarray, AT: np.ndarray, S, Hm: np.ndarray, box=BOX_MM) -> tuple[np.ndarray, np.ndarray]:
    """사진 지도로 한 시점을 다시 그린다(검증: 남겨 둔 시점의 실제 영상과 견준다). 그 시점의 픽셀마다 본 3D 점 → 사진 지도의 색.
    돌려주는 값: 그린 영상 (H, W, 3) uint8, 그릴 수 있었던 픽셀(윗면을 본 픽셀)"""
    W, H = rig.size
    vs, us = np.mgrid[0:H, 0:W]
    rays = rig.rays(np.stack([us.ravel(), vs.ravel()], 1).astype(float))
    d = rays @ AT[:3, :3].T
    t = Z.ravel().astype(float)
    sn = snap.ravel() & (d[:, 2] < -1e-3)
    t[sn] = -AT[2, 3] / d[sn, 2]
    P = AT[:3, 3] + d * t[:, None]
    if sn.any():
        t[sn] = (S(P[sn, :2]) - AT[2, 3]) / d[sn, 2]
        P = AT[:3, 3] + d * t[:, None]
    res = photo["res"]
    fx = (P[:, 0] - photo["x0"]) / res - 0.5
    fy = (P[:, 1] - photo["y0"]) / res - 0.5
    hh, ww = photo["alpha"].shape
    inb = valid.ravel() & np.isfinite(fx) & np.isfinite(fy) & (fx >= 0) & (fx <= ww - 1) & (fy >= 0) & (fy <= hh - 1)
    fxc, fyc = np.clip(np.nan_to_num(fx), 0, ww - 1), np.clip(np.nan_to_num(fy), 0, hh - 1)
    gx = np.clip(np.nan_to_num((P[:, 0] - box[0]) / res - 0.5), 0, Hm.shape[1] - 1)
    gy = np.clip(np.nan_to_num((P[:, 1] - box[2]) / res - 0.5), 0, Hm.shape[0] - 1)
    top = _sample(Hm, gx, gy, 1)
    h = P[:, 2] - S(P[:, :2])
    h[sn] = 0.0
    on_top = np.abs(h - top) < np.maximum(4.0, 0.15 * top)   # 윗면을 본 픽셀만(물체 옆면은 사진 지도에 없다)
    a = _sample((photo["alpha"] > 0) & ~photo["filled"], fxc, fyc, 0)   # 메운 칸은 검증에 넣지 않는다(본 것이 아니다)
    ok = inb & on_top & a
    img = np.zeros((H * W, 3), np.float32)
    img[ok] = _sample(photo["rgb"].astype(np.float32), fxc[ok], fyc[ok], 1)
    return np.clip(img, 0, 255).astype(np.uint8).reshape(H, W, 3), ok.reshape(H, W)


def psnr(a: np.ndarray, b: np.ndarray, mask: np.ndarray) -> float | None:
    if mask.sum() < 100:
        return None
    mse = float(((a[mask].astype(float) - b[mask].astype(float)) ** 2).mean())
    return round(10.0 * math.log10(255.0 ** 2 / max(mse, 1e-9)), 2)
