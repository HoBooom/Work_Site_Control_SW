"""프레임 이음부 찾기 상주 서비스(2026-12-11, 브랜치 scan-upper-view). 시연 때 '스캔 끝 → 이음부 목록'을 몇 초 안에 낸다.

모델(MM-Grounding-DINO)을 한 번만 올려 두고, 둘러보기 시점(arm/view)이 올 때마다 바로 상자를 찾는다.
마지막 시점(last)이 오면 frame_joints.find_joints로 3D 이음부를 풀고 용접 순서를 정해 world/joints(retained)로 낸다.
결과 그림·목록은 --save-dir/<scan_id>/frame_joints.{json,jpg}(world.py가 같은 폴더에 시점을 남긴다).

  python reality/frame_joints_live.py --broker 100.124.18.38:1883 --site ship-block --cell spider-up
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import sys
import threading
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import frame_joints as FJ  # noqa: E402
import recon  # noqa: E402

TOPIC = "innoworks/{site}/{cell}/"


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def weld_order(joints: list[dict]) -> list[str]:
    """용접 순서: 밑동에서 가장 가까운 이음부부터, 그다음은 앞 이음부에서 가장 가까운 것(팔이 덜 움직이게)"""
    left = {j["id"]: np.array(j["xyz_mm"], float) for j in joints}
    order, cur = [], np.zeros(3)
    while left:
        k = min(left, key=lambda i: float(np.linalg.norm(left[i] - cur)))
        order.append(k)
        cur = left.pop(k)
    return order


class Live:
    def __init__(self, a):
        self.a = a
        self.rings = set(a.rings.split(","))
        self.prompts = [s.strip() for s in a.prompts.split(",") if s.strip()]
        self.rig = recon.real_rig()
        t0 = time.time()
        from recon_map import Detector
        self.det = Detector()
        log("모델 올림 %.1f초(MM-Grounding-DINO), 카메라 f %.0fpx, 이름 %s" % (time.time() - t0, self.rig.f(), self.prompts))
        self.reset(None)

    def reset(self, scan_id):
        self.scan_id, self.frames, self.dets, self.t_first = scan_id, [], [], time.time()

    def add(self, view: dict) -> dict | None:
        sid = view.get("scan_id")
        if sid != self.scan_id:
            self.reset(sid)
        if view.get("ring") in self.rings:
            from PIL import Image
            rgb = np.array(Image.open(io.BytesIO(base64.b64decode(view["jpeg"]))).convert("RGB"))
            f = {"seq": int(view["seq"]), "ring": view["ring"], "joints_deg": view["joints_deg"], "rgb": rgb}
            t0 = time.time()
            d = FJ.detect_all([f], self.det, self.prompts, self.a.threshold, log=lambda *_: None)
            self.frames.append(f)
            self.dets += d
            log("%s 시점 %d(%s): 상자 %d, %.2f초" % (sid, f["seq"], f["ring"], len(d), time.time() - t0))
        if not view.get("last"):
            return None
        t0 = time.time()
        joints = FJ.find_joints(self.rig, self.frames, self.dets, tol_mm=self.a.tol_mm, radius_mm=self.a.radius_mm,
                                min_views=self.a.min_views)
        order = weld_order(joints)
        corners = FJ.group_corners(joints, self.a.corner_mm)
        corners = [c for c in corners if c["n_views"] >= self.a.corner_min_views]
        for c in corners:
            c["look"] = FJ.corner_look(self.rig, c["xyz_mm"], self.frames)
        corner_order = weld_order(corners)
        body = {"map_id": sid, "status": "ok" if joints else "no_joints", "frames": len(self.frames), "detections": len(self.dets),
                "joints": joints, "order": order, "corners": corners, "corner_order": corner_order,
                "seconds": {"solve": round(time.time() - t0, 2), "since_first_view": round(time.time() - self.t_first, 1)}}
        if self.a.save_dir and sid:
            out = ROOT / self.a.save_dir / sid
            out.mkdir(parents=True, exist_ok=True)
            (out / "frame_joints.json").write_text(json.dumps(dict(body, detections_list=self.dets), ensure_ascii=False, indent=1))
            threading.Thread(target=FJ.overlay, args=(self.rig, list(self.frames), list(self.dets), joints, out / "frame_joints.jpg"),
                             daemon=True).start()
        log("%s 이음부 %d(순서 %s), 풀기 %.2f초, 첫 시점부터 %.1f초" % (sid, len(joints), " → ".join(order), body["seconds"]["solve"],
                                                         body["seconds"]["since_first_view"]))
        for j in joints:
            log("   %s %s mm 시점 %d 어긋남 %.1fmm" % (j["id"], j["xyz_mm"], j["n_views"], j["ray_resid_mm"]))
        for c in corners:
            log("   모서리 %s %s mm 이음부 %s 시점 %d 퍼짐 %.0fmm 바라보기 %s" % (c["id"], c["xyz_mm"], ",".join(c["joints"]), c["n_views"],
                                                                 c["spread_mm"], c["look"]))
        self.reset(None)
        return body


def main() -> None:
    import paho.mqtt.client as mqtt

    ap = argparse.ArgumentParser(description="프레임 이음부 찾기 상주 서비스")
    ap.add_argument("--broker", default="localhost:1883")
    ap.add_argument("--site", default="ship-block")
    ap.add_argument("--cell", default="spider-up", help="토픽 셀(듣기 arm/view, 내기 world/joints)")
    ap.add_argument("--prompts", default=",".join(FJ.PROMPTS))
    ap.add_argument("--threshold", type=float, default=0.25)
    ap.add_argument("--tol-mm", type=float, default=12.0)
    ap.add_argument("--radius-mm", type=float, default=35.0)
    ap.add_argument("--min-views", type=int, default=3)
    ap.add_argument("--rings", default="up,up2,up3")
    ap.add_argument("--corner-mm", type=float, default=80.0, help="이음부를 한 모서리로 묶는 거리")
    ap.add_argument("--corner-min-views", type=int, default=8, help="모서리로 내려면 본 시점 수 합")
    ap.add_argument("--save-dir", default="data/scans")
    a = ap.parse_args()
    live = Live(a)
    base = TOPIC.format(site=a.site, cell=a.cell)
    inbox: list = []
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="frame-joints-%d" % (int(time.time()) % 10000))
    c.on_connect = lambda cl, *_: (cl.subscribe(base + "arm/view", qos=1), log("MQTT 연결:", a.broker, base + "arm/view"))
    c.on_message = lambda _c, _u, m: inbox.append(m.payload)
    host, _, port = a.broker.partition(":")
    c.connect(host, int(port or 1883), keepalive=30)
    c.loop_start()
    c.publish(base + "world/joints/ready", json.dumps({"v": 1, "ts": int(time.time() * 1000), "ready": True}), qos=1, retain=True)
    log("이음부 찾기 대기:", base)
    while True:
        if not inbox:
            time.sleep(0.02)
            continue
        try:
            view = json.loads(inbox.pop(0))
        except ValueError:
            continue
        if view.get("ring") == "look":  # 모서리 바라보기 자세에서 찍은 가까운 영상: <둘러보기>/corners/<scan_id>.jpg·json
            sid = str(view.get("scan_id") or "")
            if a.save_dir and "-C" in sid:
                out = ROOT / a.save_dir / sid.rsplit("-C", 1)[0] / "corners"
                out.mkdir(parents=True, exist_ok=True)
                name = "C" + sid.rsplit("-C", 1)[1]  # C1 또는 C1-2(같은 모서리의 다른 각도)
                (out / (name + ".jpg")).write_bytes(base64.b64decode(view["jpeg"]))
                (out / (name + ".json")).write_text(json.dumps({k: v for k, v in view.items() if k != "jpeg"}, ensure_ascii=False))
                log("모서리 가까운 영상:", out / (name + ".jpg"), view.get("joints_deg"))
            continue
        try:
            body = live.add(view)
        except Exception as e:  # noqa: BLE001  한 시점이 틀려도 서비스는 산다
            log("시점 처리 실패:", e)
            continue
        if body is not None:
            c.publish(base + "world/joints", json.dumps(dict(v=1, ts=int(time.time() * 1000), **body), ensure_ascii=False), qos=1, retain=True)


if __name__ == "__main__":
    main()
