"""보이는 모습(ADR 0023): 사진 지도(A안)를 가상 팔 Mock으로 끝까지, 스플랫(B안)은 싣는 형식만(학습은 Spark의 GPU에서만 돈다)."""
import base64
import io
import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "reality"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import photo as PH  # noqa: E402
import splat as SP  # noqa: E402


class _Place:
    R, t = np.array([[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]]), np.array([1500.0, 2000.0, 300.0])

    def to_site(self, P):
        return np.atleast_2d(P) @ self.R.T + self.t


def test_surface_heights_puts_objects_on_a_flat_desk_and_skips_paper():
    pytest.importorskip("scipy")
    h = np.zeros((6, 10))
    h[1:5, 2:8] = 40.0
    objs = [{"grid": {"x0": 100.0, "y0": -20.0, "cell": 4.0, "h": h}, "height": 40.0, "kind": "object"},
            {"grid": {"x0": 300.0, "y0": 0.0, "cell": 4.0, "h": np.full((5, 5), 2.0)}, "height": 2.0, "kind": "object"}]
    Hm = PH.surface_heights(objs, box=(0.0, 400.0, -100.0, 100.0), res=1.0)
    assert Hm.shape == (200, 400)
    assert abs(Hm[100 - 20 + 12, 100 + 20] - 40.0) < 1.0      # 물체 가운데(x 120, y -8)
    assert Hm[100, 50] == 0.0 and Hm[100 + 10, 310] == 0.0     # 맨 책상, 그리고 종이(납작한 것은 책상으로 친다)


def test_support_grid_ranks_seen_few_filled_generated_none():
    n = np.array([[0, 0, 0, 1, 3]], np.uint8)
    photo = {"views": n, "filled": np.array([[False, True, False, False, False]]), "generated": np.array([[False, False, True, False, False]])}
    assert PH.support_grid(photo).tolist() == [[0, 128, 64, 192, 255]]
    del photo["generated"]
    assert PH.support_grid(photo).tolist() == [[0, 128, 0, 192, 255]]


def test_fill_holes_stays_inside_its_own_kind_and_distance():
    pytest.importorskip("scipy")
    rgb = np.zeros((40, 80, 3), np.uint8)
    seen = np.zeros((40, 80), bool)
    Hm = np.zeros((40, 80), np.float32)
    Hm[10:30, 40:60] = 30.0                                    # 물체
    seen[:, :30] = True                                        # 책상의 왼쪽만 봤다
    rgb[:, :30] = (200, 180, 150)
    seen[10:30, 40:45] = True                                  # 물체의 한쪽 끝만 봤다
    rgb[10:30, 40:45] = (180, 140, 40)
    out, filled = PH.fill_holes(rgb, seen, Hm, res=1.0, desk_mm=5.0, obj_mm=40.0)
    assert filled[20, 32] and not filled[20, 38]               # 책상: 5mm 안만 메운다
    assert tuple(out[20, 32]) == (200, 180, 150)
    assert filled[20, 58] and tuple(out[20, 58]) == (180, 140, 40)   # 물체: 같은 물체의 색으로(책상 색이 넘어오지 않는다)
    assert not filled[20, 70]


