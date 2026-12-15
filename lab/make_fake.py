"""가짜 에피소드 생성기(ADR 0014). 대시보드 개발과 검사에 쓴다. 진짜 기록(data/episodes/)과 섞지 않는다.

    uv run --project lab python lab/make_fake.py [--out data/fake/episodes] [--count 200] [--days 14] [--seed 7]
                                                [--end 2026-12-07] [--no-frames] [--clean]

현장 서버가 남기는 것과 같은 모양이다(server/storage/episodes.py, contracts/schemas/episode.schema.json).
불합격은 바람·조도·신뢰도·모델 버전에 따라 조금 더 잘 나오게 섞는다(3단계 분석이 찾을 것이 있게).
--clean은 --out 안의 날짜 폴더 가운데 이 생성기가 만든 것(.fake 표시가 있는 것)만 지우고 다시 만든다.
"""
from __future__ import annotations

import argparse
import json
import random
import shutil
import struct
import sys
import time
import zlib
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
W, H = 480, 300
SITES = {
    "ship-block": {"cells": ["spider-1", "spider-2"], "surface": "bottom-shell", "weight": 3},
    "factory": {"cells": ["weld-booth-1"], "surface": None, "weight": 1},
}
OPERATORS = ["op-7f3a", "op-22c1", "op-b810"]
MANAGERS = ["mgr-kim", "mgr-lee"]
STOPS = ["ESTOP", "HEARTBEAT_LOST", "ROBOT_FAULT"]
JOINTS = ["so101_1", "so101_2", "so101_3", "so101_4", "so101_5"]


def png(rgb: np.ndarray) -> bytes:
    """H×W×3 uint8 → PNG. 줄마다 왼쪽 픽셀과의 차이를 적는다(Sub 필터: 완만한 밝기 변화가 잘 줄어든다)"""
    h, w, _ = rgb.shape
    sub = rgb.copy()
    sub[:, 1:] -= rgb[:, :-1]
    raw = b"".join(b"\x01" + sub[y].tobytes() for y in range(h))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 4)) + chunk(b"IEND", b"")


def seam_y(seam: list[list[float]], xs: np.ndarray) -> np.ndarray:
    return np.interp(xs, [p[0] for p in seam], [p[1] for p in seam])


