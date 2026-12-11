"""Place generated object meshes in the bench frame at metric scale, measure them against the perceived map, draw the figure.

  ~/env_obj/bin/python ~/src/obj/place_obj.py --data ~/welding-hitl/data/chase/s6 --objects 0,2 --fig ~/welding-hitl/reality/docs/img/v6/51-object-back.jpg

Per object: <data>/obj/<n>.glb (bench metres, z up), <data>/obj/<n>.json (transform + numbers). CPU only.
"""
import argparse
import itertools
import json
from pathlib import Path

import numpy as np
import trimesh
from matplotlib.path import Path as MPath
from PIL import Image
from scipy import ndimage

RNG = np.random.default_rng(0)


def cube_rotations():
    out = []
    for perm in itertools.permutations(range(3)):
        for signs in itertools.product((1, -1), repeat=3):
            R = np.zeros((3, 3))
            for r in range(3):
                R[r, perm[r]] = signs[r]
            if np.linalg.det(R) > 0:
                out.append(R)
    return out


def rotz(deg):
    c, s = np.cos(np.radians(deg)), np.sin(np.radians(deg))
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])


def look_at(eye, target, up=(0, 0, 1.0)):
    z = np.asarray(target, float) - np.asarray(eye, float)
    z /= np.linalg.norm(z)
    x = np.cross(z, up)
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    R = np.stack([x, y, z])
    T = np.eye(4)
    T[:3, :3] = R
    T[:3, 3] = -R @ np.asarray(eye, float)
    return T


def raster_xy(P_mm, x0, y0, shape):
    """top-down occupancy and top height (mm) of points on a 1 mm grid"""
    j = np.floor(P_mm[:, 0] - x0).astype(int)
    i = np.floor(P_mm[:, 1] - y0).astype(int)
    ok = (i >= 0) & (i < shape[0]) & (j >= 0) & (j < shape[1])
    top = np.full(shape, -np.inf)
    np.maximum.at(top, (i[ok], j[ok]), P_mm[ok, 2])
    occ = np.isfinite(top)
    occ = ndimage.binary_fill_holes(ndimage.binary_closing(occ, iterations=1))
    return occ, top


def iou(a, b):
    u = (a | b).sum()
    return float((a & b).sum()) / float(u) if u else 0.0


def project(P, T, K):
    X = P @ T[:3, :3].T + T[:3, 3]
    z = X[:, 2]
    uv = X[:, :2] / np.maximum(z[:, None], 1e-9) * [K[0, 0], K[1, 1]] + [K[0, 2], K[1, 2]]
    return uv, z


def mask_from_points(uv, z, box, shape):
    a0, b0, a1, b1 = box
    u = np.floor(uv[:, 0] - a0).astype(int)
    v = np.floor(uv[:, 1] - b0).astype(int)
    ok = (z > 0.005) & (u >= 0) & (u < shape[1]) & (v >= 0) & (v < shape[0])
    m = np.zeros(shape, bool)
    m[v[ok], u[ok]] = True
    return ndimage.binary_fill_holes(ndimage.binary_closing(m, iterations=2))


def splat(P, N, col, T, K, size, light=None):
    """point z-buffer picture: P (n,3) world, N normals, col (n,3) 0..1. Returns (H, W, 3) uint8 on white."""
    W, H = size
    uv, z = project(P, T, K)
    u = np.round(uv[:, 0]).astype(int)
    v = np.round(uv[:, 1]).astype(int)
    eye = -T[:3, :3].T @ T[:3, 3]
    to_eye = eye - P
    to_eye /= np.linalg.norm(to_eye, axis=1, keepdims=True)
    lam = np.clip((N * to_eye).sum(1), 0, 1)
    front = (N * to_eye).sum(1) > 0
    shade = (0.35 + 0.65 * lam)[:, None] * col
    ok = (z > 0.005) & (u >= 0) & (u < W) & (v >= 0) & (v < H) & front
    idx = np.flatnonzero(ok)
    idx = idx[np.argsort(-z[idx])]
    img = np.ones((H, W, 3))
    hit = np.zeros((H, W), bool)
    img[v[idx], u[idx]] = shade[idx]
    hit[v[idx], u[idx]] = True
    # fill pin-holes inside the silhouette
    inside = ndimage.binary_fill_holes(ndimage.binary_closing(hit, iterations=2))
    holes = inside & ~hit
    if holes.any():
        ii = ndimage.distance_transform_edt(~hit, return_distances=False, return_indices=True)
        img[holes] = img[ii[0][holes], ii[1][holes]]
    return (img * 255).astype(np.uint8), inside


