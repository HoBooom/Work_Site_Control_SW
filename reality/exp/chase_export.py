"""둘러보기 하나를 바깥 모델(한 걸음 보정기, 한 번에 내는 스플랫 모델, 물체 생성 모델)이 읽기 쉬운 꼴로 내보낸다(ADR 0024의 6~8번 시험).

  python reality/exp/chase_export.py data/scans/<scan_id> data/chase/<이름>

나오는 것(길이는 m, 좌표는 작업대: 밑동 = 원점, x = 팔 앞, z = 위. 카메라는 OpenCV 방식: x 오른쪽, y 아래, z 앞):
  images/NNN.jpg     휨을 편 영상(960×600). NNN = 시점 번호(frames의 번호)
  depth/NNN.npy      같은 픽셀의 깊이(z, m). 0 = 모름(구역 밖이거나 채우지 않은 곳)
  cls/NNN.png        픽셀 구분: 1 구역 안, 2 비어야 함, 3 색만, 0 쓰지 않음(레이저 점)
  cams.json          K(3×3), size, views[{i, ring, pan_deg, flip, world_to_cam(4×4), cam_to_world(4×4)}],
                     conditions{interp, ring, sector: 남겨 둘 시점 번호}, chase{이름: world_to_cam}, chase_K, chase_size
  objects.json       인식한 물체들(높은 것부터: 이름, 가운데 mm, 높이 mm, 본 시점 수, 바닥 윤곽 mm)
  objects/<k>/…      물체마다: 그 물체를 가장 크게 본 시점 셋의 영상 조각(crop_N.png, RGBA: 물체 밖은 투명. view_N.jpg는 같은 자리의 원래 영상)
  map_points.npz     지도 점(자리 m, 색), height_grid_mm.npy 인식한 윗면 높이 격자(1mm 칸)"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import photo as PH  # noqa: E402
import splat as SP  # noqa: E402
from devfig_chase import CHASE_K, CHASE_SIZE, chase_cams, conditions, pan_of  # noqa: E402
from devfig_look import build  # noqa: E402


def main():
    scan, out = Path(sys.argv[1]), Path(sys.argv[2])
    for d in ("images", "depth", "cls"):
        (out / d).mkdir(parents=True, exist_ok=True)
    wb, place = build(scan)
    look = wb.look
    rig, frames, Zs, S = look["rig"], look["frames"], look["Zs"], look["S"]
    data = SP.prepare(rig, frames, Zs, S, fill_max_mm=look["fill_max_mm"])
    views = []
    for k, i in enumerate(data["idx"]):
        Image.fromarray(data["rgb"][k]).save(out / "images" / f"{i:03d}.jpg", quality=95)
        np.save(out / "depth" / f"{i:03d}.npy", data["depth"][k].astype(np.float32))
        Image.fromarray(data["cls"][k]).save(out / "cls" / f"{i:03d}.png")
        vm = data["viewmat"][k]
        views.append({"i": int(i), "ring": frames[i]["ring"], "pan_deg": pan_of(frames[i]), "flip": bool(frames[i].get("flip")),
                      "world_to_cam": vm.tolist(), "cam_to_world": np.linalg.inv(vm).tolist()})
    conds = {k: sorted(int(i) for i in v if i in Zs) for k, v in conditions(frames).items()}
    (out / "cams.json").write_text(json.dumps({"scan": scan.name, "K": data["K"].tolist(), "size": list(data["size"]), "views": views, "conditions": conds,
                                               "chase": {n: v.tolist() for n, v in chase_cams(data).items()}, "chase_K": CHASE_K.tolist(),
                                               "chase_size": list(CHASE_SIZE)}, ensure_ascii=False, indent=1))
    # 처음 자리로 쓰는 지도 점(작업대 m, 휨을 더한 높이)도 함께: 바깥 모델의 결과와 같은 좌표에서 견준다
    P = np.asarray(look["P"], float).copy()
    P[:, 2] += S(P[:, :2])
    np.savez_compressed(out / "map_points.npz", P=(P / 1000.0).astype(np.float32), C=np.asarray(look["C"], np.uint8))
    Hm = PH.surface_heights(look["objects"])
    np.save(out / "height_grid_mm.npy", Hm.astype(np.float32))
    from matplotlib.path import Path as MPath  # noqa: PLC0415
    W, H = data["size"]
    K = data["K"]
    vs, us = np.mgrid[0:H, 0:W]
    objs = []
    order = sorted(range(len(look["objects"])), key=lambda k: -float(look["objects"][k]["height"]))
    for n, k in enumerate(order):
        o = look["objects"][k]
        c = np.asarray(o["center"], float).ravel()
        rec = {"k": n, "label": o.get("label"), "center_mm": [round(float(v), 1) for v in c[:2]], "height_mm": round(float(o["height"]), 1),
               "seen_views": len(o["views"]) if hasattr(o.get("views"), "__len__") else int(o.get("views") or 0),
               "footprint_mm": np.asarray(o["footprint"], float).round(1).tolist(), "crops": []}
        objs.append(rec)
        if n >= 6 or o["height"] < 10.0:
            continue
        poly = MPath(np.asarray(o["footprint"], float))
        cand = []
        for kk, i in enumerate(data["idx"]):
            z = data["depth"][kk].astype(float)
            Tcw = np.linalg.inv(data["viewmat"][kk])
            X = np.stack([(us - K[0, 2]) / K[0, 0] * z, (vs - K[1, 2]) / K[1, 1] * z, z], -1).reshape(-1, 3) @ Tcw[:3, :3].T + Tcw[:3, 3]
            Xm = X * 1000.0
            m = (z.ravel() > 0) & poly.contains_points(Xm[:, :2]) & ((Xm[:, 2] - S(Xm[:, :2])) > 3.0)
            m = m.reshape(H, W)
            if m.sum() < 1500:
                continue
            ys, xs = np.nonzero(m)
            x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
            edge = min(x0, y0, W - 1 - x1, H - 1 - y1)
            cand.append((int(m.sum()) * (1.0 if edge > 8 else 0.3), kk, i, m, (int(x0), int(y0), int(x1), int(y1))))
        cand.sort(key=lambda t: -t[0])
        od = out / "objects" / str(n)
        od.mkdir(parents=True, exist_ok=True)
        for j, (_, kk, i, m, (x0, y0, x1, y1)) in enumerate(cand[:3]):
            pad = int(0.15 * max(x1 - x0, y1 - y0)) + 8
            a0, a1, b0, b1 = max(0, x0 - pad), min(W, x1 + pad + 1), max(0, y0 - pad), min(H, y1 + pad + 1)
            rgba = np.dstack([data["rgb"][kk][b0:b1, a0:a1], (m[b0:b1, a0:a1] * 255).astype(np.uint8)])
            if frames[i].get("flip"):
                rgba = rgba[::-1, ::-1]                    # 카메라가 뒤집혀 달렸다: 생성 모델에는 바로 세워 넣는다
            Image.fromarray(rgba).save(od / f"crop_{j}.png")
            Image.fromarray(data["rgb"][kk][b0:b1, a0:a1][::-1, ::-1] if frames[i].get("flip") else data["rgb"][kk][b0:b1, a0:a1]).save(od / f"view_{j}.jpg", quality=95)
            rec["crops"].append({"file": f"objects/{n}/crop_{j}.png", "view": int(i), "box_xyxy": [a0, b0, a1, b1], "flipped": bool(frames[i].get("flip")), "mask_px": int(m.sum())})
    (out / "objects.json").write_text(json.dumps({"box_mm": list(PH.BOX_MM), "res_mm": PH.RES_MM, "objects": objs}, ensure_ascii=False, indent=1))
    print("내보냄:", out, len(views), "시점,", len(objs), "물체")


if __name__ == "__main__":
    main()
