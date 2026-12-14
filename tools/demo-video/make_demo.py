"""불량없조 데모 영상(2026-12-14): 발표본 첫 장 느낌 → 문제·해결 빠르게 → 현장 대시보드에서
주위 인지 → 용접 구역 확인 → 관리자 승인 → 승인 구역 용접 → 결과.

대시보드는 영상용으로 그린 화면이다(실제 /field 앱이 아니다). 안에 넣는 영상·사진·숫자는 실제 기록이다:
  둘러보기 외부 영상·3D 지도 영상(발표본에서 꺼냄), 2026-12-13 19:06 둘러보기 59시점과 이음새 인식(zones.json),
  2026-12-13 18:58 A·B·C 연속 실행(아크 뷰·일반 뷰, run.log, weld-traces).

  python tools/demo-video/make_demo.py --assets <폴더> --out <mp4> [--only 4.5] [--still t1,t2,...]
"""
import argparse
import json
import math
import re
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H, FPS = 1920, 1080, 30
BG = (18, 18, 18)
CARD = (24, 24, 24)
CARD2 = (31, 31, 31)
LINE = (42, 42, 42)
GREEN = (30, 215, 96)
ORANGE = (255, 164, 43)
WHITE = (255, 255, 255)
GREY = (179, 179, 179)
DIM = (124, 124, 124)
RED = (240, 72, 72)
FONT = "C:/Windows/Fonts/NotoSansKR-VF.ttf"
_fonts = {}


def F(size, weight="Regular"):
    k = (size, weight)
    if k not in _fonts:
        f = ImageFont.truetype(FONT, size)
        f.set_variation_by_name(weight)
        _fonts[k] = f
    return _fonts[k]


def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def ease(x):
    x = clamp(x)
    return 1 - (1 - x) ** 3


def ramp(t, t0, d=0.5):
    return ease((t - t0) / d) if d > 0 else float(t >= t0)


def mix(c1, c2, a):
    return tuple(int(round(c1[i] * (1 - a) + c2[i] * a)) for i in range(3))


def text(d, xy, s, size, color=WHITE, weight="Regular", anchor="la", spacing=0):
    if spacing:
        f = F(size, weight)
        x, y = xy
        total = sum(f.getlength(ch) for ch in s) + spacing * (len(s) - 1)
        if anchor[0] == "m":
            x -= total / 2
        elif anchor[0] == "r":
            x -= total
        for ch in s:
            d.text((x, y), ch, font=f, fill=color, anchor="l" + anchor[1])
            x += f.getlength(ch) + spacing
        return total
    d.text(xy, s, font=F(size, weight), fill=color, anchor=anchor)
    return F(size, weight).getlength(s)


def rich(d, xy, parts, size, weight="Bold", anchor="mm"):
    """parts: [(글, 색)]. 가운데 맞춤 한 줄."""
    f = F(size, weight)
    total = sum(f.getlength(s) for s, _ in parts)
    x, y = xy
    if anchor[0] == "m":
        x -= total / 2
    elif anchor[0] == "r":
        x -= total
    for s, c in parts:
        d.text((x, y), s, font=f, fill=c, anchor="l" + anchor[1])
        x += f.getlength(s)


def rrect(d, box, r, fill=None, outline=None, width=1):
    d.rounded_rectangle(box, r, fill=fill, outline=outline, width=width)


def alpha_paste(base, layer, a):
    """layer(RGBA, 화면 크기)를 a만큼 덮는다."""
    if a <= 0:
        return
    if a < 1:
        al = layer.getchannel("A").point(lambda v: int(v * a))
        layer = layer.copy()
        layer.putalpha(al)
    base.alpha_composite(layer)


def layer():
    return Image.new("RGBA", (W, H), (0, 0, 0, 0))


def fit_img(im, w, h, cover=False):
    iw, ih = im.size
    s = max(w / iw, h / ih) if cover else min(w / iw, h / ih)
    im = im.resize((max(1, int(iw * s)), max(1, int(ih * s))), Image.LANCZOS)
    if cover:
        x, y = (im.width - w) // 2, (im.height - h) // 2
        im = im.crop((x, y, x + w, y + h))
    return im


def round_mask(size, r):
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), r, fill=255)
    return m


def paste_round(base, im, xy, r=14, a=1.0):
    im = im.convert("RGBA")
    m = round_mask(im.size, r)
    if a < 1:
        m = m.point(lambda v: int(v * a))
    base.paste(im, xy, m)


class Video:
    """앞으로만 읽는 영상(시간 → 장)."""

    def __init__(self, path):
        self.path = str(path)
        self.cap = cv2.VideoCapture(self.path)
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 30
        self.n = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
        self.i, self.cur = -1, None

    def at(self, t):
        k = int(clamp(t * self.fps, 0, self.n - 1))
        if k < self.i:
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, k)
            self.i = k - 1
        if k - self.i > 90:
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, k)
            self.i = k - 1
        while self.i < k:
            ok, f = self.cap.read()
            if not ok:
                break
            self.cur, self.i = f, self.i + 1
        return Image.fromarray(cv2.cvtColor(self.cur, cv2.COLOR_BGR2RGB))


def imread(p):
    return Image.open(p).convert("RGB")


# ---------------------------------------------------------------- 자료
class Assets:
    def __init__(self, root):
        r = Path(root)
        self.r = r
        self.scan_ext = Video(r / "deck" / "01_perception-ours.mp4")
        self.scan_map = Video(r / "deck" / "03_perception-ours.mp4")
        self.arc = Video(r / "abc" / "ABC_arc_view.mp4")
        self.plain = Video(r / "abc" / "ABC_plain_view.mp4")
        self.plain2 = Video(r / "abc" / "ABC_plain_view.mp4")  # 결과 썸네일용
        Z = json.load(open(r / "zones" / "zones.json"))
        self.zones = Z
        self.fit = json.load(open(r / "fit3d.json"))["corners"]
        self.scan_imgs = sorted((r / "scan59").glob("*.jpg"))
        self.views = {v["seq"]: v for v in Z["views"]}
        # 코너마다 보여 줄 시점: 마디가 화면 안쪽, 이음새가 길게 보이는 것
        self.best = {}
        for k in "ABCDE":
            cand = []
            for v in Z["views"]:
                p = v["corners"].get(k)
                if not p:
                    continue
                n = np.array(p[0])
                if not (150 < n[0] < 810 and 110 < n[1] < 490):
                    continue
                L = sum(np.linalg.norm(np.array(q) - n) for q in p[1:])
                cen = np.hypot(n[0] - 480, n[1] - 300)
                cand.append((L - 0.25 * cen, v["seq"]))
            cand.sort(reverse=True)
            self.best[k] = cand[0][1]
        self.run = json.load(open(r / "abc_times.json"))
        # 아크가 켜진 때: 아크 뷰가 일반 뷰보다 훨씬 밝은 장
        self.arc_on = self._arc_on()

    def scan_view(self, seq):
        p = self.r / "scan59" / ("%03d.jpg" % seq)
        return imread(p).rotate(180)

    def prob(self, seq):
        return Image.open(self.r / "zones" / ("prob_%03d.png" % seq)).convert("L")

    def _arc_on(self):
        cache = self.r / "arc_on.json"
        if cache.exists():
            return json.load(open(cache))
        a, b = cv2.VideoCapture(str(self.r / "abc" / "ABC_arc_view.mp4")), cv2.VideoCapture(str(self.r / "abc" / "ABC_plain_view.mp4"))
        on = []
        while True:
            ok1, f1 = a.read()
            ok2, f2 = b.read()
            if not (ok1 and ok2):
                break
            g1 = cv2.cvtColor(cv2.resize(f1, (240, 150)), cv2.COLOR_BGR2GRAY).astype(float)
            g2 = cv2.cvtColor(cv2.resize(f2, (240, 150)), cv2.COLOR_BGR2GRAY).astype(float)
            on.append(float((g1 > 245).mean() - (g2 > 245).mean()))
        json.dump(on, open(cache, "w"))
        return on


