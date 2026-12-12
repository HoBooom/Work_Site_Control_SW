"""네 방법을 같은 서라운드 카메라 길로 견주는 2×2 영상(발표용, ADR 0039). 맥에서 돈다(모델은 Spark).

  1) 길과 내보내기   python reality/exp/orbit_compare.py export data/scans/<scan> data/rebuild/<scan>.npz data/wm/orbit
  2) Spark에서 Cosmos3 · NeoVerse를 그 길로 돌린다(명령은 export가 찍어 준다. 맥에서는 ./x orbit)
  3) 지도 둘 그리기  python reality/exp/orbit_compare.py render data/wm/orbit --ours data/rebuild/<scan>.npz --v1 data/rebuild/v1-<scan>.json
  4) 합치기          python reality/exp/orbit_compare.py grid data/wm/orbit --out data/wm/orbit/compare.mp4

길: 실제로 찍은 한 장(먼 고리, 프레임 쪽)에서 출발해 뒤 위로 물러난 뒤 장면 둘레를 한 바퀴(81장, 12장/초 기준).
생성 모델은 첫 장이 실제 사진이어야 하므로 네 칸 모두 그 자세에서 시작한다.
- 지도 둘(깊이 모델 하나 = 1판 mapanything-mv, Ours = 2판 recon)은 지도 점을 같은 점 그리기로 그린다(작업대 좌표 그대로).
- 영상 생성 모델 둘은 3D 지도를 내지 않는다: 같은 카메라 길을 조건으로 모델이 낸 화면이다.
  Cosmos3-Edge는 첫 장 + 길(camera_pose), NeoVerse는 첫 장 + 가까운 실제 영상 16장 + 우리 자세로 지은 3D를 길 따라 생성한다.
칸 배치는 사분면 번호대로: 1사분면(오른쪽 위) 깊이 모델 하나, 2(왼쪽 위) Cosmos3, 3(왼쪽 아래) NeoVerse, 4(오른쪽 아래) Ours.
좌표: 작업대 m(밑동이 원점, z 위), 카메라는 OpenCV 축, 영상은 바로 세운 것(실물 카메라는 180° 돌아 달렸다).
"""
from __future__ import annotations

import argparse
import base64
import json
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

W, H = 960, 600
N_IN, N_ORBIT = 10, 71          # 물러나기 10장 + 한 바퀴 71장 = 81장(NeoVerse가 한 번에 내는 4k+1의 상한)
LOOK_AT = np.array([0.26, 0.03, 0.10])   # 팔 밑동과 프레임 앞판 사이, 책상 위 10cm
RADIUS, HEIGHT = 0.66, 0.46
FLIP = np.diag([-1.0, -1.0, 1.0, 1.0])
LABELS = {1: "① 깊이 모델 하나에 다 맡김 (MapAnything)", 2: "② 영상 생성 모델 (Cosmos3)",
          3: "③ 재구성 + 생성 (NeoVerse)", 4: "④ Ours: 팔 기하 + 삼각측량"}
NOTES = {1: "지도 점을 같은 길로 그림", 2: "첫 장 + 카메라 길로 생성한 화면", 3: "실제 영상 16장으로 지은 3D를 길 따라 생성", 4: "지도 점을 같은 길로 그림"}
FONT = "/System/Library/Fonts/Supplemental/AppleGothic.ttf"


def look_at(eye, at) -> np.ndarray:
    """카메라→세계 4×4(OpenCV 축: x 오른쪽, y 아래, z 앞). 세계 z가 위"""
    eye, at = np.asarray(eye, float), np.asarray(at, float)
    f = (at - eye) / np.linalg.norm(at - eye)
    r = np.cross(f, [0.0, 0.0, 1.0])
    r /= np.linalg.norm(r)
    d = np.cross(f, r)
    T = np.eye(4)
    T[:3, 0], T[:3, 1], T[:3, 2], T[:3, 3] = r, d, f, eye
    return T


