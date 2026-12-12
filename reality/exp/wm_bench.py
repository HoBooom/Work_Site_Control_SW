"""월드 모델을 우리 장면에서 재는 틀(ADR 0025). Spark에서:

  PATH=$HOME/env_depth/bin:/usr/local/cuda/bin:$PATH python reality/exp/wm_bench.py reality/docs/img/v7 data/scans/<scan_id> [--export data/wm/<이름>] [--pred 이름=폴더 …]

월드 모델 = '지금 본 것 + 앞으로 할 동작 → 앞으로 볼 것'. 우리 팔에서 그 물음은 이렇다:
  손목 카메라가 처음 한 장을 봤다. 팔이 이 자세들로 움직이면(밑동을 돌리며 훑기) 카메라는 무엇을 보게 되나?
정답은 둘러보기에 있다. 고리 하나(먼 고리 · 높은 줄)를 통째로 빼 두면, 그 고리의 영상들은 '팔이 실제로 그렇게 움직였을 때 본 것'이다.

에피소드 하나 = 뺀 고리의 시점들(찍은 순서). 처음 한 장이 문맥, 나머지의 카메라 자세가 동작, 나머지의 실제 영상이 정답.
견줄 기준 셋(받을 모델 없이 된다):
  copy   처음 한 장을 그대로 둔다(아무것도 예측하지 않는 것. 이것을 못 이기면 월드 모델이 아니다)
  warp   처음 한 장을 그 깊이로 다음 자세에 다시 투영한다(장면이 멈춰 있고 움직임을 알면 예측은 다시 투영이다)
  map    둘러보기 지도(스플랫. 뺀 고리 없이 배운 것)를 다음 자세에서 그린다 = 명시적 월드 모델
바깥 모델(생성 모델)은 --export가 낸 자료를 읽어 --pred 폴더에 <에피소드>/NNN.jpg(바로 세운 960×600)를 쓰면 같은 자로 잰다.

재는 것(걸음마다): PSNR·SSIM(배운 시점 둘 이상이 본 자리 / 구역 안 전부), 그린 몫. 못 그린 픽셀은 처음 한 장의 평균 색으로 채운다.
나오는 것: bench.json, 01-horizon.png(걸음마다 화질), 02-strip-<에피소드>.jpg(실제와 기준 셋)"""
import json
import sys
from pathlib import Path

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from PIL import Image  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import splat as SP  # noqa: E402
from devfig import BLUE, GRID, INK, MUTED, ORANGE, korean_font  # noqa: E402
from devfig_chase import chase_cams, pan_of  # noqa: E402
from devfig_look import build, upright  # noqa: E402
from looks import SPLAT_OPTS  # noqa: E402

STEPS = 2000
RINGS = {"far": "먼 고리", "high": "높은 줄"}
FLIP = np.diag([-1.0, -1.0, 1.0, 1.0])       # 영상을 바로 세우면 카메라는 광축 둘레로 180° 돈다


def episodes(frames: list[dict], Zs: dict) -> dict:
    """고리마다: 그 고리의 시점 번호들(찍은 순서). 지도에 든 시점만"""
    out = {}
    for ring in RINGS:
        order = [i for i, f in enumerate(frames) if f["ring"] == ring and i in Zs]
        if len(order) >= 4:
            out[ring] = order
    return out


def warp(data: dict, k0: int, k: int) -> tuple[np.ndarray, np.ndarray]:
    """시점 k0의 영상을 그 깊이로 시점 k에 다시 투영한다. 돌려주는 값: 영상, 그린 픽셀"""
    W, H = data["size"]
    K = data["K"]
    z = data["depth"][k0].astype(float)
    vs, us = np.nonzero(z > 0)
    zz = z[vs, us]
    X = np.stack([(us - K[0, 2]) / K[0, 0] * zz, (vs - K[1, 2]) / K[1, 1] * zz, zz], -1)
    T = data["viewmat"][k] @ np.linalg.inv(data["viewmat"][k0])
    Y = X @ T[:3, :3].T + T[:3, 3]
    ok = Y[:, 2] > 0.01
    Y, col = Y[ok], data["rgb"][k0][vs[ok], us[ok]]
    u, v = Y[:, 0] / Y[:, 2] * K[0, 0] + K[0, 2], Y[:, 1] / Y[:, 2] * K[1, 1] + K[1, 2]
    order = np.argsort(-Y[:, 2])                       # 먼 것부터 칠해 가까운 것이 덮는다
    img, m = np.zeros((H, W, 3), np.uint8), np.zeros((H, W), bool)
    for du in (0, 1):
        for dv in (0, 1):                              # 2×2로 찍어 바늘구멍을 막는다
            x, y = np.floor(u[order]).astype(int) + du, np.floor(v[order]).astype(int) + dv
            inb = (x >= 0) & (x < W) & (y >= 0) & (y < H)
            img[y[inb], x[inb]] = col[order][inb]
            m[y[inb], x[inb]] = True
    return img, m


