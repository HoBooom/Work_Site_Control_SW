"""둘러보기가 끝난 뒤 '보이는 모습'을 만든다(ADR 0023): 사진 지도(A안, photo.py)와 가우시안 스플랫(B안, splat.py).

지도(world)는 끝나자마자 나간다. 보이는 모습은 그 뒤에 뒤에서 만들어 따로 낸다(world/photo 몇 초, world/splat 수십 초):
지도를 기다리게 하지 않는다. 새 둘러보기가 시작되면 하던 것을 그만둔다.
재료는 recon_map.ReconWorld.look(시점 영상, 시점마다의 깊이와 다듬은 자세, 작업대 휨 면, 물체, 지도 점)."""
from __future__ import annotations

import threading
import time

import json
import os
import numpy as np

import photo as PH

HOLD_EVERY = 8  # 검증: 여덟 시점마다 하나를 빼고 만든 뒤 그 시점을 다시 그려 실제 영상과 견준다


def make_photo(look: dict, place, res: float = PH.RES_MM) -> tuple[dict, dict]:
    """사진 지도. 돌려주는 값: world/photo 몸통(v·ts·map_id 빼고), 사진 지도(검증·그림용)"""
    Hm = PH.surface_heights(look["objects"], res=res)
    ph = PH.build(look["rig"], look["frames"], look["Zs"], look["S"], Hm, res=res)
    ph["Hm"] = Hm
    return PH.encode(ph, place), ph


# 스플랫을 배우는 값(ADR 0024): 시점마다의 깊이를 되쏘아 2.5mm 칸으로 고른 납작한 원판에서 시작하고(init dense) 늘리기를 끈다.
# 지도 점에서 시작해 늘려 가던 것(ADR 0023)과 화질은 같고, 둘러보지 않은 각도에서 형태가 인식한 지도에 두 배 가깝다(3.5 → 1.7mm)
# 시작 개수를 11만으로 묶는다: 20만일 때와 화질이 같고(보간 −0.3dB, 넘어가기 −0.1dB) 보내는 크기가 4.8 → 3.2MB
SPLAT_OPTS = dict(init="dense", densify=False, near=0.005, scene_by="depth", cap=110_000)


def make_splat(look: dict, place, steps: int = 2000, cap: int = 150_000, stop=None, log=print) -> tuple[dict, dict, dict] | None:
    """가우시안 스플랫(Spark에서만: gsplat·CUDA). 돌려주는 값: world/splat 몸통, 가우시안들(작업대 m), 보고. 그만두면 None"""
    import splat as SP  # noqa: PLC0415

    data = SP.prepare(look["rig"], look["frames"], look["Zs"], look["S"], fill_max_mm=look.get("fill_max_mm", 450.0))
    P = np.asarray(look["P"], float).copy()
    P[:, 2] += look["S"](P[:, :2])                       # 지도 점은 휨을 뺀 높이다. 카메라 자세는 휨을 빼기 전 좌표라 도로 더한다
    opts = dict(SPLAT_OPTS, **json.loads(os.environ.get("SPLAT_OPTS_JSON", "{}")))  # 실험·시연용 덮어쓰기(예: {"cap": 450000})
    every = int(os.environ.get("SPLAT_HOLD_EVERY", "0"))   # 실험용: 시점을 몇 개마다 하나 남겨 두고 끝에 그 사진과 견준다(보고의 curve)
    if every > 1:
        opts.update(hold={i for k, i in enumerate(data["idx"]) if k % every == every // 2}, eval_at=(steps,))
    out = SP.train(data, P, np.asarray(look["C"]), steps=steps, stop=stop, log=log, **opts)
    if out is None:
        return None
    g, rep = out
    g = SP.clip_zone(g)
    g["means"] = g["means"].copy()
    g["means"][:, 2] -= look["S"](g["means"][:, :2] * 1000.0) / 1000.0   # 지도와 같은 높이 기준(작업대 = 0)으로
    return SP.encode(g, place, rep, cap=cap), g, rep


class Looks:
    """뒤에서 보이는 모습을 만들어 낸다. publish(접미사, 몸통): world.py가 준다"""

    def __init__(self, publish, place, kinds=("photo",), steps: int = 2000, log=print):
        self.publish, self.place, self.kinds, self.steps, self.log = publish, place, tuple(kinds), steps, log
        self._gen = 0
        self._thread: threading.Thread | None = None

    def cancel(self) -> None:
        self._gen += 1

    def start(self, look: dict | None, map_id: str) -> None:
        self.cancel()
        if look is None or not self.kinds:
            return
        gen = self._gen
        self._thread = threading.Thread(target=self._run, args=(look, map_id, gen), daemon=True)
        self._thread.start()

    def wait(self, timeout: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def _run(self, look: dict, map_id: str, gen: int) -> None:
        stale = lambda: gen != self._gen  # noqa: E731
        try:
            if "photo" in self.kinds and not stale():
                body, ph = make_photo(look, self.place)
                if not stale():
                    self.publish("world/photo", dict(map_id=map_id, **body))
                    self.log("사진 지도:", ph["stats"], f"{len(body['jpeg']) * 3 // 4 // 1000}kB")
            if "splat" in self.kinds and not stale():
                t0 = time.time()
                out = make_splat(look, self.place, steps=self.steps, stop=stale, log=lambda *a: None)
                if out is not None and not stale():
                    body, _, rep = out
                    self.publish("world/splat", dict(map_id=map_id, **body))
                    self.log("스플랫:", {k: rep[k] for k in ("steps", "views", "count", "seconds")}, f"보낸 것 {body['count']}개 "
                             f"{len(body['data']) * 3 // 4 / 1e6:.1f}MB, 준비까지 {time.time() - t0:.1f}s")
        except Exception as e:  # noqa: BLE001  보이는 모습이 안 돼도 지도는 이미 나갔다
            self.log("보이는 모습 실패:", type(e).__name__, e)