def point_at(path: list[list[float]], k: float) -> tuple[float, float]:
    """꺾은선의 길이 비율 k 지점"""
    seg = [((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5 for a, b in zip(path, path[1:])]
    left = sum(seg) * min(1.0, max(0.0, k))
    for (a, b), s in zip(zip(path, path[1:]), seg):
        if left <= s and s > 0:
            t = left / s
            return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
        left -= s
    return path[-1][0], path[-1][1]


class Scene:
    """철판 두 장이 만나는 이음선을 위에서 본 그림. 조도에 따라 밝기가 달라진다"""

    def __init__(self, seed: int, seam: list[list[float]], lux: float, smoke: float):
        nrng = np.random.default_rng(seed)
        ys, xs = np.mgrid[0:H, 0:W].astype(np.float32)
        self.xs, self.ys = xs, ys
        self.dist = ys - seam_y(seam, np.arange(W, dtype=np.float32))[None, :]
        light = 0.45 + min(1.0, lux / 700.0) * 0.55
        plate = np.where(self.dist < 0, 92.0, 78.0) + (xs / W - 0.5) * 14 + (ys / H - 0.5) * 8
        grain = np.kron(nrng.normal(0, 5, (H // 10, W // 10)), np.ones((10, 10)))[:H, :W]
        gap = np.exp(-(self.dist**2) / 6.0) * 46
        base = (plate + grain - gap) * light
        self.base = np.stack([base * 0.98, base, base * 1.05], axis=-1)
        self.smoke = smoke

    def frame(self, path: list[list[float]] | None = None, progress: float | None = None) -> bytes:
        img = self.base.copy()
        if path is not None and progress is not None:
            px, py = point_at(path, progress)
            # 지나온 구간의 비드
            bead_x = self.xs <= px
            bead = np.exp(-(self.dist**2) / 10.0) * bead_x
            img += bead[..., None] * np.array([70, 62, 48], dtype=np.float32)
            if progress < 1:
                d2 = (self.xs - px) ** 2 + (self.ys - py) ** 2
                img += (np.exp(-d2 / 60.0) * 260)[..., None] * np.array([1.0, 0.96, 0.82], dtype=np.float32)
                img += (np.exp(-d2 / 2600.0) * (60 + 140 * self.smoke))[..., None]  # 아크 번짐·연기
        return png((np.clip(img, 0, 255).astype(np.uint8) >> 2) << 2)  # 아래 2비트를 버려 파일을 줄인다


def jitter(rng: random.Random, path: list[list[float]], dy: float, noise: float) -> list[list[float]]:
    return [[round(p[0], 1), round(min(H - 2, max(2, p[1] + dy + rng.uniform(-noise, noise))), 1)] for p in path]


def to_mm(path_px: list[list[float]]) -> list[list[float]]:
    """작업판 좌표(mm). 화면 아래가 y 작은 쪽"""
    return [[round(1000 + p[0] * 2.5, 1), round(2000 - p[1] * 2.5, 1)] for p in path_px]


def env_at(rng: random.Random, ts: int, day_wind: float, hour: float) -> dict:
    wind = max(0.0, day_wind + rng.uniform(-1.2, 1.2))
    lux = max(80.0, 520 - abs(hour - 13) * 55 + rng.uniform(-60, 60))
    return {
        "weather": {"ts": ts - 1000, "values": {"temp_c": round(3 + rng.uniform(-3, 4), 1), "humidity_pct": round(60 + rng.uniform(-15, 20)), "wind_mps": round(wind, 1), "condition": "windy" if wind > 5 else "cloudy", "raining": False}},
        "site-sensor": {"ts": ts - 400, "values": {"illuminance_lux": round(lux), "dust_ugm3": round(35 + rng.uniform(-15, 30)), "noise_db": round(72 + rng.uniform(-5, 7), 1)}},
    }


def make_one(rng: random.Random, out: Path, *, site: str, cell: str, seq: int, ts: int, day_wind: float, model: str, now_ms: int, frames: bool, learn: float = 0.5) -> dict:
    """learn: 기간 안에서 몇째 날인가(0 첫날 ~ 1 마지막 날). 검수 기록이 쌓일수록 사람이 고치는 일이 준다(발표 '데이터가 쌓일수록 개입이 준다')"""
    hour = datetime.fromtimestamp(ts / 1000).hour + datetime.fromtimestamp(ts / 1000).minute / 60
    env0 = env_at(rng, ts, day_wind, hour)
    wind, lux = env0["weather"]["values"]["wind_mps"], env0["site-sensor"]["values"]["illuminance_lux"]
    y0, slope = rng.uniform(110, 190), rng.uniform(-28, 28)
    seam = [[40.0, y0], [180.0, y0 + slope * 0.3 + rng.uniform(-6, 6)], [320.0, y0 + slope * 0.7 + rng.uniform(-6, 6)], [440.0, y0 + slope]]
    # 인식이 얼마나 빗나갔나: 어두우면 더 빗나간다. 옛 모델(0.3.0)이 조금 더 빗나간다
    miss = abs(rng.gauss(0, 3.0)) + (7 if lux < 300 and rng.random() < 0.5 else 0) + (3 if model.endswith("0.3.0") and rng.random() < 0.3 else 0)
    confidence = round(max(0.35, min(0.99, 0.95 - miss * 0.035 + rng.uniform(-0.05, 0.03))), 3)
    ai = jitter(rng, seam, rng.choice([-1, 1]) * miss, 1.2)
    task_id = f"t-{cell}-{seq:04d}"
    d = out / time.strftime("%Y-%m-%d", time.localtime(ts / 1000)) / f"{task_id}_{ts}"
    (d / "frames").mkdir(parents=True, exist_ok=True)
    scene_seed = rng.getrandbits(32)  # 그림을 만들지 않아도 같은 수를 뽑아, 같은 seed면 같은 기록이 나오게 한다
    scene = Scene(scene_seed, seam, lux, smoke=min(1.0, wind / 9)) if frames else None

    def save(name: str, **kw) -> str:
        rel = f"frames/{name}.png"
        if scene:
            (d / rel).write_bytes(scene.frame(**kw))
        return rel

    surface = SITES[site]["surface"]
    ep: dict = {"v": 1, "episode_id": f"{site}_{task_id}_{ts}", "site": site, "cell": cell, "task_id": task_id}
    if surface:
        ep["surface"] = surface
    ep.update(created_ts=ts, outcome="open", model_version=model, frame_size=[W, H])
    ep["proposal"] = {"path_px": ai, "path": to_mm(ai), "confidence": confidence}
    if frames:
        ep["proposal"]["frame"] = save("proposal")
    ep["edits"] = []
    ep["env"] = {"start": env0}
    events = [{"ts": ts, "kind": "proposed", "detail": {"task_id": task_id, "confidence": confidence}}]
    operator = rng.choice(OPERATORS)
    t = ts + rng.randint(2500, 9000)
    path, conf, edited = ai, confidence, False

    # 사람이 고친다: 많이 빗나갔으면 대개 고친다
    # 기간 처음엔 1.7배, 끝엔 0.3배(가운데 날과 --trend 없이는 예전과 같다)
    if rng.random() < (0.75 if miss > 6 else 0.12) * (1 + 1.4 * (0.5 - learn)):
        if rng.random() < 0.3:  # 먼저 너무 멀리 그려 수렴에 실패
            far = jitter(rng, seam, rng.choice([-1, 1]) * rng.uniform(45, 70), 4)
            row = {"ts": t, "ok": False, "drawn_px": far, "score": round(rng.uniform(0.1, 0.35), 4)}
            if frames:
                row["frame"] = save(f"edit-{len(ep['edits']) + 1}")
            ep["edits"].append(row)
            events.append({"ts": t, "kind": "snap_failed", "detail": {"task_id": task_id, "score": row["score"]}})
            t += rng.randint(2000, 6000)
        drawn = jitter(rng, seam, rng.uniform(-5, 5), 4)
        snapped = jitter(rng, seam, 0, 0.8)
        row = {"ts": t, "ok": True, "drawn_px": drawn, "path_px": snapped, "score": round(rng.uniform(0.82, 0.97), 4)}
        if frames:
            row["frame"] = save(f"edit-{len(ep['edits']) + 1}")
        ep["edits"].append(row)
        events.append({"ts": t, "kind": "snapped", "detail": {"task_id": task_id, "score": row["score"]}})
        path, conf, edited = snapped, row["score"], True
        t += rng.randint(1500, 5000)

    trace: list[dict] = []
    env_rows: list[dict] = []
    final_miss = 0.0 if edited else miss
    roll = rng.random()
    if roll < 0.02 and now_ms - ts < 2 * 86400_000:  # 닫지 못한 것(최근 것만)
        pass
    elif roll < 0.02 + 0.06 * (1 + 1.4 * (0.5 - learn)) and not edited:  # 거부(고치기처럼 기간이 갈수록 준다)
        ep.update(ended_ts=t, outcome="rejected", reject={"ts": t, "reason": rng.choice(["선이 다르다", "작업물이 아직 안 왔다", "위치가 어긋났다"]), "operator": operator})
        ep["env"]["end"] = env_at(rng, t, day_wind, hour)
        events.append({"ts": t, "kind": "rejected_plan", "detail": {"task_id": task_id, "operator": operator}})
    else:
        ep["final"] = {"ts": t, "path_px": path, "path": to_mm(path), "confidence": conf, "edited": edited, "operator": operator}
        events.append({"ts": t, "kind": "approved", "detail": {"task_id": task_id, "operator": operator}})
        run_ms = rng.randint(9000, 16000)
        stops = [rng.choice(STOPS)] if rng.random() < 0.05 else []
        n = run_ms // 500
        shots = {int(round(i * (n - 1) / 5)) for i in range(6)} if frames else set()
        run_frames = 0
        for i in range(n):
            k = (i + 1) / n
            row = {"ts": t + i * 500, "progress": round(k, 4), "robot": {"joints": {j: round(20 * np.sin(k * 3.1 + a) + a * 8, 3) for a, j in enumerate(JOINTS)}}}
            if i in shots:
                run_frames += 1
                row["frame"] = save(f"run-{run_frames:05d}", path=path, progress=k * 0.98)
            trace.append(row)
        if stops:
            ts_stop = t + run_ms // 2
            events.append({"ts": ts_stop, "kind": "paused" if stops[0] != "ESTOP" else "estop", "detail": {"task_id": task_id, "code": stops[0]}})
            events.append({"ts": ts_stop + 4000, "kind": "resumed", "detail": {"task_id": task_id}})
            run_ms += 4000
        env_rows.append({"ts": t + run_ms // 2, "source": "weather", "values": env_at(rng, t, day_wind, hour)["weather"]["values"]})
        done = t + run_ms
        ep["run"] = {"started_ts": t, "ended_ts": done, "frames": run_frames, "stops": stops}
        if frames:
            save("done", path=path, progress=1.0)
        events.append({"ts": done, "kind": "completed", "detail": {"task_id": task_id}})
        end = done + rng.randint(4000, 20000)
        # 불합격이 나오는 까닭을 섞는다
        p_fail = 0.05 + (0.22 if wind > 6 else 0) + (0.12 if lux < 300 else 0) + min(0.5, final_miss * 0.05) + (0.2 if stops else 0)
        result = "fail" if rng.random() < p_fail else "ok"
        ep.update(ended_ts=end, outcome=result, confirm={"ts": end, "result": result, "operator": operator})
        ep["env"]["end"] = env_at(rng, end, day_wind, hour)
        events.append({"ts": end, "kind": "confirmed", "detail": {"task_id": task_id, "result": result, "operator": operator}})
        if result == "fail":
            ep["check"] = {"state": "pending"}
            if now_ms - end > 36 * 3600_000 or rng.random() < 0.3:  # 하루 반 넘은 것은 대개 확인이 끝났다
                cause = "vision" if final_miss > 6 else "disturbance" if wind > 6 else "tracking" if stops else rng.choice(["workpiece", "calibration", "tracking", "other"])
                note = {"vision": "이음선에서 벗어나 용접됨", "disturbance": "바람에 보호 가스가 날려 기공", "tracking": "중간에 비드가 끊김", "workpiece": "판 사이 틈이 넓다", "calibration": "전체가 한쪽으로 2mm 밀림", "other": "다시 확인 필요"}[cause]
                at = min(now_ms, end + rng.randint(1, 20) * 3600_000)
                ep["check"] = {"state": "done", "ts": at, "by": rng.choice(MANAGERS), "cause": cause, "note": note}
                events.append({"ts": at, "kind": "checked", "detail": ep["check"]})

    (d / "episode.json").write_text(json.dumps(ep, ensure_ascii=False, indent=1), "utf-8")
    for name, rows in (("events.jsonl", events), ("trace.jsonl", trace), ("env.jsonl", env_rows)):
        if rows:
            (d / name).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
    return ep


def generate(out: Path, *, count: int = 200, days: int = 14, seed: int = 7, end: date | None = None, frames: bool = True, trend: bool = False) -> list[dict]:
    """trend: 기간이 갈수록 사람이 고치고 거부하는 일이 준다(현황의 사람 개입률 추이 시연용). 끄면 예전과 같은 기록"""
    rng = random.Random(seed)
    end = end or date.today()
    now_ms = int(datetime.combine(end, datetime.min.time()).timestamp() * 1000) + 17 * 3600_000  # 마지막 날 17시를 "지금"으로
    out.mkdir(parents=True, exist_ok=True)
    seqs: dict[str, int] = {}
    made = []
    sites = [s for s, v in SITES.items() for _ in range(v["weight"])]
    for k in range(days):
        day = end - timedelta(days=days - 1 - k)
        n = count // days + (1 if k < count % days else 0)
        day_wind = rng.choice([2.0, 2.5, 3.0, 3.5, 4.5, 6.5, 7.5])
        model = "policy-0.3.0" if k < days // 2 else "policy-0.3.1"
        start = datetime.combine(day, datetime.min.time()).timestamp() * 1000
        for minute in sorted(rng.sample(range(8 * 60, 17 * 60), n)):
            ts = int(start + minute * 60_000 + rng.randint(0, 59_000))
            if ts > now_ms:
                continue
            site = rng.choice(sites)
            cell = rng.choice(SITES[site]["cells"])
            seqs[cell] = seqs.get(cell, 0) + 1
            made.append(make_one(rng, out, site=site, cell=cell, seq=seqs[cell], ts=ts, day_wind=day_wind, model=model if site == "ship-block" else "rule-line-1", now_ms=now_ms, frames=frames, learn=k / max(1, days - 1) if trend else 0.5))
        (out / day.isoformat() / ".fake").write_text("lab/make_fake.py가 만든 가짜 기록\n", "utf-8")
    return made


def clean(out: Path) -> int:
    """이 생성기가 만든 날짜 폴더(.fake 표시)만 지운다"""
    n = 0
    if out.is_dir():
        for day in out.iterdir():
            if day.is_dir() and (day / ".fake").is_file():
                shutil.rmtree(day)
                n += 1
    return n


def main(argv: list[str]) -> None:
    p = argparse.ArgumentParser(description="가짜 에피소드 생성기")
    p.add_argument("--out", default=str(ROOT / "data" / "fake" / "episodes"))
    p.add_argument("--count", type=int, default=200)
    p.add_argument("--days", type=int, default=14)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--end", default=None, help="마지막 날(YYYY-MM-DD). 없으면 오늘")
    p.add_argument("--no-frames", action="store_true", help="그림 없이(빠르다)")
    p.add_argument("--trend", action="store_true", help="기간이 갈수록 사람 개입(고침·거부)이 준다")
    p.add_argument("--clean", action="store_true", help="앞서 만든 가짜 기록을 지우고 다시 만든다")
    a = p.parse_args(argv)
    out = Path(a.out)
    if a.clean:
        print(f"지움: 날짜 폴더 {clean(out)}개")
    elif out.is_dir() and any(out.iterdir()):
        sys.exit(f"{out}에 이미 기록이 있다. 다시 만들려면 --clean(가짜 기록만 지운다)")
    made = generate(out, count=a.count, days=a.days, seed=a.seed, end=date.fromisoformat(a.end) if a.end else None, frames=not a.no_frames, trend=a.trend)
    by: dict[str, int] = {}
    for ep in made:
        by[ep["outcome"]] = by.get(ep["outcome"], 0) + 1
    print(f"가짜 에피소드 {len(made)}건: {out}  {by}")


if __name__ == "__main__":
    main(sys.argv[1:])
