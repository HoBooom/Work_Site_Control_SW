"""시점마다의 모델 일이 GPU를 얼마나 채우나(2026-12-13).

지도 계산이 느린 까닭이 'GPU가 꽉 차서'인지 '사이사이 놀아서'인지 잰다.
모델 넷(깊이 MoGe-2 · 물체 찾기 MM-Grounding-DINO · 윤곽 SAM 2.1 · 대응점 RoMa v2)을
① 하나씩 따로 ② 지금 구조대로(인식 스레드 + 대응점 스레드) ③ 넷을 한꺼번에 돌리며
GPU 사용률(nvidia-smi 0.1초마다)과 이 프로세스의 CPU 코어 수를 적는다.

Spark에서:  python -u reality/exp/gpu_probe.py data/scans/<scan> --n 24 --out data/rebuild/gpu_probe.json
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import recon as RC  # noqa: E402
import recon_map as RM  # noqa: E402


class Sampler:
    """GPU 전체 사용률(%)과 이 프로세스 사용률(pmon sm%)을 시각과 함께 모은다"""

    def __init__(self):
        self.gpu: list[tuple[float, float]] = []
        self.mine: list[tuple[float, float]] = []
        self.pid = os.getpid()
        self._p1 = subprocess.Popen(["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits", "-lms", "100"],
                                    stdout=subprocess.PIPE, text=True)
        self._p2 = subprocess.Popen(["nvidia-smi", "pmon", "-d", "1", "-s", "u"], stdout=subprocess.PIPE, text=True)
        threading.Thread(target=self._r1, daemon=True).start()
        threading.Thread(target=self._r2, daemon=True).start()

    def _r1(self):
        for ln in self._p1.stdout:
            try:
                self.gpu.append((time.time(), float(ln.strip())))
            except ValueError:
                pass

    def _r2(self):
        for ln in self._p2.stdout:
            s = ln.split()
            if len(s) > 3 and s[1] == str(self.pid) and s[3] != "-":
                self.mine.append((time.time(), float(s[3])))

    def stop(self):
        self._p1.terminate()
        self._p2.terminate()

    def between(self, t0: float, t1: float) -> dict:
        g = np.array([v for t, v in self.gpu if t0 <= t <= t1])
        m = np.array([v for t, v in self.mine if t0 <= t <= t1])
        if not len(g):
            return {}
        return {"gpu_mean": round(float(g.mean()), 1), "gpu_p10": round(float(np.percentile(g, 10)), 1),
                "gpu_p90": round(float(np.percentile(g, 90)), 1), "gpu_under50_pct": round(float((g < 50).mean() * 100), 1),
                "gpu_over90_pct": round(float((g >= 90).mean() * 100), 1), "mine_mean": round(float(m.mean()), 1) if len(m) else None,
                "samples": int(len(g))}


def cpu_s() -> float:
    t = os.times()
    return t.user + t.system


def phase(name: str, S: Sampler, fn, units: int, out: dict):
    import torch
    torch.cuda.synchronize()
    c0, t0 = cpu_s(), time.time()
    fn()
    torch.cuda.synchronize()
    t1, c1 = time.time(), cpu_s()
    r = {"wall_s": round(t1 - t0, 2), "per_unit_s": round((t1 - t0) / max(units, 1), 3), "units": units,
         "cpu_cores": round((c1 - c0) / (t1 - t0), 2), **S.between(t0, t1)}
    out[name] = r
    print(name, json.dumps(r, ensure_ascii=False), flush=True)
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scan")
    ap.add_argument("--n", type=int, default=24, help="쓸 시점 수(고르게 뽑는다)")
    ap.add_argument("--out", default="data/rebuild/gpu_probe.json")
    a = ap.parse_args()

    frames = RC.load_frames(Path(a.scan))
    rig = RC.real_rig()
    flip = abs((rig.roll_deg % 360.0) - 180.0) < 45.0
    for f in frames:
        f["flip"] = flip
    pairs_all = RC.pair_list(frames)
    idx = np.linspace(0, len(frames) - 1, a.n).round().astype(int)
    use = [frames[i] for i in idx]
    pairs = [pairs_all[i] for i in np.linspace(0, len(pairs_all) - 1, a.n).round().astype(int)]
    labels = list(RM.PROMPTS["target"]) + list(RM.PROMPTS["objects"])
    print(f"시점 {len(frames)} 가운데 {len(use)} · 쌍 {len(pairs_all)} 가운데 {len(pairs)} · 영상 {use[0]['rgb'].shape}", flush=True)

    S = Sampler()
    out: dict = {"scan": Path(a.scan).name, "n": a.n}
    time.sleep(12)
    t = time.time()
    out["idle_before_load"] = S.between(t - 10, t)  # 우리 모델을 올리기 전: 다른 서비스(실시간 다시 보기)의 몫
    print("idle_before_load", out["idle_before_load"], flush=True)

    mono, det, seg, roma = RM.MoGe2(), RM.Detector(), RM.Segmenter(), RC.RoMa("base")
    up = lambda f: f["rgb"][::-1, ::-1].copy() if f.get("flip") else f["rgb"]  # noqa: E731
    boxes: dict[int, list] = {}

    def run_mono(fs=use):
        for f in fs:
            mono(f)

    def run_det(fs=use):
        for f in fs:
            boxes[f["seq"]] = [d[2] for d in det(up(f), labels)]

    def run_seg(fs=use):
        for f in fs:
            b = boxes.get(f["seq"]) or []
            if b:
                seg(up(f), b)

    def run_roma(ps=pairs):
        for i, j in ps:
            RC.match_pair(frames[i], frames[j], roma)

    def run_perceive(fs=use):
        for f in fs:
            mono(f)
            b = [d[2] for d in det(up(f), labels)]
            if b:
                seg(up(f), b)

    def together(*fns):
        ths = [threading.Thread(target=fn) for fn in fns]
        for th in ths:
            th.start()
        for th in ths:
            th.join()

    # 데우기(처음 한 번은 느리다)
    run_mono(use[:2]); run_det(use[:2]); run_seg(use[:2]); run_roma(pairs[:2])

    time.sleep(5)
    t = time.time()
    out["idle_loaded"] = S.between(t - 4, t)
    solo = {}
    solo["mono"] = phase("mono(깊이) 혼자", S, run_mono, len(use), out)
    solo["det"] = phase("det(물체 찾기) 혼자", S, run_det, len(use), out)
    solo["seg"] = phase("seg(윤곽) 혼자", S, run_seg, len(use), out)
    solo["roma"] = phase("roma(대응점) 혼자", S, run_roma, len(pairs), out)
    out["boxes_per_view"] = round(float(np.mean([len(v) for v in boxes.values()])), 1)

    now = phase("지금 구조: 인식 스레드 + 대응점 스레드", S, lambda: together(run_perceive, run_roma), len(use), out)
    four = phase("넷을 한꺼번에(스레드 넷)", S, lambda: together(run_mono, run_det, run_seg, run_roma), len(use), out)
    half = [use[: len(use) // 2], use[len(use) // 2:]]
    two = phase("인식을 두 줄로 나눠", S, lambda: together(lambda: run_perceive(half[0]), lambda: run_perceive(half[1])), len(use), out)
    one = phase("인식 한 줄(견줄 값)", S, run_perceive, len(use), out)

    seq_sum = sum(solo[k]["wall_s"] for k in solo)
    out["summary"] = {
        "따로 돌린 합_s": round(seq_sum, 2),
        "지금 구조_s": now["wall_s"], "지금 구조 / 따로 합": round(now["wall_s"] / seq_sum, 2),
        "넷 한꺼번에_s": four["wall_s"], "넷 한꺼번에 / 따로 합": round(four["wall_s"] / seq_sum, 2),
        "인식 한 줄_s": one["wall_s"], "인식 두 줄_s": two["wall_s"], "두 줄 / 한 줄": round(two["wall_s"] / one["wall_s"], 2),
    }
    print("summary", json.dumps(out["summary"], ensure_ascii=False), flush=True)
    S.stop()
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
    print("남김:", a.out)


if __name__ == "__main__":
    main()
