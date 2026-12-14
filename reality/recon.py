"""둘러보기 지도 2판(ADR 0020): 모델 하나의 깊이를 믿지 않고, 여러 모델·논문의 방법을 일마다 나눠 묶는다.

  1. 대응점   RoMa v2(ECCV 2026): 이웃 시점 쌍마다 픽셀끼리 어디가 같은 곳인지(촘촘히, 믿음 값과 함께)
  2. 보정     관절 자세(FK)를 바탕으로, 대응점의 에피폴라 오차가 가장 작게 팔-카메라 장착·관절 0점·초점거리를 맞춘다
              (JCR·AnchorHEC 방식: 배율은 깊이 모델이 아니라 팔 링크 길이에서 온다)
  3. 삼각측량 보정한 자세로 대응점을 3D 점으로(밑동 좌표, mm). 시차가 작은 점·빛줄기가 어긋난 점은 버린다
  4. 채우기   MoGe-2(한 장 깊이)를 시점마다 삼각측량 깊이에 맞춰(배율·밀림) 빈 곳을 메운다
  5. 물체     MM-Grounding-DINO(글로 물체 찾기) + SAM 2.1(윤곽) → 3D 덩어리에 이름표(objects.py)

여기는 1~3과 그 재료(자세 계산·기하)다. numpy·scipy만 쓰는 부분은 맥에서 검사한다(tests/reality/test_recon.py).
모델(RoMa)은 Spark에만 있다.

  python reality/recon.py match  data/scans/<id>            # 대응점 → <id>/matches.npz (Spark)
  python reality/recon.py calib  data/scans/<id> [--save]   # 보정 → <id>/calib.json (--save면 reality/arm_calib.json에도)
"""
from __future__ import annotations

import argparse
import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from kinematics import Arm

# 모델을 빠르게 돌리는 선택(2026-12-13 실험, reality/exp/opt_bench.py). 쉼표로: half · msda · compile. 비우면 예전 그대로
RECON_OPT = {x.strip() for x in __import__("os").environ.get("RECON_OPT", "").split(",") if x.strip()}

HERE = Path(__file__).resolve().parent
ARM_CALIB = HERE / "arm_calib.json"  # 실물에서 맞춘 값(있으면 world·live가 쓴다)
RINGS = ("near", "mid", "far", "high", "top", "up", "up2", "up3")  # high: chase 높은 줄(ADR 0024). top: frame_top 프레임 상단 줄(ADR 0035). up·up2·up3: upper 둘러보기의 위를 보는 줄(2026-12-11)
RING_NEXT = {frozenset(p) for p in (("near", "mid"), ("mid", "far"), ("far", "high"), ("far", "top"), ("high", "top"), ("far", "up"), ("up", "up2"), ("up2", "up3"))}  # 이웃 줄(밑동 10° 안에서 짝짓는다)
TOOL_VIEW = HERE / "tool_view.json"  # 끝단(막대)이 영상에 찍히는 자리: 가림판·끝 픽셀(ADR 0035). 장착을 바꾸면 다시 뽑는다


def ring_gap(a: str, b: str) -> int:
    """같은 줄 0, 이웃 줄 1, 그 밖 2"""
    return 0 if a == b else (1 if frozenset((a, b)) in RING_NEXT else 2)


def load_tool_view(path: Path = TOOL_VIEW) -> dict | None:
    """{"mask": (H, W) bool, "tip_px": (x, y), "tip_tool_mm": (3,)} 또는 None. 가림판은 영상 원본 그대로(돌리지 않은) 픽셀이다"""
    if not Path(path).exists():
        return None
    d = json.loads(Path(path).read_text())
    from PIL import Image  # noqa: PLC0415
    m = np.array(Image.open(Path(path).parent / d["mask_png"])) > 127
    return {"mask": m, "tip_px": tuple(d["tip_px"]) if d.get("tip_px") else None,
            "tip_tool_mm": np.array(d["tip_tool_mm"], float) if d.get("tip_tool_mm") else None, "source": d.get("source")}


def tool_keep(px: np.ndarray, mask: np.ndarray | None) -> np.ndarray:
    """끝단(막대) 가림판 밖의 픽셀. 막대는 카메라와 함께 움직여 모든 영상의 같은 자리에 찍힌다(가짜 대응점, 레이저 점과 같다)"""
    if mask is None:
        return np.ones(len(px), bool)
    u = np.clip(np.round(px).astype(int), 0, [mask.shape[1] - 1, mask.shape[0] - 1])
    return ~mask[u[:, 1], u[:, 0]]


def tip_in_chain_camera(tip_tool_mm, chain: Path | None = None) -> np.ndarray:
    """끝단 좌표(mm)의 점 → 사슬(arm_chain.json)의 카메라 좌표(OpenCV 축, mm). 카메라와 끝단은 같은 몸에 붙어 있어 상수다"""
    c = json.loads(Path(chain or (HERE / "arm_chain.json")).read_text())["camera"]
    w, x, y, z = c["quat_wxyz"]
    R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                  [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                  [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])
    gl = R.T @ (np.asarray(tip_tool_mm, float) - np.array(c["pos"], float) * 1000.0)
    return np.array([gl[0], -gl[1], -gl[2]])


def tip_residual(rig: "Rig", p: np.ndarray, tip: dict) -> np.ndarray:
    """끝단 끝이 영상의 그 픽셀에 찍혀야 한다(장착 값 6개 + 초점거리·휨이 정한다). tip = {"px", "P"(사슬 카메라 좌표)}"""
    Rd = rig.roll() @ rodrigues(p[2:5])
    Pc = Rd.T @ (tip["P"] - p[5:8])
    if Pc[2] <= 1.0:
        return np.array([1e3, 1e3])
    return rig.project(Pc[None], p)[0] - np.asarray(tip["px"], float)
PARAMS = ("lift_deg", "elbow_deg", "rx_deg", "ry_deg", "rz_deg", "tx_mm", "ty_mm", "tz_mm", "log_f", "k1")
SIGMA = np.array([6.0, 6.0, 10.0, 10.0, 10.0, 25.0, 25.0, 25.0, 0.35, 0.15])  # 약한 사전값(관측이 못 정하는 방향만 잡는다)
TABLE_SIGMA_MM = 1.5  # 작업대 점의 높이 오차 1.5mm를 대응점 1px 오차와 같은 무게로 본다


def rodrigues(r_deg) -> np.ndarray:
    r = np.radians(np.asarray(r_deg, float))
    th = float(np.linalg.norm(r))
    if th < 1e-12:
        return np.eye(3)
    k = r / th
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + math.sin(th) * K + (1 - math.cos(th)) * K @ K


