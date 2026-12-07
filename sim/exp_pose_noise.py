"""실험 1: 팔의 자세 오차가 지도·추종을 얼마나 무너뜨리나 (ADR 0017, sim/docs/map-experiments.md).

가상 팔의 한 작업(훑기 → 지도 이음선 → 가까이 보기 → 경로 → 따라가기)을 MQTT 없이 그대로 돌리고, 자세 오차를 넣어 가며 잰다.
  서보 오차   관절마다 표준편차 σ(도). 사진을 찍는 자세마다, 따라가기 한 번마다 새로 뽑는다
  핸드-아이   우리가 믿는 카메라 자세가 진짜와 늘 같은 만큼(회전 도, 이동 mm) 다르다

영상은 진짜 자세에서, 기하(지도에 올리기, 경로를 3D로 올리기, 자세 풀기)는 믿는 자세로 계산한다. 실물에서 생기는 일과 같다.
인식은 기본으로 정답 마스크(--learned면 학습 모델)를 써서 자세 오차의 영향만 떼어 본다.

  uv run --project sim python sim/exp_pose_noise.py --seeds 6 --out sim/results/pose_noise.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import bridge  # noqa: E402

# (이름, 서보 σ 도, 핸드-아이 도, 핸드-아이 mm)
CONDITIONS = [
    ("none", 0.0, 0.0, 0.0),
    ("servo 0.1", 0.1, 0.0, 0.0),
    ("servo 0.25", 0.25, 0.0, 0.0),
    ("servo 0.5", 0.5, 0.0, 0.0),
    ("servo 1.0", 1.0, 0.0, 0.0),
    ("hand-eye 0.5/1", 0.0, 0.5, 1.0),
    ("hand-eye 1/2", 0.0, 1.0, 2.0),
    ("hand-eye 2/4", 0.0, 2.0, 4.0),
    ("servo 0.25 + hand-eye 1/2", 0.25, 1.0, 2.0),
]


class NullMqtt:
    """브로커 없이 돌린다: 보내는 것은 버리고 받는 것은 없다"""

    def __init__(self, *_a, **_k):
        pass

    def send(self, *_a, **_k):
        pass

    def frame(self, *_a, **_k):
        pass

    def messages(self):
        return iter(())

    def close(self):
        pass


def drain(gen):
    """브리지의 단계(제너레이터)를 끝까지 돌리고 반환값을 준다"""
    try:
        while True:
            next(gen)
    except StopIteration as e:
        return e.value


def axis_errors(arm, hits: np.ndarray) -> dict:
    """레이저 점들의 오차를 옆(수평, 이음선에 수직)과 높이로 나눈다(mm)"""
    G = arm._gt_dense
    lat, ver, tot = [], [], []
    for h in hits:
        dist = np.linalg.norm(G - h, axis=1)
        i = int(np.argmin(dist))
        t = G[min(i + 1, len(G) - 1)] - G[max(i - 1, 0)]
        t /= np.linalg.norm(t) + 1e-12
        d = h - G[i]
        r = d - (d @ t) * t
        lat.append(np.linalg.norm(r[:2]) * 1000)
        ver.append(abs(r[2]) * 1000)
        tot.append(dist[i] * 1000)
    lat, ver, tot = np.array(lat), np.array(ver), np.array(tot)
    return {"mean_mm": float(tot.mean()), "p95_mm": float(np.percentile(tot, 95)), "max_mm": float(tot.max()),
            "lateral_mean_mm": float(lat.mean()), "vertical_mean_mm": float(ver.mean())}


def run_job(scene: str, seed: int, servo: float, he_deg: float, he_mm: float, learned: bool = False,
            seam_source: str = "vote") -> dict:
    a = bridge.make_parser().parse_args(["--seam-source", seam_source])
    a.scene, a.seed, a.joint_noise_deg, a.handeye_err, a.oracle = scene, seed, servo, [he_deg, he_mm], not learned
    a.live_map = False  # 작업 중 지도 쌓기는 결과(난수 순서)에 끼지 않게 끈다
    bridge.Mqtt = NullMqtt
    arm = bridge.SimArm(a)
    out = {"scene": scene, "seed": seed, "servo_deg": servo, "handeye_deg": he_deg, "handeye_mm": he_mm, "seam_source": seam_source}
    t0 = time.time()
    drain(arm.scan())
    seam, conf = arm.map_seam()
    arm.gt_error_mm(np.zeros(3))  # 정답 점 준비
    if len(seam) >= 2:
        d = np.array([np.min(np.linalg.norm(arm._gt_dense - p, axis=1)) for p in seam]) * 1000
        out["map_seam_median_mm"] = float(np.median(d))
        out["map_seam_vertical_mm"] = float(np.median([abs(p[2] - arm._gt_dense[np.argmin(np.linalg.norm(arm._gt_dense - p, axis=1))][2]) for p in seam]) * 1000)
    plan = None
    for tries in range(3):
        plan = drain(arm.propose())
        if plan:
            break
        drain(arm.scan())
    out["found"] = plan is not None
    if plan:
        drain(arm.run(plan["path_px"]))
        if arm.err_vec:
            hits = np.array(arm.ds.trail[-len(arm.err_vec):])
            out["track"] = axis_errors(arm, hits)
    out["seconds"] = round(time.time() - t0, 1)
    return out


def summarize(rows: list[dict]) -> list[dict]:
    table = []
    for name, servo, hd, hm in CONDITIONS:
        for scene in ("pipe", "pin"):
            rs = [r for r in rows if r["scene"] == scene and r["servo_deg"] == servo and r["handeye_deg"] == hd and r["handeye_mm"] == hm]
            if not rs:
                continue
            tr = [r["track"] for r in rs if "track" in r]
            ms = [r["map_seam_median_mm"] for r in rs if "map_seam_median_mm" in r]
            med = lambda xs: float(np.median(xs)) if xs else None  # noqa: E731
            table.append({
                "condition": name, "scene": scene, "jobs": len(rs), "found": sum(r["found"] for r in rs),
                "map_seam_mm": med(ms),
                "track_mean_mm": med([t["mean_mm"] for t in tr]), "track_p95_mm": med([t["p95_mm"] for t in tr]),
                "track_max_mm": float(max(t["max_mm"] for t in tr)) if tr else None,
                "lateral_mm": med([t["lateral_mean_mm"] for t in tr]), "vertical_mm": med([t["vertical_mean_mm"] for t in tr]),
            })
    return table


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=6)
    ap.add_argument("--scenes", nargs="+", default=["pipe", "pin"])
    ap.add_argument("--only", default=None, help="이 이름의 조건만")
    ap.add_argument("--learned", action="store_true", help="정답 마스크 대신 학습 모델")
    ap.add_argument("--seam-source", choices=["vote", "depth"], default="vote", help="지도 이음선을 찾는 방법(bridge --seam-source)")
    ap.add_argument("--out", default=str(HERE / "results" / "pose_noise.json"))
    a = ap.parse_args()
    rows = []
    for name, servo, hd, hm in CONDITIONS:
        if a.only and name != a.only:
            continue
        for scene in a.scenes:
            for seed in range(a.seeds):
                r = run_job(scene, seed, servo, hd, hm, learned=a.learned, seam_source=a.seam_source)
                r["condition"] = name
                rows.append(r)
                t = r.get("track", {})
                print(f"{name:28s} {scene:4s} seed {seed}  지도 {r.get('map_seam_median_mm', float('nan')):5.2f}mm  "
                      f"추종 평균 {t.get('mean_mm', float('nan')):5.2f} p95 {t.get('p95_mm', float('nan')):5.2f}  {r['seconds']}s", flush=True)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"note": "sim/exp_pose_noise.py, ADR 0017. 정답 마스크 인식" if not a.learned else "학습 모델 인식",
                               "conditions": CONDITIONS, "summary": summarize(rows), "jobs": rows}, ensure_ascii=False, indent=1))
    print("저장:", out)


if __name__ == "__main__":
    main()