def test_photo_map_on_sim_scan_shows_the_scene_and_fits_the_contract():
    jsonschema = pytest.importorskip("jsonschema")
    pytest.importorskip("scipy")
    import looks as LK  # noqa: PLC0415
    import recon_map as RM  # noqa: PLC0415
    from test_recon_map import _sim  # noqa: PLC0415

    (views, place), _ = _sim()
    wb = RM.ReconWorld(place, RM.SimMatcher(), mono=RM.SimDepth(), log=lambda *a: None)
    wb.keep_look = True
    for v in views:
        wb.add(v)
    assert wb.look is not None and len(wb.look["Zs"]) > 40
    body, ph = LK.make_photo(wb.look, place)
    jsonschema.validate(dict(v=1, ts=1, map_id="scan", **body), json.loads((ROOT / "contracts" / "schemas" / "world-photo.schema.json").read_text()))
    st = ph["stats"]
    assert st["views"] > 40 and st["seen_pct"] > 25 and st["filled_pct"] < 10
    from PIL import Image  # noqa: PLC0415
    jpg = np.asarray(Image.open(io.BytesIO(base64.b64decode(body["jpeg"]))))
    mask = np.asarray(Image.open(io.BytesIO(base64.b64decode(body["mask_png"]))))
    assert jpg.shape[:2] == mask.shape == (body["height"], body["width"]) and mask.max() == 255 and mask.min() == 0
    # 출처 칸(ADR 0025): 같은 크기, 정해진 다섯 값만, 사진이 없는 칸은 '못 봄', 세 시점 넘게 본 몫이 숫자와 맞는다
    sup = np.asarray(Image.open(io.BytesIO(base64.b64decode(body["support_png"]))))
    assert sup.shape == mask.shape and set(np.unique(sup)) <= {0, 64, 128, 192, 255}
    assert (sup[mask == 0] == 0).all() and (sup == 255).any() and body["generated_pct"] == 0
    assert abs(100 * float((sup == 255).mean()) - body["seen3_pct"]) < 0.11
    # 남겨 둔 시점을 사진 지도로 다시 그리면 실제 영상과 비슷해야 한다(가상 팔이라 밝기가 같다)
    hold = set(range(3, len(wb.frames), LK.HOLD_EVERY))
    look = wb.look
    ph2 = PH.build(look["rig"], look["frames"], look["Zs"], look["S"], ph["Hm"], skip=hold, fill=False)
    ps = []
    for i in sorted(hold):
        Z, valid, snap, AT = look["Zs"][i]
        img, ok = PH.render_view(ph2, look["rig"], Z, valid, snap, AT, look["S"], ph["Hm"])
        p = PH.psnr(img, look["frames"][i]["rgb"], ok)
        if p is not None and ok.mean() > 0.1:
            ps.append(p)
    assert len(ps) >= 3 and float(np.mean(ps)) > 24.0, ps
    # 둘러보기를 새로 시작하면 재료를 버린다
    wb.reset("next", 0)
    assert wb.look is None


def test_splat_pack_layout_and_site_frame():
    g = {"means": np.array([[0.1, 0.0, 0.0], [0.2, 0.05, 0.01]]), "scales": np.array([[0.004, 0.004, 0.001], [0.002, 0.002, 0.002]]),
         "quats": np.array([[1.0, 0.0, 0.0, 0.0], [0.7071, 0.0, 0.0, 0.7071]]), "opacities": np.array([0.9, 0.5]),
         "colors": np.array([[1.0, 0.5, 0.0], [0.2, 0.2, 0.2]])}
    body = SP.encode(g, _Place(), {"steps": 10, "views": 2, "seconds": 0.1})
    raw = base64.b64decode(body["data"])
    assert body["count"] == 2 and len(raw) == 64 and body["format"] == "splat32"
    rec = np.frombuffer(raw, dtype=[("p", "<f4", 3), ("s", "<f4", 3), ("c", "u1", 4), ("q", "u1", 4)])
    assert np.allclose(rec["p"][0], [1500.0, 2100.0, 300.0], atol=0.01)       # 크고 불투명한 것이 먼저, 사이트 mm(작업대 x → 사이트 y)
    assert np.allclose(rec["s"][0], [4.0, 4.0, 1.0], atol=1e-3) and tuple(rec["c"][0]) == (255, 127, 0, 229)
    q = (rec["q"][0].astype(float) - 128.0) / 128.0                           # 밑동이 z 둘레로 90° 돌아 놓였다 → (cos45, 0, 0, sin45)
    assert np.allclose(np.abs(q), [0.7071, 0.0, 0.0, 0.7071], atol=0.02)
    # 방향을 옮긴 것이 맞나: 사원수로 세운 공분산이 R·Σ·Rᵀ와 같아야 한다
    def cov(qw, s):
        w, x, y, z = qw / np.linalg.norm(qw)
        Rm = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                       [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                       [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])
        return Rm @ np.diag(s ** 2) @ Rm.T
    s2 = SP.to_site(g, _Place())
    for k in range(2):
        assert np.allclose(cov(s2["quats"][k], g["scales"][k]), _Place.R @ cov(g["quats"][k], g["scales"][k]) @ _Place.R.T, atol=1e-9)
    jsonschema = pytest.importorskip("jsonschema")
    jsonschema.validate(dict(v=1, ts=1, map_id="scan", **body), json.loads((ROOT / "contracts" / "schemas" / "world-splat.schema.json").read_text()))
