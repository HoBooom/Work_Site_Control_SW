"""녹화 영상을 한 장씩 넣으며 가우시안을 '맞추는 과정 없이' 바로 쌓는다(ADR 0025의 뒤 실험, 발표용). Spark에서 돈다.

  1) 깊이   ~/env_dp2/bin/python   reality/exp/live_splat.py depth  data/scan-videos/<rec> data/wm/live_splat
  2) 쌓기   ~/env_depth/bin/python reality/exp/live_splat.py render data/scan-videos/<rec> data/wm/live_splat --map data/rebuild/<scan>.npz
  (맥) 영상 python reality/exp/live_splat.py video data/wm/live_splat --rec data/scan-videos/<rec>

한 장마다 하는 일(학습 없음):
  영상 → 한 장 깊이(Depth Pro 2 B, 실시간 서비스와 같은 모델) → 배율 맞추기(관절 자세로 아는 카메라 높이: 작업대가 보이는 픽셀의 '작업대까지 깊이 ÷ 모델 깊이')
  → 픽셀(3칸마다)을 3D로 올려 그 면에 누운 납작한 원판 하나씩(자리 · 방향 · 크기 · 그 픽셀의 색, 불투명도 고정)
  → 2mm 칸마다 가장 가까이서 본 원판 하나만 남기며 쌓는다
카메라 자세는 녹화의 관절 읽기를 영상 시각에 맞춘 값(앞뒤 읽기 사이 + 시각 차이) + 지도가 쓴 장착 값이다. 지도의 점·깊이는 쓰지 않는다
(--map은 장착 값 · 작업대 변환 · 시각 차이만 읽는다).
그리기는 두 구도: follow(손목 카메라 뒤 위에서 따라간다) · orbit(장면 둘레를 천천히 돈다). 영상 한 장 = 화면 한 장이라 재생은 실제 속도다.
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

STRIDE = 3
VOXEL_M = 0.002
ZONE_R, Z_LO, Z_HI = 0.62, -0.03, 0.45   # 쌓는 구역(밑동에서 반지름 m, 높이 m)
MAX_Z = 0.85                             # 카메라에서 이보다 먼 픽셀은 버린다(방 배경)
W, H = 960, 600
FLIP = np.diag([-1.0, -1.0, 1.0, 1.0])
LOOK_AT = np.array([0.26, 0.03, 0.10])
RADIUS, HEIGHT = 0.66, 0.46
BG = (0.90, 0.905, 0.915)


def load_rec(rec: Path):
    import video_scan as VS  # noqa: PLC0415

    F, tj, qj, meta = VS.load(rec)
    return F, tj, qj, VS


def cmd_depth(a) -> None:
    """장마다 한 장 깊이(미터, 광축 방향)를 3칸마다 떠 둔다. 실시간 서비스와 같은 모델·같은 화각"""
    from PIL import Image  # noqa: PLC0415

    import depth as D  # noqa: PLC0415

    rec, out = Path(a.rec), Path(a.out)
    (out / "depth").mkdir(parents=True, exist_ok=True)
    F, _, _, _ = load_rec(rec)
    model = D.make(a.model, a.fov)
    times = []
    for f in F:
        rgb = np.array(Image.open(rec / "frames" / ("%06d.jpg" % f["i"])).convert("RGB"))
        t0 = time.time()
        d, _ = model(rgb)
        times.append(time.time() - t0)
        np.save(out / "depth" / ("%06d.npy" % f["i"]), d[::STRIDE, ::STRIDE].astype(np.float16))
    ms = np.array(times[5:]) * 1000
    (out / "depth_timing.json").write_text(json.dumps({"model": a.model, "frames": len(F), "ms_median": round(float(np.median(ms)), 1),
                                                       "ms_p90": round(float(np.percentile(ms, 90)), 1)}))
    print(f"깊이 {len(F)}장: 중앙값 {np.median(ms):.0f}ms")


class Stack:
    """쌓인 원판들: 2mm 칸마다 가장 가까이서 본 것 하나"""

    def __init__(self):
        self.key = np.zeros((0,), np.int64)
        self.P, self.N, self.C, self.R = np.zeros((0, 3)), np.zeros((0, 3)), np.zeros((0, 3), np.uint8), np.zeros((0,))

    def add(self, P, N, C, R) -> None:
        k = np.floor(P / VOXEL_M).astype(np.int64)
        key = (k[:, 0] + 4096) * (1 << 26) + (k[:, 1] + 4096) * (1 << 13) + (k[:, 2] + 4096)
        key = np.concatenate([self.key, key])
        P, N, C, R = np.concatenate([self.P, P]), np.concatenate([self.N, N]), np.concatenate([self.C, C]), np.concatenate([self.R, R])
        order = np.lexsort((R, key))
        first = np.ones(len(order), bool)
        first[1:] = key[order][1:] != key[order][:-1]
        sel = order[first]
        self.key, self.P, self.N, self.C, self.R = key[sel], P[sel], N[sel], C[sel], R[sel]

    def gaussians(self) -> dict:
        r = np.maximum(self.R, VOXEL_M / 2) * 0.85
        z = self.N / np.maximum(np.linalg.norm(self.N, axis=1, keepdims=True), 1e-9)
        a = np.where(np.abs(z[:, :1]) < 0.9, np.array([[1.0, 0.0, 0.0]]), np.array([[0.0, 1.0, 0.0]]))
        x = np.cross(a, z)
        x /= np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-9)
        y = np.cross(z, x)
        Rm = np.stack([x, y, z], -1)                         # 로컬 z(얇은 축) = 면의 법선
        from scipy.spatial.transform import Rotation  # noqa: PLC0415
        q = Rotation.from_matrix(Rm).as_quat()               # xyzw
        return {"means": self.P.astype(np.float32), "quats": q[:, [3, 0, 1, 2]].astype(np.float32),
                "scales": np.stack([r, r, 0.25 * r], 1).astype(np.float32), "opacities": np.full(len(self.P), 0.97, np.float32),
                "colors": (self.C / 255.0).astype(np.float32)}


def look_at(eye, at) -> np.ndarray:
    eye, at = np.asarray(eye, float), np.asarray(at, float)
    f = (at - eye) / np.linalg.norm(at - eye)
    r = np.cross(f, [0.0, 0.0, 1.0])
    r /= np.linalg.norm(r)
    d = np.cross(f, r)
    T = np.eye(4)
    T[:3, 0], T[:3, 1], T[:3, 2], T[:3, 3] = r, d, f, eye
    return T


def cmd_render(a) -> None:
    """장마다 원판을 쌓고, 그때의 모습을 두 구도로 그려 둔다. 장마다 걸린 시간도"""
    from PIL import Image  # noqa: PLC0415

    import recon as RC  # noqa: PLC0415
    import splat as SP  # noqa: PLC0415

    rec, out = Path(a.rec), Path(a.out)
    F, tj, qj, VS = load_rec(rec)
    z = np.load(a.map)
    rig = RC.Rig.from_json(json.loads(str(z["rig"])))
    A = z["A"]
    dt = float((json.loads(str(z["report"])).get("time_offset") or {}).get("dt_ms") or 0.0)
    tool = RC.load_tool_view()
    tm = tool["mask"][::STRIDE, ::STRIDE] if tool is not None else np.zeros((H // STRIDE, W // STRIDE), bool)
    from scipy import ndimage  # noqa: PLC0415
    tm = ndimage.binary_dilation(tm, iterations=7)   # 막대 둘레 21px 더: 깊이 모델이 막대 가장자리에서 번진다(첫 판: 막대가 얼룩으로 남았다)
    vs, us = np.mgrid[0:H:STRIDE, 0:W:STRIDE]
    rays = rig.rays(np.stack([us.ravel(), vs.ravel()], 1).astype(float)).reshape(*us.shape, 3)   # 휜 영상 픽셀의 빛줄기(z = 1)
    f_px = rig.f()
    Kv = np.array([[f_px, 0, W / 2.0], [0, f_px, H / 2.0], [0, 0, 1.0]])
    for name in ("follow", "orbit"):
        (out / name).mkdir(parents=True, exist_ok=True)
    stack, scale_prev, log = Stack(), None, []
    eye_s = at_s = None
    n = len(F)
    for i, f in enumerate(F):
        t0 = time.time()
        q = VS.joints_at(f["t_ms"] + dt, tj, qj)
        T = A @ rig.pose(dict(zip(VS.JOINTS, q)))                 # 카메라 → 작업대(mm)
        T[:3, 3] /= 1000.0
        d = np.load(out / "depth" / ("%06d.npy" % f["i"])).astype(np.float32)
        rgb = np.array(Image.open(rec / "frames" / ("%06d.jpg" % f["i"])).convert("RGB"))[::STRIDE, ::STRIDE]
        # 배율: 관절 자세로 아는 카메라에서 작업대(z = 0)까지의 깊이와 모델 깊이의 비(최빈값 둘레의 중앙값)
        dw = rays @ T[:3, :3].T
        with np.errstate(divide="ignore", invalid="ignore"):
            plane = np.where(dw[..., 2] < -1e-3, -T[2, 3] / dw[..., 2], np.nan)   # 빛줄기 z = 1 기준이라 곧 광축 깊이
            ratio = plane / d
        ok = np.isfinite(ratio) & (d > 0.03) & (plane < 0.9) & ~tm
        # 배율 하나로는 책상이 장마다 다른 높이에 쌓였다(첫 판). 깊이 = a × 모델 깊이 + b 로 맞춘다: 최빈값 둘레에서 시작해 두 번 다시
        fit, how = scale_prev, "앞 장"
        if ok.sum() > 800:
            lr = np.log(ratio[ok])
            h, e = np.histogram(lr, bins=60, range=(np.percentile(lr, 2), np.percentile(lr, 98)))
            mode = 0.5 * (e[np.argmax(h)] + e[np.argmax(h) + 1])
            dm, pl = d[ok], plane[ok]
            inl = np.abs(lr - mode) < 0.10
            ab = None
            for _ in range(3):
                if inl.sum() < 400:
                    ab = None
                    break
                A2 = np.stack([dm[inl], np.ones(int(inl.sum()))], 1)
                ab = np.linalg.lstsq(A2, pl[inl], rcond=None)[0]
                inl = np.abs(ab[0] * dm + ab[1] - pl) < 0.02 * pl + 0.002
            if ab is not None and ab[0] > 0.05 and inl.sum() >= 400:
                fit, how = (float(ab[0]), float(ab[1])), "작업대"
        if fit is None:
            log.append({"i": i, "skip": True})
            continue
        scale_prev, scale = fit, fit[0]
        zc = d * fit[0] + fit[1]
        X = rays * zc[..., None]                                   # 카메라 좌표 m
        Pw = X @ T[:3, :3].T + T[:3, 3]
        keep = (zc > 0.05) & (zc < MAX_Z) & ~tm & (np.hypot(Pw[..., 0], Pw[..., 1]) < ZONE_R) & (Pw[..., 2] > Z_LO) & (Pw[..., 2] < Z_HI)
        onz = np.abs(Pw[..., 2]) < 0.006                            # 작업대에서 6mm 안은 작업대다: 면에 붙인다(겹겹이 쌓이지 않게)
        Pw[onz, 2] = 0.0
        dx, dy = np.zeros_like(X), np.zeros_like(X)
        dx[:, 1:-1], dy[1:-1] = X[:, 2:] - X[:, :-2], X[2:] - X[:-2]
        flat = (np.abs(dx[..., 2]) < 0.1 * zc) & (np.abs(dy[..., 2]) < 0.1 * zc)
        nrm = np.cross(dx, dy)
        nrm /= np.maximum(np.linalg.norm(nrm, axis=-1, keepdims=True), 1e-12)
        nrm[nrm[..., 2] > 0] *= -1
        nrm[~flat] = (0.0, 0.0, -1.0)
        nrm[np.linalg.norm(nrm, axis=-1) < 0.5] = (0.0, 0.0, -1.0)   # 가장자리(이웃이 없다): 카메라를 보는 쪽
        nw = nrm @ T[:3, :3].T
        nw[onz] = (0.0, 0.0, 1.0)
        keep &= flat | (zc < 0.5)                                  # 깊이가 끊긴 가장자리의 먼 점은 버린다(허공의 조각)
        stack.add(Pw[keep], nw[keep], rgb[keep], (zc / f_px * STRIDE)[keep])
        t_build = time.time() - t0
        g = stack.gaussians()
        # 구도 1: 손목 카메라 뒤 위에서 따라간다(바로 세운 카메라 기준)
        fwd, c = T[:3, 2], T[:3, 3]
        fh = np.array([fwd[0], fwd[1], 0.0])
        fh = fh / max(np.linalg.norm(fh), 1e-6)
        eye = c - 0.26 * fh + np.array([0.0, 0.0, 0.16])
        hit = c + fwd * min(0.45, max(0.12, -c[2] / fwd[2] if fwd[2] < -0.05 else 0.3))
        eye_s = eye if eye_s is None else 0.85 * eye_s + 0.15 * eye
        at_s = hit if at_s is None else 0.85 * at_s + 0.15 * hit
        Vf = look_at(eye_s, at_s)
        # 구도 2: 장면 둘레를 녹화 길이 동안 한 바퀴
        phi = math.pi + 2 * math.pi * i / max(1, n - 1)
        Vo = look_at(LOOK_AT + np.array([RADIUS * math.cos(phi), RADIUS * math.sin(phi), HEIGHT - LOOK_AT[2]]), LOOK_AT)
        t1 = time.time()
        for name, V in (("follow", Vf), ("orbit", Vo)):
            if not len(stack.P):
                img = np.full((H, W, 3), [int(255 * v) for v in BG], np.uint8)
            else:
                img, _, _ = SP.render(g, np.linalg.inv(V), Kv, (W, H), bg=BG)
            Image.fromarray(img).save(out / name / f"{i:04d}.jpg", quality=90)
        log.append({"i": i, "t_ms": f["t_ms"], "count": int(len(stack.P)), "build_ms": round(t_build * 1000, 1), "render_ms": round((time.time() - t1) * 500, 1),
                    "scale": round(scale, 4), "scale_from": how, "cam_c2w": T.tolist(), "follow_c2w": Vf.tolist(), "orbit_c2w": Vo.tolist()})
        if i % 50 == 0:
            print(f"{i}/{n} 원판 {len(stack.P):,} 쌓기 {t_build * 1000:.0f}ms 배율 {scale:.3f}({how})", flush=True)
    b = np.array([r["build_ms"] for r in log if "build_ms" in r])
    r_ = np.array([r["render_ms"] for r in log if "render_ms" in r])
    (out / "frames.json").write_text(json.dumps({"K": Kv.tolist(), "size": [W, H], "stride": STRIDE, "voxel_mm": VOXEL_M * 1000, "frames": log,
                                                 "build_ms_median": round(float(np.median(b)), 1), "render_ms_median": round(float(np.median(r_)), 1),
                                                 "count_final": int(len(stack.P))}))
    g = stack.gaussians()
    np.savez_compressed(out / "gauss_final.npz", **g)
    print(f"끝: 원판 {len(stack.P):,}개, 쌓기 {np.median(b):.0f}ms/장, 그리기 {np.median(r_):.0f}ms/장")


def cmd_video(a) -> None:
    """맥에서: 그려 둔 화면에 지금 영상(작은 창) · 카메라 테두리 · 숫자를 얹어 영상 둘로"""
    import subprocess  # noqa: PLC0415

    from PIL import Image, ImageDraw, ImageFont  # noqa: PLC0415

    out, rec = Path(a.out), Path(a.rec)
    fj = json.loads((out / "frames.json").read_text())
    dj = json.loads((out / "depth_timing.json").read_text())
    Kv = np.array(fj["K"], float)
    F = [json.loads(x) for x in (rec / "frames.jsonl").read_text().splitlines()]
    font = "/System/Library/Fonts/Supplemental/AppleGothic.ttf"
    big, small = ImageFont.truetype(font, 26), ImageFont.truetype(font, 19)
    rows = [r for r in fj["frames"] if "count" in r]
    t_first = rows[0]["t_ms"]
    per = dj["ms_median"] + fj["build_ms_median"]
    for name, title in (("follow", "카메라 따라 보기"), ("orbit", "서라운드")):
        tmp = out / f"{name}_video"
        tmp.mkdir(exist_ok=True)
        for k, r in enumerate(rows):
            im = Image.open(out / name / f"{r['i']:04d}.jpg").convert("RGB")
            dr = ImageDraw.Draw(im)
            # 지금 카메라가 보는 범위(18cm 앞까지의 사각뿔)
            V = np.linalg.inv(np.array(r[f"{name}_c2w"]))
            C = np.array(r["cam_c2w"]) @ FLIP
            cor = [np.array([sx * 0.5 * W / Kv[0, 0], sy * 0.5 * H / Kv[1, 1], 1.0]) * 0.18 for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
            pts = [C[:3, :3] @ p + C[:3, 3] for p in cor] + [C[:3, 3]]

            def proj(p):
                q = V[:3, :3] @ p + V[:3, 3]
                return None if q[2] < 0.03 else (Kv[0, 0] * q[0] / q[2] + Kv[0, 2], Kv[1, 1] * q[1] / q[2] + Kv[1, 2])
            pp = [proj(p) for p in pts]
            if all(p is not None for p in pp):
                for i0, i1 in ((0, 1), (1, 2), (2, 3), (3, 0), (4, 0), (4, 1), (4, 2), (4, 3)):
                    dr.line([pp[i0], pp[i1]], fill=(62, 106, 225), width=2)
            # 지금 영상(바로 세워서)
            raw = Image.open(rec / "frames" / ("%06d.jpg" % F[r["i"]]["i"])).convert("RGB").rotate(180).resize((288, 180))
            im.paste(raw, (W - 288 - 14, 14))
            dr.rectangle([W - 288 - 14, 14, W - 14, 14 + 180], outline=(255, 255, 255), width=2)
            dr.text((W - 288 - 8, 14 + 184), "팔 카메라의 지금 영상", font=small, fill=(60, 66, 78))
            dr.rounded_rectangle([14, 14, 14 + 470, 14 + 96], radius=12, fill=(255, 244, 214))
            dr.text((28, 20), f"학습 없이 바로 쌓는 가우시안 · {title}", font=big, fill=(20, 30, 60))
            dr.text((30, 56), f"{(r['t_ms'] - t_first) / 1000:5.1f}초 · 영상 {k + 1}/{len(rows)} · 원판 {r['count']:,}개", font=small, fill=(70, 76, 88))
            dr.text((30, 80), f"한 장에 깊이 {dj['ms_median']:.0f}ms + 쌓기 {fj['build_ms_median']:.0f}ms = {per:.0f}ms", font=small, fill=(70, 76, 88))
            im.save(tmp / f"{k:04d}.jpg", quality=92)
        lst = tmp / "list.txt"
        fps = len(rows) / max(1e-6, (rows[-1]["t_ms"] - t_first) / 1000.0)          # 실제 속도
        lst.write_text("".join(f"file '{(tmp / f'{k:04d}.jpg').resolve()}'\nduration {1 / fps:.5f}\n" for k in range(len(rows))))
        enc = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
        codec = ["-c:v", "libx264", "-crf", "19"] if "libx264" in enc else ["-c:v", "h264_videotoolbox", "-b:v", "6M"]
        dst = out / f"live-splat-{name}.mp4"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-vf", f"fps={fps:.3f},format=yuv420p",
                        *codec, "-movflags", "+faststart", str(dst)], check=True)
        print(f"{dst}: {len(rows) / fps:.1f}초 · {fps:.1f}장/초(실제 속도)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("depth")
    d.add_argument("rec")
    d.add_argument("out")
    d.add_argument("--model", default="depthpro2-b")
    d.add_argument("--fov", type=float, default=50.8)
    r = sub.add_parser("render")
    r.add_argument("rec")
    r.add_argument("out")
    r.add_argument("--map", required=True, help="Ours 지도(world.py --dump): 장착 값 · 작업대 변환 · 시각 차이만 읽는다")
    v = sub.add_parser("video")
    v.add_argument("out")
    v.add_argument("--rec", required=True)
    a = ap.parse_args()
    {"depth": cmd_depth, "render": cmd_render, "video": cmd_video}[a.cmd](a)


if __name__ == "__main__":
    main()