def orbit_path(start_c2w: np.ndarray) -> list[np.ndarray]:
    """시작 자세(실제 사진) → 둘레 길의 첫 자리로 물러나기 → 한 바퀴. 카메라→세계 목록"""
    from scipy.spatial.transform import Rotation, Slerp  # noqa: PLC0415

    e0 = start_c2w[:3, 3]
    phi0 = math.atan2(e0[1] - LOOK_AT[1], e0[0] - LOOK_AT[0])

    def on_orbit(phi):
        return look_at(LOOK_AT + np.array([RADIUS * math.cos(phi), RADIUS * math.sin(phi), HEIGHT - LOOK_AT[2]]), LOOK_AT)

    first = on_orbit(phi0)
    sl = Slerp([0.0, 1.0], Rotation.from_matrix(np.stack([start_c2w[:3, :3], first[:3, :3]])))
    out = []
    for k in range(N_IN):
        s = k / N_IN
        s = s * s * (3 - 2 * s)  # 부드럽게 출발
        T = np.eye(4)
        T[:3, :3] = sl(s).as_matrix()
        T[:3, 3] = (1 - s) * e0 + s * first[:3, 3]
        out.append(T)
    out += [on_orbit(phi0 + 2 * math.pi * k / (N_ORBIT - 1)) for k in range(N_ORBIT)]
    return out


# ── 1) 길과 내보내기 ──
def cmd_export(a) -> None:
    from PIL import Image  # noqa: PLC0415

    import recon as RC  # noqa: PLC0415

    scan, out = Path(a.scan), Path(a.out)
    z = np.load(a.dump)
    rig = RC.Rig.from_json(json.loads(str(z["rig"])))
    A = z["A"]
    dt = float((json.loads(str(z["report"])).get("time_offset") or {}).get("dt_ms") or 0.0)
    views = [json.loads(x) for x in (scan / "views.jsonl").read_text().splitlines()]
    K = [[rig.f(), 0.0, W / 2.0], [0.0, rig.f(), H / 2.0], [0.0, 0.0, 1.0]]

    def pose(v) -> np.ndarray:  # 바로 세운 영상의 카메라→세계(작업대 m)
        q = RC.shifted({"joints_deg": v["joints_deg"], "rate": v.get("joint_rate_deg_s")}, dt)
        T = A @ rig.pose(q)
        T[:3, 3] /= 1000.0
        return T @ FLIP

    def upright(v) -> "Image.Image":
        return Image.open(scan / f"{int(v['seq']):03d}.jpg").convert("RGB").rotate(180)

    rings = [v for v in views if v.get("ring") in RC.RINGS]
    start = next(v for v in rings if int(v["seq"]) == a.start) if a.start is not None else \
        min((v for v in rings if v["ring"] == "far"), key=lambda v: abs(v["joints_deg"]["shoulder_pan"] - 10.0))
    c2w = orbit_path(pose(start))
    w2c = [np.linalg.inv(T).tolist() for T in c2w]
    out.mkdir(parents=True, exist_ok=True)
    (out / "path.json").write_text(json.dumps({"scan": scan.name, "size": [W, H], "K": K, "start_view": int(start["seq"]), "fps": 12,
                                               "path_world_to_cam": w2c, "look_at_m": LOOK_AT.tolist(), "radius_m": RADIUS, "height_m": HEIGHT}))
    # Cosmos3: <root>/<scan>/orbit/{ep.json, frames/000.jpg}
    cd = out / "cosmos_in" / scan.name / "orbit"
    (cd / "frames").mkdir(parents=True, exist_ok=True)
    upright(start).save(cd / "frames" / "000.jpg", quality=95)
    (cd / "ep.json").write_text(json.dumps({
        "scan": scan.name, "ring": "orbit", "size": [W, H], "K": K, "upright": True, "units": "m", "path_fps": 12,
        "steps": [{"n": k, "view": None, "world_to_cam": w2c[k], "cam_to_world": c2w[k].tolist()} for k in range(len(c2w))],
        "path_world_to_cam": w2c, "path_index_of_step": list(range(len(c2w))), "note": "서라운드 길(정답 사진 없음)"}))
    # NeoVerse: <root>/<scan>/chase/{ep.json, first.jpg} + 실제 영상 모음 <root>/<scan>/real/{ep.json, frames/NNN.jpg}
    nd = out / "neo_in" / scan.name
    (nd / "chase").mkdir(parents=True, exist_ok=True)
    (nd / "real" / "frames").mkdir(parents=True, exist_ok=True)
    upright(start).save(nd / "chase" / "first.jpg", quality=95)
    (nd / "chase" / "ep.json").write_text(json.dumps({"scan": scan.name, "size": [W, H], "K": K, "start_view": int(start["seq"]), "path_world_to_cam": w2c}))
    steps = []
    for n, v in enumerate(rings):
        upright(v).save(nd / "real" / "frames" / f"{n:03d}.jpg", quality=92)
        steps.append({"n": n, "view": int(v["seq"]), "world_to_cam": np.linalg.inv(pose(v)).tolist()})
    (nd / "real" / "ep.json").write_text(json.dumps({"scan": scan.name, "ring": "real", "size": [W, H], "K": K, "steps": steps}))
    print(f"길 {len(c2w)}장(시작 시점 {start['seq']} · 밑동 {start['joints_deg']['shoulder_pan']:.0f}°), 실제 영상 {len(steps)}장 → {out}")