# ---------------------------------------------------------------- 공통 그림
def bg_frame():
    im = Image.new("RGBA", (W, H), BG + (255,))
    return im


def top_progress(d, frac):
    d.rectangle((0, 0, int(W * frac), 5), fill=GREEN)


def pill(d, cx, cy, s, size=24, fill=GREEN, color=(0, 0, 0), padx=46, pady=18, outline=None):
    f = F(size, "Bold")
    tw = sum(f.getlength(ch) for ch in s) + 3 * (len(s) - 1)
    w, h = tw + 2 * padx, size + 2 * pady
    rrect(d, (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2), h / 2, fill=fill, outline=outline, width=2)
    text(d, (cx, cy), s, size, color, "Bold", "mm", spacing=3)
    return w


def glow_lines(base, segs, color, width, blur=10, a=1.0):
    """segs: [((x1,y1),(x2,y2))] 화면 좌표. 번지는 빛 + 가운데 선."""
    if a <= 0 or not segs:
        return
    g = layer()
    gd = ImageDraw.Draw(g)
    for p, q in segs:
        gd.line([p, q], fill=color + (255,), width=width * 3)
    g = g.filter(ImageFilter.GaussianBlur(blur))
    alpha_paste(base, g, 0.8 * a)
    s = layer()
    sd = ImageDraw.Draw(s)
    for p, q in segs:
        sd.line([p, q], fill=color + (255,), width=width)
        sd.line([p, q], fill=(230, 255, 235, 255), width=max(1, width // 3))
    alpha_paste(base, s, a)


def cursor(d, x, y, click=0.0):
    if click > 0:
        r = 10 + 26 * click
        d.ellipse((x - r, y - r, x + r, y + r), outline=GREEN + (int(255 * (1 - click)),), width=3)
    pts = [(x, y), (x, y + 30), (x + 8, y + 23), (x + 14, y + 36), (x + 20, y + 33), (x + 14, y + 21), (x + 24, y + 21)]
    d.polygon([(px + 2, py + 2) for px, py in pts], fill=(0, 0, 0, 120))
    d.polygon(pts, fill=WHITE, outline=(0, 0, 0), width=2)


# ---------------------------------------------------------------- 1. 표지
def s_cover(A, t, T):
    im = bg_frame()
    d = ImageDraw.Draw(im)
    top_progress(d, 0.04 + 0.06 * ramp(t, 0, T))
    a1, a2, a3, a4 = ramp(t, 0.2, 0.8), ramp(t, 0.6, 0.8), ramp(t, 1.1, 0.9), ramp(t, 1.8, 0.8)
    o = Image.new("RGBA", (W, H))
    od = ImageDraw.Draw(o)
    text(od, (W / 2, 392 + 12 * (1 - a1)), "TEAM · 불량없조  —  2026-2 ADVANTECH AIoT INNOWORKS", 20, GREEN + (int(255 * a1),), "Bold", "mm", spacing=3)
    rich(od, (W / 2, 452 + 14 * (1 - a2)), [("용접공 10명 → 사람 1명 + 로봇 ", WHITE + (int(255 * a2),)), ("10 대", GREEN + (int(255 * a2),))], 34, "Bold")
    text(od, (W / 2, 548 + 20 * (1 - a3)), "조선소 용접 로봇 종합 관제 솔루션", 86, GREEN + (int(255 * a3),), "Black", "mm")
    im.alpha_composite(o)
    p = Image.new("RGBA", (W, H))
    pd = ImageDraw.Draw(p)
    for k, (s, cx) in enumerate((("PERCEPTION", W / 2 - 300), ("WELDING", W / 2 - 15), ("HUMAN REVIEW", W / 2 + 290))):
        pill(pd, cx, 660 + 16 * (1 - ramp(t, 1.8 + 0.15 * k, 0.6)), s, 22)
    alpha_paste(im, p, a4)
    text(d, (64, 1020), "TEAM 불량없조", 20, GREY, "Bold", "lm")
    text(d, (W - 64, 1020), "DEMO", 20, DIM, "Bold", "rm", spacing=3)
    return im


# ---------------------------------------------------------------- 2. 문제
def s_problem(A, t, T):
    im = bg_frame()
    d = ImageDraw.Draw(im)
    top_progress(d, 0.12 + 0.08 * ramp(t, 0, T))
    text(d, (96, 92), "PROBLEM", 20, GREEN, "Bold", "lm", spacing=3)
    text(d, (96, 160), "조선소는 매번 다른 배를 만듭니다", 60, WHITE, "Bold", "lm")
    # 흐름 칩
    x = 96
    for k, (s, hi) in enumerate((("노동집약 산업", False), ("고정 로봇의 한계", False), ("움직이는 로봇", True))):
        a = ramp(t, 0.2 + 0.15 * k, 0.4)
        f = F(22, "Bold")
        w = f.getlength(s) + 48
        rrect(d, (x, 222, x + w, 268), 23, fill=mix(BG, (0, 60, 28) if hi else CARD2, a), outline=mix(BG, GREEN if hi else LINE, a), width=2)
        text(d, (x + w / 2, 245), s, 22, mix(BG, GREEN if hi else WHITE, a), "Bold", "mm")
        x += w
        if k < 2:
            text(d, (x + 26, 245), "→", 26, mix(BG, GREY, a), "Bold", "mm")
            x += 52
    text(d, (96, 304), "그런데, 움직이는 로봇 앞에는 벽이 두 개 있습니다", 24, mix(BG, ORANGE, ramp(t, 0.8, 0.4)), "Bold", "lm")
    cards = (("01", "WALL 01 · MAPPING", "갈 때마다, 처음부터", "작업 위치가 배를 따라 매번 바뀌어", "주변을 처음부터 다시 알아야 합니다."),
             ("02", "WALL 02 · VISION", "아크광과 연기", "용접을 시작하는 순간", "카메라의 비전 인지가 힘들어집니다."))
    for k, (num, tag, head, l1, l2) in enumerate(cards):
        a = ramp(t, 1.0 + 0.35 * k, 0.6)
        if a <= 0:
            continue
        x0, y0 = 96 + k * 880, 360 + 40 * (1 - a)
        c = Image.new("RGBA", (W, H))
        cd = ImageDraw.Draw(c)
        rrect(cd, (x0, y0, x0 + 848, y0 + 560), 22, fill=CARD + (255,))
        cd.rectangle((x0, y0 + 556, x0 + 848, y0 + 560), fill=ORANGE)
        text(cd, (x0 + 56, y0 + 120), num, 120, ORANGE, "Black", "lm")
        text(cd, (x0 + 56, y0 + 300), tag, 20, ORANGE, "Bold", "lm", spacing=3)
        text(cd, (x0 + 56, y0 + 360), head, 50, WHITE, "Bold", "lm")
        text(cd, (x0 + 56, y0 + 432), l1, 26, GREY, "Regular", "lm")
        text(cd, (x0 + 56, y0 + 474), l2, 26, ORANGE, "Bold", "lm")
        alpha_paste(im, c, a)
    return im


# ---------------------------------------------------------------- 3. 해결
def s_solution(A, t, T):
    im = bg_frame()
    d = ImageDraw.Draw(im)
    top_progress(d, 0.2 + 0.08 * ramp(t, 0, T))
    text(d, (96, 92), "SOLUTION · OVERVIEW", 20, GREEN, "Bold", "lm", spacing=3)
    text(d, (96, 168), "인지 → 용접 → 검수", 72, WHITE, "Black", "lm")
    rich(d, (96, 240), [("AI가 짠 코드를 검수하듯, 피지컬 AI 도입의 과도기에는 ", GREY), ("사람이 마지막에 확인합니다.", WHITE)], 26, "Regular", anchor="lm")
    steps = (("STEP 1 · ROBOT", "인지", "로봇이 주변을 보고", "작업 공간을 파악합니다"),
             ("STEP 2 · ROBOT", "용접", "할 일을 제안하고", "용접을 진행합니다"),
             ("STEP 3 · HUMAN", "검수", "사람이 결과를", "확인합니다"))
    for k, (tag, head, l1, l2) in enumerate(steps):
        a = ramp(t, 0.4 + 0.35 * k, 0.5)
        if a <= 0:
            continue
        x0, y0 = 96 + k * 600, 380 + 30 * (1 - a)
        hi = k == 2
        c = Image.new("RGBA", (W, H))
        cd = ImageDraw.Draw(c)
        rrect(cd, (x0, y0, x0 + 520, y0 + 330), 22, fill=(CARD if not hi else (20, 34, 24)) + (255,), outline=(GREEN if hi else LINE) + (255,), width=3 if hi else 1)
        text(cd, (x0 + 260, y0 + 70), tag, 20, GREEN, "Bold", "mm", spacing=3)
        text(cd, (x0 + 260, y0 + 150), head, 64, WHITE, "Black", "mm")
        text(cd, (x0 + 260, y0 + 236), l1, 24, GREY, "Regular", "mm")
        text(cd, (x0 + 260, y0 + 272), l2, 24, GREY, "Regular", "mm")
        if k < 2:
            text(cd, (x0 + 560, y0 + 165), "→", 48, GREEN, "Bold", "mm")
        alpha_paste(im, c, a)
    a = ramp(t, 1.8, 0.5)
    rich(d, (W / 2, 800), [("사람이 검수한 데이터가 쌓일수록", mix(BG, GREEN, a)), (" 모델은 점점 더 단단해집니다.", mix(BG, GREY, a))], 26, "Bold")
    return im


# ---------------------------------------------------------------- 4. 데모로 넘어감
def s_bridge(A, t, T):
    im = bg_frame()
    d = ImageDraw.Draw(im)
    top_progress(d, 0.28 + 0.04 * ramp(t, 0, T))
    a, b = ramp(t, 0.1, 0.5), ramp(t, 0.4, 0.6)
    text(d, (W / 2, 470 + 10 * (1 - a)), "LIVE DEMO  ·  REAL ROBOT", 22, mix(BG, GREEN, a), "Bold", "mm", spacing=4)
    text(d, (W / 2, 560 + 16 * (1 - b)), "주위 인지부터 결과까지, 현장 대시보드 한 화면에서", 56, mix(BG, WHITE, b), "Bold", "mm")
    steps = ("주위 인지", "용접 구역 확인", "관리자 승인", "용접 진행", "결과")
    x0 = W / 2 - 2 * 250
    for k, s in enumerate(steps):
        c = ramp(t, 0.8 + 0.12 * k, 0.4)
        x = x0 + k * 250
        d.ellipse((x - 9, 680 - 9, x + 9, 680 + 9), fill=mix(BG, GREEN, c))
        if k < 4:
            d.line((x + 16, 680, x + 234, 680), fill=mix(BG, LINE, c), width=2)
        text(d, (x, 720), s, 22, mix(BG, GREY, c), "Bold", "mm")
    return im


# ---------------------------------------------------------------- 5. 대시보드 틀
STEPS = ("주위 인지", "용접 구역 확인", "관리자 승인", "용접 진행", "결과")
MX0, MY0, MX1, MY1 = 40, 180, 1300, 1040   # 가운데 큰 화면
PX0, PX1 = 1330, 1880                        # 오른쪽 패널


def shell(step, t_abs, clock, sub=None, live=True):
    """대시보드 바탕: 머리줄, 단계 줄, 빈 화면 틀. step 0~4(소수면 넘어가는 중)."""
    im = bg_frame()
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, W, 72), fill=(12, 12, 12))
    d.line((0, 72, W, 72), fill=LINE, width=1)
    d.ellipse((40, 24, 64, 48), fill=GREEN)
    d.ellipse((47, 31, 57, 41), fill=(12, 12, 12))
    text(d, (78, 36), "불량없조", 26, WHITE, "Black", "lm")
    text(d, (198, 36), "현장 관제 대시보드", 20, GREY, "Regular", "lm")
    rrect(d, (430, 20, 730, 52), 16, fill=CARD2)
    text(d, (580, 36), "ALUMINUM FRAME CELL · ARM-01", 15, GREY, "Bold", "mm", spacing=1)
    # 오른쪽: LIVE + 시계 + 긴급정지
    if live:
        blink = 0.6 + 0.4 * math.sin(t_abs * 5)
        rrect(d, (1380, 20, 1474, 52), 16, fill=(40, 16, 16))
        d.ellipse((1394, 30, 1406, 42), fill=mix((40, 16, 16), RED, blink))
        text(d, (1442, 36), "LIVE", 16, RED, "Bold", "mm", spacing=2)
    text(d, (1600, 36), clock, 20, WHITE, "Medium", "mm")
    rrect(d, (1700, 18, 1880, 54), 10, fill=(150, 24, 24))
    text(d, (1790, 36), "긴급 정지", 18, WHITE, "Bold", "mm")
    # 단계 줄
    d.rectangle((0, 73, W, 160), fill=(15, 15, 15))
    d.line((0, 160, W, 160), fill=LINE)
    n = len(STEPS)
    xs = [140 + k * (W - 280) / (n - 1) for k in range(n)]
    for k in range(n - 1):
        f = clamp(step - k)
        d.line((xs[k] + 22, 104, xs[k + 1] - 22, 104), fill=LINE, width=3)
        if f > 0:
            d.line((xs[k] + 22, 104, xs[k] + 22 + (xs[k + 1] - xs[k] - 44) * f, 104), fill=GREEN, width=3)
    for k, s in enumerate(STEPS):
        x = xs[k]
        if step >= k + 1 - 1e-6:          # 끝남
            d.ellipse((x - 18, 86, x + 18, 122), fill=(14, 60, 32), outline=GREEN, width=2)
            d.line([(x - 8, 104), (x - 2, 111), (x + 9, 97)], fill=GREEN, width=3)
            col = GREY
        elif step >= k - 1e-6:            # 지금
            g = 0.5 + 0.5 * math.sin(t_abs * 4)
            r = 22 + 4 * g
            d.ellipse((x - r, 104 - r, x + r, 104 + r), outline=mix((15, 15, 15), GREEN, 0.35), width=2)
            d.ellipse((x - 18, 86, x + 18, 122), fill=GREEN)
            text(d, (x, 104), str(k + 1), 18, (0, 0, 0), "Black", "mm")
            col = WHITE
        else:
            d.ellipse((x - 18, 86, x + 18, 122), fill=(15, 15, 15), outline=(70, 70, 70), width=2)
            text(d, (x, 104), str(k + 1), 18, DIM, "Bold", "mm")
            col = DIM
        text(d, (x, 142), s, 19, col, "Bold" if col == WHITE else "Medium", "mm")
    return im, d