@dataclass
class Rig:
    """팔 + 손목 카메라. 보정 값 p(PARAMS 순서)를 더한 카메라 자세와 안쪽 값"""
    arm: Arm = field(default_factory=Arm)
    roll_deg: float = 0.0          # 실물 카메라는 광축 둘레로 180° 돌아 달렸다(real_camera.json)
    f0: float = 640.0              # 초점거리 첫 값(px, 영상 너비 기준)
    size: tuple[int, int] = (960, 600)
    p: np.ndarray = field(default_factory=lambda: np.zeros(len(PARAMS)))

    def roll(self) -> np.ndarray:
        c, s = math.cos(math.radians(self.roll_deg)), math.sin(math.radians(self.roll_deg))
        return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])

    def pose(self, joints_deg: dict, p: np.ndarray | None = None) -> np.ndarray:
        """카메라→밑동 4×4(OpenCV 축, mm)"""
        p = self.p if p is None else p
        q = dict(joints_deg)
        q["shoulder_lift"] = q["shoulder_lift"] + p[0]
        q["elbow_flex"] = q["elbow_flex"] + p[1]
        T = self.arm.camera_from_deg(q).copy()
        T[:3, 3] *= 1000.0
        D = np.eye(4)
        D[:3, :3] = self.roll() @ rodrigues(p[2:5])
        D[:3, 3] = p[5:8]
        return T @ D

    def f(self, p: np.ndarray | None = None) -> float:
        p = self.p if p is None else p
        return self.f0 * math.exp(float(p[8]))

    def K(self, p: np.ndarray | None = None) -> np.ndarray:
        f = self.f(p)
        return np.array([[f, 0, self.size[0] / 2.0], [0, f, self.size[1] / 2.0], [0, 0, 1.0]])

    def rays(self, px: np.ndarray, p: np.ndarray | None = None) -> np.ndarray:
        """픽셀 (N, 2) → 카메라 좌표 빛줄기 (N, 3), z=1. 렌즈 휨은 x_u = x_d(1 + k1 r²)"""
        p = self.p if p is None else p
        f = self.f(p)
        x = (np.asarray(px, float) - np.array([self.size[0] / 2.0, self.size[1] / 2.0])) / f
        x = x * (1.0 + p[9] * (x ** 2).sum(-1, keepdims=True))
        return np.concatenate([x, np.ones((len(x), 1))], 1)

    def project(self, Pc: np.ndarray, p: np.ndarray | None = None) -> np.ndarray:
        """카메라 좌표 점 (N, 3) → 픽셀(휜 영상). 휨의 역은 몇 번 되풀이로 푼다"""
        p = self.p if p is None else p
        xu = Pc[:, :2] / Pc[:, 2:3]
        xd = xu.copy()
        for _ in range(6):
            xd = xu / (1.0 + p[9] * (xd ** 2).sum(-1, keepdims=True))
        return xd * self.f(p) + np.array([self.size[0] / 2.0, self.size[1] / 2.0])

    def to_json(self) -> dict:
        return {"params": dict(zip(PARAMS, (round(float(v), 5) for v in self.p))), "f_px": round(self.f(), 2), "f0_px": self.f0,
                "roll_deg": self.roll_deg, "frame_size": list(self.size)}

    @classmethod
    def from_json(cls, d: dict, arm: Arm | None = None) -> "Rig":
        return cls(arm=arm or Arm(), roll_deg=float(d.get("roll_deg", 0.0)), f0=float(d.get("f0_px", 640.0)),
                   size=tuple(d.get("frame_size", (960, 600))), p=np.array([d["params"][k] for k in PARAMS], float))

# 이웃 줄(카메라 기울기가 가까운 줄끼리 짝짓는다). high는 far 옆, up은 far(20° 아래 ↔ 13° 위) 옆이다


# ── 시점·쌍 ──
def load_frames(scan: Path, decode: bool = True) -> list[dict]:
    """둘러보기 폴더 → 고리(near·mid·far) 시점들. 시작 자세(작업물 바로 위 44mm, 흐리다)는 뺀다"""
    out = []
    for ln in (Path(scan) / "views.jsonl").read_text().splitlines():
        v = json.loads(ln)
        if v.get("ring") not in RINGS:
            continue
        f = {"seq": int(v["seq"]), "ring": v["ring"], "joints_deg": v["joints_deg"], "laser_px": v.get("laser_px"),
             "laser": v.get("laser", "always_on"), "path": Path(scan) / f"{int(v['seq']):03d}.jpg", "camera": v.get("camera")}
        if decode:
            from PIL import Image
            f["rgb"] = np.array(Image.open(f["path"]).convert("RGB"))
        out.append(f)
    return out


def pair_list(frames: list[dict], max_pan: float = 20.0) -> list[tuple[int, int]]:
    """맞춰 볼 쌍(frames의 번호): 같은 고리에서 밑동이 max_pan 안, 이웃 고리에서 밑동이 10° 안"""
    out = []
    for i, a in enumerate(frames):
        for j in range(i + 1, len(frames)):
            b = frames[j]
            dp = abs(a["joints_deg"]["shoulder_pan"] - b["joints_deg"]["shoulder_pan"])
            dr = ring_gap(a["ring"], b["ring"])
            # 여유 4°: 지나며 찍은 시점(ADR 0032)은 밑동 각이 10° 눈금에서 벗어난다(고른 영상 0.5° + 시각 차이를 풀기 전 1~2°,
            # 줄마다 도는 방향이 반대라 줄 사이는 그 두 배). 서서 찍은 시점은 눈금 그대로라 달라지지 않는다
            if (dr == 0 and 1.0 < dp <= max_pan + 4.0) or (dr == 1 and dp <= 14.0):
                out.append((i, j))
    return out


def laser_keep(px: np.ndarray, spot, r: float = 30.0) -> np.ndarray:
    """레이저 점 둘레가 아닌 픽셀. 점은 카메라와 함께 움직여 두 영상의 같은 픽셀에 찍힌다(가짜 대응점)"""
    if spot is None:
        return np.ones(len(px), bool)
    return np.hypot(px[:, 0] - spot[0], px[:, 1] - spot[1]) > r