# ── 3) 지도 점 그리기 ──
def background() -> np.ndarray:
    g = np.linspace(236, 214, H)[:, None, None]
    return np.broadcast_to(g, (H, W, 3)).astype(np.uint8).copy()


def render_points(P: np.ndarray, C: np.ndarray, w2c: np.ndarray, K: np.ndarray, pt_m: float = 0.0045) -> np.ndarray:
    """점 구름을 네모 점으로(먼 것부터 칠한다). P 작업대 m, C 0~255"""
    Pc = P @ w2c[:3, :3].T + w2c[:3, 3]
    ok = Pc[:, 2] > 0.06
    Pc, Cc = Pc[ok], C[ok]
    u = K[0, 0] * Pc[:, 0] / Pc[:, 2] + K[0, 2]
    v = K[1, 1] * Pc[:, 1] / Pc[:, 2] + K[1, 2]
    r = np.clip(np.round(0.5 * pt_m * K[0, 0] / Pc[:, 2]), 0, 6).astype(int)  # 점 반지름(px)
    img = background()
    flat = img.reshape(-1, 3)
    order = np.argsort(-Pc[:, 2])
    u, v, r, Cc = np.round(u[order]).astype(int), np.round(v[order]).astype(int), r[order], Cc[order]
    for rr in range(int(r.max()) + 1 if len(r) else 0):  # 반지름이 rr 이상인 점은 rr 고리까지 칠한다(먼 것 → 가까운 것 순서 유지)
        sel = np.flatnonzero(r >= rr)
        if not len(sel):
            continue
        for dx in range(-rr, rr + 1):
            for dy in range(-rr, rr + 1):
                if max(abs(dx), abs(dy)) != rr:
                    continue
                x, y = u[sel] + dx, v[sel] + dy
                m = (x >= 0) & (x < W) & (y >= 0) & (y < H)
                flat[y[m] * W + x[m]] = Cc[sel][m]
    return img


