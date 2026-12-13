"""이음새 학습 자료 묶기: 밑그림(drafts.json) + 사람 검토(reviews.json) → labels.json + 확인 그림(2026-12-13, 브랜치 scan-upper-view).

  python reality/seam_pack.py data/seam-dataset/<세트> [--hard 15,16,23,24]
labels.json: 사진마다 코너(자리 픽셀·맞음 여부)와 이음새 선(바로 세운 960x600 픽셀, 시작 = 코너 쪽).
이름(S1·S2·S3)은 한 코너 안에서 같은 3D 선이다. 나중에 기준을 정하면 다시 붙인다.
"""
import argparse, json
from pathlib import Path
import cv2, numpy as np

COL = {"S1": (255, 200, 59), "S2": (59, 154, 255), "S3": (123, 255, 123)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("set")
    ap.add_argument("--hard", default="")
    a = ap.parse_args()
    d = Path(a.set)
    D = json.load(open(d / "drafts.json", encoding="utf-8"))
    R = json.load(open(d / "reviews.json", encoding="utf-8"))["reviews"]
    hard = {int(x) for x in a.hard.split(",") if x}
    out, tiles, gap = [], [], []
    for it in D["items"]:
        img = cv2.imread(str(d / "images" / it["image"]))
        corners, seams, complete = [], [], True
        for c in it["corners"]:
            r = R.get(it["image"] + "/" + c["id"], {"corner": "ok", "seams": {}})
            ok = r["corner"] != "bad"
            corners.append({"id": c["id"], "node_px": c["node_px"], "visible": ok, "dist_mm": c["dist_mm"], "complete": True})
            if not ok:
                continue
            cv2.circle(img, tuple(int(v) for v in c["node_px"]), 6, (0, 0, 255), -1)
            cv2.putText(img, c["id"], (int(c["node_px"][0]) + 8, int(c["node_px"][1]) + 22), 0, 0.7, (0, 0, 255), 2)
            for s in c["seams"]:
                v = r["seams"].get(s["id"])
                if not v:  # 손대지 않은 밑그림: 그 코너 둘레만 학습에서 뺀다(2026-12-13, 사진 전체를 빼면 같은 사진의 다른 코너 선도 잃는다)
                    complete = False
                    corners[-1]["complete"] = False
                    continue
                if v["state"] == "none":
                    seams.append({"corner": c["id"], "name": s["id"], "present": False})
                    continue
                p0, p1 = v["px"]
                seams.append({"corner": c["id"], "name": s["id"], "present": True, "px": [p0, p1],
                              "source": "human" if v["state"] == "edit" else "draft_accepted"})
                q0, q1 = np.array(s["draft_px"][0]), np.array(s["draft_px"][-1])
                da = np.degrees(np.arctan2(*(q1 - q0)[::-1]) - np.arctan2(*(np.array(p1) - np.array(p0))[::-1]))
                gap.append((c["id"], s["id"], float(np.linalg.norm(np.array(p0) - q0)), abs((da + 180) % 360 - 180)))
                cv2.line(img, tuple(int(x) for x in p0), tuple(int(x) for x in p1), COL[s["id"]], 3, cv2.LINE_AA)
            for k, e in enumerate(r.get("extra", [])):
                seams.append({"corner": c["id"], "name": "X%d" % (k + 1), "present": True, "px": e, "source": "human_extra"})
                cv2.line(img, tuple(int(x) for x in e[0]), tuple(int(x) for x in e[1]), (255, 255, 255), 3, cv2.LINE_AA)
        out.append({"image": it["image"], "seq": it["seq"], "ring": it["ring"], "joints_deg": it["joints_deg"],
                    "hard": it["seq"] in hard, "complete": complete, "corners": corners, "seams": seams})
        cv2.putText(img, "%d%s%s" % (it["seq"], " hard" if it["seq"] in hard else "", "" if complete else " (incomplete)"),
                    (12, 34), 0, 1.0, (255, 255, 255), 2)
        tiles.append(cv2.resize(img, (480, 300)))
    body = {"set": d.name, "image_size": [960, 600], "upright": True, "note": "seam names are per-corner 3D lines, rename later",
            "items": out}
    (d / "labels.json").write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
    while len(tiles) % 6:
        tiles.append(np.zeros_like(tiles[0]))
    rows = [np.hstack(tiles[i:i + 6]) for i in range(0, len(tiles), 6)]
    cv2.imwrite(str(d / "labels_sheet.jpg"), np.vstack(rows))
    n_seam = sum(s["present"] for i in out for s in i["seams"])
    print("사진 %d장(끝 %d, 어려움 %d), 보이는 코너 %d, 이음새 선 %d, 없음 %d" % (
        len(out), sum(i["complete"] for i in out), sum(i["hard"] for i in out),
        sum(c["visible"] for i in out for c in i["corners"]), n_seam, sum(not s["present"] for i in out for s in i["seams"])))
    g = np.array([x[2:] for x in gap])
    print("밑그림 ↔ 사람 선: 시작점 중앙 %.0fpx, 방향 중앙 %.0f°, 방향 20° 안 %d/%d" % (
        np.median(g[:, 0]), np.median(g[:, 1]), (g[:, 1] < 20).sum(), len(g)))
    for sid in ("S1", "S2", "S3"):
        s = np.array([x[3] for x in gap if x[1] == sid])
        print("  %s 방향 차이 중앙 %.0f°" % (sid, np.median(s)))
    print("끝나지 않은 사진:", [i["seq"] for i in out if not i["complete"]])


if __name__ == "__main__":
    main()
