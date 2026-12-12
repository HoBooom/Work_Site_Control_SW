"""안 가 본 시점(뒤 위에서 따라 보기)에서 스플랫이 얼마나 버티는지 재는 틀과 그림(ADR 0024). Spark에서:

  PATH=$HOME/env_depth/bin:/usr/local/cuda/bin:$PATH python reality/exp/devfig_chase.py reality/docs/img/v6 data/scans/<scan_id> [<scan_id> …]

왜 새 틀인가: 예전 검증(여덟 시점마다 하나 빼기)은 이웃 시점이 양옆에 남아 있어 '본 시점 사이'(보간)만 잰다.
뒤 위 시점이 좋아져도 숫자가 안 움직인다. 2026년 "Mind the Gap"의 규칙을 따라 세 조건을 나란히 잰다:
  interp  여덟마다 하나(예전 방식. 견줄 기준)
  ring    먼 고리(20° 아래를 보는 19장) 통째로 빼고 가까운·가운데 고리로만 배운다 → 더 낮게·멀리 보는 쪽으로 넘어가기
  sector  밑동 각 +30°~+90°(세 고리 모두 21장) 통째로 빼고 배운다 → 옆으로 넘어가기
그리고 정답 사진이 없는 뒤 위 시점은 인식한 지도와 견준다(형태 차이 mm, 작업대 면 이탈 mm, 구멍, 떠 있는 것, 지지 몫).
나오는 것: data.json, 01-conditions.png, 02-chase.jpg, 03-held-far.jpg, 04-support.jpg"""
import json
import sys
import time
from pathlib import Path

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from PIL import Image  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import photo as PH  # noqa: E402
import splat as SP  # noqa: E402
from devfig import BLUE, GRID, INK, MUTED, ORANGE, korean_font  # noqa: E402
from devfig_look import build, look_at, upright  # noqa: E402

STEPS = 2000
BASE = dict(near=0.005, scene_by="depth")
DENSE = dict(BASE, init="dense", densify=False)
VARIANTS = [
    ("B0", "지금(2023년식 기본값)", {}),
    ("B1", "가까운 면 5mm · 장면 크기 = 깊이 중앙값", BASE),
    ("B2", "B1 + 깊이에서 촘촘히 시작 · 늘리기 끔", DENSE),
    ("B3", "B2 + 면에 눕히기 · 물체 깊이 약하게", dict(DENSE, flat_w=20.0, depth_obj_w=0.3)),
    ("B4", "B2 + 두 시점도 못 본 것 지우기", dict(DENSE, fade=True)),
    ("B5", "B2를 11만 개로 묶기(보내는 크기 3.5MB 안)", dict(DENSE, cap=110_000)),
]
CHASE_K = np.array([[643.0, 0, 480.0], [0, 643.0, 300.0], [0, 0, 1.0]])   # 세로 화각 50°, 960×600
CHASE_SIZE = (960, 600)


def pan_of(f: dict) -> float:
    j = f["joints_deg"]
    return float(j["shoulder_pan"] if isinstance(j, dict) else j[0])


def conditions(frames: list[dict]) -> dict:
    n = len(frames)
    c = {"interp": set(range(3, n, 8)), "ring": {i for i, f in enumerate(frames) if f["ring"] == "far"},
         "sector": {i for i, f in enumerate(frames) if pan_of(f) >= 29.0}}
    high = {i for i, f in enumerate(frames) if f["ring"] == "high"}       # chase 둘러보기의 높은 줄: 뒤 위 시점에 가장 가까운 실제 사진
    return dict(c, high=high) if high else c


def chase_cams(data: dict) -> dict:
    """뒤 위 시점들(작업대 좌표 m). 앞 = 밑동에서 본 카메라들의 평균 방향"""
    c = np.array([-T[:3, :3].T @ T[:3, 3] for T in data["viewmat"]])
    fwd = c[:, :2].mean(0)
    fwd = np.append(fwd / np.linalg.norm(fwd), 0.0)
    side = np.cross([0, 0, 1.0], fwd)
    at = fwd * 0.25 + np.array([0, 0, 0.03])
    return {"뒤 위(따라 보기)": look_at(-fwd * 0.55 + np.array([0, 0, 0.45]), at),
            "뒤 위 왼쪽": look_at(-fwd * 0.40 + side * 0.40 + np.array([0, 0, 0.40]), at),
            "더 높이": look_at(-fwd * 0.30 + np.array([0, 0, 0.75]), at)}


