"""폰으로 돌며 찍은 사진들의 카메라 자세를 구한다(COLMAP, 맥에서). ADR 0040: 바깥에서 한 번 찍은 사전 스캔.

  uv run --with pycolmap python reality/exp/phone_sfm.py data/phone/<name>

<name>/images/*.jpg → <name>/colmap/(database.db, sparse/0) + <name>/sfm.json(카메라 안쪽 값, 사진마다 세계→카메라, 드문 점)
사진은 영상에서 차례로 뽑은 것이라 앞뒤 20장끼리만 짝짓는다(두 바퀴를 돈 영상이면 바퀴끼리는 지도 만들기가 잇는다).
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
import pycolmap


def main() -> None:
    root = Path(sys.argv[1])
    img, out = root / "images", root / "colmap"
    out.mkdir(exist_ok=True)
    db = out / "database.db"
    if db.exists():
        db.unlink()
    t0 = time.time()
    print("pycolmap", pycolmap.__version__, flush=True)
    ro = pycolmap.ImageReaderOptions()
    ro.camera_model = "SIMPLE_RADIAL"
    eo = pycolmap.FeatureExtractionOptions()
    eo.max_image_size = 1600
    eo.sift.max_num_features = 6000
    pycolmap.extract_features(db, img, camera_mode=pycolmap.CameraMode.SINGLE, reader_options=ro, extraction_options=eo)
    print(f"특징점 {time.time() - t0:.0f}s", flush=True)
    po = pycolmap.SequentialPairingOptions()
    po.overlap = 20
    po.quadratic_overlap = True
    pycolmap.match_sequential(db, pairing_options=po)
    print(f"짝 맞추기 {time.time() - t0:.0f}s", flush=True)
    (out / "sparse").mkdir(exist_ok=True)
    maps = pycolmap.incremental_mapping(db, img, out / "sparse")
    print(f"지도 만들기 {time.time() - t0:.0f}s, 모델 {len(maps)}개", flush=True)
    rec = max(maps.values(), key=lambda r: r.num_reg_images())
    cam = next(iter(rec.cameras.values()))
    views = []
    for im in rec.images.values():
        T = np.eye(4)
        T[:3, :4] = im.cam_from_world().matrix() if callable(getattr(im, "cam_from_world", None)) else im.cam_from_world.matrix()
        views.append({"name": im.name, "world_to_cam": T.tolist()})
    views.sort(key=lambda v: v["name"])
    P = np.array([p.xyz for p in rec.points3D.values()])
    C = np.array([p.color for p in rec.points3D.values()])
    err = float(np.mean([p.error for p in rec.points3D.values()]))
    (root / "sfm.json").write_text(json.dumps({"camera": {"model": str(cam.model), "width": cam.width, "height": cam.height, "params": list(map(float, cam.params))},
                                               "views": views, "reproj_px": round(err, 3), "seconds": round(time.time() - t0, 1)}))
    np.savez_compressed(root / "sfm_points.npz", P=P.astype(np.float32), C=C.astype(np.uint8))
    print(f"자세를 구한 사진 {len(views)}장 / 점 {len(P):,}개 / 되비침 오차 {err:.2f}px / {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