def render_points_z(P: np.ndarray, C: np.ndarray, w2c: np.ndarray, K: np.ndarray, pt_m: float = 0.0045) -> np.ndarray:
    """깊이 검사로 그린다(고리마다 칠하면 큰 점의 바깥 고리가 가까운 작은 점을 덮는다): 픽셀마다 가장 가까운 점의 색"""
    Pc = P @ w2c[:3, :3].T + w2c[:3, 3]
    ok = Pc[:, 2] > 0.06
    Pc, Cc = Pc[ok], C[ok]
    u = np.round(K[0, 0] * Pc[:, 0] / Pc[:, 2] + K[0, 2]).astype(int)
    v = np.round(K[1, 1] * Pc[:, 1] / Pc[:, 2] + K[1, 2]).astype(int)
    r = np.clip(np.round(0.5 * pt_m * K[0, 0] / Pc[:, 2]), 0, 6).astype(int)
    zbuf = np.full(H * W, np.inf)
    idx = np.full(H * W, -1)
    for rr in range(int(r.max()) + 1 if len(r) else 0):
        sel = np.flatnonzero(r >= rr)
        for dx in range(-rr, rr + 1):
            for dy in range(-rr, rr + 1):
                if max(abs(dx), abs(dy)) != rr:
                    continue
                x, y = u[sel] + dx, v[sel] + dy
                m = (x >= 0) & (x < W) & (y >= 0) & (y < H)
                pix, zz, who = y[m] * W + x[m], Pc[sel][m, 2], sel[m]
                o = np.argsort(-zz)                       # 같은 픽셀이면 마지막(가장 가까운) 것이 남는다
                pix, zz, who = pix[o], zz[o], who[o]
                win = zz < zbuf[pix]
                zbuf[pix[win]] = zz[win]
                idx[pix[win]] = who[win]
    img = background().reshape(-1, 3)
    hit = idx >= 0
    img[hit] = Cc[idx[hit]]
    return img.reshape(H, W, 3)


def load_ours(path: Path) -> tuple[np.ndarray, np.ndarray]:
    z = np.load(path)
    return z["P"].astype(float) / 1000.0, np.asarray(z["C"], np.uint8)


def load_v1(path: Path, site: str, cell: str) -> tuple[np.ndarray, np.ndarray]:
    from world import BasePlace  # noqa: PLC0415

    b = json.loads(Path(path).read_text())
    P = np.frombuffer(base64.b64decode(b["points"]), "<i2").reshape(-1, 3).astype(float)
    C = np.frombuffer(base64.b64decode(b["colors"]), np.uint8).reshape(-1, 3)
    return BasePlace.load(site, cell).to_base(P) / 1000.0, C


def cmd_render(a) -> None:
    from PIL import Image  # noqa: PLC0415

    out = Path(a.out)
    path = json.loads((out / "path.json").read_text())
    K = np.array(path["K"], float)
    todo = {}
    if a.ours:
        todo["ours"] = load_ours(Path(a.ours))
    if a.v1:
        todo["v1"] = load_v1(Path(a.v1), a.site, a.cell)
    for name, (P, C) in todo.items():
        d = out / name
        d.mkdir(exist_ok=True)
        for k, w in enumerate(path["path_world_to_cam"]):
            Image.fromarray(render_points_z(P, C, np.array(w, float), K, a.pt_mm / 1000.0)).save(d / f"{k:04d}.jpg", quality=92)
        print(f"{name}: 점 {len(P):,}개 → {d} ({len(path['path_world_to_cam'])}장)")


# ── 4) 합치기 ──
def frames_of(out: Path, key: str, n: int) -> list:
    """칸마다 길의 k번째 그림 경로(없으면 None)"""
    scan = json.loads((out / "path.json").read_text())["scan"]
    if key in ("ours", "v1"):
        return [out / key / f"{k:04d}.jpg" for k in range(n)]
    if key == "cosmos":
        d = out / "cosmos_out" / "true" / scan / "orbit"
        return [out / "cosmos_in" / scan / "orbit" / "frames" / "000.jpg"] + [d / f"{k:03d}.jpg" for k in range(1, n)]
    d = out / "neo_out" / "chase" / scan
    return [d / f"gen_{k:04d}.jpg" for k in range(n)]