def chase_metrics(g: dict, data: dict, look: dict, vm: np.ndarray, Hm: np.ndarray, near: float) -> dict:
    """정답 사진이 없는 시점에서 인식한 지도와 견준다(작업대 높이 0 + 물체 높이 격자 Hm)"""
    from scipy import ndimage  # noqa: PLC0415
    S = look["S"]
    img, dep, al = SP.render(g, vm, CHASE_K, CHASE_SIZE, bg=(0.16, 0.16, 0.16), near=near)
    Tcw = np.linalg.inv(vm)
    vs, us = np.mgrid[0:CHASE_SIZE[1], 0:CHASE_SIZE[0]]
    ray = np.stack([(us - CHASE_K[0, 2]) / CHASE_K[0, 0], (vs - CHASE_K[1, 2]) / CHASE_K[1, 1], np.ones(us.shape)], -1) @ Tcw[:3, :3].T
    o = Tcw[:3, 3]
    # 이 픽셀이 작업대 면(높이 0)과 만나는 자리가 사진 지도 상자·구역 안인가
    t0 = np.where(ray[..., 2] < -1e-6, -o[2] / ray[..., 2], np.nan)
    D = (o + ray * t0[..., None]) * 1000.0
    box = PH.BOX_MM
    indesk = np.isfinite(t0) & (D[..., 0] > box[0]) & (D[..., 0] < box[1]) & (D[..., 1] > box[2]) & (D[..., 1] < box[3]) & (np.hypot(D[..., 0], D[..., 1]) < SP.ZONE[0])
    P = (o + ray * dep[..., None]) * 1000.0                                    # 그린 깊이가 가리키는 자리(mm)
    h = P[..., 2] - S(np.nan_to_num(P[..., :2]).reshape(-1, 2)).reshape(dep.shape)
    gx = np.clip(((P[..., 0] - box[0]) / PH.RES_MM - 0.5).astype(int), 0, Hm.shape[1] - 1)
    gy = np.clip(((P[..., 1] - box[2]) / PH.RES_MM - 0.5).astype(int), 0, Hm.shape[0] - 1)
    inb = (P[..., 0] > box[0]) & (P[..., 0] < box[1]) & (P[..., 1] > box[2]) & (P[..., 1] < box[3])
    solid = (al > 0.5) & inb & indesk
    top = Hm[gy, gx]
    near_obj = ndimage.maximum_filter(Hm, size=31)[gy, gx] > 0                  # 물체에서 15mm 안
    desk = solid & ~near_obj
    out = {"hole_pct": round(100 * float((al[indesk] < 0.5).mean()), 2) if indesk.any() else None,
           "geom_med_mm": round(float(np.median(np.abs(h - top)[solid])), 2) if solid.any() else None,
           "geom_p90_mm": round(float(np.percentile(np.abs(h - top)[solid], 90)), 2) if solid.any() else None,
           "desk_med_mm": round(float(np.median(np.abs(h[desk]))), 2) if desk.any() else None,
           "desk_p90_mm": round(float(np.percentile(np.abs(h[desk]), 90)), 2) if desk.any() else None,
           "float_pct": round(100 * float(((h - top) > 15.0)[solid].mean()), 2) if solid.any() else None}
    return out, img, indesk, D


def support_share(data: dict, use: list[int], D: np.ndarray, indesk: np.ndarray, S) -> tuple[float, np.ndarray]:
    """뒤 위 시점이 보는 작업대 자리 가운데, 둘러보기 시점 셋 넘게·3° 넘게 벌어져 본 자리의 몫(둘러보기의 성질이다. 방법과 무관)"""
    pts = D[indesk] / 1000.0
    pts[:, 2] = S(pts[:, :2] * 1000.0) / 1000.0
    n, spread = SP.support({"means": pts}, data, use)
    ok = (n >= 3) & (spread >= 3.0)
    m = np.zeros(indesk.shape, np.uint8)
    m[indesk] = 1 + ok
    return round(100 * float(ok.mean()), 1), m