class RoMa:
    """RoMa v2(Spark). __call__(A, B) → A 픽셀, B 픽셀, 믿음(0~1). 영상은 (H, W, 3) uint8"""

    def __init__(self, setting: str = "base"):
        import torch
        from romav2 import RoMaV2
        self.torch = torch
        self.m = RoMaV2(RoMaV2.Cfg(setting=setting)).cuda().eval()
        if RECON_OPT & {"compile", "compile_roma"}:  # 같은 영상 크기만 들어온다: 한 번 컴파일하면 끝(첫 쌍이 수십 초 더 걸린다). 1.89배, 흐름 차이 0.07px
            self.m.compile(dynamic=False)

    def __call__(self, A: np.ndarray, B: np.ndarray, stride: int = 4) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        h, w = A.shape[:2]
        p = self.m.match(A, B)
        warp = p["warp_AB"][0].float()
        conf = p["overlap_AB"][0].float().reshape(warp.shape[0], warp.shape[1])
        H, W = conf.shape
        ys, xs = self.torch.meshgrid(self.torch.arange(stride // 2, H, stride), self.torch.arange(stride // 2, W, stride), indexing="ij")
        xa = self.torch.stack([(xs.float() + 0.5) / W * w, (ys.float() + 0.5) / H * h], -1).reshape(-1, 2)
        wb = warp[ys, xs].reshape(-1, 2)
        xb = self.torch.stack([(wb[:, 0] + 1) / 2 * w, (wb[:, 1] + 1) / 2 * h], -1)
        return xa.cpu().numpy(), xb.cpu().numpy(), conf[ys, xs].reshape(-1).cpu().numpy()


def match_pair(fa: dict, fb: dict, matcher, min_conf: float = 0.3) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """두 시점의 대응점(A 픽셀, B 픽셀, 믿음). matcher는 영상 둘을 받거나(RoMa), 시점 둘을 받는다(pair: 가상 팔 Mock).
    화면 밖으로 나간 점과 레이저 점 둘레는 버린다"""
    xa, xb, c = matcher.pair(fa, fb) if hasattr(matcher, "pair") else matcher(fa["rgb"], fb["rgb"])
    h, w = fa["rgb"].shape[:2]
    keep = (c > min_conf) & (xb[:, 0] > 2) & (xb[:, 0] < w - 2) & (xb[:, 1] > 2) & (xb[:, 1] < h - 2)
    keep &= laser_keep(xa, fa.get("laser_px") if fa.get("laser") != "off" else None)
    keep &= laser_keep(xb, fb.get("laser_px") if fb.get("laser") != "off" else None)
    keep &= tool_keep(xa, fa.get("tool_mask")) & tool_keep(xb, fb.get("tool_mask"))
    return xa[keep].astype(np.float32), xb[keep].astype(np.float32), c[keep].astype(np.float32)


def match_all(frames: list[dict], pairs: list[tuple[int, int]], matcher, min_conf: float = 0.3, log=print) -> dict:
    out = {}
    for n, (i, j) in enumerate(pairs):
        out[(i, j)] = match_pair(frames[i], frames[j], matcher, min_conf)
        if n % 20 == 0:
            log(f"대응점 {n + 1}/{len(pairs)}: 시점 {frames[i]['seq']}↔{frames[j]['seq']} {len(out[(i, j)][0])}개")
    return out


def save_matches(path: Path, frames: list[dict], M: dict) -> None:
    arr = {}
    for (i, j), (xa, xb, c) in M.items():
        arr[f"{frames[i]['seq']}_{frames[j]['seq']}"] = np.concatenate([xa, xb, c[:, None]], 1).astype(np.float32)
    np.savez_compressed(path, **arr)


def load_matches(path: Path, frames: list[dict]) -> dict:
    idx = {f["seq"]: k for k, f in enumerate(frames)}
    out = {}
    with np.load(path) as z:
        for key in z.files:
            a, b = (int(v) for v in key.split("_"))
            if a in idx and b in idx:
                m = z[key]
                out[(idx[a], idx[b])] = (m[:, :2], m[:, 2:4], m[:, 4])
    return out


# ── 보정: 대응점의 에피폴라 오차 ──
def sampson_px(rig: Rig, p: np.ndarray, Ta: np.ndarray, Tb: np.ndarray, xa: np.ndarray, xb: np.ndarray) -> np.ndarray:
    """두 시점 자세에서 대응점이 에피폴라 선에서 벗어난 거리(px, 부호 있음)"""
    Tab = np.linalg.inv(Tb) @ Ta  # A 카메라 좌표 → B 카메라 좌표
    R, t = Tab[:3, :3], Tab[:3, 3]
    n = np.linalg.norm(t)
    if n < 1e-9:
        return np.zeros(len(xa))
    t = t / n
    E = np.array([[0, -t[2], t[1]], [t[2], 0, -t[0]], [-t[1], t[0], 0]]) @ R
    ra, rb = rig.rays(xa, p), rig.rays(xb, p)
    Ea, Etb = ra @ E.T, rb @ E
    num = (rb * Ea).sum(1)
    den = np.sqrt(Ea[:, 0] ** 2 + Ea[:, 1] ** 2 + Etb[:, 0] ** 2 + Etb[:, 1] ** 2) + 1e-12
    return num / den * rig.f(p)


def shifted(f: dict, dt_ms: float) -> dict:
    """움직이며 찍은 시점의 관절 각을 dt만큼 옮긴 값(읽은 값 + 빠르기 × dt). 서서 찍은 시점은 그대로"""
    r = f.get("rate")
    q = f.get("joints_read") or f["joints_deg"]
    if not r:
        return dict(q)
    return {k: float(v) + float(r.get(k, 0.0)) * dt_ms / 1000.0 for k, v in q.items()}


def time_offset(rig: Rig, frames: list[dict], M: dict, span_ms: float = 150.0, per_pair: int = 150, need: float = 0.9,
                curve: bool = False) -> tuple[float | None, dict]:
    """움직이며 찍은 시점(ADR 0032)에서 영상이 찍힌 때와 관절 각을 읽은 때의 차이 dt(ms)를 푼다.
    왜: 팔은 영상이 도착한 때의 관절 각을 싣는다. 영상은 그보다 수십 ms 먼저 찍혔다(카메라 노출·USB·버퍼).
        밑동이 15°/s로 돌면 50ms가 0.75°이고, 줄마다 도는 방향이 반대라 줄 사이가 그 두 배(1.5°) 어긋난다.
    어떻게: 관절 각(dt) = 읽은 값 + 빠르기 × dt 로 놓고, 대응점의 에피폴라 오차(중앙값)가 가장 작은 dt를 찾는다(10ms 눈금 → 1ms 눈금).
        같은 줄의 두 시점은 같은 빠르기로 돌아 dt가 둘을 함께 돌릴 뿐이다(에피폴라 오차가 그대로) → 빠르기가 다른 쌍
        (줄이 다르거나 한쪽이 서서 찍었다)만 쓴다. 그런 쌍이 모자라거나 오차가 need 배 아래로 줄지 않으면 0으로 둔다.
    돌려주는 값: (dt_ms 또는 None(움직인 시점이 없다), 보고). 고친 관절 각은 shifted(f, dt)"""
    mov = [i for i, f in enumerate(frames) if f.get("rate")]
    if len(mov) < 3:
        return None, {"moving_views": len(mov)}
    rate = np.array([[float((f.get("rate") or {}).get(k, 0.0)) for k in sorted(f["joints_deg"])] for f in frames])
    top = float(np.abs(rate).max())
    S = {k: v for k, v in subsample(M, per_pair, min_conf=0.5).items() if np.abs(rate[k[0]] - rate[k[1]]).max() > 0.2 * top}
    out = {"moving_views": len(mov), "pairs": len(S), "rate_deg_s": round(top, 1)}
    if len(S) < 6:
        return 0.0, dict(out, skipped="빠르기가 다른 쌍이 모자라다")

    def cost(dt):
        T = [rig.pose(shifted(f, dt)) for f in frames]
        return float(np.median(np.abs(np.concatenate([sampson_px(rig, rig.p, T[i], T[j], xa, xb) for (i, j), (xa, xb, _) in S.items()]))))

    c0 = cost(0.0)
    grid = np.arange(-span_ms, span_ms + 1, 10.0)
    c = [cost(float(d)) for d in grid]
    d1 = float(grid[int(np.argmin(c))])
    fine = np.arange(d1 - 10.0, d1 + 10.5, 1.0)
    cf = [cost(float(d)) for d in fine]
    dt, best = float(fine[int(np.argmin(cf))]), float(min(cf))
    out.update(px_before=round(c0, 2), px_after=round(best, 2))
    if curve:  # 그림용: dt마다의 에피폴라 오차
        out["curve"] = [[float(d), round(v, 3)] for d, v in zip(grid, c)]
    if best > need * c0 or abs(dt) >= span_ms:
        return 0.0, dict(out, dt_ms=0.0, skipped="오차가 줄지 않는다" if best > need * c0 else "찾는 범위 끝")
    return dt, dict(out, dt_ms=round(dt, 1), shift_deg=round(top * abs(dt) / 1000.0, 2))


def subsample(M: dict, per_pair: int = 400, min_conf: float = 0.6, seed: int = 0) -> dict:
    rng = np.random.default_rng(seed)
    out = {}
    for k, (xa, xb, c) in M.items():
        ok = np.nonzero(c >= min_conf)[0]
        if len(ok) < 30:
            continue
        pick = ok if len(ok) <= per_pair else rng.choice(ok, per_pair, replace=False)
        out[k] = (xa[pick], xb[pick], c[pick])
    return out


def residuals(p: np.ndarray, rig: Rig, frames: list[dict], S: dict, prior_w: float, table: dict | None = None,
              table_w: float = 1.0, tip: dict | None = None) -> np.ndarray:
    T = [rig.pose(f["joints_deg"], p) for f in frames]
    res = [sampson_px(rig, p, T[i], T[j], xa, xb) * np.sqrt(c) for (i, j), (xa, xb, c) in S.items()]
    if table:  # 작업대 위의 대응점: 삼각측량한 높이가 0이어야 한다(팔 밑동이 작업대에 서 있다 → 길이·기울기가 정해진다)
        old, rig.p = rig.p, p
        try:
            for (i, j), (xa, xb) in table.items():
                P, ok, _, _ = triangulate(rig, T[i], T[j], xa, xb, min_angle_deg=0.5, max_gap=1.0)
                res.append(np.where(ok, np.clip(P[:, 2], -400, 400), 0.0) * (table_w / TABLE_SIGMA_MM))
        finally:
            rig.p = old
    if tip:
        res.append(tip_residual(rig, p, tip) * float(tip.get("w", 10.0)))
    return np.concatenate(res + [prior_w * p / SIGMA])


def table_matches(rig: Rig, frames: list[dict], S: dict, max_r: float = 700.0, per_pair: int = 80, seed: int = 0) -> tuple[dict, dict]:
    """지금 보정으로 삼각측량해 가장 큰 수평 면(작업대)에 놓인 대응점만 고른다. (쌍 → (xa, xb), 면 보고)"""
    rng = np.random.default_rng(seed)
    T = [rig.pose(f["joints_deg"]) for f in frames]
    rows = []
    for k, (xa, xb, c) in S.items():
        P, ok, _, _ = triangulate(rig, T[k[0]], T[k[1]], xa, xb)
        ok &= np.hypot(P[:, 0], P[:, 1]) < max_r
        rows.append((k, xa[ok], xb[ok], P[ok]))
    allP = np.concatenate([r[3] for r in rows]) if rows else np.zeros((0, 3))
    if len(allP) < 200:
        return {}, {}
    fit = fit_plane(allP, tol=4.0, max_deg=35.0)
    if fit is None:
        return {}, {}
    n, d, inl, rms = fit
    out = {}
    for k, xa, xb, P in rows:
        on = np.nonzero(np.abs(P @ n - d) < 4.0)[0]
        if len(on) >= 8:
            pick = on if len(on) <= per_pair else rng.choice(on, per_pair, replace=False)
            out[k] = (xa[pick], xb[pick])
    return out, {"tilt_deg": round(math.degrees(math.acos(min(1.0, float(n[2])))), 2), "z_mm": round(d / float(n[2]), 1),
                 "rms_mm": round(rms, 2), "inlier": round(float(inl.mean()), 3)}


MOUNT = ("rx_deg", "ry_deg", "rz_deg", "tx_mm", "ty_mm", "tz_mm", "log_f", "k1")  # 기본으로 푸는 값: 카메라 장착·초점거리·렌즈 휨


def calibrate(rig: Rig, frames: list[dict], M: dict, free: tuple[str, ...] = MOUNT, per_pair: int = 400, f_scale: float = 1.5,
              table: bool = True, rounds: int = 3, log=print, tip: dict | None = None) -> dict:
    """에피폴라 오차가 가장 작은 보정 값. rig.p를 고쳐 쓰고 보고를 돌려준다.
    1단계: 에피폴라만. 카메라끼리의 방향·자리 비는 정해지지만 전체 길이(배율)와 밑동 기준 기울기는 정해지지 않는다
           (2026-12-08 실물: 이 단계만으로는 작업대가 밑동 아래 127mm, 연결핀 지름이 71mm로 나왔다 = 약 1.5배 부풀었다).
    2단계(table): 1단계로 찾은 작업대 면의 대응점 높이가 0이 되게 함께 맞춘다. 팔 밑동이 작업대에 서 있으니
           '작업대 = z 0'이 길이를 정한다(깊이 모델의 배율은 쓰지 않는다).
    관절 0점(lift·elbow)은 기본으로 풀지 않는다: 풀면 손목 자리가 자유로워져 길이가 통째로 정해지지 않는다
    (실물: 위팔 −71°·아래팔 +53° 같은 말이 안 되는 값으로 흘렀다). 0점은 joint_calib.json이 맡는다"""
    from scipy.optimize import least_squares

    S = subsample(M, per_pair)
    n = sum(len(v[0]) for v in S.values())
    if n < 500:
        raise RuntimeError(f"대응점이 모자라다({n}개): 시점끼리 겹치지 않거나 영상에 무늬가 없다")
    prior_w = math.sqrt(n * 1e-3)
    mask = np.array([k in free for k in PARAMS])
    p0 = rig.p.copy()

    # tip: 끝단 끝(막대 끝)의 영상 픽셀(ADR 0035). 대응점은 카메라끼리의 상대 자세만 정하지만, 끝 픽셀은 카메라가 끝단에 대해 어디를 보는지를 정한다
    tip_n = {**tip, "w": float(tip.get("w", 0.1 * math.sqrt(n)))} if tip else None

    def fun(x):
        p = p0.copy()
        p[mask] = x
        return residuals(p, rig, frames, S, prior_w, tip=tip_n)

    def med(p):
        r = residuals(p, rig, frames, S, 0.0)[:n]
        return float(np.median(np.abs(r))), float(np.percentile(np.abs(r), 90))

    before = med(p0)
    sol = least_squares(fun, p0[mask], loss="soft_l1", f_scale=f_scale, x_scale=SIGMA[mask] * 0.2, max_nfev=200)
    rig.p = p0.copy()
    rig.p[mask] = sol.x
    epi, plane0, n_table = med(rig.p), None, 0
    if table:
        # 에피폴라 항은 1단계 잔차로 무게를 굳히고(튀는 대응점은 가볍게), 작업대 항은 제곱 그대로 건다.
        # 통째로 soft_l1을 걸면 작업대가 멀리 있을 때(수십 mm) 그 항이 납작해져 엉뚱한 골로 빠졌다(2026-12-08 실물: f 1084px)
        for _ in range(rounds):
            Tm, pl = table_matches(rig, frames, S)
            plane0 = plane0 or pl
            n_table = sum(len(v[0]) for v in Tm.values())
            if n_table < 300:
                break
            tw = math.sqrt(0.5 * n / n_table)  # 작업대 항 전체가 에피폴라 항의 절반쯤 무게
            p1 = rig.p.copy()
            w_epi = 1.0 / np.sqrt(1.0 + (residuals(p1, rig, frames, S, 0.0)[:n] / f_scale) ** 2)

            def fun2(x, p1=p1, Tm=Tm, tw=tw, w_epi=w_epi):
                p = p1.copy()
                p[mask] = x
                r = residuals(p, rig, frames, S, prior_w, Tm, tw, tip=tip_n)
                r[:n] *= w_epi
                return r

            sol = least_squares(fun2, p1[mask], loss="linear", x_scale=SIGMA[mask] * 0.2, max_nfev=300)
            rig.p = p1.copy()
            rig.p[mask] = sol.x
    after = med(rig.p)
    # 얼마나 정해졌나: 야코비안의 특이값(작으면 그 방향은 사전값이 잡은 것)
    sv = np.linalg.svd(sol.jac[:n] * (SIGMA[mask] * 0.2), compute_uv=False)
    rep = {"pairs": len(S), "matches": n, "sampson_px_before": [round(v, 2) for v in before], "sampson_px_epipolar_only": [round(v, 2) for v in epi],
           "sampson_px_after": [round(v, 2) for v in after], "table_before_fix": plane0, "table_matches": n_table,
           "params": dict(zip(PARAMS, (round(float(v), 4) for v in rig.p))), "f_px": round(rig.f(), 1),
           "singular": [round(float(v), 1) for v in sv], "cost": round(float(sol.cost), 1)}
    if tip:
        rep["tip_px_err"] = [round(float(v), 1) for v in tip_residual(rig, rig.p, tip)]
    log("보정:", json.dumps(rep, ensure_ascii=False))
    return rep


# ── 시점마다 자세 다듬기 ──
VIEW_SIGMA = np.array([0.5, 0.5, 0.5, 3.0, 3.0, 3.0])  # 시점마다 풀어 주는 폭: 도, mm(서보 유격·팔 처짐이 낼 만한 크기)


def _rot_batch(r_deg: np.ndarray) -> np.ndarray:
    """회전 벡터(도) (V, 3) → 회전 행렬 (V, 3, 3)"""
    r = np.radians(np.asarray(r_deg, float))
    th = np.linalg.norm(r, axis=1)
    k = r / np.maximum(th, 1e-12)[:, None]
    K = np.zeros((len(r), 3, 3))
    K[:, 0, 1], K[:, 0, 2], K[:, 1, 0], K[:, 1, 2], K[:, 2, 0], K[:, 2, 1] = -k[:, 2], k[:, 1], k[:, 2], -k[:, 0], -k[:, 1], k[:, 0]
    s, c = np.sin(th)[:, None, None], np.cos(th)[:, None, None]
    return np.eye(3)[None] + s * K + (1 - c) * (K @ K)


def _tri_batch(Ra, oa, Rb, ob, ra, rb):
    """점마다 두 시점 자세(회전 (N,3,3)·자리 (N,3))와 빛줄기 → 가운데 점, 시차 각(rad), 두 빛줄기 길이"""
    da = np.einsum("nij,nj->ni", Ra, ra)
    db = np.einsum("nij,nj->ni", Rb, rb)
    da /= np.linalg.norm(da, axis=1, keepdims=True)
    db /= np.linalg.norm(db, axis=1, keepdims=True)
    w0 = oa - ob
    b = (da * db).sum(1)
    d, e = (da * w0).sum(1), (db * w0).sum(1)
    den = np.maximum(1.0 - b * b, 1e-9)
    sa, sb = (b * e - d) / den, (e - b * d) / den
    P = (oa + da * sa[:, None] + ob + db * sb[:, None]) / 2.0
    return P, np.arccos(np.clip(b, -1, 1)), sa, sb


def table_pick(h: np.ndarray, gate: float = 15.0, tol: float = 3.0, min_n: int = 40, rel: float = 0.3) -> np.ndarray | None:
    """한 쌍이 삼각측량한 점들의 높이 → 작업대 점(참·거짓). 작업대는 그 쌍이 본 것 가운데 **가장 낮은 넓은 면**이다
    (작업대 아래에는 아무것도 없다. 책상 밖 바닥은 수백 mm 아래라 gate 밖). 1mm 눈금 막대그림에서 가장 높은 꼭대기의 rel 넘는
    꼭대기 가운데 가장 낮은 것을 고르고, 거기서 tol mm 안의 점을 돌려준다. 없으면 None"""
    m = np.abs(h) < gate + tol
    if m.sum() < min_n:
        return None
    nb = int(2 * (gate + tol))
    hist = np.bincount(np.clip((h[m] + gate + tol).astype(int), 0, nb - 1), minlength=nb).astype(float)
    sm = hist.copy()
    sm[1:] += 0.7 * hist[:-1]
    sm[:-1] += 0.7 * hist[1:]
    sm[2:] += 0.3 * hist[:-2]
    sm[:-2] += 0.3 * hist[2:]
    peak = (sm >= np.r_[sm[1:], 0]) & (sm >= np.r_[0, sm[:-1]]) & (sm >= rel * sm.max())
    idx = np.flatnonzero(peak)
    idx = idx[(idx + 0.5 - gate - tol >= -gate) & (idx + 0.5 - gate - tol <= gate)]
    if not len(idx):
        return None
    c = idx[0] + 0.5 - gate - tol
    on = np.abs(h - c) < tol
    return on if on.sum() >= min_n else None


def fit_beam(x: np.ndarray, z: np.ndarray, f: float, scale_px: float = 1.5) -> tuple[np.ndarray, np.ndarray] | None:
    """레이저 줄기 보정. 레이저는 카메라에 고정된 직선이라, 점이 맺힌 자리(z=1 평면 좌표 x (N, 2))는 그 점까지의 카메라 깊이 z와
    x = x∞ + b / z 로 묶인다(x∞: 아주 먼 곳에서 맺히는 자리, b: 카메라에서 줄기까지의 간격 mm).
    돌려주는 값: (x∞ (2,), b (2,)), 잔차(px, N) 또는 None"""
    if len(z) < 6 or np.ptp(1.0 / z) < 5e-4:  # 깊이가 한 가지뿐이면 x∞와 b를 가를 수 없다
        return None
    A = np.c_[np.ones(len(z)), 1.0 / z]
    w = np.ones(len(z))
    for _ in range(6):
        c = np.linalg.lstsq(A * w[:, None], x * w[:, None], rcond=None)[0]
        r = np.linalg.norm(x - A @ c, axis=1) * f
        w = 1.0 / np.sqrt(1.0 + (r / scale_px) ** 2)
    return (c[0], c[1]), r


def beam_depth(x: np.ndarray, beam: tuple[np.ndarray, np.ndarray]) -> np.ndarray:
    """레이저 점이 맺힌 자리(z=1 평면 좌표) → 그 점까지의 카메라 깊이(mm)"""
    x0, b = beam
    B = float(np.linalg.norm(b))
    s = (x - x0) @ (b / B)
    return B / np.maximum(s, 1e-9)


def _one_blas_thread():
    """이 블록 안에서 BLAS를 한 스레드로. threadpoolctl이 없으면 아무 일도 하지 않는다"""
    try:
        from threadpoolctl import threadpool_limits
        return threadpool_limits(limits=1, user_api="blas")
    except Exception:  # noqa: BLE001
        from contextlib import nullcontext
        return nullcontext()


def refine_views(rig: Rig, frames: list[dict], M: dict, per_pair: int = 150, table: bool = True, rounds: int = 2,
                 sigma: np.ndarray = VIEW_SIGMA, f_scale: float = 1.5, hold: set | None = None, max_nfev: int = 25,
                 plane: tuple[np.ndarray, float] | None = None, not_table: dict | None = None, prior: float = 1.0,
                 zone: tuple[float, float, float] | None = (700.0, -80.0, 500.0), tol: float = 1e-4,
                 laser: bool = True, log=print) -> tuple[list[np.ndarray], dict]:
    """시점마다 카메라 자세를 조금씩 고친다(묶음 조정). 돌려주는 값: 고친 자세들(카메라→밑동 4×4), 보고.
    왜: 장착 값 8개(calibrate)는 모든 시점에 같은 오차만 잡는다. 실물 팔은 서보 유격·처짐으로 시점마다 0.몇 도씩 따로 틀어져,
        쌍마다 삼각측량한 작업대가 통째로 ±5~8mm 떠 있었다(밑동 450mm 너머. 쌍 안의 흩어짐은 3mm).
    푸는 값: 시점마다 6개(카메라 좌표의 작은 회전 3 + 옮김 3). 관절 자세에서 sigma 넘게 벗어나지 못하게 잡는다.
    맞추는 것: ① 대응점이 에피폴라 선에 놓인다(px) ② 작업대 위의 대응점은 삼각측량한 높이가 0이다(mm ÷ 그 점의 깊이 오차).
        같은 고리의 이웃 시점은 처짐이 같아 ①로는 보이지 않는다 → ②가 잡는다.
    작업대 점 고르기(쌍마다): 삼각측량한 높이의 가장 낮은 넓은 꼭대기(table_pick). 문턱은 밑동에서 멀수록 넓다(6mm + 거리의 1.2%).
        not_table(시점 번호 → 참·거짓 영상): 물체로 찾은 픽셀. 그 픽셀의 대응점은 작업대 후보에서 뺀다
        (낮고 넓은 물체를 작업대로 끌어내리지 않게. 예: 핀 옆 칸막이의 검은 받침, 높이 9mm).
    laser: 시점에 레이저 점(laser_px)이 있으면 ③ '레이저 점은 작업대 위에 있다'를 더한다(점이 물체 위가 아닐 때만).
        레이저 줄기는 이 둘러보기로 보정한다(fit_beam: 지금 자세에서 점이 작업대와 만나는 깊이 ↔ 점이 맺힌 자리).
        그러면 점의 자리가 곧 '작업대까지의 거리'다(가까운 고리 1mm, 가운데 고리 2.4mm). 대응점이 없는 흰 종이 위에서도 선다.
        ①은 높이 방향을 못 잡고 ②는 무늬가 있어야 한다 → 흰 종이 위의 핀을 보는 가까운 시점은 ③이 유일한 높이 근거다.
    zone(밑동에서의 반경, 가장 낮은 높이, 가장 높은 높이 mm): 관절 자세로 삼각측량한 점이 이 안에 드는 대응점만 쓴다.
        책상 밖 바닥·의자(1m 아래)는 지도에 들어가지 않는데, 되풀이 무늬(카펫·의자 그물)의 틀린 짝으로 자세를 끌고 간다
        (실물: 책상 끝을 보는 가까운 고리 시점들이 그 탓에 책상 가장자리를 +12mm 띄웠다).
    hold: 맞추기에 쓰지 않을 쌍(검증용)"""
    from scipy.optimize import least_squares
    from scipy.sparse import coo_matrix

    t0 = time.time()
    V = len(frames)
    T0 = [rig.pose(f["joints_deg"]) for f in frames]
    R0, o0 = np.stack([T[:3, :3] for T in T0]), np.stack([T[:3, 3] for T in T0])
    S = {k: v for k, v in subsample(M, per_pair, min_conf=0.5).items() if not (hold and k in hold)}
    if len(S) < V // 2:
        return T0, {"skipped": "쌍이 모자라다"}
    ia = np.concatenate([np.full(len(v[0]), k[0]) for k, v in S.items()])
    ib = np.concatenate([np.full(len(v[0]), k[1]) for k, v in S.items()])
    pk = np.concatenate([np.full(len(v[0]), n) for n, v in enumerate(S.values())])
    pa, pb = np.array([k[0] for k in S]), np.array([k[1] for k in S])
    ra = rig.rays(np.concatenate([v[0] for v in S.values()]))
    rb = rig.rays(np.concatenate([v[1] for v in S.values()]))
    conf = np.sqrt(np.concatenate([v[2] for v in S.values()]))
    f = rig.f()
    n = len(ia)
    free = np.ones(n, bool)  # 작업대 후보가 될 수 있나: 두 영상 어디서도 물체 픽셀이 아니다
    if not_table:
        Wd, Hd = rig.size
        xs_a = np.concatenate([v[0] for v in S.values()])
        xs_b = np.concatenate([v[1] for v in S.values()])
        for vi, mk in not_table.items():
            for idx, xs in ((ia, xs_a), (ib, xs_b)):
                m = np.flatnonzero(idx == vi)
                if len(m):
                    u = np.clip(np.round(xs[m]).astype(int), 0, [Wd - 1, Hd - 1])
                    free[m[mk[u[:, 1], u[:, 0]]]] = False

    def poses(x):
        d = x.reshape(V, 6) * sigma
        return R0 @ _rot_batch(d[:, :3]), o0 + np.einsum("vij,vj->vi", R0, d[:, 3:])

    def epi(R, o):
        Rab = np.einsum("pji,pjk->pik", R[pb], R[pa])                    # Rb^T Ra
        t = np.einsum("pji,pj->pi", R[pb], o[pa] - o[pb])
        t = t / np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9)
        X = np.zeros((len(pa), 3, 3))
        X[:, 0, 1], X[:, 0, 2], X[:, 1, 0], X[:, 1, 2], X[:, 2, 0], X[:, 2, 1] = -t[:, 2], t[:, 1], t[:, 2], -t[:, 0], -t[:, 1], t[:, 0]
        E = X @ Rab
        Ea = np.einsum("nij,nj->ni", E[pk], ra)
        Etb = np.einsum("nji,nj->ni", E[pk], rb)
        return (rb * Ea).sum(1) / (np.sqrt(Ea[:, 0] ** 2 + Ea[:, 1] ** 2 + Etb[:, 0] ** 2 + Etb[:, 1] ** 2) + 1e-12) * f

    def heights(R, o, sel=slice(None)):
        P, ang, sa, sb = _tri_batch(R[ia[sel]], o[ia[sel]], R[ib[sel]], o[ib[sel]], ra[sel], rb[sel])
        return P @ pn - pd, ang, sa, sb, P

    # 레이저 점: 시점 번호, 맺힌 자리(z=1 빛줄기), 물체 픽셀이 아닌가
    lz = [(i, fr["laser_px"]) for i, fr in enumerate(frames) if laser and fr.get("laser_px") and fr.get("laser") != "off"]
    li = np.array([i for i, _ in lz], int)
    lr = rig.rays(np.array([q for _, q in lz], float)) if lz else np.zeros((0, 3))
    lfree = np.ones(len(lz), bool)
    if not_table:
        Wd, Hd = rig.size
        for k, (i, q) in enumerate(lz):
            if i in not_table:
                lfree[k] = not not_table[i][int(np.clip(round(q[1]), 0, Hd - 1)), int(np.clip(round(q[0]), 0, Wd - 1))]

    def laser_plane(R, o):
        """레이저 점의 빛줄기가 작업대 면과 만나는 카메라 깊이(mm)"""
        d = np.einsum("nij,nj->ni", R[li], lr)
        return (pd - o[li] @ pn) / np.minimum(d @ pn, -1e-6)

    def laser_height(R, o, sel, zl):
        return (o[li[sel]] + np.einsum("nij,nj->ni", R[li[sel]], lr[sel]) * zl[:, None]) @ pn - pd

    x = np.zeros(V * 6)
    R, o = poses(x)
    e0 = epi(R, o)
    inz = np.ones(n, bool)
    if zone is not None:
        P0, a0, s0a, s0b = _tri_batch(R[ia], o[ia], R[ib], o[ib], ra, rb)
        inz = (s0a > 5) & (s0b > 5) & (np.hypot(P0[:, 0], P0[:, 1]) < zone[0]) & (P0[:, 2] > zone[1]) & (P0[:, 2] < zone[2])
        conf = conf * inz
    rep_zone = round(float(inz.mean()), 3)
    rep = {"views": V, "pairs": len(S), "matches": n, "in_zone": rep_zone, "sampson_px_before": round(float(np.median(np.abs(e0[inz]))), 2)}
    prior_w = prior * math.sqrt(n * 1e-3)
    rows_e = np.arange(n)
    for rnd in range(max(1, rounds)):
        R, o = poses(x)
        w_e = conf / np.sqrt(1.0 + (epi(R, o) / f_scale) ** 2)
        ti = np.zeros(0, int)
        if table:
            if plane is None or rnd > 0:  # 작업대 면: 지금 자세로 삼각측량한 점의 가장 큰 수평 면
                Pall, ang, sa, sb = _tri_batch(R[ia], o[ia], R[ib], o[ib], ra, rb)
                okp = inz & (sa > 5) & (sb > 5) & (ang > math.radians(1.5)) & (np.hypot(Pall[:, 0], Pall[:, 1]) < 700)
                fit = fit_plane(Pall[okp], tol=4.0, max_deg=35.0) if okp.sum() >= 200 else None
                if fit is not None:
                    plane = (fit[0], float(fit[1]))
            if plane is not None:
                pn, pd = plane
                h, ang, sa, sb, Pb = heights(R, o)
                good = inz & (sa > 5) & (sb > 5) & (ang > math.radians(0.8)) & free
                dist = np.hypot(Pb[:, 0], Pb[:, 1])
                pick = np.zeros(n, bool)
                for k in range(len(S)):
                    m = good & (pk == k)
                    on = table_pick(h[m], gate=6.0 + 0.012 * float(np.median(dist[m]))) if m.sum() >= 40 else None
                    if on is not None:
                        pick[np.flatnonzero(m)[on]] = True
                ti = np.flatnonzero(pick)
                if len(ti) >= 300:
                    zc = np.minimum(sa[ti], sb[ti])
                    w_t = 1.0 / np.maximum(zc * (0.7 / f) / np.maximum(ang[ti], 1e-3), TABLE_SIGMA_MM)
                    w_t *= math.sqrt(0.5 * float((w_e ** 2).sum()) / max(float((w_t ** 2).sum()), 1e-9))
                    rep.setdefault("table_before_mm", [round(float(v), 1) for v in np.percentile(h[ti], [10, 50, 90])])
                else:
                    ti = np.zeros(0, int)

        ls, zl, w_l = np.zeros(0, int), np.zeros(0), np.zeros(0)
        if len(lz) and plane is not None:
            pn, pd = plane
            tz = laser_plane(R, o)
            cand = lfree & (tz > 30) & (tz < 450)  # 먼 고리는 점이 흐리고 깊이 오차가 크다(5mm~)
            fb = fit_beam(lr[cand, :2], tz[cand], f) if cand.sum() >= 6 else None
            if fb is not None:
                beam, _ = fb
                z_all = beam_depth(lr[:, :2], beam)
                ls = np.flatnonzero(cand & (np.abs(z_all - tz) < 8.0))  # 8mm 넘게 다르면 점이 물체 위에 있다
                zl = z_all[ls]
                B = float(np.linalg.norm(beam[1]))
                w_l = prior_w / np.maximum(zl ** 2 * (0.5 / f) / B, 0.7)
                rep["laser"] = {"views": int(len(ls)), "of": int(len(lz)), "baseline_mm": round(B, 1),
                                "x_inf_px": [round(float(v) * f + c0, 1) for v, c0 in zip(beam[0], (rig.size[0] / 2.0, rig.size[1] / 2.0))]}
                rep.setdefault("laser_gap_before_mm", [round(float(v), 1) for v in np.percentile(np.abs(z_all[ls] - tz[ls]), [50, 90])])
        def fun(x, w_e=w_e, ti=ti, ls=ls, zl=zl, w_l=w_l):
            R, o = poses(x)
            out = [epi(R, o) * w_e]
            if len(ti):
                ht = heights(R, o, ti)[0]
                out.append(np.clip(ht, -40, 40) * w_t)
            if len(ls):
                out.append(laser_height(R, o, ls, zl) * w_l)
            out.append(prior_w * x)
            return np.concatenate(out)

        cols6 = np.arange(6)
        rr = [np.repeat(rows_e, 12), np.repeat(n + np.arange(len(ti)), 12), np.repeat(n + len(ti) + np.arange(len(ls)), 6)]
        cc = [np.concatenate([ia[:, None] * 6 + cols6, ib[:, None] * 6 + cols6], 1).ravel(),
              np.concatenate([ia[ti][:, None] * 6 + cols6, ib[ti][:, None] * 6 + cols6], 1).ravel(),
              (li[ls][:, None] * 6 + cols6).ravel()]
        rr.append(n + len(ti) + len(ls) + np.arange(V * 6))
        cc.append(np.arange(V * 6))
        rr, cc = np.concatenate(rr), np.concatenate(cc)
        Sp = coo_matrix((np.ones(len(rr), np.int8), (rr, cc)), shape=(n + len(ti) + len(ls) + V * 6, V * 6)).tocsr()
        with _one_blas_thread():  # 드문 풀이(lsmr)의 짧은 벡터 연산은 스레드를 나누면 느려진다(Spark 20코어: 6.3초 → 2.0초)
            sol = least_squares(fun, x, jac_sparsity=Sp, method="trf", loss="linear", x_scale=1.0, max_nfev=max_nfev, ftol=tol, xtol=tol)
        rep.setdefault("nfev", []).append(int(sol.nfev))
        x = sol.x
    R, o = poses(x)
    d = x.reshape(V, 6) * sigma
    rep["sampson_px_after"] = round(float(np.median(np.abs(epi(R, o)[inz]))), 2)
    if table and plane is not None and len(ti):
        pn, pd = plane
        rep["table_after_mm"] = [round(float(v), 1) for v in np.percentile(heights(R, o, ti)[0], [10, 50, 90])]
        rep["table_matches"] = int(len(ti))
    if len(ls):
        rep["laser_gap_after_mm"] = [round(float(v), 1) for v in np.percentile(np.abs(zl - laser_plane(R, o)[ls]), [50, 90])]
    rep["rot_deg"] = [round(float(v), 2) for v in np.percentile(np.linalg.norm(d[:, :3], axis=1), [50, 90, 100])]
    rep["shift_mm"] = [round(float(v), 1) for v in np.percentile(np.linalg.norm(d[:, 3:], axis=1), [50, 90, 100])]
    rep["seconds"] = round(time.time() - t0, 1)
    out = []
    for i in range(V):
        T = np.eye(4)
        T[:3, :3], T[:3, 3] = R[i], o[i]
        out.append(T)
    log("시점 자세 다듬기:", json.dumps(rep, ensure_ascii=False))
    return out, rep


# ── 삼각측량 ──
def triangulate(rig: Rig, Ta: np.ndarray, Tb: np.ndarray, xa: np.ndarray, xb: np.ndarray,
                min_angle_deg: float = 1.5, max_gap: float = 0.012) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """대응점 → 밑동 좌표 점(mm). 두 빛줄기의 가장 가까운 두 점 사이 가운데.
    돌려주는 값: 점 (N, 3), 쓸 수 있나 (N,), A에서의 깊이(카메라 z, mm), 시차 각(도)"""
    da = rig.rays(xa) @ Ta[:3, :3].T
    db = rig.rays(xb) @ Tb[:3, :3].T
    za_scale, zb_scale = np.linalg.norm(da, axis=1), np.linalg.norm(db, axis=1)
    da, db = da / za_scale[:, None], db / zb_scale[:, None]
    oa, ob = Ta[:3, 3], Tb[:3, 3]
    w0 = oa - ob
    b = (da * db).sum(1)
    d, e = da @ w0, db @ w0
    den = 1.0 - b * b
    ok = den > 1e-9
    den = np.where(ok, den, 1.0)
    sa = (b * e - d) / den
    sb = (e - b * d) / den
    Pa, Pb = oa + da * sa[:, None], ob + db * sb[:, None]
    gap = np.linalg.norm(Pa - Pb, axis=1)
    ang = np.degrees(np.arccos(np.clip(b, -1, 1)))
    ok &= (sa > 5) & (sb > 5) & (ang > min_angle_deg) & (gap < max_gap * np.minimum(sa, sb) + 0.5)
    return (Pa + Pb) / 2.0, ok, sa / za_scale, ang


def fit_plane(P: np.ndarray, tol: float = 3.0, iters: int = 500, seed: int = 0, up=(0.0, 0.0, 1.0), max_deg: float = 25.0):
    """가장 큰 평면(법선이 up에서 max_deg 안): (법선, 거리 d: n·x = d, 맞은 점 마스크, 맞은 점의 RMS mm) 또는 None"""
    rng = np.random.default_rng(seed)
    sub = P if len(P) <= 30000 else P[rng.choice(len(P), 30000, replace=False)]
    up = np.asarray(up, float)
    best, cnt = None, -1
    cmin = math.cos(math.radians(max_deg))
    for _ in range(iters):
        a, b, c = sub[rng.choice(len(sub), 3, replace=False)]
        n = np.cross(b - a, c - a)
        nn = np.linalg.norm(n)
        if nn < 1e-9:
            continue
        n = n / nn
        if n @ up < 0:
            n = -n
        if n @ up < cmin:
            continue
        k = int((np.abs(sub @ n - n @ a) < tol).sum())
        if k > cnt:
            best, cnt = (n, float(n @ a)), k
    if best is None:
        return None
    inl = np.abs(P @ best[0] - best[1]) < tol
    Q = P[inl]
    c = Q.mean(0)
    n = np.linalg.svd(Q - c, full_matrices=False)[2][2]
    if n @ up < 0:
        n = -n
    d = float(n @ c)
    inl = np.abs(P @ n - d) < tol
    return n, d, inl, float(np.sqrt(np.mean((P[inl] @ n - d) ** 2)))


def cloud(rig: Rig, frames: list[dict], M: dict, min_conf: float = 0.5) -> dict:
    """모든 쌍을 삼각측량: 점(밑동 mm)·색·어느 시점의 어느 픽셀인지·깊이"""
    T = [rig.pose(f["joints_deg"]) for f in frames]
    P, C, V, X, Z, A = [], [], [], [], [], []
    for (i, j), (xa, xb, c) in M.items():
        s = sampson_px(rig, rig.p, T[i], T[j], xa, xb)
        keep = (c >= min_conf) & (np.abs(s) < 2.0)
        if keep.sum() < 20:
            continue
        p3, ok, za, ang = triangulate(rig, T[i], T[j], xa[keep], xb[keep])
        if ok.sum() < 10:
            continue
        px = xa[keep][ok]
        P.append(p3[ok])
        Z.append(za[ok])
        A.append(ang[ok])
        X.append(px)
        V.append(np.full(int(ok.sum()), i, np.int32))
        if "rgb" in frames[i]:
            u = np.clip(np.round(px).astype(int), 0, [rig.size[0] - 1, rig.size[1] - 1])
            C.append(frames[i]["rgb"][u[:, 1], u[:, 0]])
    if not P:
        return {"P": np.zeros((0, 3)), "C": np.zeros((0, 3), np.uint8), "view": np.zeros(0, np.int32), "px": np.zeros((0, 2)),
                "z": np.zeros(0), "angle": np.zeros(0), "T": T}
    return {"P": np.concatenate(P), "C": np.concatenate(C) if C else np.zeros((0, 3), np.uint8), "view": np.concatenate(V),
            "px": np.concatenate(X), "z": np.concatenate(Z), "angle": np.concatenate(A), "T": T}


def real_rig(scan: Path | None = None) -> Rig:
    """실물 팔: 카메라 180° 돌림 + (있으면) 맞춰 둔 보정 값"""
    if scan is not None and (Path(scan) / "calib.json").exists():
        return Rig.from_json(json.loads((Path(scan) / "calib.json").read_text()))
    if ARM_CALIB.exists():
        return Rig.from_json(json.loads(ARM_CALIB.read_text()))
    roll = 0.0
    rc = HERE / "real_camera.json"
    if rc.exists():
        roll = float(json.loads(rc.read_text()).get("roll_deg", 0.0))
    return Rig(roll_deg=roll)


def main() -> None:
    ap = argparse.ArgumentParser(description="둘러보기 지도 2판: 대응점·보정·삼각측량")
    ap.add_argument("cmd", choices=["match", "calib"])
    ap.add_argument("scan")
    ap.add_argument("--setting", default="base", help="RoMa v2 설정(turbo·fast·base·precise)")
    ap.add_argument("--sim", action="store_true", help="가상 팔 둘러보기(카메라 돌림 없음, 초점거리 첫 값은 모델 값)")
    ap.add_argument("--free", default=",".join(MOUNT))
    ap.add_argument("--rounds", type=int, default=3, help="작업대 맞추기 되풀이 횟수")
    ap.add_argument("--save", action="store_true", help="보정 값을 reality/arm_calib.json에 적는다")
    a = ap.parse_args()
    scan = Path(a.scan)
    frames = load_frames(scan)
    if a.cmd == "match":
        pairs = pair_list(frames)
        print(f"시점 {len(frames)}, 쌍 {len(pairs)}")
        M = match_all(frames, pairs, RoMa(a.setting))
        save_matches(scan / "matches.npz", frames, M)
        print("대응점:", scan / "matches.npz", sum(len(v[0]) for v in M.values()))
        return
    M = load_matches(scan / "matches.npz", frames)
    rig = Rig(roll_deg=0.0, f0=960 / 2 / math.tan(math.radians(Arm().fovy_deg) / 2) * 600 / 960) if a.sim else Rig(roll_deg=real_rig().roll_deg)
    rep = calibrate(rig, frames, M, free=tuple(a.free.split(",")), rounds=a.rounds)
    cl = cloud(rig, frames, M)
    pl = fit_plane(cl["P"]) if len(cl["P"]) > 100 else None
    if pl is not None:
        n, d, inl, rms = pl
        rep["table"] = {"tilt_deg": round(math.degrees(math.acos(min(1.0, float(n[2])))), 2), "z_mm": round(d / float(n[2]), 1),
                        "rms_mm": round(rms, 2), "inlier": round(float(inl.mean()), 3)}
    rep["points"] = int(len(cl["P"]))
    out = dict(rig.to_json(), report=rep, scan=scan.name)
    (scan / "calib.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    if a.save:
        ARM_CALIB.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps(rep, ensure_ascii=False))


if __name__ == "__main__":
    main()