def interp_pose(T0: np.ndarray, T1: np.ndarray, t: float) -> np.ndarray:
    """두 카메라(world→cam) 사이의 자세. 자리는 곧게, 방향은 가장 짧은 돌기로"""
    C0, C1 = np.linalg.inv(T0), np.linalg.inv(T1)
    R = C0[:3, :3].T @ C1[:3, :3]
    ang = np.arccos(np.clip((np.trace(R) - 1) / 2, -1, 1))
    if ang < 1e-6:
        Rt = np.eye(3)
    else:
        ax = np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]]) / (2 * np.sin(ang))
        a = ang * t
        Kx = np.array([[0, -ax[2], ax[1]], [ax[2], 0, -ax[0]], [-ax[1], ax[0], 0]])
        Rt = np.eye(3) + np.sin(a) * Kx + (1 - np.cos(a)) * Kx @ Kx
    C = np.eye(4)
    C[:3, :3], C[:3, 3] = C0[:3, :3] @ Rt, (1 - t) * C0[:3, 3] + t * C1[:3, 3]
    return np.linalg.inv(C)


def lowres(img: np.ndarray, w: int = 307, h: int = 192) -> np.ndarray:
    """Cosmos 3의 256 단계(960×600 → 307×192 내용)로 줄였다가 원래 크기로 키운다(같은 해상도에서 견주기)"""
    H, W = img.shape[:2]
    return np.asarray(Image.fromarray(img).resize((w, h), Image.BICUBIC).resize((W, H), Image.BICUBIC))


def support_classes(data: dict, k: int, use: list[int], stride: int = 4) -> np.ndarray:
    """정답 시점 k의 픽셀마다 '배운 시점들이 그 면을 얼마나 봤나'(화면에 칠할 출처 표시와 같은 셈, ADR 0025).
    0 = 아무도 못 봄, 1 = 한두 시점이 봄, 2 = 세 시점 넘게 봄(사진 지도 photo.build의 '칸마다 본 시점 수'와 같은 문턱)"""
    W, H = data["size"]
    K = data["K"]
    vs, us = np.mgrid[0:H:stride, 0:W:stride]
    z = data["depth"][k][vs, us].astype(float)
    Tcw = np.linalg.inv(data["viewmat"][k])
    X = np.stack([(us - K[0, 2]) / K[0, 0] * z, (vs - K[1, 2]) / K[1, 1] * z, z], -1).reshape(-1, 3) @ Tcw[:3, :3].T + Tcw[:3, 3]
    n, _ = SP.support({"means": X}, data, use)
    c = np.where(n >= 3, 2, np.where(n >= 1, 1, 0)).reshape(z.shape)
    c[z <= 0] = 0
    return np.repeat(np.repeat(c, stride, 0), stride, 1)[:H, :W]