def cmd_grid(a) -> None:
    import subprocess  # noqa: PLC0415

    from PIL import Image, ImageDraw, ImageFont  # noqa: PLC0415

    out = Path(a.root)
    path = json.loads((out / "path.json").read_text())
    n = len(path["path_world_to_cam"])
    cells = {1: frames_of(out, "v1", n), 2: frames_of(out, "cosmos", n), 3: frames_of(out, "neo", n), 4: frames_of(out, "ours", n)}
    where = {1: (W, 0), 2: (0, 0), 3: (0, H), 4: (W, H)}  # 사분면 번호대로: 1 오른쪽 위, 2 왼쪽 위, 3 왼쪽 아래, 4 오른쪽 아래
    big, small = ImageFont.truetype(FONT, 30), ImageFont.truetype(FONT, 19)
    tmp = out / "grid"
    tmp.mkdir(exist_ok=True)
    last = {}
    for k in range(n):
        canvas = Image.new("RGB", (2 * W, 2 * H), (20, 22, 26))
        dr = ImageDraw.Draw(canvas)
        for q, files in cells.items():
            f = files[k]
            if f is not None and Path(f).exists():
                last[q] = Image.open(f).convert("RGB").resize((W, H), Image.BICUBIC)
            x, y = where[q]
            if q in last:
                canvas.paste(last[q], (x, y))
            hot = q == 4
            dr.rectangle([x, y, x + W, y + 58], fill=(255, 244, 214) if hot else (255, 255, 255))
            dr.text((x + 16, y + 6), LABELS[q], font=big, fill=(20, 30, 60))
            tw = dr.textlength(NOTES[q], font=small)
            dr.text((x + W - tw - 16, y + 20), NOTES[q], font=small, fill=(90, 95, 105))
        dr.line([(W, 0), (W, 2 * H)], fill=(20, 22, 26), width=4)
        dr.line([(0, H), (2 * W, H)], fill=(20, 22, 26), width=4)
        ang = 0 if k < N_IN else round(360 * (k - N_IN) / (N_ORBIT - 1))
        cap = "실제 사진 자리에서 출발" if k < N_IN else f"둘레 {ang:3d}°"
        dr.rectangle([W - 150, H - 20, W + 150, H + 20], fill=(20, 22, 26))
        dr.text((W - dr.textlength(cap, font=small) / 2, H - 11), cap, font=small, fill=(255, 255, 255))
        canvas.save(tmp / f"{k:04d}.jpg", quality=93)
    # 한 바퀴를 a.loops번 돈다(출발 구간은 한 번만)
    order = list(range(n)) + [k for _ in range(a.loops - 1) for k in range(N_IN, n)]
    lst = tmp / "list.txt"
    lst.write_text("".join(f"file '{(tmp / f'{k:04d}.jpg').resolve()}'\nduration {1 / a.fps:.5f}\n" for k in order))
    # H.264: libx264가 있으면 그것, 없으면 맥의 하드웨어 인코더(anaconda의 ffmpeg에는 libx264가 없다)
    enc = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    codec = ["-c:v", "libx264", "-crf", "18"] if "libx264" in enc else ["-c:v", "h264_videotoolbox", "-b:v", "14M"]
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-vf", f"fps={a.fps},format=yuv420p",
                    *codec, "-movflags", "+faststart", str(a.out)], check=True)
    missing = {q: sum(1 for f in fs if f is None or not Path(f).exists()) for q, fs in cells.items()}
    print(f"영상 {a.out}: {len(order)}장 · {len(order) / a.fps:.1f}초 · {2 * W}×{2 * H}. 없는 그림(칸마다): {missing}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("scan")
    e.add_argument("dump")
    e.add_argument("out")
    e.add_argument("--start", type=int, help="시작 시점 번호(기본: 먼 고리에서 밑동 10°에 가장 가까운 것)")
    r = sub.add_parser("render")
    r.add_argument("out")
    r.add_argument("--ours")
    r.add_argument("--v1")
    r.add_argument("--site", default="ship-block")
    r.add_argument("--cell", default="spider-1")
    r.add_argument("--pt-mm", type=float, default=4.5)
    g = sub.add_parser("grid")
    g.add_argument("root")
    g.add_argument("--out", required=True)
    g.add_argument("--fps", type=float, default=12.0)
    g.add_argument("--loops", type=int, default=2)
    a = ap.parse_args()
    {"export": cmd_export, "render": cmd_render, "grid": cmd_grid}[a.cmd](a)


if __name__ == "__main__":
    main()
