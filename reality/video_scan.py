"""둘러보기 연속 녹화(ADR 0035) → 지도 다시 돌리기 형식(data/scans/<id>/: NNN.jpg + views.jsonl) + 끝단 가림판.

  python reality/video_scan.py data/scan-videos/<scan_id> --out data/scans --every-deg 6 [--tool-view]

녹화는 영상 모두(frames/*.jpg, frames.jsonl: 받은 시각)와 관절 읽기 모두(joints.jsonl)다. 영상마다 그 시각의 관절 각(앞뒤 읽기 사이 값)과
빠르기(0.25초 창)를 붙인다. 찍힌 때와 받은 때의 차이는 지도 쪽이 푼다(recon.time_offset: 빠르기가 다른 쌍의 에피폴라 오차).
줄(near·mid·far·top)은 관절 각이 그 줄의 서기 자세(arm_scan)에 3° 안인 영상이고, 같은 줄 안에서는 밑동이 --every-deg 넘게 돈 영상만 고른다.
처음·끝(쉬는 자세)은 home으로 한 장씩.

--tool-view: 끝단(막대)이 찍힌 자리를 영상들의 시간 흔들림(픽셀 표준편차)이 가장 작은 덩어리로 찾아 reality/tool_mask.png ·
reality/tool_view.json(끝 픽셀 = 가림판 안의 빨간 점 가운데)에 적는다. 막대는 카메라와 함께 움직여 모든 영상의 같은 자리에 있다.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "tools" / "arm-bridge"))
import arm_scan as S  # noqa: E402

JOINTS = list(S.JOINTS)


def ring_poses() -> dict:
    """줄 이름 → (위팔, 아래팔, 손목) 서기 자세(arm_scan 계획과 같은 값)"""
    lift, elbow = S.STANCE
    out = {r: (lift, elbow, S.WRIST[r]) for r in ("near", "mid", "far")}
    out["top"] = (S.STANCE_TOP[0], S.STANCE_TOP[1], S.WRIST["top"])
    out["high"] = (S.STANCE_HIGH[0], S.STANCE_HIGH[1], S.WRIST["high"])
    return out


def classify(q: np.ndarray, poses: dict, tol: float = 3.0) -> str:
    for r, (l, e, w) in poses.items():
        if abs(q[1] - l) <= tol and abs(q[2] - e) <= tol and abs(q[3] - w) <= tol:
            return r
    return "transit"


def load(rec: Path):
    F = [json.loads(x) for x in (rec / "frames.jsonl").read_text().splitlines()]
    J = [json.loads(x) for x in (rec / "joints.jsonl").read_text().splitlines()]
    meta = json.loads((rec / "meta.json").read_text())
    tj = np.array([j["t_ms"] for j in J], float)
    qj = np.array([j["deg"] for j in J], float)
    if qj[:, 4].max() > 360:  # 손목 돌림이 눈금 이음매 너머로 읽혔다(2873° = 실제 약 −7°): 모델 각으로
        qj[:, 4] = (qj[:, 4] + 180.0) % 360.0 - 180.0
    return F, tj, qj, meta


def joints_at(t: float, tj: np.ndarray, qj: np.ndarray) -> np.ndarray:
    return np.array([np.interp(t, tj, qj[:, k]) for k in range(qj.shape[1])])


def rate_at(t: float, tj: np.ndarray, qj: np.ndarray, win_ms: float = 250.0) -> np.ndarray:
    a, b = joints_at(t - win_ms / 2, tj, qj), joints_at(t + win_ms / 2, tj, qj)
    return (b - a) / (win_ms / 1000.0)


def tool_view(rec: Path, F: list, step: int = 3, out_dir: Path = HERE) -> dict:
    """끝단 가림판(원본 해상도, 원본 방향)과 끝 픽셀. reality/tool_mask.png · tool_view.json에 적는다"""
    import cv2  # noqa: PLC0415
    from PIL import Image  # noqa: PLC0415
    from scipy import ndimage  # noqa: PLC0415

    ims = np.stack([cv2.imread(str(rec / "frames" / ("%06d.jpg" % F[i]["i"])))[::2, ::2].astype(np.float32) for i in range(0, len(F), step)])
    std = ims.std(0).mean(-1)
    med = np.median(ims, 0)
    m = std < np.percentile(std, 2) + 6.0
    lab, n = ndimage.label(m)
    sizes = ndimage.sum(m, lab, range(1, n + 1))
    big = lab == (int(np.argmax(sizes)) + 1)
    big = ndimage.binary_fill_holes(ndimage.binary_closing(big, iterations=3))
    big = ndimage.binary_dilation(big, iterations=4)  # 반 해상도 4px = 원본 8px 여유(흔들림·번짐)
    b, g, r = med[..., 0], med[..., 1], med[..., 2]
    red = (r > 120) & (r > 1.6 * g) & (r > 1.6 * b) & ndimage.binary_dilation(big, iterations=6)
    ys, xs = np.nonzero(red)
    tip = [round(float(xs.mean()) * 2 + 0.5, 1), round(float(ys.mean()) * 2 + 0.5, 1)] if len(xs) >= 20 else None
    full = np.kron(big, np.ones((2, 2), bool))
    H, W = full.shape
    Image.fromarray((full * 255).astype(np.uint8)).save(out_dir / "tool_mask.png")
    tool = json.loads((ROOT / "sim" / "arm" / "tool.json").read_text())["rod"]
    d = {"_doc": "끝단(막대)이 손목 카메라 영상에 찍히는 자리(ADR 0035). 영상 원본 그대로(돌리지 않은) 픽셀. 지도(recon)가 대응점·한 장 깊이·물체에서 빼고, "
                 "끝 픽셀은 장착 값을 다시 맞출 때 '막대 끝이 이 픽셀에 찍힌다'로 쓴다. 장착을 바꾸면 reality/video_scan.py --tool-view로 다시 뽑는다",
         "mask_png": "tool_mask.png", "frame_size": [W, H], "mask_px": int(full.sum()), "tip_px": tip,
         "tip_tool_mm": [tool["axis_xy_mm"][0], tool["axis_xy_mm"][1], tool["tip_z_mm"]],
         "source": "%s 영상 %d장의 픽셀 흔들림(하위 2%% + 6), 빨간 점 %d px" % (rec.name, len(ims), len(xs))}
    (out_dir / "tool_view.json").write_text(json.dumps(d, ensure_ascii=False, indent=1))
    return d


def convert(rec: Path, out_root: Path, every_deg: float = 6.0, suffix: str = "-video") -> Path:
    F, tj, qj, meta = load(rec)
    poses = ring_poses()
    scan_id = meta["scan_id"] + suffix
    out = out_root / scan_id
    out.mkdir(parents=True, exist_ok=True)
    (out / "views.jsonl").write_text("")
    rows = []
    for f in F:
        q = joints_at(f["t_ms"], tj, qj)
        rows.append((f, q, classify(q, poses), rate_at(f["t_ms"], tj, qj)))
    pick, last_pan = [], {}
    home0 = next(k for k, r in enumerate(rows) if r[1][1] < -100)
    pick.append((home0, "home"))
    for k, (f, q, ring, rate) in enumerate(rows):
        if ring not in poses:
            continue
        if ring in last_pan and abs(q[0] - last_pan[ring]) < every_deg:
            continue
        last_pan[ring] = q[0]
        pick.append((k, ring))
    home1 = max(k for k, r in enumerate(rows) if r[1][1] < -100)
    pick.append((home1, "home"))
    n = len(pick)
    with (out / "views.jsonl").open("a") as fo:
        for seq, (k, ring) in enumerate(pick):
            f, q, _, rate = rows[k]
            (out / f"{seq:03d}.jpg").write_bytes((rec / "frames" / ("%06d.jpg" % f["i"])).read_bytes())
            v = {"v": 1, "ts": int(f["t_ms"]), "scan_id": scan_id, "seq": seq, "total": n, "last": seq == n - 1, "ring": ring,
                 "joints_deg": {j: round(float(x), 3) for j, x in zip(JOINTS, q)}, "laser": "none", "laser_px": None,
                 "frame_size": [960, 600], "motion": "sweep", "video_frame": f["i"]}
            if ring != "home" and np.abs(rate[:4]).max() > 1.0:  # 움직이는 중: 시각 차이를 풀 때 쓴다(ADR 0032)
                v["joint_rate_deg_s"] = {j: round(float(x), 2) for j, x in zip(JOINTS, rate)}
            fo.write(json.dumps(v, ensure_ascii=False) + "\n")
    counts = {}
    for _, r in pick:
        counts[r] = counts.get(r, 0) + 1
    print(f"{scan_id}: 영상 {len(F)}장 → 시점 {n} {counts} → {out}")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("rec", help="data/scan-videos/<scan_id>")
    ap.add_argument("--out", default=str(ROOT / "data" / "scans"))
    ap.add_argument("--every-deg", type=float, default=6.0,
                    help="같은 줄 안에서 밑동이 이만큼 돌 때마다 한 장. 6° = 약 108시점: 3°(215시점)와 지도가 같고 4배 빠르다, 10°보다 성기면 위 가로대가 끊긴다(ADR 0038)")
    ap.add_argument("--suffix", default="-video")
    ap.add_argument("--tool-view", action="store_true", help="끝단 가림판·끝 픽셀을 reality/tool_view.json에 적는다")
    a = ap.parse_args()
    rec = Path(a.rec)
    if a.tool_view:
        F, _, _, _ = load(rec)
        print(json.dumps({k: v for k, v in tool_view(rec, F).items() if k != "_doc"}, ensure_ascii=False))
    convert(rec, Path(a.out), a.every_deg, a.suffix)


if __name__ == "__main__":
    main()
