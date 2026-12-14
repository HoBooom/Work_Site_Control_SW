"""네 방법을 같은 둘러보기·같은 서라운드 카메라 길로 견주는 발표용 영상 셋(ADR 0025). 맥에서 돈다(모델은 Spark). 한 번에: ./x orbit <scan>

  export   <scan 폴더> <Ours 지도 npz> <out>   길(81장)과 Cosmos3·NeoVerse 입력, 스플랫용 촘촘한 길(325장)
  (Spark)  1판·Ours를 world.py --replay --dump-steps로(자라는 과정 + 시간), Ours 스플랫을 --splat-path로, Cosmos3·NeoVerse를 그 길로
  times    <out> <scan 폴더>                    방법마다 입력과 걸린 시간 → times.json
  render   <out> --ours npz --v1 json          지도 둘을 같은 점 그리기로
  final    <out> --out 1.mp4                   완성본 2×2(머리띠에 입력·시간)
  progress <out> <scan 폴더> --out 2.mp4       만들어지는 과정 2×2(둘러보기 시작부터의 시계, 6배속)
  splat    <out> --out 3.mp4                   Ours 지도 + 가우시안 스플랫 하나만 전체 화면

같은 자료: 네 방법 모두 같은 둘러보기 한 번에서 받을 수 있는 만큼 받는다.
  ① 깊이 모델 하나(1판 mapanything-mv)와 ④ Ours(2판 recon)는 영상 78장 + 관절 자세 → 지도 점을 같은 점 그리기로 그린다.
  ② Cosmos3-Edge는 첫 장 한 장 + 카메라 길이 받는 전부다. ③ NeoVerse는 실제 영상 전부(76장) + 우리 자세 + 카메라 길.
  ②③은 3D 지도를 내지 않는다: 같은 카메라 길을 조건으로 모델이 낸 화면이다.
길: 실제로 찍은 한 장(먼 고리, 프레임 쪽)에서 출발해 뒤 위로 물러난 뒤 장면 둘레를 한 바퀴(81장, 12장/초 기준).
시간: 모델을 올려 둔 상태에서 처음부터 계산한 시간. 과정 영상은 그 계산 시간을 '영상이 오는 대로 처리'하는 시각표로 옮긴다(stream_times).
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


def orbit_path(start_c2w: np.ndarray, n_in: int = N_IN, n_orbit: int = N_ORBIT) -> list[np.ndarray]:
    """시작 자세(실제 사진) → 둘레 길의 첫 자리로 물러나기 → 한 바퀴. 카메라→세계 목록"""
    from scipy.spatial.transform import Rotation, Slerp  # noqa: PLC0415

    e0 = start_c2w[:3, 3]
    phi0 = math.atan2(e0[1] - LOOK_AT[1], e0[0] - LOOK_AT[0])

    def on_orbit(phi):
        return look_at(LOOK_AT + np.array([RADIUS * math.cos(phi), RADIUS * math.sin(phi), HEIGHT - LOOK_AT[2]]), LOOK_AT)

    first = on_orbit(phi0)
    sl = Slerp([0.0, 1.0], Rotation.from_matrix(np.stack([start_c2w[:3, :3], first[:3, :3]])))
    out = []
    for k in range(n_in):
        s = k / n_in
        s = s * s * (3 - 2 * s)  # 부드럽게 출발
        T = np.eye(4)
        T[:3, :3] = sl(s).as_matrix()
        T[:3, 3] = (1 - s) * e0 + s * first[:3, 3]
        out.append(T)
    out += [on_orbit(phi0 + 2 * math.pi * k / (n_orbit - 1)) for k in range(n_orbit)]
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
    # Ours 스플랫 전체 화면(ADR 0039): 같은 길을 촘촘히(물러나기 36장 + 한 바퀴 288장 = 24장/초로 13.5초), 1920×1200
    K2 = [[2 * K[0][0], 0.0, W], [0.0, 2 * K[1][1], H], [0.0, 0.0, 1.0]]
    dense = orbit_path(pose(start), 36, 289)
    (out / "splat_path.json").write_text(json.dumps({"scan": scan.name, "size": [2 * W, 2 * H], "K": K2, "fps": 24, "n_in": 36,
                                                     "path_world_to_cam": [np.linalg.inv(T).tolist() for T in dense]}))
    # 같은 길(81장)의 스플랫도: 2×2의 Ours 칸에 견줄 때 쓴다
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
    d = out / ("neo_out_all" if (out / "neo_out_all" / "chase" / scan / "gen_0080.jpg").exists() else "neo_out") / "chase" / scan
    return [d / f"gen_{k:04d}.jpg" for k in range(n)]


WHERE = {1: (W, 0), 2: (0, 0), 3: (0, H), 4: (W, H)}  # 사분면 번호대로: 1 오른쪽 위, 2 왼쪽 위, 3 왼쪽 아래, 4 오른쪽 아래
HEAD = 76


def _fonts():
    from PIL import ImageFont  # noqa: PLC0415
    return ImageFont.truetype(FONT, 29), ImageFont.truetype(FONT, 20), ImageFont.truetype(FONT, 24)


CLEAN = False  # 글씨 없는 판(--clean): 머리띠·딱지·시계·발 글씨를 그리지 않는다. 편집 프로그램에서 직접 얹을 때


def _panel(canvas, dr, q: int, img, line2: str, chip: tuple[str, tuple] | None, fonts) -> None:
    """한 칸: 그림 + 머리띠(이름, 둘째 줄: 입력·시간) + 오른쪽 상태 딱지"""
    big, small, mid = fonts
    x, y = WHERE[q]
    if img is not None:
        canvas.paste(img, (x, y))
    if CLEAN:
        return
    dr.rectangle([x, y, x + W, y + HEAD], fill=(255, 244, 214) if q == 4 else (255, 255, 255))
    dr.text((x + 16, y + 5), LABELS[q], font=big, fill=(20, 30, 60))
    dr.text((x + 18, y + 44), line2, font=small, fill=(70, 76, 88))
    if chip:
        text, col = chip
        tw = dr.textlength(text, font=mid)
        dr.rounded_rectangle([x + W - tw - 40, y + 14, x + W - 14, y + 58], radius=10, fill=col)
        dr.text((x + W - tw - 27, y + 22), text, font=mid, fill=(255, 255, 255))


def _encode(tmp: Path, order: list[int], fps: float, dst: str, crop: str = "") -> None:
    import subprocess  # noqa: PLC0415

    lst = tmp / "list.txt"
    lst.write_text("".join(f"file '{(tmp / f'{k:04d}.jpg').resolve()}'\nduration {1 / fps:.5f}\n" for k in order))
    # H.264: libx264가 있으면 그것, 없으면 맥의 하드웨어 인코더(anaconda의 ffmpeg에는 libx264가 없다)
    enc = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    codec = ["-c:v", "libx264", "-crf", "18"] if "libx264" in enc else ["-c:v", "h264_videotoolbox", "-b:v", "14M"]
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-vf", (crop + "," if crop else "") + f"fps={fps},format=yuv420p",
                    *codec, "-movflags", "+faststart", str(dst)], check=True)


def _encode_cells(tmp: Path, order: list[int], fps: float, dst: str) -> None:
    """글씨 없는 판: 네 칸을 방법마다 파일 하나씩으로도 낸다(편집에서 배치를 직접 정할 때)"""
    names = {1: "1-depth-only", 2: "2-cosmos3", 3: "3-neoverse", 4: "4-ours"}
    for q, (x, y) in WHERE.items():
        _encode(tmp, order, fps, str(Path(dst).with_name(f"{Path(dst).stem}-{names[q]}.mp4")), crop=f"crop={W}:{H}:{x}:{y}")


def load_times(out: Path) -> dict:
    """방법마다 입력과 걸린 시간(times 명령이 모아 둔 것)"""
    return json.loads((out / "times.json").read_text())


def cmd_times(a) -> None:
    """Spark에서 가져온 기록에서 방법마다 입력과 걸린 시간을 모아 times.json에 적는다"""
    out = Path(a.root)
    scan = json.loads((out / "path.json").read_text())
    cos = json.loads((out / "cosmos_out" / "report.json").read_text())["episodes"][0]
    nd = out / ("neo_out_all" if (out / "neo_out_all").exists() else "neo_out") / "chase" / scan["scan"]
    neo = json.loads((nd / "log.json").read_text())
    v1 = json.loads((out / "steps_v1" / "timing.json").read_text())
    ours = json.loads((out / "steps_ours_fresh" / "timing.json").read_text())
    views = [json.loads(x) for x in (Path(a.scan) / "views.jsonl").read_text().splitlines()]
    first = next(i for i, v in enumerate(views) if int(v["seq"]) == int(scan["start_view"]))
    T = {"1": {"input": f"영상 {v1['views']}장 + 관절 자세", "seconds": v1["total_compute_s"]},
         "2": {"input": "첫 장 1 + 카메라 길 (모델이 받는 전부)", "seconds": cos["seconds"], "chunk_s": [c["seconds"] for c in cos["chunks"]],
               "first_view_index": first},
         "3": {"input": f"영상 {neo['context'] + 1}장 + 우리 자세 + 카메라 길", "seconds": neo["gen_s"], "align": neo["align"]},
         "4": {"input": f"영상 {ours['views']}장 + 관절 자세", "seconds": ours["total_compute_s"]},
         "note": "시간: 모델을 올려 둔 상태에서 같은 둘러보기를 처음부터 계산한 시간(DGX Spark).  ①④ 지도 만들기 · ②③ 화면 81장 생성",
         "note_progress": "영상은 팔이 찍은 뒤에야 처리할 수 있다(시각 = 그 계산 시간을 도착 순서에 맞춘 것)"}
    (out / "times.json").write_text(json.dumps(T, ensure_ascii=False, indent=1))
    print({k: v["seconds"] for k, v in T.items() if isinstance(v, dict)})


def cmd_final(a) -> None:
    """완성본: 네 칸이 같은 길을 돈다. 머리띠에 입력과 걸린 시간"""
    from PIL import Image, ImageDraw  # noqa: PLC0415

    out = Path(a.root)
    path = json.loads((out / "path.json").read_text())
    T = load_times(out)
    n = len(path["path_world_to_cam"])
    cells = {1: frames_of(out, "v1", n), 2: frames_of(out, "cosmos", n), 3: frames_of(out, "neo", n), 4: frames_of(out, "ours", n)}
    fonts = _fonts()
    tmp = out / ("grid_clean" if CLEAN else "grid")
    tmp.mkdir(exist_ok=True)
    last = {}
    for k in range(n):
        canvas = Image.new("RGB", (2 * W, 2 * H), (20, 22, 26))
        dr = ImageDraw.Draw(canvas)
        for q, files in cells.items():
            f = files[k]
            if f is not None and Path(f).exists():
                last[q] = Image.open(f).convert("RGB").resize((W, H), Image.BICUBIC)
            m = T[str(q)]
            _panel(canvas, dr, q, last.get(q), f"입력 {m['input']}", (f"{m['seconds']:.0f}초", (40, 60, 110) if q != 4 else (190, 120, 20)), fonts)
        if CLEAN:
            canvas.save(tmp / f"{k:04d}.jpg", quality=95)
            continue
        dr.line([(W, 0), (W, 2 * H)], fill=(20, 22, 26), width=4)
        dr.line([(0, H), (2 * W, H)], fill=(20, 22, 26), width=4)
        ang = 0 if k < N_IN else round(360 * (k - N_IN) / (N_ORBIT - 1))
        cap = "실제 사진 자리에서 출발" if k < N_IN else f"둘레 {ang:3d}°"
        foot = T.get("note", "")
        dr.rectangle([0, 2 * H - 34, 2 * W, 2 * H], fill=(20, 22, 26))
        dr.text((16, 2 * H - 29), foot, font=fonts[1], fill=(210, 214, 222))
        dr.text((2 * W - dr.textlength(cap, font=fonts[1]) - 16, 2 * H - 29), cap, font=fonts[1], fill=(255, 255, 255))  # 머리띠를 가리지 않게 아래 오른쪽에
        canvas.save(tmp / f"{k:04d}.jpg", quality=93)
    order = list(range(n)) + [k for _ in range(a.loops - 1) for k in range(N_IN, n)]
    _encode(tmp, order, a.fps, a.out)
    if CLEAN:
        _encode_cells(tmp, order, a.fps, a.out)
    print(f"완성본 {a.out}: {len(order) / a.fps:.1f}초 · {2 * W}×{2 * H}")


def _steps(out: Path, name: str, site: str, cell: str):
    """자라는 과정: [(시점 번호, 점 m, 색)] + 끝 지도. 좌표는 작업대 m"""
    from world import BasePlace  # noqa: PLC0415

    place = BasePlace.load(site, cell)
    d = out / name

    def dec(f):
        b = json.loads(f.read_text())
        P = np.frombuffer(base64.b64decode(b["points"]), "<i2").reshape(-1, 3).astype(float)
        C = np.frombuffer(base64.b64decode(b["colors"]), np.uint8).reshape(-1, 3)
        return place.to_base(P) / 1000.0, C

    steps = [(int(f.stem), *dec(f)) for f in sorted(d.glob("[0-9][0-9][0-9].json"))]
    return steps, dec(d / "final.json")


def stream_times(timing: dict, arrive: dict[int, float]) -> tuple[dict[int, float], float]:
    """다시 돌리기에서 잰 계산 시간을 '영상이 오는 대로 처리'하는 시각표로: 시점은 팔이 찍은 뒤에야 처리할 수 있다.
    done(n) = max(앞 단계가 끝난 때, n이 도착한 때) + 그 사이 계산 시간. (단계마다 끝난 때, 지도가 나온 때)"""
    done, prev_done, prev_c = {}, 0.0, 0.0
    for st in timing["steps"]:
        n, c = int(st["n"]), float(st["compute_s"])
        prev_done = max(prev_done, arrive.get(n, 0.0)) + (c - prev_c)
        done[n], prev_c = prev_done, c
    final = max(prev_done, max(arrive.values())) + (float(timing["total_compute_s"]) - prev_c)
    return done, final


def cmd_progress(a) -> None:
    """만들어지는 과정: 둘러보기 시작부터의 시계에 맞춰, 그때까지 나온 것을 같은 길로 돌려 보인다"""
    from PIL import Image, ImageDraw  # noqa: PLC0415

    out = Path(a.root)
    path = json.loads((out / "path.json").read_text())
    K = np.array(path["K"], float)
    w2c = [np.array(w, float) for w in path["path_world_to_cam"]]
    n = len(w2c)
    T = load_times(out)
    views = [json.loads(x) for x in (Path(a.scan) / "views.jsonl").read_text().splitlines()]
    arrive = {i: (v["ts"] - views[0]["ts"]) / 1000.0 for i, v in enumerate(views)}
    arm_end = max(arrive.values())
    fonts = _fonts()
    # 지도 둘: 단계마다의 점과 끝 지도, 끝난 시각
    maps = {}
    for q, name, tname in ((1, "steps_v1", "steps_v1"), (4, "steps_ours", "steps_ours_fresh")):
        steps, final = _steps(out, name, a.site, a.cell)
        done, t_final = stream_times(json.loads((out / tname / "timing.json").read_text()), arrive)
        if q == 4 and a.ours:
            final = load_ours(Path(a.ours))
        maps[q] = {"steps": steps, "final": final, "done": done, "t_final": t_final}
    # 생성 모델 둘: 길의 k번째 화면이 나온 시각
    cos, neo = T["2"], T["3"]
    t_cos0 = arrive[int(cos["first_view_index"])]
    cos_ready = []
    for k in range(n):
        c = min(max(0, (k - 1) // 16), len(cos["chunk_s"]) - 1)
        cos_ready.append(t_cos0 + sum(cos["chunk_s"][: c + 1]))
    t_neo = arm_end + float(neo["seconds"])
    files = {2: frames_of(out, "cosmos", n), 3: frames_of(out, "neo", n)}
    t_end = max(maps[1]["t_final"], maps[4]["t_final"], t_neo, cos_ready[-1]) + a.tail
    tmp = out / ("progress_clean" if CLEAN else "progress")
    tmp.mkdir(exist_ok=True)
    total = int(math.ceil(t_end / a.speed * a.fps))
    cache: dict = {}
    for i in range(total):
        t = i * a.speed / a.fps
        k = N_IN + (i % (N_ORBIT - 1))          # 둘레 길만 되풀이해 돈다
        canvas = Image.new("RGB", (2 * W, 2 * H), (20, 22, 26))
        dr = ImageDraw.Draw(canvas)
        for q in (1, 4):
            m = maps[q]
            if t >= m["t_final"]:
                P, C = m["final"]
                chip = (f"완성 {m['t_final']:.0f}초", (30, 130, 70))
            else:
                got = [s for s in m["steps"] if m["done"].get(s[0], 1e9) <= t]
                P, C = (got[-1][1], got[-1][2]) if got else (np.zeros((0, 3)), np.zeros((0, 3), np.uint8))
                seen = sum(1 for v in arrive.values() if v <= t)
                chip = (f"영상 받는 중 {seen}/{len(views)}" if t < arm_end else "계산 중", (120, 124, 134))
            img = Image.fromarray(render_points_z(P, C, w2c[k], K) if len(P) else background())
            _panel(canvas, dr, q, img, f"입력 {T[str(q)]['input']}", chip, fonts)
        # Cosmos3: 첫 장이 찍히면 시작, 16장씩 나온다
        if t < t_cos0:
            img, chip = None, ("첫 장을 기다리는 중", (120, 124, 134))
        else:
            have = max((j for j in range(n) if cos_ready[j] <= t), default=0)
            f = files[2][k] if k <= have else files[2][have]
            img = Image.open(f).convert("RGB").resize((W, H), Image.BICUBIC) if Path(f).exists() else None
            if k > have and img is not None:
                img = Image.blend(img, Image.new("RGB", (W, H), (20, 22, 26)), 0.55)
            chip = (f"완성 {cos_ready[-1]:.0f}초", (30, 130, 70)) if have >= n - 1 else (f"생성 중 {have + 1}/{n}", (120, 124, 134))
        _panel(canvas, dr, 2, img, f"입력 {cos['input']}", chip, fonts)
        # NeoVerse: 영상이 다 온 뒤 한 번에
        if t >= t_neo:
            f = files[3][k]
            img = Image.open(f).convert("RGB").resize((W, H), Image.BICUBIC) if Path(f).exists() else None
            chip = (f"완성 {t_neo:.0f}초", (30, 130, 70))
        else:
            img = None
            seen = sum(1 for v in arrive.values() if v <= t)
            chip = (f"영상 받는 중 {seen}/{len(views)}" if t < arm_end else "재구성 · 생성 중", (120, 124, 134))
        _panel(canvas, dr, 3, img, f"입력 {neo['input']}", chip, fonts)
        if CLEAN:
            canvas.save(tmp / f"{i:04d}.jpg", quality=95)
            continue
        dr.line([(W, 0), (W, 2 * H)], fill=(20, 22, 26), width=4)
        dr.line([(0, H), (2 * W, H)], fill=(20, 22, 26), width=4)
        # 가운데 시계와 팔 진행 띠
        cap = f"둘러보기 시작 후 {t:5.0f}초 · {a.speed:.0f}배속"
        tw = dr.textlength(cap, font=fonts[2])
        # 가운데 시계: 아래 칸들의 머리띠 바로 위(위 칸 그림의 맨 아래)에 둔다
        dr.rounded_rectangle([W - tw / 2 - 22, H - 58, W + tw / 2 + 22, H - 8], radius=12, fill=(20, 22, 26))
        dr.text((W - tw / 2, H - 48), cap, font=fonts[2], fill=(255, 255, 255))
        dr.rectangle([0, 2 * H - 34, 2 * W, 2 * H], fill=(20, 22, 26))
        bar = min(1.0, t / arm_end)
        dr.rectangle([0, 2 * H - 34, int(2 * W * bar * arm_end / t_end), 2 * H - 28], fill=(62, 106, 225))
        foot = (f"팔이 둘러보는 중 {t:.0f}/{arm_end:.0f}초" if t < arm_end else f"팔 둘러보기 끝({arm_end:.0f}초). ") + "  " + T.get("note_progress", "")
        dr.text((16, 2 * H - 27), foot, font=fonts[1], fill=(210, 214, 222))
        canvas.save(tmp / f"{i:04d}.jpg", quality=92)
    _encode(tmp, list(range(total)), a.fps, a.out)
    if CLEAN:
        _encode_cells(tmp, list(range(total)), a.fps, a.out)
    print(f"과정 {a.out}: {total / a.fps:.1f}초(실제 {t_end:.0f}초 · {a.speed:.0f}배속). 완성 시각: 1판 {maps[1]['t_final']:.0f} · Cosmos {cos_ready[-1]:.0f} · NeoVerse {t_neo:.0f} · Ours {maps[4]['t_final']:.0f}초")


def cmd_splat(a) -> None:
    """Ours 지도에 가우시안 스플랫을 입힌 것 하나만 전체 화면으로 한 바퀴"""
    from PIL import Image, ImageDraw, ImageFont  # noqa: PLC0415

    out = Path(a.root)
    pj = json.loads((out / "splat_path.json").read_text())
    tj = json.loads((out / "splat_full" / "timing.json").read_text())
    n, (SW, SH) = len(pj["path_world_to_cam"]), pj["size"]
    big, small = ImageFont.truetype(FONT, 40), ImageFont.truetype(FONT, 26)
    n_in = int(pj.get("n_in", 0))
    order = list(range(n)) + [k for _ in range(a.loops - 1) for k in range(n_in, n)]
    if CLEAN:                                   # 그린 장면 그대로(글씨 없음)
        _encode(out / "splat_full", order, pj.get("fps", 24), a.out)
        print(f"스플랫(글씨 없음) {a.out}: {len(order) / pj.get('fps', 24):.1f}초 · {SW}×{SH} · {a.loops}바퀴")
        return
    tmp = out / "splat_video"
    tmp.mkdir(exist_ok=True)
    for k in range(n):
        im = Image.open(out / "splat_full" / f"{k:04d}.jpg").convert("RGB")
        dr = ImageDraw.Draw(im)
        dr.rounded_rectangle([24, 24, 24 + 800, 24 + 112], radius=14, fill=(255, 244, 214))
        dr.text((44, 34), "Ours: 지도 + 가우시안 스플랫", font=big, fill=(20, 30, 60))
        dr.text((46, 88), f"가우시안 {tj['count']:,}개 · 배우기 {tj['train_s']:.0f}초 · 지도의 점과 자세에서 시작", font=small, fill=(70, 76, 88))
        im.save(tmp / f"{k:04d}.jpg", quality=93)
    _encode(tmp, order, pj.get("fps", 24), a.out)
    print(f"스플랫 {a.out}: {len(order) / pj.get('fps', 24):.1f}초 · {SW}×{SH}")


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
    g = sub.add_parser("final")
    g.add_argument("root")
    g.add_argument("--out", required=True)
    g.add_argument("--fps", type=float, default=12.0)
    g.add_argument("--loops", type=int, default=2)
    pr = sub.add_parser("progress")
    pr.add_argument("root")
    pr.add_argument("scan")
    pr.add_argument("--out", required=True)
    pr.add_argument("--ours", help="Ours 끝 지도(솎기 전 점, world.py --dump). 없으면 화면에 보내는 몫")
    pr.add_argument("--site", default="ship-block")
    pr.add_argument("--cell", default="spider-1")
    pr.add_argument("--fps", type=float, default=12.0)
    pr.add_argument("--speed", type=float, default=6.0, help="몇 배속")
    pr.add_argument("--tail", type=float, default=30.0, help="마지막 것이 완성된 뒤 더 보여 줄 실제 초")
    tm = sub.add_parser("times")
    tm.add_argument("root")
    tm.add_argument("scan")
    sp = sub.add_parser("splat")
    sp.add_argument("root")
    sp.add_argument("--out", required=True)
    sp.add_argument("--loops", type=int, default=1, help="둘레를 몇 바퀴")
    for q_ in (g, pr, sp):
        q_.add_argument("--clean", action="store_true", help="글씨 없이 그림만(완성본·과정은 방법마다 파일 하나씩도 낸다)")
    a = ap.parse_args()
    global CLEAN
    CLEAN = bool(getattr(a, "clean", False))
    {"export": cmd_export, "render": cmd_render, "times": cmd_times, "final": cmd_final, "progress": cmd_progress, "splat": cmd_splat}[a.cmd](a)


if __name__ == "__main__":
    main()
