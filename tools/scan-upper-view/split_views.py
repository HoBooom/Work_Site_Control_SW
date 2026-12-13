"""연속 실행 녹화(rec_frames.py) → 일반 뷰·아크광 뷰 두 영상(2026-12-13).
경로를 따라가는 동안 브리지가 내는 영상(arm/frame)은 아크광·실시간 보간을 입힌 것이라 그대로 '아크광 뷰'로,
'일반 뷰'는 그 구간만 코너별 camera.mp4(아크 없이 바로 세운 원본)로 갈아 끼운다. 둘 다 실제 시간 그대로.
  python tools/scan-upper-view/split_views.py data/abc-runs/<시각>    (그 안에 abc-runs/<시각>/frames, robot/weld-traces/*/camera.mp4)
"""
import glob, json, sys
import cv2

R = sys.argv[1]
F = glob.glob(R + "/abc-runs/*/frames")[0]
rows = [json.loads(l) for l in open(F + "/frames.jsonl", encoding="utf-8")]
fr = [r for r in rows if "i" in r]
st = []
for r in rows:
    if r.get("topic") == "arm/status":
        try:
            m = json.loads(r["msg"])
            st.append((r["t"], m.get("phase"), m.get("step") or ""))
        except ValueError:
            pass


def phase(t):
    s = [x for x in st if x[0] <= t]
    return s[-1] if s else (0, "", "")


segs, cur = [], None
for j, r in enumerate(fr):
    run = phase(r["t"])[1] == "running"
    if run and cur is None:
        cur = [j, j]
    elif run:
        cur[1] = j
    elif cur is not None:
        segs.append(cur)
        cur = None
if cur:
    segs.append(cur)
cams = sorted(glob.glob(R + "/robot/weld-traces/*/camera.mp4"))
print("경로 구간", segs, "코너 영상", len(cams))


def load(p):
    c, out = cv2.VideoCapture(p), []
    while True:
        ok, f = c.read()
        if not ok:
            return out
        out.append(f)


plain = {}
for (a, b), p in zip(segs, cams):
    V, m = load(p), b - a + 1
    for i in range(m):
        plain[a + i] = V[min(len(V) - 1, int(i * len(V) / m))]
t0, FPS = fr[0]["t"], 15


def raw(j, r):
    return cv2.rotate(cv2.imread("%s/%06d.jpg" % (F, r["i"])), cv2.ROTATE_180)


def write(name, get):
    vw = cv2.VideoWriter(R + "/" + name, cv2.VideoWriter_fourcc(*"mp4v"), FPS, (960, 600))
    for j, r in enumerate(fr):
        im = get(j, r)
        if im is None:
            continue
        if im.shape[:2] != (600, 960):
            im = cv2.resize(im, (960, 600))
        _, ph, stp = phase(r["t"])
        txt = ("%5.1fs  %s %s" % ((r["t"] - t0) / 1000, ph, stp))[:70]
        cv2.putText(im, txt, (14, 34), 0, 0.8, (0, 0, 0), 4, cv2.LINE_AA)
        cv2.putText(im, txt, (14, 34), 0, 0.8, (255, 255, 255), 2, cv2.LINE_AA)
        tn = fr[j + 1]["t"] if j + 1 < len(fr) else r["t"] + 100
        for _ in range(max(1, round((tn - r["t"]) / 1000 * FPS))):
            vw.write(im)
    vw.release()


write("ABC_arc_view.mp4", raw)
write("ABC_plain_view.mp4", lambda j, r: plain[j].copy() if j in plain else raw(j, r))