def panel_card(d, y0, h, title, tag=None, tagc=GREEN, a=1.0):
    rrect(d, (PX0, y0, PX1, y0 + h), 16, fill=mix(BG, CARD, a), outline=mix(BG, LINE, a))
    text(d, (PX0 + 26, y0 + 32), title, 19, mix(BG, GREY, a), "Bold", "lm", spacing=1)
    if tag:
        f = F(15, "Bold")
        w = f.getlength(tag) + 24
        rrect(d, (PX1 - 26 - w, y0 + 18, PX1 - 26, y0 + 46), 14, fill=mix(BG, mix(CARD, tagc, 0.18), a))
        text(d, (PX1 - 26 - w / 2, y0 + 32), tag, 15, mix(BG, tagc, a), "Bold", "mm")


def main_frame(im, d, title, badge=None, badgec=GREEN):
    rrect(d, (MX0, MY0, MX1, MY1), 18, fill=(10, 10, 10), outline=LINE)
    text(d, (MX0 + 24, MY0 + 30), title, 20, WHITE, "Bold", "lm")
    if badge:
        f = F(15, "Bold")
        w = f.getlength(badge) + 26
        rrect(d, (MX1 - 24 - w, MY0 + 16, MX1 - 24, MY0 + 44), 14, fill=mix(CARD, badgec, 0.2))
        text(d, (MX1 - 24 - w / 2, MY0 + 30), badge, 15, badgec, "Bold", "mm")


