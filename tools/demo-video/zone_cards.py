"""코너 용접 화면(/corner, ADR 0044) 구역 카드 그림: 데모 영상 '관리자 승인' 카드와 같은 그림(둘러보기 사진 + 이음새 두 줄 + 마디).

  python tools/demo-video/zone_cards.py --assets <make_demo 자료 폴더> [--out frontend/public/corner]
결과: <out>/<구역>.jpg(600x400), <out>/zones.json(구역마다 이음새 길이 mm, 그림 출처)
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_demo as M  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--assets", required=True)
    ap.add_argument("--out", default="frontend/public/corner")
    ap.add_argument("--zones", default="ABC")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    A = M.Assets(a.assets)
    meta = {"made_from": "둘러보기 2026-12-13 19:06 59시점의 이음새 인식(데모 영상과 같은 그림)", "zones": {}}
    for k in a.zones:
        im = M.draw_zone_view(A, k, (0, 0, 600, 400), 1.0, 0.0, label=False, tg=0.0).convert("RGB")
        im.save(os.path.join(a.out, f"{k}.jpg"), quality=85)
        arms, nv, taught = M.zone_info(A, k)
        meta["zones"][k] = {"arms_mm": arms, "views": nv, "taught": bool(taught), "seq": A.best[k]}
        print(k, meta["zones"][k])
    json.dump(meta, open(os.path.join(a.out, "zones.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