class Scorer:
    def __init__(self):
        self.win = SP._window("cuda")

    def __call__(self, img: np.ndarray, drawn: np.ndarray, real: np.ndarray, zone: np.ndarray, seen: np.ndarray, pad, cls: np.ndarray | None = None) -> dict:
        import torch  # noqa: PLC0415
        img = np.where(drawn[..., None], img, np.asarray(pad, np.uint8)[None, None])
        r = {"cover_pct": round(100 * float(drawn[zone].mean()), 1) if zone.any() else None}
        a, b = img.astype(np.float32), real.astype(np.float32)
        if zone.sum() > 1000:
            a = np.clip(a * np.median(b[zone].mean(-1) / np.maximum(a[zone].mean(-1), 1.0)), 0, 255)
        ta, tb = (torch.from_numpy(x / 255.0).cuda().permute(2, 0, 1)[None].contiguous() for x in (a, b))
        smap = SP._ssim(ta, tb, self.win).mean(1)[0].cpu().numpy()
        parts = [("zone", zone), ("seen", zone & seen)]
        if cls is not None:
            parts += [(f"sup{c}", zone & (cls == c)) for c in (0, 1, 2)]
        for name, m in parts:
            ok = m.sum() > 1000
            r[f"{name}_psnr"] = round(SP.psnr_gain(img, real, m), 2) if ok else None
            r[f"{name}_ssim"] = round(float(smap[m].mean()), 3) if ok else None
            if name.startswith("sup"):
                r[f"{name}_pct"] = round(100 * float(m.sum()) / max(1, int(zone.sum())), 1)
        return r