def one_scan(scan: Path, out: Path | None, variants=VARIANTS) -> dict:
    wb, place = build(scan)
    look = wb.look
    rig, frames, Zs, S = look["rig"], look["frames"], look["Zs"], look["S"]
    data = SP.prepare(rig, frames, Zs, S, fill_max_mm=look["fill_max_mm"])
    P = np.asarray(look["P"], float).copy()
    P[:, 2] += S(P[:, :2])
    C = np.asarray(look["C"])
    Hm = PH.surface_heights(look["objects"])
    conds = conditions(frames)
    cams = chase_cams(data)
    allv = list(range(len(data["idx"])))
    row = {"scan": scan.name, "views": len(Zs), "held": {k: len([i for i in v if i in Zs]) for k, v in conds.items()}, "variants": {}, "A": {}}
    # ── A(사진 입히기): 조건마다 남겨 둔 시점을 다시 그린다(자기가 그릴 수 있는 윗면 픽셀에서)
    for cn, hold in conds.items():
        phh = PH.build(rig, frames, Zs, S, Hm, skip=hold, fill=False)
        ps, cov = [], []
        for i in sorted(hold):
            if i not in Zs:
                continue
            Z, valid, snap, AT = Zs[i]
            img, ok = PH.render_view(phh, rig, Z, valid, snap, AT, S, Hm)
            cov.append(100 * float(ok.mean()))
            if ok.sum() > 2000:
                ps.append(SP.psnr_gain(img, frames[i]["rgb"], ok))
        row["A"][cn] = {"psnr": round(float(np.mean(ps)), 2) if ps else None, "cover_pct": round(float(np.mean(cov)), 1), "views_drawn": len(ps)}
    print(scan.name, "A", row["A"], flush=True)
    pics, held_pics = {}, {}
    seen = {cn: SP.seen_masks(data, hold) for cn, hold in conds.items()}
    far_show = sorted(i for i in conds["ring"] if i in Zs)[len(conds["ring"]) // 2]
    for key, _, kw in variants:
        near = kw.get("near", 0.02)
        r = {}
        for cn, hold in conds.items():
            g, rep = SP.train(data, P, C, steps=STEPS, hold=hold, log=lambda *a: None, **kw)
            g = SP.clip_zone(g)
            r[cn] = {**SP.evaluate(g, data, hold, near=near, seen=seen[cn]), "seconds": rep["seconds"], "count": rep["count"]}
            if cn == "ring" and out is not None:
                k = list(data["idx"]).index(far_show)
                held_pics[key] = SP.render(g, data["viewmat"][k], data["K"], data["size"], bg=(0.16, 0.16, 0.16), near=near)[0]
        t = time.time()
        g, rep = SP.train(data, P, C, steps=STEPS, log=lambda *a: None, **kw)
        g = SP.clip_zone(g)
        r["full"] = {"seconds": rep["seconds"], "wall_s": round(time.time() - t, 1), "count": rep["count"], "init": rep["init"], "scene_m": rep.get("scene_m"), "faded": rep.get("faded")}
        r["chase"] = {}
        for name, vm in cams.items():
            m, img, indesk, D = chase_metrics(g, data, look, vm, Hm, near)
            r["chase"][name] = m
            pics[(key, name)] = img
            if "support" not in row:
                row.setdefault("support_tmp", {})[name] = (D, indesk)
        if "support" not in row:
            row["support"], sup_pics = {}, {}
            for name, (D, indesk) in row.pop("support_tmp").items():
                row["support"][name], sup_pics[name] = support_share(data, allv, D, indesk, S)
        r["gap_ring_db"] = round(r["interp"]["seen_psnr"] - r["ring"]["seen_psnr"], 2)       # 본 자리에서 잰 보간 − 넘어가기
        r["gap_sector_db"] = round(r["interp"]["seen_psnr"] - r["sector"]["seen_psnr"], 2)
        row["variants"][key] = r
        print(scan.name, key, json.dumps(r, ensure_ascii=False), flush=True)
        if out is not None and key == variants[-1][0]:
            np.savez_compressed(out / "best-gauss.npz", **g)
    if out is not None:
        k = list(data["idx"]).index(far_show)
        fl = frames[far_show].get("flip")
        fig_chase(pics, [v[0] for v in variants], list(cams), out / "02-chase.jpg")
        fig_held(upright(data["rgb"][k], fl), {a: upright(b, fl) for a, b in held_pics.items()}, row, out / "03-held-far.jpg")
        fig_support(sup_pics, pics, variants[0][0], row["support"], out / "04-support.jpg")
    return row


def photo_from(ph: dict, vm: np.ndarray, K: np.ndarray, size, S) -> tuple[np.ndarray, np.ndarray]:
    """사진 지도를 아무 시점에서나 그린다(미리 보기용: 작업대 면에 붙인 사진만. 물체 윗면 높이는 무시한다. 진짜 혼합 장면은 웹이 그린다)"""
    Tcw = np.linalg.inv(vm)
    vs, us = np.mgrid[0:size[1], 0:size[0]]
    ray = np.stack([(us - K[0, 2]) / K[0, 0], (vs - K[1, 2]) / K[1, 1], np.ones(us.shape)], -1) @ Tcw[:3, :3].T
    o = Tcw[:3, 3]
    t = np.where(ray[..., 2] < -1e-6, -o[2] / ray[..., 2], np.nan)
    D = (o + ray * t[..., None]) * 1000.0
    fx, fy = (D[..., 0] - ph["x0"]) / ph["res"] - 0.5, (D[..., 1] - ph["y0"]) / ph["res"] - 0.5
    hh, ww = ph["alpha"].shape
    ok = np.isfinite(t) & (fx >= 0) & (fx <= ww - 1) & (fy >= 0) & (fy <= hh - 1)
    ix, iy = np.clip(np.nan_to_num(fx), 0, ww - 1).astype(int), np.clip(np.nan_to_num(fy), 0, hh - 1).astype(int)
    ok &= ph["alpha"][iy, ix] > 0
    return np.where(ok[..., None], ph["rgb"][iy, ix], 0).astype(np.uint8), ok


def screen_eval(scan: Path, out: Path | None) -> dict:
    """화면이 실제로 보여 줄 것으로 견준다: 못 그린 픽셀은 바닥 깔개 색(작업대 평균색)으로 채운 뒤, 구역 안 픽셀 전부에서 잰다.
      A   사진 입히기만            B0  지금 스플랫            B2  손질한 스플랫
      H   혼합 = 사진 평면 위에 '물체만 배운 스플랫'을 얹는다"""
    import torch  # noqa: PLC0415
    wb, place = build(scan)
    look = wb.look
    rig, frames, Zs, S = look["rig"], look["frames"], look["Zs"], look["S"]
    data = SP.prepare(rig, frames, Zs, S, fill_max_mm=look["fill_max_mm"])
    dobj = SP.objects_only(data)
    P = np.asarray(look["P"], float).copy()
    P[:, 2] += S(P[:, :2])
    C = np.asarray(look["C"])
    Hm = PH.surface_heights(look["objects"])
    um = SP.undistort_map(rig)
    win = SP._window("cuda")
    row = {"scan": scan.name, "screen": {}, "chase_by": {}}
    conds = dict(conditions(frames), full=set())
    pick = [x.split("=")[1].split(",") for x in sys.argv if x.startswith("--conds=")]
    if pick:
        conds = {k: v for k, v in conds.items() if k in pick[0]}
    pics, shown = {}, {}

    def score(img, real, m):
        a, b = img.astype(np.float32), real.astype(np.float32)
        a = np.clip(a * np.median(b[m].mean(-1) / np.maximum(a[m].mean(-1), 1.0)), 0, 255)
        ta, tb = (torch.from_numpy(x / 255.0).cuda().permute(2, 0, 1)[None].contiguous() for x in (a, b))
        return SP.psnr_gain(img, real, m), float(SP._ssim(ta, tb, win).mean(1)[0][torch.from_numpy(m).cuda()].mean())

    for cn, hold in conds.items():
        seen = SP.seen_masks(data, hold) if hold else {}
        ph = PH.build(rig, frames, Zs, S, Hm, skip=hold, fill=cn == "full")
        phf = ph if cn == "full" else PH.build(rig, frames, Zs, S, Hm, skip=hold, fill=True)   # 화면이 쓰는 것처럼 못 본 칸을 메운 사진
        drawn = ph["alpha"] > 0
        pad = ph["rgb"][drawn].reshape(-1, 3).mean(0) if drawn.any() else np.array([128.0] * 3)
        gs, secs = {}, {}
        for key, d, kw in (("B0", data, {}), ("B2", data, DENSE), ("H", dobj, DENSE)):
            g, rep = SP.train(d, P, C, steps=STEPS, hold=hold, log=lambda *a: None, **kw)
            gs[key], secs[key] = SP.clip_zone(g), {"seconds": rep["seconds"], "count": rep["count"], "init": rep["init"]}
        # 뒤 위 시점: 이 조건으로 배운 것의 구멍·형태 오차와, 그 시점이 보는 작업대 가운데 둘러보기가 받쳐 주는 몫
        use = [k for k, i in enumerate(data["idx"]) if i not in hold]
        row["chase_by"][cn] = {}
        for name, vm in chase_cams(data).items():
            met, _, indesk, D = chase_metrics(gs["B2"], data, look, vm, Hm, 0.005)
            row["chase_by"][cn][name] = dict(met, support_pct=support_share(data, use, D, indesk, S)[0])
        if cn == "full":
            row["full"] = secs
            for name, vm in chase_cams(data).items():
                base, okA = photo_from(ph, vm, CHASE_K, CHASE_SIZE, S)
                base = np.where(okA[..., None], base, pad).astype(np.float32)
                pics[("A", name)] = base.astype(np.uint8)
                for key in ("B0", "B2"):
                    pics[(key, name)] = SP.render(gs[key], vm, CHASE_K, CHASE_SIZE, bg=tuple(pad / 255.0), near=0.005)[0]
                imgB, _, al = SP.render(gs["H"], vm, CHASE_K, CHASE_SIZE, near=0.005)
                pics[("H", name)] = np.clip(imgB + (1 - al[..., None]) * base, 0, 255).astype(np.uint8)
            if out is not None:
                (out / "chase").mkdir(exist_ok=True)       # 보정기 시험(6번)에 넘길 원본 그림: chase/<방법>-<시점 번호>.png
                for (key, name), im in pics.items():
                    Image.fromarray(im).save(out / "chase" / f"{key}-{list(chase_cams(data)).index(name)}.png")
                np.savez_compressed(out / "hybrid-gauss.npz", **gs["H"])
                np.savez_compressed(out / "dense-gauss.npz", **gs["B2"])
            continue
        acc = {k: [] for k in ("A", "B0", "B2", "H", "AF", "HP")}   # AF = 메운 사진만, HP = 메운 사진이 있는 곳은 사진·없는 곳은 B2
        for k, i in enumerate(data["idx"]):
            if i not in hold:
                continue
            m = (data["cls"][k] == SP.IN) & seen[k]
            if m.sum() < 1000:
                continue
            real = data["rgb"][k]
            Z, valid, snap, AT = Zs[i]
            ia, oka = PH.render_view(ph, rig, Z, valid, snap, AT, S, Hm)
            oka = SP._remap(oka.astype(np.uint8), um, nearest=True) > 0
            base = np.where(oka[..., None], SP._remap(ia, um), pad).astype(np.float32)
            acc["A"].append((*score(base.astype(np.uint8), real, m), 100 * float(oka[m].mean())))
            gs_img = {}
            for key in ("B0", "B2"):
                img, _, al = SP.render(gs[key], data["viewmat"][k], data["K"], data["size"], bg=tuple(pad / 255.0), near=kw.get("near", 0.02) if key != "B0" else 0.02)
                gs_img[key] = img
                acc[key].append((*score(img, real, m), 100 * float((al[m] > 0.5).mean())))
            imgB, _, al = SP.render(gs["H"], data["viewmat"][k], data["K"], data["size"], near=0.005)
            hyb = np.clip(imgB + (1 - al[..., None]) * base, 0, 255).astype(np.uint8)
            acc["H"].append((*score(hyb, real, m), 100 * float((oka | (al > 0.5))[m].mean())))
            iaf, okf = PH.render_view(phf, rig, Z, valid, snap, AT, S, Hm)
            okf = SP._remap(okf.astype(np.uint8), um, nearest=True) > 0
            iaf = SP._remap(iaf, um)
            acc["AF"].append((*score(np.where(okf[..., None], iaf, pad).astype(np.uint8), real, m), 100 * float(okf[m].mean())))
            acc["HP"].append((*score(np.where(okf[..., None], iaf, gs_img["B2"]).astype(np.uint8), real, m), 100 * float(okf[m].mean())))
            if cn in ("ring", "high") and len(acc["A"]) == max(1, len(hold) // 2):   # 그림에 쓸 가운데 시점 하나
                shown[cn] = (i, {"실제": real, "A": base.astype(np.uint8), "B0": gs_img["B0"], "B2": gs_img["B2"], "H": hyb},
                             {k: acc[k][-1][0] for k in acc})
            if out is not None and cn == "ring":           # 보정기 시험에 넘길 것: 배우지 않은 먼 고리 시점의 실제·그린 것·잴 픽셀
                hd = out / "held"
                hd.mkdir(exist_ok=True)
                Image.fromarray(real).save(hd / f"{i:03d}-real.png")
                Image.fromarray(hyb).save(hd / f"{i:03d}-H.png")
                Image.fromarray(img).save(hd / f"{i:03d}-B2.png")
                Image.fromarray((m * 255).astype(np.uint8)).save(hd / f"{i:03d}-mask.png")
        row["screen"][cn] = {k: {"psnr": round(float(np.mean([x[0] for x in v])), 2), "ssim": round(float(np.mean([x[1] for x in v])), 3),
                                 "drawn_pct": round(float(np.mean([x[2] for x in v])), 1), "views": len(v), **secs.get(k, {})} for k, v in acc.items()}
        print(scan.name, "화면", cn, json.dumps(row["screen"][cn], ensure_ascii=False), flush=True)
    if out is not None:
        names = list(chase_cams(data))
        if pics:
            fig_chase(pics, ["A", "B0", "B2", "H"], names, out / "05-screen-chase.jpg")
        for cn, (i, ims, ps) in shown.items():
            fig, axes = plt.subplots(1, len(ims), figsize=(3.6 * len(ims), 2.5), dpi=110)
            for ax, (k, im) in zip(axes, ims.items()):
                ax.imshow(upright(im, frames[i].get("flip")))
                _label(ax, k if k == "실제" else f"{k} · {ps[k]:.1f}dB")
            fig.suptitle(f"배우지 않은 {'높은 줄' if cn == 'high' else '먼 고리'} 시점 {i}", fontsize=11, color=INK, x=0.01, ha="left")
            fig.tight_layout()
            fig.savefig(out / f"06-held-{cn}-{scan.name[-1]}.jpg", pil_kwargs={"quality": 88})
            plt.close(fig)
    return row


def _label(ax, text):
    ax.set_title(text, fontsize=11, color=INK, loc="left")
    ax.axis("off")


def fig_chase(pics, keys, cams, path):
    fig, axes = plt.subplots(len(cams), len(keys), figsize=(3.6 * len(keys), 2.4 * len(cams)), dpi=110)
    for r, cn in enumerate(cams):
        for c, k in enumerate(keys):
            axes[r, c].imshow(pics[(k, cn)])
            _label(axes[r, c], f"{k} · {cn}")
    fig.tight_layout()
    fig.savefig(path, pil_kwargs={"quality": 88})
    plt.close(fig)


def fig_held(real, held, row, path):
    keys = list(held)
    fig, axes = plt.subplots(1, len(keys) + 1, figsize=(3.6 * (len(keys) + 1), 2.6), dpi=110)
    axes[0].imshow(real)
    _label(axes[0], "실제(먼 고리, 배우지 않은 시점)")
    for ax, k in zip(axes[1:], keys):
        ax.imshow(held[k])
        _label(ax, f"{k} · {row['variants'][k]['ring']['seen_psnr']}dB")
    fig.tight_layout()
    fig.savefig(path, pil_kwargs={"quality": 88})
    plt.close(fig)


def fig_support(sup, pics, key0, share, path):
    names = list(sup)
    fig, axes = plt.subplots(2, len(names), figsize=(4.2 * len(names), 5.4), dpi=110)
    for c, n in enumerate(names):
        axes[0, c].imshow(pics[(key0, n)])
        _label(axes[0, c], f"{n}: {key0}")
        col = np.array([[40, 40, 40], [226, 120, 60], [70, 130, 200]], np.uint8)[sup[n]]   # 밖, 지지 약함, 지지 됨
        axes[1, c].imshow(col)
        _label(axes[1, c], f"파랑 = 세 시점 넘게 본 작업대 자리 {share[n]}%")
    fig.tight_layout()
    fig.savefig(path, pil_kwargs={"quality": 88})
    plt.close(fig)


def fig_conditions(rows, variants, path):
    """조건마다 남겨 둔 시점의 PSNR(둘러보기들의 평균). 보간 − 넘어가기 차이가 줄어드는지 본다"""
    keys = [v[0] for v in variants]
    conds = [("interp", "여덟마다 하나(보간)", MUTED), ("ring", "먼 고리 통째", BLUE), ("sector", "부채꼴 통째", ORANGE)]
    fig, ax = plt.subplots(figsize=(9.6, 4.2), dpi=120)
    x = np.arange(len(keys))
    for j, (cn, lab, col) in enumerate(conds):
        v = [np.mean([r["variants"][k][cn]["seen_psnr"] for r in rows]) for k in keys]
        b = ax.bar(x + (j - 1) * 0.27, v, 0.25, color=col, label=lab)
        for xx, vv in zip(x + (j - 1) * 0.27, v):
            ax.text(xx, vv + 0.1, f"{vv:.1f}", ha="center", fontsize=8, color=INK)
    a = {cn: np.mean([r["A"][cn]["psnr"] for r in rows if r["A"][cn]["psnr"]]) for cn, _, _ in conds}
    ax.set_xticks(x, keys)
    ax.set_ylabel("남겨 둔 시점 PSNR (dB, 배운 시점이 본 자리)")
    ax.set_ylim(15, max(30, ax.get_ylim()[1]))
    ax.grid(axis="y", color=GRID, lw=0.6)
    ax.set_axisbelow(True)
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    ax.set_title("조건마다 남겨 둔 시점의 화질 (A 사진 입히기, 제 픽셀에서: " + " · ".join(f"{lab.split('(')[0]} {a[cn]:.1f}" for cn, lab, _ in conds) + ")", fontsize=10, loc="left")
    ax.legend(frameon=False, ncol=3, loc="upper right", fontsize=9)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def main():
    korean_font()
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    scans = [Path(p) for p in sys.argv[2:] if not p.startswith("--")]
    only = [a.split("=")[1].split(",") for a in sys.argv if a.startswith("--only=")]
    variants = [v for v in VARIANTS if not only or v[0] in only[0]]
    if "--screen" in sys.argv:
        rows = [screen_eval(scan, out if n == 0 else None) for n, scan in enumerate(scans)]
        (out / "screen.json").write_text(json.dumps({"steps": STEPS, "scans": rows}, ensure_ascii=False, indent=1))
        return
    rows = []
    for n, scan in enumerate(scans):
        rows.append(one_scan(scan, out if n == 0 else None, variants))
        (out / "data.json").write_text(json.dumps({"steps": STEPS, "variants": [{"key": k, "what": w, "options": o} for k, w, o in variants], "scans": rows}, ensure_ascii=False, indent=1))
    fig_conditions(rows, variants, out / "01-conditions.png")


if __name__ == "__main__":
    main()