def seen_by(P, N, cams, K, size, tol=0.0015, bin_px=3):
    """for each surface point: is it seen by at least one camera (front-facing, inside the image, nearest in its pixel bin)?"""
    W, H = size
    seen = np.zeros(len(P), bool)
    for T in cams:
        uv, z = project(P, T, K)
        eye = -T[:3, :3].T @ T[:3, 3]
        facing = ((eye - P) * N).sum(1) > 0
        inimg = (z > 0.01) & (uv[:, 0] >= 0) & (uv[:, 0] < W) & (uv[:, 1] >= 0) & (uv[:, 1] < H)
        if not inimg.any():
            continue
        b = (np.floor(uv[:, 1] / bin_px).astype(np.int64) * (W // bin_px + 2) + np.floor(uv[:, 0] / bin_px).astype(np.int64))
        zb = np.full(int((H // bin_px + 2) * (W // bin_px + 2)), np.inf)
        ii = np.flatnonzero(inimg)
        np.minimum.at(zb, b[ii], z[ii])
        vis = inimg & facing
        vis[ii] &= z[ii] <= zb[b[ii]] + tol
        seen |= vis
    return seen


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--objects", required=True)
    ap.add_argument("--crop", type=int, default=0)
    ap.add_argument("--fig")
    ap.add_argument("--model", default="TripoSG")
    ap.add_argument("--suffix", default="", help="reads obj/<n><suffix>-raw.glb, writes obj/<n><suffix>.glb/.json")
    a = ap.parse_args()
    data = Path(a.data).expanduser()
    cams = json.loads((data / "cams.json").read_text())
    K = np.array(cams["K"], float)
    size = tuple(cams["size"])
    views = {v["i"]: v for v in cams["views"]}
    all_T = [np.array(v["world_to_cam"], float) for v in cams["views"]]
    oj = json.loads(((data / "obj" / "objects_plus.json") if (data / "obj" / "objects_plus.json").exists() else (data / "objects.json")).read_text())
    bx0, bx1, by0, by1 = oj["box_mm"]
    res = float(oj["res_mm"])
    Hm = np.load(data / "height_grid_mm.npy")
    rows = []
    items = []
    for it in a.objects.split(","):          # "n" or "n:crop:suffix"
        q = it.split(":")
        items.append((int(q[0]), int(q[1]) if len(q) > 1 and q[1] != "" else a.crop, q[2] if len(q) > 2 else a.suffix))
    for n, crop_j, suffix in items:
        o = oj["objects"][n]
        crop = o["crops"][crop_j]
        Tin = np.array(views[crop["view"]]["world_to_cam"], float)
        box = crop["box_xyxy"]
        rgba = np.asarray(Image.open(data / crop["file"]).convert("RGBA"))
        mask_in = rgba[..., 3] > 0
        if crop["flipped"]:
            mask_in = mask_in[::-1, ::-1]          # back to the camera's own image orientation
        poly = np.asarray(o["footprint_mm"], float)
        height = float(o["height_mm"])
        mesh = trimesh.load(data / "obj" / f"{n}{suffix}-raw.glb", force="mesh")
        P0, fi = trimesh.sample.sample_surface(mesh, 120_000, seed=0)
        P0 = np.asarray(P0)
        # 1 mm grid around the footprint
        pad = 40.0
        gx0, gy0 = np.floor(poly.min(0) - pad)
        gx1, gy1 = np.ceil(poly.max(0) + pad)
        shape = (int(gy1 - gy0), int(gx1 - gx0))
        yy, xx = np.mgrid[0:shape[0], 0:shape[1]]
        foot = MPath(poly).contains_points(np.stack([gx0 + xx.ravel() + 0.5, gy0 + yy.ravel() + 0.5], 1)).reshape(shape)
        fc = np.array([gx0 + xx[foot].mean() + 0.5, gy0 + yy[foot].mean() + 0.5])

        def place(R, shift=(0.0, 0.0)):
            """rotation R (mesh -> bench axes), scaled to the perceived height, standing on z = 0, silhouette centroid on the footprint centroid (+shift, mm)"""
            Q = P0 @ R.T
            s = height / (Q[:, 2].max() - Q[:, 2].min())      # mm per mesh unit
            Q = Q * s
            Q[:, 2] -= Q[:, 2].min()
            occ, _ = raster_xy(Q - [Q[:, 0].mean() - shape[1] / 2, Q[:, 1].mean() - shape[0] / 2, 0], 0, 0, shape)
            ci = np.array([xx[occ].mean() + 0.5, yy[occ].mean() + 0.5]) + [Q[:, 0].mean() - shape[1] / 2, Q[:, 1].mean() - shape[0] / 2]
            t = np.array([fc[0] - ci[0] + shift[0], fc[1] - ci[1] + shift[1], 0.0])
            return Q + t, s

        def score(R, shift=(0.0, 0.0)):
            Q, s = place(R, shift)
            occ, _ = raster_xy(Q, gx0, gy0, shape)
            f = iou(occ, foot)
            uv, z = project(Q / 1000.0, Tin, K)
            m = mask_from_points(uv, z, box, mask_in.shape)
            return f, iou(m, mask_in)

        # candidate orientations: (a) one of the mesh axes is bench-up, any yaw; (b) the mesh is in the input view's frame (24 axis assignments), yaw +-20 deg
        cands = []
        ups = [R for R in cube_rotations()]
        seen_up = set()
        for R in ups:                       # R[2] = which mesh axis (and sign) goes to bench z
            key = tuple(R[2])
            if key in seen_up:
                continue
            seen_up.add(key)
            for yaw in range(0, 360, 5):
                cands.append(("up=%s" % ("+-"[int(R[2].sum() < 0)] + "xyz"[int(np.argmax(np.abs(R[2])))]), yaw, rotz(yaw) @ R))
        Rc2w = np.linalg.inv(Tin)[:3, :3]
        F = np.diag([1.0, -1.0, -1.0]) if not crop["flipped"] else np.diag([-1.0, 1.0, -1.0])   # view frame (x right, y up, z to viewer) -> camera axes
        for M in cube_rotations():
            for yaw in range(-20, 21, 5):
                cands.append(("view-frame", yaw, rotz(yaw) @ Rc2w @ F @ M))
        best = None
        table = []
        for name, yaw, R in cands:
            f, m = score(R)
            table.append((name, yaw, f, m))
            if best is None or f + m > best[0]:
                best = (f + m, f, m, name, yaw, R)
        _, f0, m0, name, yaw, R = best
        # fine search: yaw +-4 deg, shift +-6 mm, maximising the top-down IoU (the reprojection must not get worse than 0.05)
        fine = (f0, m0, R, (0.0, 0.0), 0)
        for dy in range(-4, 5, 2):
            for sx in range(-6, 7, 2):
                for sy in range(-6, 7, 2):
                    R2 = rotz(dy) @ R
                    f, m = score(R2, (sx, sy))
                    if f > fine[0] and m > m0 - 0.05:
                        fine = (f, m, R2, (float(sx), float(sy)), dy)
        f1, m1, R, shift, dyaw = fine
        best_by_hyp = {}
        for nm, yw, f, m in table:
            k = "view-frame" if nm == "view-frame" else "axis-up"
            if k not in best_by_hyp or f + m > best_by_hyp[k]["sum"]:
                best_by_hyp[k] = {"sum": round(f + m, 3), "footprint_iou": round(f, 3), "input_view_iou": round(m, 3), "name": nm, "yaw": yw}
        # final transform on the full mesh (bench metres)
        Q, s_mm = place(R, shift)
        # recover translation: Q = s*R*P0 + t  ->  t from the centroid
        t_mm = Q.mean(0) - (P0 @ R.T * s_mm).mean(0)
        A = np.eye(4)
        A[:3, :3] = R * (s_mm / 1000.0)
        A[:3, 3] = t_mm / 1000.0
        placed = mesh.copy()
        placed.apply_transform(A)
        placed.export(data / "obj" / f"{n}{suffix}.glb")
        # dense samples for the measurements
        P, fi = trimesh.sample.sample_surface(placed, 1_200_000, seed=1)
        P = np.asarray(P)
        N = np.asarray(placed.face_normals)[fi]
        occ, top = raster_xy(P * 1000.0, gx0, gy0, shape)
        # perceived height at the same cells
        jj = np.clip(np.floor((gx0 + xx + 0.5 - bx0) / res).astype(int), 0, Hm.shape[1] - 1)
        ii = np.clip(np.floor((gy0 + yy + 0.5 - by0) / res).astype(int), 0, Hm.shape[0] - 1)
        Hp = Hm[ii, jj]
        topz = np.where(np.isfinite(top), top, 0.0)
        cells = foot & (Hp > 0)
        d = topz[cells] - Hp[cells]
        both = cells & occ
        d2 = topz[both] - Hp[both]
        seen_all = seen_by(P, N, all_T, K, size)
        seen_in = seen_by(P, N, [Tin], K, size)
        bottom = (N[:, 2] < -0.7) & (P[:, 2] < 0.002)
        rec = {"k": n, "label": o.get("label"), "model": a.model, "perceived": {"center_mm": o["center_mm"], "height_mm": height, "seen_views": o.get("seen_views"), "footprint_area_mm2": int(foot.sum())},
               "input": {"crop": crop["file"], "view": crop["view"], "ring": views[crop["view"]]["ring"], "flipped": crop["flipped"]},
               "orientation": {"chosen": name, "coarse_yaw_deg": yaw, "fine_yaw_deg": dyaw, "shift_mm": list(shift), "by_hypothesis": best_by_hyp},
               "transform_mesh_to_bench_m": A.round(6).tolist(), "scale_mm_per_unit": round(float(s_mm), 3),
               "placed_extent_mm": [round(float(x) * 1000, 1) for x in placed.extents],
               "footprint_iou": round(f1, 3), "input_view_silhouette_iou": round(m1, 3),
               "height_diff_mm": {"cells": int(cells.sum()), "median_abs": round(float(np.median(np.abs(d))), 2), "p90_abs": round(float(np.percentile(np.abs(d), 90)), 2), "median_signed": round(float(np.median(d)), 2),
                                  "overlap_cells": int(both.sum()), "overlap_median_abs": round(float(np.median(np.abs(d2))), 2) if both.any() else None,
                                  "overlap_p90_abs": round(float(np.percentile(np.abs(d2), 90)), 2) if both.any() else None},
               "surface_share_pct": {"not_seen_by_any_scan_camera": round(100 * float((~seen_all).mean()), 1), "of_which_underside_on_table": round(100 * float((bottom & ~seen_all).mean()), 1),
                                     "not_seen_in_the_input_view": round(100 * float((~seen_in).mean()), 1),
                                     "facing_away_from_every_camera": None}}
        # literal reading: back-facing for every camera (no occlusion or image-frame test)
        ff = np.zeros(len(P), bool)
        for T in all_T:
            eye = -T[:3, :3].T @ T[:3, 3]
            ff |= ((eye - P) * N).sum(1) > 0
        rec["surface_share_pct"]["facing_away_from_every_camera"] = round(100 * float((~ff).mean()), 1)
        (data / "obj" / f"{n}{suffix}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1))
        print(json.dumps(rec, ensure_ascii=False), flush=True)
        # pictures
        c = np.array([fc[0], fc[1], height / 2]) / 1000.0
        eye_in = -Tin[:3, :3].T @ Tin[:3, 3]
        dist = np.linalg.norm(eye_in - c)
        Wp = 420

        def fit(T):
            """focal length that makes the object fill 86% of the square picture from this camera (looking at c)"""
            X = P[::50] @ T[:3, :3].T + T[:3, 3]
            r = np.abs(X[:, :2] / X[:, 2:3]).max()
            f = 0.43 * Wp / r
            return np.array([[f, 0, Wp / 2], [0, f, Wp / 2], [0, 0, 1.0]])
        col = np.where(seen_all[:, None], np.array([[0.80, 0.82, 0.86]]), np.array([[0.98, 0.55, 0.15]]))
        Tf = look_at(eye_in, c)
        front, _ = splat(P, N, col, Tf, fit(Tf), (Wp, Wp))
        # the back: opposite azimuth, low (20 deg above the table), same distance: the side no camera of the scan could look at
        hz = (c - eye_in)[:2]
        hz /= np.linalg.norm(hz)
        eye_back = c + dist * np.array([hz[0] * np.cos(np.radians(20)), hz[1] * np.cos(np.radians(20)), np.sin(np.radians(20))])
        Tb = look_at(eye_back, c)
        back, _ = splat(P, N, col, Tb, fit(Tb), (Wp, Wp))
        al = rgba[..., 3:].astype(float) / 255
        white = (rgba[..., :3] * al + 255 * (1 - al)).astype(np.uint8)
        rows.append({"n": n, "rec": rec, "input": white, "front": front, "back": back, "Hp": Hp, "occ": occ, "foot": foot, "extent": (gx0, gx1, gy0, gy1), "poly": poly})
    if a.fig:
        import sys
        sys.path.insert(0, str(Path.home() / "welding-hitl/reality"))
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, axes = plt.subplots(len(rows), 4, figsize=(16.5, 4.0 * len(rows)), dpi=110, squeeze=False)
        for ax_row, r in zip(axes, rows):
            rec = r["rec"]
            sh = rec["surface_share_pct"]
            ax_row[0].imshow(r["input"])
            ax_row[0].set_title(f"input crop (background removed)\nobject {r['n']} ({rec['label'] or 'no label'}), view {rec['input']['view']}, {rec['input']['ring']} ring", fontsize=9)
            ax_row[1].imshow(r["front"])
            ax_row[1].set_title(f"{rec['model']} mesh at metric pose, from the input camera\nsilhouette IoU with the crop {rec['input_view_silhouette_iou']}", fontsize=9)
            ax_row[2].imshow(r["back"])
            ax_row[2].set_title(f"from the back, low (orange = no scan camera saw it)\ninvented {sh['not_seen_by_any_scan_camera']}% of the surface ({sh['of_which_underside_on_table']}% = underside)", fontsize=9)
            gx0, gx1, gy0, gy1 = r["extent"]
            im = ax_row[3].imshow(r["Hp"], extent=(gx0, gx1, gy0, gy1), origin="lower", cmap="Greys", vmin=0, vmax=max(1.0, rec["perceived"]["height_mm"]))
            ax_row[3].contour(np.arange(gx0, gx1) + 0.5, np.arange(gy0, gy1) + 0.5, r["occ"].astype(float), levels=[0.5], colors=["#f57c00"], linewidths=1.8)
            pp = np.vstack([r["poly"], r["poly"][:1]])
            ax_row[3].plot(pp[:, 0], pp[:, 1], color="#1565c0", lw=1.8)
            hd = rec["height_diff_mm"]
            ax_row[3].set_title(f"top-down: perceived (blue) vs mesh (orange)\nIoU {rec['footprint_iou']} · height diff med {hd['median_abs']} / p90 {hd['p90_abs']} mm", fontsize=9)
            ax_row[3].set_xlabel("bench x (mm)", fontsize=8)
            ax_row[3].set_ylabel("bench y (mm)", fontsize=8)
            ax_row[3].set_aspect("equal")
            plt.colorbar(im, ax=ax_row[3], fraction=0.046, label="perceived height (mm)")
            for ax in ax_row[:3]:
                ax.set_xticks([])
                ax.set_yticks([])
        fig.tight_layout()
        Path(a.fig).expanduser().parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(Path(a.fig).expanduser(), pil_kwargs={"quality": 90})
        print("figure", a.fig)


if __name__ == "__main__":
    main()