def proxy_video(g: dict, path: list[np.ndarray], data: dict, out: Path, near: float, flip: bool, support_of=None):
    """지도(스플랫)를 카메라 길 따라 그린 것: 색·깊이·불투명도(그리고 '둘러보기가 받치는 자리'). 생성 모델에 뼈대로 넣는다"""
    import cv2  # noqa: PLC0415
    out.mkdir(parents=True, exist_ok=True)
    W, H = data["size"]
    wr = {n: cv2.VideoWriter(str(out / f"{n}.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 12, (W, H)) for n in ("rgb", "alpha", "depth")}
    for n, vm in enumerate(path):
        img, d, al = SP.render(g, vm, data["K"], data["size"], bg=(0.0, 0.0, 0.0), near=near)
        sup = support_of(vm, d, al) if support_of is not None else None      # 뒤집기 전의 깊이로 센다
        img, d, al = upright(img, flip), upright(d, flip), upright(al, flip)
        Image.fromarray(np.ascontiguousarray(img)).save(out / f"rgb_{n:04d}.jpg", quality=95)
        Image.fromarray((np.clip(al, 0, 1) * 255).astype(np.uint8)).save(out / f"alpha_{n:04d}.png")
        np.save(out / f"depth_{n:04d}.npy", np.where(al > 0.5, d, 0).astype(np.float32))
        if sup is not None:
            Image.fromarray(np.ascontiguousarray(upright(sup, flip))).save(out / f"support_{n:04d}.png")
        dv = np.clip(1.0 - d / 1.2, 0, 1) * (al > 0.5)      # 가까울수록 밝게, 1.2m 너머·빈 곳은 검게
        wr["rgb"].write(np.ascontiguousarray(img[..., ::-1]))
        wr["alpha"].write(np.repeat((np.clip(al, 0, 1) * 255).astype(np.uint8)[..., None], 3, 2))
        wr["depth"].write(np.repeat((dv * 255).astype(np.uint8)[..., None], 3, 2))
    for w in wr.values():
        w.release()


GL = np.diag([1.0, -1.0, -1.0, 1.0])          # OpenCV 카메라 축 → OpenGL(ArtiFixer transforms.json)
ARTIFIXER = "--artifixer" in sys.argv
# --context=N: 뺀 고리 밖(배운 시점)에서 뺀 고리 카메라들에 가장 가까운 실제 영상 N장도 내보낸다(여러 장을 넣는 월드 모델용, NeoVerse)
CONTEXT = next((int(a.split("=", 1)[1]) for a in sys.argv if a.startswith("--context=")), 0)


def context_views(root: Path, data: dict, frames: list, order: list, use: list, kof: dict, n: int) -> None:
    """<root>/NNN.jpg(바로 세움) + context.json(시점 번호, world_to_cam). 뺀 고리 카메라 중심들의 평균에 가까운 순"""
    C = lambda k: np.linalg.inv(data["viewmat"][k])[:3, 3]  # noqa: E731
    mid = np.mean([C(kof[i]) for i in order], 0)
    pick = sorted(use, key=lambda k: float(np.linalg.norm(C(k) - mid)))[:n]
    root.mkdir(parents=True, exist_ok=True)
    rows = []
    for m, k in enumerate(pick):
        i = int(data["idx"][k])
        fl = bool(frames[i].get("flip"))
        Image.fromarray(np.ascontiguousarray(upright(data["rgb"][k], fl))).save(root / f"{m:03d}.jpg", quality=95)
        vm = (FLIP @ data["viewmat"][k]) if fl else data["viewmat"][k]
        rows.append({"n": m, "view": i, "world_to_cam": vm.tolist(), "dist_m": round(float(np.linalg.norm(C(k) - mid)), 4)})
    (root / "context.json").write_text(json.dumps({"views": rows, "note": "뺀 고리 밖의 실제 영상. 카메라는 OpenCV, 작업대 좌표(m)"}, ensure_ascii=False, indent=1))


def artifixer_scene(root: Path, scene_id: str, data: dict, g: dict, order: list, use: list, kof: dict, flip: bool, Kup: np.ndarray, near: float) -> None:
    """ArtiFixer(nv-tlabs) 'reconstructed_colmap' 장면 하나를 우리 둘러보기에서 바로 만든다(COLMAP·다시 짓기·Qwen 설명 없이).

    - 모든 시점 = transforms.json의 장(번호 = data 순서 k). 사진은 실제 영상(바로 세움), 카메라→세계는 OpenGL 축, m(metric_scale 1).
    - 배운 시점(selected_indices) = 뺀 고리 밖, 고칠 시점(target_indices) = 뺀 고리(찍은 순서).
    - renders/·opacity/ = 뺀 고리 없이 배운 스플랫을 그 시점에서 그린 것(우리 지도 그림이 ArtiFixer가 고칠 '망가진 그림').
    - 설명 임베딩(caption.h5)은 wm_artifixer.py --caption이 Wan의 UMT5로 따로 만든다.
    """
    W, H = data["size"]
    for d in ("images", "renders", "opacity"):
        (root / d).mkdir(parents=True, exist_ok=True)
    fr = []
    for k in range(len(data["idx"])):
        Image.fromarray(np.ascontiguousarray(upright(data["rgb"][k], flip))).save(root / "images" / f"{k:04d}.jpg", quality=95)
        img, _, al = SP.render(g, data["viewmat"][k], data["K"], data["size"], bg=(0.0, 0.0, 0.0), near=near)
        Image.fromarray(np.ascontiguousarray(upright(img, flip))).save(root / "renders" / f"{k:05d}.png")
        Image.fromarray(np.ascontiguousarray(upright((np.clip(al, 0, 1) * 255).astype(np.uint8), flip))).save(root / "opacity" / f"{k:05d}.png")
        vm = (FLIP @ data["viewmat"][k]) if flip else data["viewmat"][k]
        fr.append({"file_path": f"{k:04d}.jpg", "transform_matrix": (np.linalg.inv(vm) @ GL).tolist(), "view": int(data["idx"][k])})
    tr = {"camera_model": "PINHOLE", "w": W, "h": H, "fl_x": float(Kup[0, 0]), "fl_y": float(Kup[1, 1]), "cx": float(Kup[0, 2]), "cy": float(Kup[1, 2]), "frames": fr}
    (root / "transforms.json").write_text(json.dumps(tr, indent=1))
    (root / "selected_indices.json").write_text(json.dumps(sorted(int(k) for k in use)))
    targets = [kof[i] for i in order]
    (root / "target_indices.json").write_text(json.dumps(targets))
    (root / "steps.json").write_text(json.dumps({"order_views": [int(i) for i in order], "target_k": targets}))
    (root / "recon.txt").write_text("우리 스플랫(wm_bench.py)으로 그린 것. ArtiFixer 다시 짓기는 쓰지 않았다\n")
    entry = {"scene_id": scene_id, "transforms_path": "transforms.json", "image_root": "images", "render_dir": "renders",
             "opacity_dir": "opacity", "selected_indices_path": "selected_indices.json", "target_indices_path": "target_indices.json",
             "prompt_path": "caption.h5", "reconstruction_checkpoint": "recon.txt", "camera_scale": 0.01}
    (root / "split.json").write_text(json.dumps({"test": {scene_id: entry}}, indent=1))


def one_scan(scan: Path, out: Path | None, export: Path | None, preds: dict) -> dict:
    wb, place = build(scan)
    look = wb.look
    rig, frames, Zs, S = look["rig"], look["frames"], look["Zs"], look["S"]
    data = SP.prepare(rig, frames, Zs, S, fill_max_mm=look["fill_max_mm"])
    P = np.asarray(look["P"], float).copy()
    P[:, 2] += S(P[:, :2])
    C = np.asarray(look["C"])
    kof = {int(i): k for k, i in enumerate(data["idx"])}
    near = SPLAT_OPTS.get("near", 0.02)
    W, H = data["size"]
    Kup = data["K"].copy()
    score = Scorer()
    row = {"scan": scan.name, "views": len(Zs), "episodes": {}}
    strips = {}
    for ring, order in episodes(frames, Zs).items():
        hold = set(order)
        seen = SP.seen_masks(data, hold)
        use = [k for k, i in enumerate(data["idx"]) if int(i) not in hold]
        g, rep = SP.train(data, P, C, steps=STEPS, hold=hold, log=lambda *a: None, **SPLAT_OPTS)
        g = SP.clip_zone(g)
        k0 = kof[order[0]]
        pad = data["rgb"][k0].reshape(-1, 3).mean(0)
        flip = bool(frames[order[0]].get("flip"))
        ep = {"ring": ring, "views": order, "splat_count": rep["count"], "steps": []}
        pics = []
        for n, i in enumerate(order[1:], 1):
            k = kof[i]
            real, zone = data["rgb"][k], data["cls"][k] == SP.IN
            dpan = abs(pan_of(frames[i]) - pan_of(frames[order[0]]))
            got = {"copy": (data["rgb"][k0], np.ones((H, W), bool)), "warp": warp(data, k0, k)}
            img, _, al = SP.render(g, data["viewmat"][k], data["K"], data["size"], near=near)
            got["map"] = (img, al > 0.5)
            if preds:   # 생성 모델은 320×192로 그린다: 같은 해상도로 줄였다 키운 지도(map@320)와 실제 영상(real@320, 그 해상도의 천장)도 잰다
                got["map320"] = (lowres(img), al > 0.5)
                got["real320"] = (lowres(real), np.ones((H, W), bool))
            for name, folder in preds.items():
                f = Path(folder) / scan.name / ring / f"{n:03d}.jpg"
                if f.exists():
                    im = np.asarray(Image.open(f).convert("RGB").resize((W, H)))
                    got[name] = (np.ascontiguousarray(upright(im, flip)), np.ones((H, W), bool))
            st = {"n": n, "view": int(i), "pan_from_first_deg": round(dpan, 1), "seen_pct": round(100 * float((zone & seen[k]).sum()) / max(1, int(zone.sum())), 1)}
            cls = support_classes(data, k, use)
            for name, (im, dr) in got.items():
                st[name] = score(im, dr, real, zone, seen[k], pad, cls)
            ep["steps"].append(st)
            pics.append((n, dpan, upright(real, flip), {a: upright(np.where(b[1][..., None], b[0], pad.astype(np.uint8)), flip) for a, b in got.items()}))
        names = [a for a in ep["steps"][0] if isinstance(ep["steps"][0][a], dict)]
        mets = ("seen_psnr", "zone_psnr", "seen_ssim", "cover_pct", "sup0_psnr", "sup1_psnr", "sup2_psnr", "sup0_pct", "sup1_pct", "sup2_pct")
        ep["mean"] = {a: {m: (round(float(np.mean(v)), 2) if (v := [s[a][m] for s in ep["steps"] if s[a].get(m) is not None]) else None)
                          for m in mets} for a in names}
        row["episodes"][ring] = ep
        strips[ring] = pics
        print(scan.name, ring, json.dumps(ep["mean"], ensure_ascii=False), flush=True)
        if export is not None:
            ed = export / scan.name / ring
            (ed / "frames").mkdir(parents=True, exist_ok=True)
            steps = []
            for n, i in enumerate(order):
                k = kof[i]
                Image.fromarray(np.ascontiguousarray(upright(data["rgb"][k], flip))).save(ed / "frames" / f"{n:03d}.jpg", quality=95)
                Image.fromarray(np.ascontiguousarray(upright((seen[k] & (data["cls"][k] == SP.IN)).astype(np.uint8) * 255, flip))).save(ed / "frames" / f"{n:03d}_seen.png")
                np.save(ed / "frames" / f"{n:03d}_depth.npy", np.ascontiguousarray(upright(data["depth"][k], flip)).astype(np.float32))
                vm = (FLIP @ data["viewmat"][k]) if flip else data["viewmat"][k]
                j = frames[i]["joints_deg"]
                steps.append({"n": n, "view": int(i), "world_to_cam": vm.tolist(), "cam_to_world": np.linalg.inv(vm).tolist(),
                              "joints_deg": j if isinstance(j, dict) else list(map(float, j))})
            if flip:
                Kup = data["K"].copy()
                Kup[0, 2], Kup[1, 2] = W - 1 - Kup[0, 2], H - 1 - Kup[1, 2]
            sub = 8                                        # 둘러보기 자세 사이를 여덟으로 나눠 매끈한 길로(생성 모델은 이어진 영상을 기대한다)
            path, marks = [], []
            for a, b in zip(order[:-1], order[1:]):
                for s in range(sub):
                    path.append(interp_pose(data["viewmat"][kof[a]], data["viewmat"][kof[b]], s / sub))
                marks.append(len(path))
            path.append(data["viewmat"][kof[order[-1]]])
            proxy_video(g, path, data, ed / "proxy", near, flip)
            if CONTEXT:
                context_views(ed / "context", data, frames, order, use, kof, CONTEXT)
            if ARTIFIXER:
                artifixer_scene(ed / "artifixer", f"{scan.name}-{ring}", data, g, order, use, kof, flip, Kup, near)
            (ed / "ep.json").write_text(json.dumps({
                "scan": scan.name, "ring": ring, "size": [W, H], "K": Kup.tolist(), "upright": True, "units": "m, 작업대 좌표(밑동 = 원점, z = 위), 카메라는 OpenCV 방식",
                "steps": steps, "path_fps": 12, "path_world_to_cam": [((FLIP @ v) if flip else v).tolist() for v in path],
                "path_index_of_step": [0] + marks, "note": "frames/000.jpg가 문맥, 001…이 정답. proxy/는 뺀 고리 없이 배운 지도를 길 따라 그린 것(rgb·alpha·depth)"},
                ensure_ascii=False, indent=1))
    # ── 뒤 위로 올라가는 길: 정답 사진이 없다. 둘러본 자세에서 시작해 이어진 길로 뒤 위까지(갑자기 건너뛰면 생성 모델이 참조를 옮겨 그린다)
    if export is not None:
        gf, _ = SP.train(data, P, C, steps=STEPS, log=lambda *a: None, **SPLAT_OPTS)
        gf = SP.clip_zone(gf)
        allv = list(range(len(data["idx"])))
        ring = "high" if "high" in row["episodes"] else "far"
        order = row["episodes"][ring]["views"]
        start = data["viewmat"][kof[order[len(order) // 2]]]
        flip = bool(frames[order[0]].get("flip"))
        end = chase_cams(data)["뒤 위(따라 보기)"]
        end_same_roll = (FLIP @ end) if flip else end      # 바로 세운 영상에서 위가 위가 되게: 저장 방향(뒤집힌 채)으로 맞춘다
        n = 60
        path = [interp_pose(start, end_same_roll, 0.5 - 0.5 * np.cos(np.pi * t / (n - 1))) for t in range(n)]

        def support_of(vm, d, al):
            vs, us = np.mgrid[0:H:4, 0:W:4]
            z = d[vs, us].astype(float)
            Tcw = np.linalg.inv(vm)
            X = np.stack([(us - data["K"][0, 2]) / data["K"][0, 0] * z, (vs - data["K"][1, 2]) / data["K"][1, 1] * z, z], -1).reshape(-1, 3) @ Tcw[:3, :3].T + Tcw[:3, 3]
            cnt, spread = SP.support({"means": X}, data, allv)
            ok = ((cnt >= 3) & (spread >= 3.0)).reshape(z.shape) & (al[vs, us] > 0.5)
            return (np.repeat(np.repeat(ok, 4, 0), 4, 1)[:H, :W] * 255).astype(np.uint8)

        cd = export / scan.name / "chase"
        proxy_video(gf, path, data, cd / "proxy", near, flip, support_of)
        k0 = kof[order[len(order) // 2]]
        Image.fromarray(np.ascontiguousarray(upright(data["rgb"][k0], flip))).save(cd / "first.jpg", quality=95)
        (cd / "ep.json").write_text(json.dumps({
            "scan": scan.name, "size": [W, H], "K": Kup.tolist(), "upright": True, "path_fps": 12,
            "path_world_to_cam": [((FLIP @ v) if flip else v).tolist() for v in path], "start_view": int(order[len(order) // 2]),
            "note": "first.jpg(실제 영상)에서 시작해 뒤 위까지 이어진 길. proxy/는 모든 시점으로 배운 지도를 그린 것. support_NNNN.png = 둘러보기 시점 셋 넘게·3° 넘게 벌어져 본 자리(관측), 나머지는 생성이 채울 곳"},
            ensure_ascii=False, indent=1))
        np.savez_compressed(cd / "gauss.npz", **gf)
    if out is not None:
        for ring, pics in strips.items():
            fig_strip(pics, out / f"02-strip-{ring}.jpg")
    return row


def fig_strip(pics, path):
    pick = [pics[j] for j in sorted({0, len(pics) // 3, 2 * len(pics) // 3, len(pics) - 1})]
    names = list(pick[0][3])
    fig, ax = plt.subplots(len(names) + 1, len(pick), figsize=(3.2 * len(pick), 2.05 * (len(names) + 1)))
    for c, (n, dpan, real, got) in enumerate(pick):
        for r, (lab, im) in enumerate([("실제", real)] + [(a, got[a]) for a in names]):
            ax[r, c].imshow(im)
            ax[r, c].set_xticks([])
            ax[r, c].set_yticks([])
            if c == 0:
                ax[r, c].set_ylabel(lab, fontsize=10, color=INK)
            if r == 0:
                ax[r, c].set_title(f"{n}걸음 · 밑동 {dpan:.0f}° 돌린 뒤", fontsize=10, color=INK)
    fig.tight_layout()
    fig.savefig(path, dpi=110, pil_kwargs={"quality": 88})
    plt.close(fig)


def fig_horizon(rows, path):
    eps = [(r["scan"][-10:], ring, ep) for r in rows for ring, ep in r["episodes"].items()]
    fig, ax = plt.subplots(1, len(eps), figsize=(5.2 * len(eps), 3.6), squeeze=False)
    cols = {"copy": MUTED, "warp": ORANGE, "map": BLUE}
    extra = ["#2e7d32", "#8e24aa", "#c62828", "#00838f"]
    for a, (sc, ring, ep) in zip(ax[0], eps):
        names = [n for n in ep["steps"][0] if isinstance(ep["steps"][0][n], dict)]
        for j, n in enumerate(names):
            ys = [s[n]["seen_psnr"] for s in ep["steps"]]
            a.plot([s["pan_from_first_deg"] for s in ep["steps"]], ys, "-o", ms=3.5, lw=1.8, color=cols.get(n, extra[(j - 3) % len(extra)]), label=n)
        a.set_title(f"{RINGS[ring]} · {sc}", fontsize=11, color=INK)
        a.set_xlabel("처음 한 장에서 밑동을 돌린 각(°)", color=INK)
        a.set_ylabel("PSNR(dB, 배운 시점이 본 자리)", color=INK)
        a.grid(color=GRID, lw=0.6)
        a.legend(frameon=False, fontsize=9)
        for sp in ("top", "right"):
            a.spines[sp].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    opts = sys.argv[1:]
    export = Path(opts[opts.index("--export") + 1]) if "--export" in opts else None
    preds = dict(o.split("=", 1) for j, o in enumerate(opts) if j > 0 and opts[j - 1] == "--pred")
    if export is not None:
        args = [a for a in args if a != str(export)]
    args = [a for a in args if "=" not in a]
    out = Path(args[0])
    out.mkdir(parents=True, exist_ok=True)
    korean_font()
    rows = [one_scan(Path(s), out if n == 0 else None, export, preds) for n, s in enumerate(args[1:])]
    (out / "bench.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    fig_horizon(rows, out / "01-horizon.png")
    print("끝:", out / "bench.json")


if __name__ == "__main__":
    main()