VX0, VY0, VX1, VY1 = MX0 + 16, MY0 + 60, MX1 - 16, MY1 - 16   # 화면 안 영상 자리


def put_video(im, frame, box=(VX0, VY0, VX1, VY1), cover=True, r=12, a=1.0):
    x0, y0, x1, y1 = box
    f = fit_img(frame, int(x1 - x0), int(y1 - y0), cover=cover)
    paste_round(im, f, (int(x0 + (x1 - x0 - f.width) / 2), int(y0 + (y1 - y0 - f.height) / 2)), r, a)
    return f


def clock_of(sec):
    """2026-12-13 18:58:46(녹화 시작)부터 sec초."""
    s = 18 * 3600 + 58 * 60 + 46 + int(sec)
    return "%02d:%02d:%02d" % (s // 3600, s // 60 % 60, s % 60)


def bar(d, x0, y, w, frac, h=10, col=GREEN, back=(44, 44, 44)):
    rrect(d, (x0, y, x0 + w, y + h), h // 2, fill=back)
    if frac > 0.005:
        rrect(d, (x0, y, x0 + max(h, w * clamp(frac)), y + h), h // 2, fill=col)


def ring(d, cx, cy, r, frac, w=12, col=GREEN):
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(44, 44, 44), width=w)
    if frac > 0:
        d.arc((cx - r, cy - r, cx + r, cy + r), -90, -90 + 360 * clamp(frac), fill=col, width=w)


def toast(im, s, a, y=MY1 - 70, col=GREEN):
    if a <= 0:
        return
    t = Image.new("RGBA", (W, H))
    td = ImageDraw.Draw(t)
    f = F(22, "Bold")
    w = f.getlength(s) + 90
    cx = (MX0 + MX1) / 2
    yy = y + 20 * (1 - a)
    rrect(td, (cx - w / 2, yy - 28, cx + w / 2, yy + 28), 28, fill=(16, 16, 16, 235), outline=col + (255,), width=2)
    td.ellipse((cx - w / 2 + 22, yy - 9, cx - w / 2 + 40, yy + 9), fill=col)
    text(td, (cx + 14, yy), s, 22, WHITE, "Bold", "mm")
    alpha_paste(im, t, a)


# ---------------------------------------------------------------- 5a. 주위 인지
def s_scan(A, t, T, tg):
    T1 = 11.0   # 바깥 영상 → 3D 지도
    im, d = shell(0 + 0.0, tg, clock_of(-160 + t))
    if t < T1 + 0.6:
        main_frame(im, d, "현장 카메라 · 팔이 주변을 둘러보는 중", "SCANNING", ORANGE)
        put_video(im, A.scan_ext.at(t * 1.0 + 1.0))
    if t > T1:
        a = ramp(t, T1, 0.6)
        c = Image.new("RGBA", (W, H))
        cd = ImageDraw.Draw(c)
        main_frame(c, cd, "3D 지도 · 관절 각 + 손목 카메라로 세운 작업 공간", "MAP READY", GREEN)
        put_video(c, A.scan_map.at(8 + (t - T1) * 1.6))
        alpha_paste(im, c, a)
    # 손목 카메라 작은 화면(둘러보기 시점이 넘어감)
    nv = 59
    k = int(clamp(t / (T1 - 0.5), 0, 1) * (nv - 1))
    wx0, wy0 = VX1 - 400, VY1 - 268
    if t < T1 + 0.6:
        rrect(d, (wx0 - 6, wy0 - 6, VX1 - 10, VY1 - 10), 14, fill=(10, 10, 10))
        v = A.scan_view(int(re.findall(r"\d+", A.scan_imgs[k].name)[0]))
        put_video(im, v, (wx0, wy0, VX1 - 16, VY1 - 16), cover=True, r=10)
        text(d, (wx0 + 14, wy0 + 22), "손목 카메라 · 시점 %02d/59" % (k + 1), 16, WHITE, "Bold", "lm")
    # 오른쪽 패널
    panel_card(d, 180, 300, "둘러보기 진행", "자동", GREEN)
    frac = clamp(t / (T1 - 0.5))
    ring(d, PX0 + 120, 335, 82, frac)
    text(d, (PX0 + 120, 322), "%d" % (1 + int(frac * 58)), 52, WHITE, "Black", "mm")
    text(d, (PX0 + 120, 368), "/ 59 시점", 17, GREY, "Medium", "mm")
    rows = (("가까운 고리", 0.0, 0.34), ("가운데 고리", 0.34, 0.68), ("먼 고리", 0.68, 1.0))
    for i, (s, f0, f1) in enumerate(rows):
        y = 262 + i * 62
        ff = clamp((frac - f0) / (f1 - f0))
        text(d, (PX0 + 240, y), s, 19, WHITE if ff > 0 else DIM, "Bold", "lm")
        bar(d, PX0 + 240, y + 20, 270, ff, 8)
    panel_card(d, 500, 250, "인지 방식", None)
    lines = (("관절 각", "팔이 어디를 보는지 정확히 안다"), ("손목 카메라 1대", "추가 센서 없이 여러 시점"), ("3D 지도", "길이는 팔 링크에서, 지어내지 않음"))
    for i, (a_, b_) in enumerate(lines):
        y = 560 + i * 60
        d.ellipse((PX0 + 28, y - 6, PX0 + 40, y + 6), fill=GREEN)
        text(d, (PX0 + 56, y - 2), a_, 20, WHITE, "Bold", "lm")
        text(d, (PX0 + 56 + F(20, "Bold").getlength(a_) + 14, y - 1), b_, 17, GREY, "Regular", "lm")
    panel_card(d, 770, 270, "작업 공간", "MAP", GREEN if t > T1 else DIM)
    a = ramp(t, T1 + 0.3, 0.6)
    stats = (("시점", "59"), ("고리", "3"), ("둘러보기", "약 70초"))
    for i, (k_, v_) in enumerate(stats):
        x = PX0 + 30 + i * 175
        text(d, (x, 870), k_, 17, GREY, "Medium", "lm")
        text(d, (x, 920), v_ if a > 0 else "—", 40, mix(BG, WHITE, max(a, 0.3)), "Black", "lm")
    text(d, (PX0 + 30, 990), "지도 완성 → 이음 자리 찾기로" if a > 0 else "지도 쌓는 중…", 18, GREEN if a > 0 else DIM, "Bold", "lm")
    toast(im, "주변 3D 지도 완성 · 59시점", ramp(t, T1 + 1.2, 0.5) * (1 - ramp(t, T - 1.2, 0.4)))
    return im


# ---------------------------------------------------------------- 5b. 용접 구역 확인
ZONE_ORDER = "ABCDE"


def zone_info(A, k):
    c = A.zones["corners"][k]
    arms = [round(x["length_mm"]) for x in c["arms"]]
    fit = A.fit.get(k, {})
    nv = len(fit.get("views", [])) if k != "C" else None
    return arms, nv, c.get("taught", False)


def draw_zone_view(A, k, box, prog=1.0, heat=0.0, label=True, tg=0.0):
    """그 코너를 가장 잘 본 시점 사진 + 모델 확률(초록 빛) + 이음새(빛나는 선) + 마디."""
    seq = A.best[k]
    v = A.scan_view(seq)
    x0, y0, x1, y1 = box
    bw, bh = int(x1 - x0), int(y1 - y0)
    p = A.views[seq]["corners"][k]
    n = np.array(p[0])
    # 마디가 가운데 오게 잘라 키움
    z = 1.8
    cw, ch = 960 / z, 600 / z
    if bw / bh > cw / ch:
        ch = cw * bh / bw
    else:
        cw = ch * bw / bh
    cx, cy = clamp(n[0], cw / 2, 960 - cw / 2), clamp(n[1], ch / 2, 600 - ch / 2)
    crop = (cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2)
    s = bw / cw
    img = v.crop(tuple(int(q) for q in crop)).resize((bw, bh), Image.LANCZOS)
    base = Image.new("RGBA", (bw, bh))
    base.paste(img, (0, 0))
    if heat > 0:
        pr = A.prob(seq).crop(tuple(int(q) for q in crop)).resize((bw, bh), Image.BILINEAR)
        g = Image.new("RGBA", (bw, bh), GREEN + (0,))
        g.putalpha(pr.point(lambda q: int(min(255, max(0, (q - 70) * 1.6)) * heat)))
        base.alpha_composite(g)
    to = lambda q: (float((q[0] - crop[0]) * s), float((q[1] - crop[1]) * s))
    N = to(n)
    segs = []
    for q in p[1:]:
        E = to(q)
        segs.append((N, (N[0] + (E[0] - N[0]) * prog, N[1] + (E[1] - N[1]) * prog)))
    if prog > 0:
        glow_lines_local(base, segs, GREEN, 7, 9)
        dd = ImageDraw.Draw(base)
        pulse = 0.5 + 0.5 * math.sin(tg * 5)
        r = 10 + 8 * pulse
        dd.ellipse((N[0] - r, N[1] - r, N[0] + r, N[1] + r), outline=ORANGE + (int(200 * (1 - pulse * 0.5)),), width=3)
        dd.ellipse((N[0] - 7, N[1] - 7, N[0] + 7, N[1] + 7), fill=ORANGE)
        if label:
            rrect(dd, (N[0] + 18, N[1] - 58, N[0] + 70, N[1] - 14), 10, fill=(0, 0, 0, 200), outline=GREEN + (255,), width=2)
            text(dd, (N[0] + 44, N[1] - 36), k, 26, GREEN, "Black", "mm")
    return base


def glow_lines_local(base, segs, color, width, blur):
    g = Image.new("RGBA", base.size)
    gd = ImageDraw.Draw(g)
    for p, q in segs:
        gd.line([p, q], fill=color + (255,), width=width * 3)
    g = g.filter(ImageFilter.GaussianBlur(blur))
    g.putalpha(g.getchannel("A").point(lambda v: int(v * 0.85)))
    base.alpha_composite(g)
    gd = ImageDraw.Draw(base)
    for p, q in segs:
        gd.line([p, q], fill=color + (255,), width=width)
        gd.line([p, q], fill=(225, 255, 232, 255), width=max(2, width // 3))


def zone_list(d, t, y0, shown, status=None, hi=None, tg=0.0):
    """오른쪽 패널의 구역 카드 다섯. shown[k] 0~1. status[k]: None·'approved'·'hold'·'done'·'welding'."""
    for i, k in enumerate(ZONE_ORDER):
        a = shown.get(k, 0)
        if a <= 0:
            continue
        y = y0 + i * 118
        st = (status or {}).get(k)
        border = GREEN if (hi == k) else LINE
        rrect(d, (PX0, y, PX1, y + 106), 14, fill=mix(BG, CARD2 if hi == k else CARD, a), outline=mix(BG, border, a), width=2 if hi == k else 1)
        rrect(d, (PX0 + 18, y + 18, PX0 + 88, y + 88), 12, fill=mix(BG, (14, 50, 28), a))
        text(d, (PX0 + 53, y + 53), k, 40, mix(BG, GREEN, a), "Black", "mm")
        arms, nv, taught = zone_info(A_GLOBAL, k)
        text(d, (PX0 + 108, y + 34), "코너 이음 · 이음새 %d줄" % len(arms), 21, mix(BG, WHITE, a), "Bold", "lm")
        sub = " / ".join("%dmm" % L for L in arms) + ("  ·  티칭 경로" if taught else "  ·  %d시점이 확인" % nv)
        text(d, (PX0 + 108, y + 70), sub, 17, mix(BG, GREY, a), "Regular", "lm")
        tag, tc = None, GREEN
        if k in "DE" and st is None:
            tag, tc = "NEW", ORANGE
        if st == "approved":
            tag, tc = "승인", GREEN
        elif st == "hold":
            tag, tc = "보류", ORANGE
        elif st == "welding":
            tag, tc = "용접 중", ORANGE
        elif st == "done":
            tag, tc = "완료", GREEN
        elif st == "queued":
            tag, tc = "대기", GREY
        if tag:
            f = F(16, "Bold")
            w = f.getlength(tag) + 28
            rrect(d, (PX1 - 22 - w, y + 38, PX1 - 22, y + 68), 15, fill=mix(BG, mix(CARD, tc, 0.22), a))
            text(d, (PX1 - 22 - w / 2, y + 53), tag, 16, mix(BG, tc, a), "Bold", "mm")


def mini_map(d, box, a=1.0, hi=None, status=None, tg=0.0):
    """위에서 본 구역 자리(밑동 기준, 실제 mm)."""
    x0, y0, x1, y1 = box
    rrect(d, box, 14, fill=mix(BG, (14, 14, 14), a), outline=mix(BG, LINE, a))
    # 좌표: x(앞) 200~400 → 화면 아래→위, y(왼쪽) -230~300 → 화면 오른→왼
    def P(x, y):
        u = x1 - 30 - (y + 230) / 530 * (x1 - x0 - 60)
        v = y1 - 30 - (x - 180) / 230 * (y1 - y0 - 70)
        return u, v
    for gx in range(200, 420, 50):
        d.line([P(gx, -230), P(gx, 300)], fill=mix(BG, (30, 30, 30), a))
    for k in ZONE_ORDER:
        n = A_GLOBAL.zones["corners"][k]["node_mm"]
        u, v = P(n[0], n[1])
        st = (status or {}).get(k)
        col = ORANGE if st in ("hold", "welding") else GREEN
        if st == "queued":
            col = GREY
        if hi == k:
            r = 16 + 5 * (0.5 + 0.5 * math.sin(tg * 5))
            d.ellipse((u - r, v - r, u + r, v + r), outline=mix(BG, col, a), width=2)
        d.ellipse((u - 8, v - 8, u + 8, v + 8), fill=mix(BG, col, a))
        text(d, (u + 14, v - 2), k, 20, mix(BG, WHITE, a), "Black", "lm")
    text(d, (x0 + 16, y0 + 22), "위에서 본 자리 · 팔 밑동 기준", 15, mix(BG, GREY, a), "Bold", "lm")


def s_zones(A, t, T, tg):
    im, d = shell(1, tg, clock_of(-60 + t))
    main_frame(im, d, "AI 이음새 인식 · 둘러보기 사진 위에 3D로 맞춘 용접 구역", "AI DETECT", GREEN)
    per = (T - 1.0) / 5
    i = int(clamp((t - 0.3) / per, 0, 4.999))
    k = ZONE_ORDER[i]
    tl = t - 0.3 - i * per
    prog = ramp(tl, 0.5, 0.9)
    heat = ramp(tl, 0.0, 0.4) * (1 - 0.5 * ramp(tl, 1.4, 0.6))
    zv = draw_zone_view(A, k, (VX0, VY0, VX1, VY1), prog, heat, tg=tg)
    fade = ramp(tl, 0, 0.35)
    paste_round(im, zv, (VX0, VY0), 12, fade)
    # 왼쪽 위 설명 띠
    arms, nv, taught = zone_info(A, k)
    o = Image.new("RGBA", (W, H))
    od = ImageDraw.Draw(o)
    rrect(od, (VX0 + 20, VY0 + 20, VX0 + 560, VY0 + 148), 14, fill=(0, 0, 0, 190))
    text(od, (VX0 + 44, VY0 + 58), "구역 %s" % k, 32, GREEN, "Black", "lm")
    text(od, (VX0 + 190, VY0 + 58), "코너 이음 · NEW" if k in "DE" else "코너 이음", 22, WHITE, "Bold", "lm")
    text(od, (VX0 + 44, VY0 + 112), "이음새 %s" % " · ".join("%dmm" % L for L in arms) + ("  |  티칭 경로" if taught else "  |  %d시점 투표" % nv), 19, GREY, "Medium", "lm")
    # 범례
    rrect(od, (VX1 - 380, VY1 - 64, VX1 - 20, VY1 - 20), 12, fill=(0, 0, 0, 190))
    od.line((VX1 - 356, VY1 - 42, VX1 - 320, VY1 - 42), fill=GREEN, width=5)
    text(od, (VX1 - 308, VY1 - 42), "용접 경로", 16, WHITE, "Bold", "lm")
    od.ellipse((VX1 - 210, VY1 - 50, VX1 - 194, VY1 - 34), fill=ORANGE)
    text(od, (VX1 - 184, VY1 - 42), "이음 자리(마디)", 16, WHITE, "Bold", "lm")
    im.alpha_composite(o)
    # 오른쪽: 구역 목록 + 지도
    shown = {z: ramp(t, 0.3 + j * per + 0.8, 0.4) for j, z in enumerate(ZONE_ORDER)}
    text(d, (PX0 + 4, 200), "찾은 용접 구역", 22, WHITE, "Bold", "lm")
    n_found = sum(1 for v in shown.values() if v > 0)
    text(d, (PX1 - 4, 200), "%d / 5" % n_found, 22, GREEN, "Black", "rm")
    zone_list(d, t, 228, shown, hi=k, tg=tg)
    mini_map(d, (PX0, 826, PX1, 1040), 1.0, hi=k, status={z: (None if shown[z] > 0 else "queued") for z in ZONE_ORDER}, tg=tg)
    return im


# ---------------------------------------------------------------- 5c. 관리자 승인
def s_approve(A, t, T, tg):
    im, d = shell(2, tg, clock_of(-20 + t))
    main_frame(im, d, "관리자 승인 · 로봇이 제안한 용접 구역을 사람이 고른다", "HUMAN REVIEW", ORANGE)
    # 다섯 카드(위 셋, 아래 둘)
    gx0, gy0 = VX0, VY0
    cw, chh = (VX1 - VX0 - 2 * 18) / 3, (VY1 - VY0 - 18) / 2
    boxes = {}
    for i, k in enumerate(ZONE_ORDER):
        r, c = divmod(i, 3)
        x = gx0 + c * (cw + 18) + (0 if r == 0 else (cw + 18) / 2)
        y = gy0 + r * (chh + 18)
        boxes[k] = (x, y, x + cw, y + chh)
    # 클릭 계획: (시각, 구역, 동작)
    plan = [(1.2, "A", "approved"), (2.0, "B", "approved"), (2.8, "C", "approved"), (3.7, "D", "hold"), (4.4, "E", "hold")]
    go_t = 5.6
    status = {}
    for tc, k, st in plan:
        if t >= tc:
            status[k] = st
    for k in ZONE_ORDER:
        x0, y0, x1, y1 = boxes[k]
        st = status.get(k)
        zv = draw_zone_view(A, k, (x0, y0, x1, y1 - 84), 1.0, 0.0, label=False, tg=tg)
        paste_round(im, zv, (int(x0), int(y0)), 12)
        border = GREEN if st == "approved" else ORANGE if st == "hold" else LINE
        rrect(d, (x0, y0, x1, y1), 12, outline=border, width=3 if st else 1)
        d.rectangle((x0 + 2, y1 - 84, x1 - 2, y1 - 2), fill=CARD)
        text(d, (x0 + 20, y1 - 56), k, 30, GREEN, "Black", "lm")
        arms, nv, taught = zone_info(A, k)
        text(d, (x0 + 56, y1 - 56), "이음새 %d줄 · %s" % (len(arms), "티칭 경로" if taught else "AI 인식"), 17, WHITE, "Bold", "lm")
        text(d, (x0 + 20, y1 - 24), ("경로 검증 전 · 다음에" if st == "hold" else " / ".join("%dmm" % L for L in arms)), 15, ORANGE if st == "hold" else GREY, "Regular", "lm")
        # 버튼
        bx = x1 - 196
        if st is None:
            rrect(d, (bx, y1 - 72, bx + 84, y1 - 36), 10, fill=(14, 60, 32), outline=GREEN)
            text(d, (bx + 42, y1 - 54), "승인", 17, GREEN, "Bold", "mm")
            rrect(d, (bx + 94, y1 - 72, bx + 178, y1 - 36), 10, fill=CARD2, outline=LINE)
            text(d, (bx + 136, y1 - 54), "보류", 17, GREY, "Bold", "mm")
        else:
            tag, tc_ = ("✓ 승인됨", GREEN) if st == "approved" else ("보류", ORANGE)
            rrect(d, (bx + 40, y1 - 72, bx + 178, y1 - 36), 10, fill=mix(CARD, tc_, 0.25))
            text(d, (bx + 109, y1 - 54), tag, 17, tc_, "Bold", "mm")
    # 커서
    tgt = [(0.4, ((VX0 + VX1) / 2, (VY0 + VY1) / 2))]
    for tc, k, st in plan:
        x0, y0, x1, y1 = boxes[k]
        bx = x1 - 196
        tgt.append((tc, (bx + 42 if st == "approved" else bx + 136, y1 - 54)))
    btn = (PX0 + 30, 940, PX1 - 30, 1012)
    tgt.append((go_t, ((btn[0] + btn[2]) / 2, (btn[1] + btn[3]) / 2)))
    # 위치 보간
    pos = tgt[0][1]
    for (ta, pa), (tb, pb) in zip(tgt, tgt[1:]):
        if t >= tb:
            pos = pb
        elif t >= ta:
            u = ease((t - ta) / max(0.01, (tb - ta) * 0.75))
            pos = (pa[0] + (pb[0] - pa[0]) * u, pa[1] + (pb[1] - pa[1]) * u)
            break
    click = 0.0
    for tc, _ in tgt[1:]:
        if 0 <= t - tc < 0.45:
            click = (t - tc) / 0.45
    # 오른쪽 패널
    text(d, (PX0 + 4, 200), "승인 요청", 22, WHITE, "Bold", "lm")
    zone_list(d, t, 228, {k: 1 for k in ZONE_ORDER}, status=status)
    rrect(d, (PX0, 826, PX1, 1040), 16, fill=CARD, outline=LINE)
    na = sum(1 for v in status.values() if v == "approved")
    nh = sum(1 for v in status.values() if v == "hold")
    text(d, (PX0 + 30, 864), "승인 %d" % na, 30, GREEN, "Black", "lm")
    text(d, (PX0 + 190, 864), "보류 %d" % nh, 30, ORANGE, "Black", "lm")
    text(d, (PX0 + 30, 904), "승인해야만 로봇이 움직입니다", 17, GREY, "Regular", "lm")
    ready = na == 3 and nh == 2
    pressed = t >= go_t
    rrect(d, btn, 14, fill=GREEN if ready else (44, 44, 44))
    text(d, ((btn[0] + btn[2]) / 2, (btn[1] + btn[3]) / 2), ("용접 시작 ▶" if not pressed else "로봇에 전송됨"), 24, (0, 0, 0) if ready else DIM, "Black", "mm")
    o = Image.new("RGBA", (W, H))
    cursor(ImageDraw.Draw(o), pos[0], pos[1], click)
    im.alpha_composite(o)
    toast(im, "승인한 구역 A · B · C → 로봇에 전송", ramp(t, go_t + 0.3, 0.4))
    return im


# ---------------------------------------------------------------- 5d. 용접 진행
# 실제 실행(18:58:46 녹화 시작) 구간: 모서리마다 바라보기 자세 → 미끄러지기
WELD_SEGS = [("A", 9.0, 42.0), ("B", 49.0, 76.0), ("C", 84.0, 112.0)]
FAST = 4.0       # 아크 없는 이동은 4배속, 아크가 켜진 미끄러지기는 실제 속도
_WMAP = None


def weld_map():
    """데모 장마다 (구역, 녹화 시간, 배속)."""
    global _WMAP
    if _WMAP is None:
        on = A_GLOBAL.arc_on
        lit = lambda rt: any(on[int(clamp(q * 15, 0, len(on) - 1))] > 0.02 for q in (rt - 0.6, rt, rt + 0.6))
        out = []
        for k, a, b in WELD_SEGS:
            rt = a
            while rt < b:
                sp = 1.0 if lit(rt) else FAST
                out.append((k, rt, sp))
                rt += sp / FPS
        _WMAP = out
    return _WMAP


def weld_clock(t):
    m = weld_map()
    return m[int(clamp(t * FPS, 0, len(m) - 1))]


def weld_len():
    return len(weld_map()) / FPS


def zone_progress(A, k, rt):
    pts = A.run[k]
    n = 30 if k == "A" else 32
    done = [kk for tt, kk in pts if tt <= rt]
    if not done:
        return 0.0
    if rt > pts[-1][0] + 0.5:
        return 1.0
    return clamp((max(done) + 1) / n)


def s_weld(A, t, T, tg):
    k, rt, sp = weld_clock(t)
    im, d = shell(3, tg, clock_of(rt))
    arc_on = A.arc_on[int(clamp(rt * 15, 0, len(A.arc_on) - 1))] > 0.02
    main_frame(im, d, "손목 카메라 · 아크광 + 실시간 보간 경로   |   구역 %s" % k, "ARC ON" if arc_on else "이동 중", ORANGE if arc_on else GREY)
    put_video(im, A.arc.at(rt), cover=True)
    # 일반 뷰 작은 화면
    px0, py0 = VX1 - 420, VY1 - 280
    rrect(d, (px0 - 6, py0 - 6, VX1 - 10, VY1 - 10), 14, fill=(10, 10, 10))
    put_video(im, A.plain.at(rt), (px0, py0, VX1 - 16, VY1 - 16), cover=True, r=10)
    o = Image.new("RGBA", (W, H))
    od = ImageDraw.Draw(o)
    rrect(od, (px0 + 10, py0 + 10, px0 + 170, py0 + 40), 10, fill=(0, 0, 0, 180))
    text(od, (px0 + 90, py0 + 25), "일반 카메라 뷰", 15, WHITE, "Bold", "mm")
    sl = "실제 속도" if sp == 1 else "%d× 배속" % sp
    rrect(od, (MX1 - 300, MY0 + 16, MX1 - 170, MY0 + 44), 14, fill=(0, 0, 0, 255), outline=(ORANGE if sp == 1 else LINE) + (255,))
    text(od, (MX1 - 235, MY0 + 30), sl, 15, ORANGE if sp == 1 else WHITE, "Bold", "mm")
    im.alpha_composite(o)
    # 오른쪽
    text(d, (PX0 + 4, 200), "용접 진행", 22, WHITE, "Bold", "lm")
    order = "ABC"
    tot = 0.0
    for i, z in enumerate(order):
        p = zone_progress(A, z, rt)
        tot += p
        y = 232 + i * 122
        cur = z == k and p < 1
        rrect(d, (PX0, y, PX1, y + 108), 14, fill=CARD2 if cur else CARD, outline=ORANGE if cur else LINE, width=2 if cur else 1)
        text(d, (PX0 + 26, y + 36), z, 36, GREEN, "Black", "lm")
        st = "완료" if p >= 1 else ("용접 중" if cur and p > 0 else ("이동 중" if cur else "대기"))
        sc = GREEN if p >= 1 else ORANGE if cur else GREY
        text(d, (PX0 + 76, y + 36), "구역 %s · 이음새 2줄" % z, 20, WHITE, "Bold", "lm")
        text(d, (PX1 - 26, y + 36), st, 18, sc, "Bold", "rm")
        bar(d, PX0 + 26, y + 70, PX1 - PX0 - 140, p, 12, GREEN if p >= 1 else ORANGE)
        text(d, (PX1 - 26, y + 76), "%d%%" % round(p * 100), 18, WHITE, "Bold", "rm")
    # D·E 보류
    rrect(d, (PX0, 600, PX1, 660), 14, fill=CARD, outline=LINE)
    text(d, (PX0 + 26, 630), "D · E", 20, ORANGE, "Black", "lm")
    text(d, (PX0 + 100, 630), "보류 · 관리자 결정으로 이번 작업에서 제외", 17, GREY, "Regular", "lm")
    # 상태 카드
    rrect(d, (PX0, 680, PX1, 1040), 16, fill=CARD, outline=LINE)
    text(d, (PX0 + 26, 714), "실시간 상태", 19, GREY, "Bold", "lm", spacing=1)
    ring(d, PX0 + 120, 850, 84, tot / 3, 14, GREEN)
    text(d, (PX0 + 120, 838), "%d%%" % round(tot / 3 * 100), 44, WHITE, "Black", "mm")
    text(d, (PX0 + 120, 882), "전체", 16, GREY, "Medium", "mm")
    rows = (("아크", "ON" if arc_on else "OFF", ORANGE if arc_on else DIM), ("경과", "%d초" % max(0, rt - 3), WHITE),
            ("보간", "실시간 · 12걸음", GREEN), ("경로", "승인된 3구역", WHITE))
    for i, (a_, b_, c_) in enumerate(rows):
        y = 770 + i * 58
        text(d, (PX0 + 250, y), a_, 17, GREY, "Medium", "lm")
        text(d, (PX0 + 330, y), b_, 21, c_, "Bold", "lm")
    return im


# ---------------------------------------------------------------- 5e. 결과
def s_result(A, t, T, tg):
    im, d = shell(4, tg, clock_of(126 + t))
    main_frame(im, d, "작업 결과 · 2026-12-13 18:58 A·B·C 연속 용접", "COMPLETE", GREEN)
    # KPI 줄
    kpis = (("용접 구역", "3 / 3", "승인한 구역 모두 완료"), ("이음새", "6 / 6", "구역마다 2줄"),
            ("작업 시간", "1분 50초", "첫 구역 → 마지막 구역"), ("사람 개입", "승인 1회", "작업 중 손대지 않음"))
    kw = (VX1 - VX0 - 3 * 18) / 4
    for i, (a_, b_, c_) in enumerate(kpis):
        a = ramp(t, 0.2 + 0.12 * i, 0.5)
        x = VX0 + i * (kw + 18)
        y = VY0 + 6 + 20 * (1 - a)
        rrect(d, (x, y, x + kw, y + 150), 14, fill=mix(BG, CARD, a), outline=mix(BG, LINE, a))
        text(d, (x + 24, y + 34), a_, 18, mix(BG, GREY, a), "Bold", "lm")
        text(d, (x + 24, y + 86), b_, 44, mix(BG, GREEN if i < 2 else WHITE, a), "Black", "lm")
        text(d, (x + 24, y + 128), c_, 15, mix(BG, DIM, a), "Regular", "lm")
    # 구역별 줄: 끝난 뒤 사진 + 시간 막대
    durs = {"A": (3, 43), "B": (43, 76), "C": (76, 113)}  # run.log 기준(바라보기 → 물러남), 초
    pts = {"A": 30, "B": 32, "C": 32}
    y0 = VY0 + 186
    for i, k in enumerate("ABC"):
        a = ramp(t, 0.8 + 0.25 * i, 0.5)
        if a <= 0:
            continue
        y = y0 + i * 196
        c = Image.new("RGBA", (W, H))
        cd = ImageDraw.Draw(c)
        rrect(cd, (VX0, y, VX1, y + 180), 14, fill=CARD + (255,), outline=LINE + (255,))
        th = A.plain2.at(durs[k][1] - 2)
        paste_round(c, fit_img(th, 280, 156, cover=True), (VX0 + 12, y + 12), 10)
        text(cd, (VX0 + 316, y + 40), "구역 %s" % k, 30, GREEN, "Black", "lm")
        text(cd, (VX0 + 440, y + 40), "이음새 2줄 · 짚은 점 %d개" % pts[k], 20, WHITE, "Bold", "lm")
        dd = durs[k][1] - durs[k][0]
        text(cd, (VX0 + 316, y + 92), "작업 시간", 16, GREY, "Medium", "lm")
        bar(cd, VX0 + 410, y + 86, 380, dd / 40 * ramp(t, 1.0 + 0.25 * i, 0.8), 12, GREEN)
        text(cd, (VX0 + 806, y + 92), "%d초" % dd, 20, WHITE, "Bold", "lm")
        text(cd, (VX0 + 316, y + 140), "아크광 속에서도 보간 경로로 끝까지 · 사람 검수 대기", 16, DIM, "Regular", "lm")
        # 검수 버튼
        rv = t >= 3.4 + 0.5 * i
        bx = VX1 - 210
        if rv:
            rrect(cd, (bx, y + 62, bx + 180, y + 118), 12, fill=(14, 60, 32), outline=GREEN + (255,), width=2)
            text(cd, (bx + 90, y + 90), "✓ 검수 합격", 20, GREEN, "Bold", "mm")
        else:
            rrect(cd, (bx, y + 62, bx + 180, y + 118), 12, fill=CARD2, outline=ORANGE + (255,), width=2)
            text(cd, (bx + 90, y + 90), "검수 대기", 20, ORANGE, "Bold", "mm")
        alpha_paste(im, c, a)
    # 커서가 검수 버튼을 차례로 누름
    if t > 2.6:
        pts_ = [(2.6, (VX1 - 300, VY1 - 60))] + [(3.4 + 0.5 * i, (VX1 - 120, y0 + i * 196 + 90)) for i in range(3)]
        pos = pts_[0][1]
        for (ta, pa), (tb, pb) in zip(pts_, pts_[1:]):
            if t >= tb:
                pos = pb
            elif t >= ta:
                u = ease((t - ta) / max(0.01, (tb - ta) * 0.75))
                pos = (pa[0] + (pb[0] - pa[0]) * u, pa[1] + (pb[1] - pa[1]) * u)
                break
        click = 0.0
        for tc, _ in pts_[1:]:
            if 0 <= t - tc < 0.45:
                click = (t - tc) / 0.45
        if t < 5.6:
            o = Image.new("RGBA", (W, H))
            cursor(ImageDraw.Draw(o), pos[0], pos[1], click)
            im.alpha_composite(o)
    # 오른쪽 패널
    text(d, (PX0 + 4, 200), "구역 상태", 22, WHITE, "Bold", "lm")
    status = {"A": "done", "B": "done", "C": "done", "D": "hold", "E": "hold"}
    zone_list(d, t, 228, {k: 1 for k in ZONE_ORDER}, status=status)
    rrect(d, (PX0, 826, PX1, 1040), 16, fill=CARD, outline=LINE)
    a = ramp(t, 5.0, 0.6)
    text(d, (PX0 + 30, 866), "작업 기록 저장", 22, WHITE, "Bold", "lm")
    text(d, (PX0 + 30, 904), "영상 · 경로 · 판정이 한 묶음으로", 17, GREY, "Regular", "lm")
    bar(d, PX0 + 30, 940, PX1 - PX0 - 60, ramp(t, 4.6, 1.4), 10)
    text(d, (PX0 + 30, 990), "→ 연구자 대시보드로 · 모델 개선에 사용", 18, mix(BG, GREEN, a), "Bold", "lm")
    toast(im, "검수 완료 · 다음 작업 대기", ramp(t, 5.8, 0.5))
    return im


# ---------------------------------------------------------------- 6. 맺음
def s_closing(A, t, T):
    im = bg_frame()
    d = ImageDraw.Draw(im)
    top_progress(d, 1.0)
    a1, a2, a3 = ramp(t, 0.2, 0.6), ramp(t, 0.6, 0.7), ramp(t, 1.4, 0.6)
    cx, cy = W / 2, 360
    d.ellipse((cx - 44, cy - 44, cx + 44, cy + 44), fill=mix(BG, GREEN, a1))
    d.polygon([(cx - 12, cy - 20), (cx - 12, cy + 20), (cx + 22, cy)], fill=mix(BG, (0, 0, 0), a1))
    text(d, (W / 2, 480), "용접공 열 명이 하던 일을, 사람 한 명과 로봇 열 대가.", 30, mix(BG, GREY, a1), "Regular", "mm")
    rich(d, (W / 2, 570), [("오늘 보여드린 ", mix(BG, WHITE, a2)), ("인지 · 용접 · 검수", mix(BG, GREEN, a2)), ("의 흐름으로", mix(BG, WHITE, a2))], 52, "Black")
    text(d, (W / 2, 650), "조선 현장의 미래가 선명하게 그려졌기를 바랍니다.", 52, mix(BG, WHITE, a2), "Black", "mm")
    text(d, (W / 2, 760), "TEAM · 불량없조  —  감사합니다", 24, mix(BG, WHITE, a3), "Bold", "mm", spacing=3)
    return im


# ---------------------------------------------------------------- 이어 붙이기
A_GLOBAL = None


def timeline():
    wl = weld_len()
    return [
        ("cover", 5.5, s_cover, False),
        ("problem", 5.0, s_problem, False),
        ("solution", 5.0, s_solution, False),
        ("bridge", 3.0, s_bridge, False),
        ("scan", 19.0, s_scan, True),
        ("zones", 15.0, s_zones, True),
        ("approve", 8.0, s_approve, True),
        ("weld", wl, s_weld, True),
        ("result", 8.0, s_result, True),
        ("closing", 6.0, s_closing, False),
    ]


XF = 0.5  # 장면 사이 겹침(초)


def render(A, out, only=None, stills=None):
    TL = timeline()
    starts, t0 = [], 0.0
    for name, dur, fn, dash in TL:
        starts.append(t0)
        t0 += dur
    total = t0
    print("길이 %.1f초" % total, [(n, round(s, 1)) for (n, *_), s in zip(TL, starts)], flush=True)

    def frame_at(tg):
        idx = max(i for i, s in enumerate(starts) if s <= tg + 1e-9)
        name, dur, fn, dash = TL[idx]
        tl = tg - starts[idx]
        im = fn(A, tl, dur, tg) if dash else fn(A, tl, dur)
        # 앞 장면에서 넘어올 때 겹침
        if idx > 0 and tl < XF:
            pn, pd, pf, pdash = TL[idx - 1]
            prev = pf(A, pd - 1e-3, pd, tg) if pdash else pf(A, pd - 1e-3, pd)
            a = ease(tl / XF)
            im = Image.blend(prev.convert("RGB"), im.convert("RGB"), a)
        return im.convert("RGB")

    if stills:
        for s in stills:
            frame_at(s).save(str(Path(out).with_name("still_%05.1f.jpg" % s)), quality=90)
        return
    wr = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    n = int(total * FPS)
    rng = range(n)
    if only:
        a, b = [float(x) for x in only.split(":")]
        rng = range(int(a * FPS), int(b * FPS))
    for i in rng:
        wr.write(cv2.cvtColor(np.asarray(frame_at(i / FPS)), cv2.COLOR_RGB2BGR))
        if i % 150 == 0:
            print("  %.0f / %.0f초" % (i / FPS, total), flush=True)
    wr.release()
    print("→", out)


def main():
    global A_GLOBAL
    ap = argparse.ArgumentParser()
    ap.add_argument("--assets", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", default="", help="a:b 초만")
    ap.add_argument("--still", default="", help="이 시각들의 한 장씩(쉼표)")
    a = ap.parse_args()
    A = Assets(a.assets)
    A_GLOBAL = A
    print("코너별 시점", A.best, flush=True)
    render(A, a.out, a.only or None, [float(x) for x in a.still.split(",")] if a.still else None)


if __name__ == "__main__":
    main()
