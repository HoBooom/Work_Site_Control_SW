"""2026 판넬 양식(A0, 841x1189mm)에 A안 포스터 내용을 얹는다. 단위 mm. 같은 폴더에 양식을 template.pptx로 두고 python3 build.py out.pptx (Pretendard 글꼴이 ~/Library/Fonts에 있어야 폭 어림이 맞다)."""
import copy, os, sys
from PIL import ImageFont
from pptx import Presentation
from pptx.util import Mm, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION, XL_LABEL_POSITION
from pptx.oxml.ns import qn
from lxml import etree

HERE = os.path.dirname(os.path.abspath(__file__))
IMG = os.path.join(HERE, 'img')
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, 'panel.pptx')

NAVY, ORANGE, ORANGE_D = '0F2557', 'F39800', 'A84A06'
TINT, OTINT, TEXT, GREY, LINE, MUTE = 'EEF2FA', 'FFF4E0', '1F2937', '4B5563', 'C9D3E3', '9CA3AF'
F_REG, F_SEMI, F_XB = 'Pretendard', 'Pretendard SemiBold', 'Pretendard ExtraBold'
FONTFILE = {F_REG: 'Pretendard-Regular.otf', F_SEMI: 'Pretendard-SemiBold.otf', F_XB: 'Pretendard-ExtraBold.otf'}
_fc = {}
def pil(face):
    if face not in _fc:
        _fc[face] = ImageFont.truetype(os.path.expanduser('~/Library/Fonts/' + FONTFILE[face]), 200)
    return _fc[face]

PT = 0.3528  # mm per pt
def width_mm(text, face, pt):
    return pil(face).getlength(text) / 200 * pt * PT

def wrap_count(runs, pt, w):
    """runs: [(text, face)] — 몇 줄로 접히는지 어림(단어 단위, 한글은 글자 단위로도 끊긴다)."""
    # 한 문단을 토큰(공백 단위)으로 나눠 폭을 더한다
    toks = []
    for text, face in runs:
        parts = text.split(' ')
        for i, p in enumerate(parts):
            toks.append((p + (' ' if i < len(parts) - 1 else ''), face))
    lines, cur = 1, 0.0
    for t, face in toks:
        tw = width_mm(t, face, pt)
        if cur + width_mm(t.rstrip(), face, pt) > w and cur > 0:
            lines += 1; cur = tw
        else:
            cur += tw
    return lines

def line_h(pt, ls):
    return pt * PT * 1.21 * ls

prs = Presentation(os.path.join(HERE, 'template.pptx'))
slide = prs.slides[0]
SH = slide.shapes
REPORT = []

def rgb(h): return RGBColor.from_string(h)

def set_face(run, face):
    rPr = run._r.get_or_add_rPr()
    rPr.set('lang', 'ko-KR'); rPr.set('altLang', 'en-US')
    for tag in ('a:latin', 'a:ea', 'a:cs'):
        el = rPr.find(qn(tag))
        if el is None:
            el = etree.SubElement(rPr, qn(tag))
        el.set('typeface', face)

def rect(x, y, w, h, fill=None, line=None, r=0, name=None, lw=0.6):
    shp = SH.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE if r else MSO_SHAPE.RECTANGLE, Mm(x), Mm(y), Mm(w), Mm(h))
    if r:
        shp.adjustments[0] = min(0.5, r / min(w, h))
    if fill: shp.fill.solid(); shp.fill.fore_color.rgb = rgb(fill)
    else: shp.fill.background()
    if line: shp.line.color.rgb = rgb(line); shp.line.width = Mm(lw)
    else: shp.line.fill.background()
    shp.shadow.inherit = False
    if name: shp.name = name
    shp.text_frame.text = ''
    return shp

def oval(x, y, d, fill):
    shp = SH.add_shape(MSO_SHAPE.OVAL, Mm(x), Mm(y), Mm(d), Mm(d))
    shp.fill.solid(); shp.fill.fore_color.rgb = rgb(fill); shp.line.fill.background(); shp.shadow.inherit = False
    return shp

def text(x, y, w, paras, pt=25, ls=1.15, color=TEXT, align='l', h=None, anchor='t', name=None, space=0, check=True):
    """paras: 문단 목록. 문단 = 문자열 또는 [(text, style)] (style: 'b' 굵게, 'o' 주황 굵게, 'n' 남색 굵게, 'g' 회색, '' 보통).
    돌려주는 값: 어림 높이(mm)."""
    norm = []
    for p in paras:
        if isinstance(p, str): p = [(p, '')]
        norm.append(p)
    est = 0
    for p in norm:
        pp = p[0][2] if len(p[0]) > 2 else pt
        runs = [(t, F_SEMI if s in ('b', 'o', 'n') else (F_XB if s == 'x' else F_REG)) for t, s, *_ in p]
        est += wrap_count(runs, pp, w) * line_h(pp, ls)
    est += space * (len(norm) - 1)
    hh = h if h is not None else est * 1.06 + 1
    tb = SH.add_textbox(Mm(x), Mm(y), Mm(w), Mm(hh))
    if name: tb.name = name
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = {'t': MSO_ANCHOR.TOP, 'm': MSO_ANCHOR.MIDDLE, 'b': MSO_ANCHOR.BOTTOM}[anchor]
    bodyPr = tf._txBody.find(qn('a:bodyPr'))
    for el in bodyPr.findall(qn('a:spAutoFit')) + bodyPr.findall(qn('a:normAutofit')):
        bodyPr.remove(el)
    etree.SubElement(bodyPr, qn('a:noAutofit'))
    for i, p in enumerate(norm):
        para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        para.alignment = {'l': PP_ALIGN.LEFT, 'c': PP_ALIGN.CENTER, 'r': PP_ALIGN.RIGHT}[align]
        para.line_spacing = ls
        if space and i > 0: para.space_before = Pt(space / PT)
        for t, s, *rest in p:
            r = para.add_run(); r.text = t
            r.font.size = Pt(rest[0] if rest else pt)
            face = {'b': F_SEMI, 'o': F_SEMI, 'n': F_SEMI, 'x': F_XB}.get(s, F_REG)
            set_face(r, face)
            c = {'o': ORANGE_D, 'n': NAVY, 'g': GREY}.get(s, color)
            if len(rest) > 1: c = rest[1]
            r.font.color.rgb = rgb(c)
    if check and h is not None and est > h * 1.0:
        REPORT.append(f'넘침 어림: {t[:20]}… 어림 {est:.1f}mm > 칸 {h:.1f}mm')
    return hh if h is not None else est * 1.06 + 1

def picture(path, x, y, w, h, border=True, name=None):
    pic = SH.add_picture(os.path.join(IMG, path), Mm(x), Mm(y), Mm(w), Mm(h))
    if border:
        pic.line.color.rgb = rgb(LINE); pic.line.width = Mm(0.5)
    if name: pic.name = name
    return pic

def tag(x, y, label, fill=TINT, color=NAVY, pt=18, right=None):
    w = width_mm(label, F_SEMI, pt) + 8
    h = pt * PT * 1.55
    if right is not None: x = right - w
    rect(x, y, w, h, fill=fill, r=h / 2)
    text(x, y, w, [[(label, 'n', pt, color)]], pt=pt, align='c', h=h, anchor='m', check=False)
    return w

def sub(x, y, w, label, tagtxt=None, tagfill=TINT):
    """소제목: 남색 굵은 30pt + 오른쪽 출처 꼬리표."""
    h = line_h(30, 1.0)
    text(x, y, w, [[(label, 'n', 30)]], pt=30, ls=1.0, h=h + 1, check=False)
    if tagtxt:
        tag(0, y + (h - 18 * PT * 1.55) / 2, tagtxt, fill=tagfill, right=x + w)
    return h + 4

# ── 머리 ── 주제 칸 채우기(팀명·팀원은 빈칸 그대로)
for shp in SH:
    if shp.name == 'TextBox 29':
        p0 = shp.text_frame.paragraphs[0]
        r0 = p0.runs[0]
        nr = copy.deepcopy(r0._r)
        p0._p.append(nr)
        nr.find(qn('a:t')).text = '사람 1명이 로봇 여러 대를 검수하는 조선소 용접 관제'
        nr.find(qn('a:rPr')).set('sz', '5000')
        label_w = width_mm('주 제 : ', F_SEMI, 50) + 50 * PT  # 글머리표 들여쓰기 포함
        topic_w = width_mm('사람 1명이 로봇 여러 대를 검수하는 조선소 용접 관제', F_SEMI, 50)
        REPORT.append(f'주제 줄 폭 어림 {label_w + topic_w:.0f}mm / 칸 550mm')

# ── 주황 제목 띠 네 개에 글 얹기 ──
PILLS = {'Picture 23': '프로젝트 개요', 'Picture 24': '주변·월드 인지', 'Picture 18': '용접선 검출', 'Picture 19': '작업자·연구자 대시보드'}
NUM = {'Picture 23': '01', 'Picture 24': '02', 'Picture 18': '03', 'Picture 19': '04'}
pill_geo = {}
for shp in list(SH):
    if shp.name in PILLS:
        x, y, w, h = [v / 36000 for v in (shp.left, shp.top, shp.width, shp.height)]
        pill_geo[shp.name] = (x, y, w, h)
for k, (x, y, w, h) in pill_geo.items():
    text(x, y, w, [[(NUM[k] + '  ', 'x', 38, 'FFFFFF'), (PILLS[k], 'x', 38, NAVY)]], pt=38, ls=1.0, align='c', h=h, anchor='m', check=False)

LX, RX, CW = 62, 432, 346
TOP_Y, TOP_END = 243, 598
BOT_Y, BOT_END = 657, 1110
GAP = 9

def done(name, y, end):
    REPORT.append(f'{name}: 끝 {y:.0f}mm / 한계 {end}mm (여유 {end - y:.0f}mm)')

# ══ 01 프로젝트 개요 (왼쪽 위) ══
GAP = 13
x, y = LX, TOP_Y
y += text(x, y, CW, [[('조선소 용접은 거대한 블록 안의 좁고 제각각인 공간에서 이루어져, 한 자리에 고정한 용접 로봇만으로는 한계가 있다. 그래서 현장은 스파이더 용접 로봇·휴머노이드처럼 ', ''), ('스스로 움직이는 피지컬 AI', 'b'), ('를 들이려 한다. 하지만 움직이는 로봇은 갈 때마다 주변을 새로 알아야 하고, ', ''), ('아크광·먼지', 'b'), (' 속에서 용접선을 안정적으로 찾기 어렵다.', '')]], pt=27, ls=1.2) + GAP
# 우리의 판단 상자
bx_y = y
pad = 7
inner = CW - 2 * pad
th = text(x + pad, y + pad, inner, [[('우리의 판단  ', 'n'), ('완벽한 자동화를 기다리기보다, 도입 초기에는 ', ''), ('사람이 검수하면서 로봇을 늘리는 구조', 'b'), ('가 맞다.', '')]], pt=25, ls=1.15)
iy = y + pad + th + 4
# 10명 → 1명 + 10대
d = 8; g = 2.6
for i in range(10): oval(x + pad + i * (d + g), iy, d, MUTE)
lw = 10 * (d + g)
text(x + pad, iy + d + 2.5, lw + 10, [[('기존: 용접 인력 10명', 'g', 22)]], pt=22, ls=1.0, check=False)
ax = x + pad + lw + 6
arr = SH.add_shape(MSO_SHAPE.RIGHT_ARROW, Mm(ax), Mm(iy - 0.5), Mm(16), Mm(d + 1))
arr.fill.solid(); arr.fill.fore_color.rgb = rgb(ORANGE); arr.line.fill.background(); arr.shadow.inherit = False
rx0 = ax + 24
oval(rx0, iy - 1, d + 2, ORANGE)
for i in range(10): rect(rx0 + d + 6 + i * (d + g), iy, d, d, fill=NAVY, r=1)
text(rx0, iy + d + 2.5, CW - (rx0 - x) - pad, [[('목표: 검수 인력 1명 ', 'b', 22), ('●', 'b', 22, ORANGE), (' + 로봇 10대 ', 'b', 22), ('■', 'b', 22, NAVY)]], pt=22, ls=1.0, check=False)
bh = (iy + d + 2.5 + line_h(22, 1.0) + pad) - bx_y
box = rect(x, bx_y, CW, bh, fill=TINT, r=5)
y = bx_y + bh + GAP
y += sub(x, y, CW, '그래서 네 가지를 만들었다')
cells = [('가는 곳마다 주변이 다르다', '주변·월드 인지', False), ('아크광·먼지가 선을 가린다', '강건한 용접선 검출', False),
         ('초기엔 사람 검수가 필요', '작업자 대시보드', True), ('검수 결과가 계속 쌓인다', '연구자 대시보드', True)]
cw2 = (CW - 6) / 2; ch2 = 32
for i, (prob, sol, dark) in enumerate(cells):
    cx = x + (i % 2) * (cw2 + 6); cy = y + (i // 2) * (ch2 + 5)
    rect(cx, cy, cw2, ch2, fill=NAVY if dark else 'FFFFFF', line=NAVY, r=4, lw=0.7)
    text(cx + 6, cy + 3, cw2 - 12, [[(prob, '', 21, 'DCE6F7' if dark else GREY)]], pt=21, ls=1.0, h=line_h(21, 1.0) + 1)
    text(cx + 6, cy + 4 + line_h(21, 1.0) + 2, cw2 - 12, [[('→ ' + sol, 'b', 28, 'FFFFFF' if dark else NAVY)]], pt=28, ls=1.0, h=line_h(28, 1.0) + 1)
y += 2 * ch2 + 5 + GAP
y += sub(x, y, CW, '작업 흐름')
chips = ['① 둘러보기', '② 3D 지도', '③ 용접선 찾기', '④ AI 경로 제안', '⑤ 작업자 승인', '⑥ 레이저로 따라가기', '⑦ 합격·불합격 기록']
cx, cy, chh = x, y, 14
for c in chips:
    w = width_mm(c, F_SEMI, 23) + 10
    if cx + w > x + CW: cx = x; cy += chh + 3.5
    hot = c.startswith('⑤')
    rect(cx, cy, w, chh, fill=ORANGE if hot else TINT, r=chh / 2)
    text(cx, cy, w, [[(c, 'b', 23, NAVY)]], pt=23, ls=1.0, align='c', h=chh, anchor='m', check=False)
    cx += w + 3.5
y = cy + chh + 4
y += text(x, y, CW, [[('현장의 로봇 팔·MIC-711D가 찍고 움직이고, 관제 서버가 작업 상태를 정하며, GPU 서버가 지도와 인식을 계산한다. 사람은 두 화면만 본다.', 'g', 21)]], pt=21, ls=1.15)
done('01 개요', y, TOP_END)

# ══ 02 주변·월드 인지 (오른쪽 위) ══
GAP = 9
x, y = RX, TOP_Y
tag(0, y, '실제 팔에서 측정', fill=OTINT, color=ORANGE_D, right=x + CW)
y += text(x, y, CW - 62, [[('사람은 두 눈의 차이로 거리를 안다. ', ''), ('카메라는 하나지만 팔이 ', ''), ('59곳', 'b'), ('을 돌며 찍으면 같은 점을 여러 각도에서 본다. 관절 각도로 카메라 위치를 아니까 ', ''), ('삼각측량', 'b'), ('으로 3D 위치를 계산한다.', '')]], pt=26, ls=1.18) + 5
hh = CW / (1200 / 470)
hh = 128
picture('hero.jpg', x, y, CW, hh, name='hero')
y += hh + 2.5
y += text(x, y, CW, [[('실제 팔이 만든 주변 지도를 팔 뒤 위에서 본 화면. 파랑이 용접 대상(연결핀).', 'g', 20)]], pt=20, ls=1.1) + 6
stats = [('42.5', 'mm', '핀 높이', '실제 42.7'), ('0.5', 'px', '사진끼리 어긋남', '처음 25'), ('95~99', '%', '먼 책상 ±3mm 안', '처음 53~69'), ('16', '초', '둘러본 뒤 지도 완성', '처음 150')]
sw = (CW - 3 * 5) / 4; shh = 44
for i, (n, u, lab, was) in enumerate(stats):
    sx = x + i * (sw + 5)
    rect(sx, y, sw, shh, fill=TINT, r=4)
    text(sx + 5, y + 3, sw - 8, [[(n, 'x', 44, ORANGE_D), (u, 'b', 22, ORANGE_D)]], pt=44, ls=1.0, h=line_h(44, 1.0) + 1, check=False)
    text(sx + 5, y + 3 + line_h(44, 1.0) + 1, sw - 8, [[(lab, 'b', 19, TEXT)], [(was, 'g', 18)]], pt=19, ls=1.05, h=shh - 3 - line_h(44, 1.0) - 2)
y += shh + GAP
wb_y = y; pad = 7
wy = y + pad
wy += sub(x + pad, wy, CW - 2 * pad, '월드 모델 = 로봇이 머릿속에 그린 세상')
wy += text(x + pad, wy, CW - 2 * pad, [[('안 본 자리의 모습을 맞히게 했더니(dB가 클수록 실제와 닮음) 최신 영상 생성 모델보다 ', ''), ('우리 지도', 'b'), ('가 훨씬 정확했다. 그래서 지도를 월드 모델로 쓴다.', '')]], pt=24, ls=1.15) + 4
# 범위 막대(23~25 / 10~13 dB, 0~28 눈금)
lab_w = 54; bar_x = x + pad + lab_w; bar_w = CW - 2 * pad - lab_w - 34; bh_ = 10
for j, (lab, lo, hi, col) in enumerate([('우리 지도', 23, 25, '2F6FDB'), ('영상 생성 모델', 10, 13, MUTE)]):
    by = wy + j * (bh_ + 5)
    text(x + pad, by, lab_w - 3, [[(lab, '', 20)]], pt=20, ls=1.0, h=bh_, anchor='m', check=False)
    rect(bar_x, by, bar_w * hi / 26, bh_, fill=col, r=2)
    text(bar_x + bar_w * hi / 26 + 2.5, by, 34, [[(f'{lo}~{hi} dB', 'b', 20)]], pt=20, ls=1.0, h=bh_, anchor='m', check=False)
wy += 2 * bh_ + 5 + pad
b2 = rect(x, wb_y, CW, wy - wb_y, line=NAVY, r=5, lw=0.7)
from pptx.enum.dml import MSO_LINE_DASH_STYLE
b2.line.dash_style = MSO_LINE_DASH_STYLE.DASH
y = wy
done('02 인지', y, TOP_END)

# ══ 03 용접선 검출 (왼쪽 아래) ══
x, y = LX, BOT_Y
y += sub(x, y, CW, '① 영상에서 찾기', '가상 환경')
iw = (CW - 2 * 5) / 3; ih = iw * 0.75
for i, (f, lab) in enumerate([('pin-clean.jpg', '맑음'), ('pin-smoke.jpg', '연기'), ('pin-glare.jpg', '빛 번짐')]):
    picture(f, x + i * (iw + 5), y, iw, ih)
    text(x + i * (iw + 5), y + ih + 1.5, iw, [[(lab, 'g', 19)]], pt=19, ls=1.0, align='c', check=False)
y += ih + 1.5 + line_h(19, 1.0) + 3
y += text(x, y, CW, [[('용접선은 두 부재가 맞닿은 선이다. AI(U-Net)가 픽셀마다 선인지 판단한다. 겹침 점수(IoU, 1이 완벽) ', ''), ('0.754', 'o'), (', MIC-711D에서 한 장 ', ''), ('5.8ms', 'o'), ('.', '')]], pt=22, ls=1.15) + GAP
y += sub(x, y, CW, '② 3D 자리 정하기: 여러 시점 투표', '가상 환경')
y += text(x, y, CW, [[('사진 한 장으로는 거리를 모른다. 여러 시점의 선을 3D에 겹쳐 가장 많이 겹친 곳을 고른다. 오차 ', ''), ('2.1~2.6mm', 'o'), (' (깊이 추정 AI만 쓰면 4.3~18mm).', '')]], pt=22, ls=1.15) + GAP
y += sub(x, y, CW, '③ 불꽃이 선을 가릴 때: 선분 보간', '팀 실험', tagfill=OTINT)
y += text(x, y, CW, [[('아크광이 선을 가리면 보이는 조각에서 튀는 점은 빼고 직선을 맞춘다(RANSAC). 불꽃 전에 본 선과 맞는 것만 받고, 다 가려지면 0.5초까지 기억한 선을 쓴다.', '')]], pt=22, ls=1.15) + 3
# 막대그래프(네이티브)
chw, chh_ = 168, 78
cd = CategoryChartData(); cd.categories = ['약', '중간', '강']
cd.add_series('보간 전', (21.5, 40.5, 20.0)); cd.add_series('보간 후', (3.9, 3.7, 4.2))
gf = SH.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Mm(x), Mm(y), Mm(chw), Mm(chh_), cd)
ch = gf.chart
ch.has_title = True
ch.chart_title.text_frame.text = '선까지 오차 중앙값(px, 불꽃 세기별)'
ch.has_legend = True; ch.legend.position = XL_LEGEND_POSITION.BOTTOM; ch.legend.include_in_layout = False
plot = ch.plots[0]; plot.gap_width = 60; plot.overlap = -10
plot.has_data_labels = True
dl = plot.data_labels; dl.number_format = '0.0'; dl.number_format_is_linked = False; dl.position = XL_LABEL_POSITION.OUTSIDE_END
for s, col in zip(plot.series, (MUTE, NAVY)):
    s.format.fill.solid(); s.format.fill.fore_color.rgb = rgb(col)
va = ch.value_axis; va.maximum_scale = 45; va.minimum_scale = 0; va.major_unit = 20; va.has_major_gridlines = True
va.major_gridlines.format.line.color.rgb = rgb('E5E7EB'); va.format.line.fill.background()
va.tick_labels.font.size = Pt(16); va.tick_labels.font.color.rgb = rgb(GREY)
ca = ch.category_axis; ca.tick_labels.font.size = Pt(18); ca.tick_labels.font.color.rgb = rgb(TEXT)
ca.format.line.color.rgb = rgb(GREY)
ch.font.size = Pt(17)
# 차트 글꼴: 한글(ea)까지 Pretendard
def chart_font(cs, face):
    for rpr in cs.iter(qn('a:defRPr')):
        for t in ('a:latin', 'a:ea'):
            el = rpr.find(qn(t))
            if el is None: el = etree.SubElement(rpr, qn(t))
            el.set('typeface', face)
ttf = ch.chart_title.text_frame.paragraphs[0]
ttf.runs[0].font.size = Pt(18); ttf.runs[0].font.bold = False; ttf.runs[0].font.color.rgb = rgb(TEXT); set_face(ttf.runs[0], F_SEMI)
ch.legend.font.size = Pt(17)
dl.font.size = Pt(16); dl.font.color.rgb = rgb(TEXT)
chart_font(ch._chartSpace, F_REG)
# 표
tx = x + chw + 6; tw = CW - chw - 6
rows = [('불꽃', '5px 안 프레임', '상위 10% 오차'), ('약', '4 → 83%', '32.5 → 5.3'), ('중간', '0 → 83%', '54.7 → 5.5'), ('강', '10 → 60%', '72.9 → 15.9')]
rh = 11.5
tbl = SH.add_table(4, 3, Mm(tx), Mm(y + 4), Mm(tw), Mm(rh * 4)).table
tblPr = tbl._tbl.tblPr
for a in ('bandRow', 'firstRow'): tblPr.set(a, '0')
sty = tblPr.find(qn('a:tableStyleId'))
if sty is not None: sty.text = '{2D5ABB26-0587-4C30-8999-92F81FD0307C}'  # No Style, Table Grid → 아래에서 선을 다시 정한다
colw = [0.22, 0.39, 0.39]
for j, f in enumerate(colw): tbl.columns[j].width = Mm(tw * f)
def cell_border(cell, bottom=None):
    tcPr = cell._tc.get_or_add_tcPr()
    for el in list(tcPr):
        if el.tag in (qn('a:lnL'), qn('a:lnR'), qn('a:lnT'), qn('a:lnB')): tcPr.remove(el)
    for k, side in enumerate(('a:lnL', 'a:lnR', 'a:lnT', 'a:lnB')):
        ln = etree.Element(qn(side)); tcPr.insert(k, ln)
        if side == 'a:lnB' and bottom:
            ln.set('w', str(int(Mm(bottom[1])))); sf = etree.SubElement(ln, qn('a:solidFill')); c = etree.SubElement(sf, qn('a:srgbClr')); c.set('val', bottom[0])
        else:
            ln.set('w', '0'); etree.SubElement(ln, qn('a:noFill'))
for i, row in enumerate(rows):
    tbl.rows[i].height = Mm(rh)
    for j, val in enumerate(row):
        cell = tbl.cell(i, j)
        cell.fill.background()
        cell.margin_left = cell.margin_right = Mm(1.2); cell.margin_top = cell.margin_bottom = Mm(0.6)
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf = cell.text_frame; p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.LEFT if j == 0 else PP_ALIGN.RIGHT
        if i > 0 and j > 0 and '→' in val:
            a, b = val.split('→')
            for t, face, col in ((a + '→ ', F_REG, GREY), (b.strip(), F_SEMI, NAVY)):
                r = p.add_run(); r.text = t; r.font.size = Pt(18); set_face(r, face); r.font.color.rgb = rgb(col)
        else:
            r = p.add_run(); r.text = val; r.font.size = Pt(17 if i == 0 else 18); set_face(r, F_SEMI if i == 0 else F_REG); r.font.color.rgb = rgb(NAVY if i == 0 else TEXT)
        cell_border(cell, bottom=(NAVY, 0.5) if i == 0 else (LINE, 0.35))
REPORT.append(f'표 머리 폭 어림: "5px 안 프레임" {width_mm("5px 안 프레임", F_SEMI, 17):.0f}mm / 칸 {tw*0.39-2.4:.0f}mm, "상위 10% 오차" {width_mm("상위 10% 오차", F_SEMI, 17):.0f}mm')
text(tx, y + 4 + rh * 4 + 3, tw, [[('실제 영상 5개에 합성 불꽃을 입힌 오프라인 비교. 강한 불꽃은 23%를 기억으로 메웠다.', 'g', 17)]], pt=17, ls=1.1)
y += chh_ + GAP
y += sub(x, y, CW, '④ 실제 팔로 따라가기', '실제 팔', tagfill=OTINT)
lw_ = 112; lh_ = lw_ * 300 / 480
picture('look-plan.jpg', x, y, lw_, lh_)
tw2 = CW - lw_ - 6
ty = y
ty += text(x + lw_ + 6, ty, tw2, [[('지도로 찾은 연결핀 칼라 둘레 ', ''), ('23점(22mm)', 'o'), ('을 승인 뒤 레이저로 끝까지 따라갔다. 지도로 낸 이음선과 ', ''), ('−0.5mm', 'o'), (', 영상 속 실제 칼라 끝과는 ', ''), ('+6.7mm', 'o'), (' 차이.', '')]], pt=21, ls=1.13)
fw = (tw2 - 2 * 4) / 3; fh = fw / 1.6
ty += 3
for i in range(3):
    picture(f'trace{i}.jpg', x + lw_ + 6 + i * (fw + 4), ty, fw, fh)
    text(x + lw_ + 6 + i * (fw + 4), ty + fh + 1, fw, [[(['점 1', '점 12', '점 23'][i], 'g', 16)]], pt=16, ls=1.0, align='c', check=False)
ty += fh + 1 + line_h(16, 1.0)
y += max(lh_, ty - y) + 2
y += text(x, y, CW, [[('왼쪽: 바라보기 자세 한 장으로 푼 레이저 경로(분홍). 오른쪽: 따라가는 동안 손목 카메라가 본 레이저 점.', 'g', 17)]], pt=17, ls=1.1)
done('03 검출', y, BOT_END)

# ══ 04 대시보드 (오른쪽 아래) ══
GAP = 13
x, y = RX, BOT_Y
y += sub(x, y, CW, '작업자 대시보드 (태블릿)', '가상 팔로 확인')
pw = (CW - 6) / 2; ph = pw / 1.6
picture('control.jpg', x, y, pw, ph); picture('trust.jpg', x + pw + 6, y, pw, ph)
text(x, y + ph + 1.5, pw, [[('AI 제안 → 승인 대기', 'g', 17)]], pt=17, ls=1.0, check=False)
text(x + pw + 6, y + ph + 1.5, pw, [[('로봇이 본 세상: 출처 표시·자세 미리보기', 'g', 17)]], pt=17, ls=1.0)
y += ph + 1.5 + line_h(17, 1.0) + 4
bul = [[('AI가 제안한 경로를 3D 화면에서 보고 ', ''), ('승인·수정·거부', 'b'), ('한다. 승인해야 로봇이 움직인다.', '')],
       [('화면은 서버가 확인한 상태만 그린다.', '')],
       [('불합격이 3건 이어지면 그 로봇을 자동으로 멈춘다.', '')],
       [('대상을 옮기면 스스로 다시 둘러보고 새 경로를 제안한다(실제 팔 190초).', '')]]
for b in bul:
    oval(x + 1.5, y + 4.2, 3.4, ORANGE)
    y += text(x + 8, y, CW - 8, [b], pt=23, ls=1.12) + 2
y += GAP - 1.5
y += sub(x, y, CW, '연구자 대시보드 (맥북)', '예시 데이터')
aw = 150; ah = aw / 1.6
picture('analysis.jpg', x, y, aw, ah)
text(x, y + ah + 1.5, aw, [[('일일 분석 화면', 'g', 17)]], pt=17, ls=1.0, check=False)
rx_ = x + aw + 6; rw_ = CW - aw - 6; ry = y
flow = ['작업 기록', '성공·실패·확인 대기', '관리자 원인 확인', '일일 보고서']
for i, f in enumerate(flow):
    fh = 10.5
    last = i == len(flow) - 1
    rect(rx_, ry, rw_, fh, fill=NAVY if last else TINT, r=3)
    text(rx_, ry, rw_, [[(('↓ ' if i else '') + f, 'b', 19, 'FFFFFF' if last else NAVY)]], pt=19, ls=1.0, align='c', h=fh, anchor='m', check=False)
    ry += fh + 2.5
ry += 1.5
ry += text(rx_, ry, rw_, [[('작업마다 영상·경로·판정이 한 묶음으로 남는다. 실패 원인 6종을 적고, 보고서 ', ''), ('숫자는 코드가 센다', 'b'), ('.', '')]], pt=20, ls=1.12)
y = max(y + ah + 1.5 + line_h(17, 1.0), ry) + GAP
y += sub(x, y, CW, '기대 효과')
eff = [('로봇', '어디를 가도 주변과 용접선을 스스로 찾는다.', NAVY, 'FFFFFF'), ('작업자 1명', '여러 대의 제안을 검수하고 마지막 결정은 사람이 한다.', ORANGE_D, OTINT), ('연구자', '검수 결과가 쌓일수록 모델이 나아져 검수 부담이 준다.', NAVY, 'FFFFFF')]
ew = (CW - 2 * 5) / 3
eh = 0
for t, body, col, fill in eff:
    eh = max(eh, 5 + line_h(24, 1.0) + 2 + wrap_count([(body, F_REG)], 21, ew - 10) * line_h(21, 1.1) + 5)
for i, (t, body, col, fill) in enumerate(eff):
    ex = x + i * (ew + 5)
    rect(ex, y, ew, eh, fill=fill, line=col, r=4, lw=0.7)
    text(ex + 5, y + 5, ew - 10, [[(t, 'b', 24, col)]], pt=24, ls=1.0, h=line_h(24, 1.0) + 1, check=False)
    text(ex + 5, y + 5 + line_h(24, 1.0) + 2, ew - 10, [[(body, '', 21)]], pt=21, ls=1.1)
y += eh + 4
y += text(x, y, CW, [[('남은 과제  ', 'b', 20, TEXT), ('손목 카메라로 다시 맞추는 닫힌 고리, 실제 용접 영상으로 불꽃 세기 맞추기, 태블릿 현장 확인.', 'g', 20)]], pt=20, ls=1.1)
done('04 대시보드', y, BOT_END)

# 판넬 흰 판(Picture 17) 바로 위로 '우리의 판단' 상자를 옮긴다(글보다 뒤)
tree = SH._spTree
pic17 = [e for e in tree if e.tag == qn('p:pic') and e.find('.//' + qn('p:cNvPr')).get('name') == 'Picture 17'][0]
for e in list(tree):
    if e is box._element:
        tree.remove(e)
tree.insert(list(tree).index(pic17) + 1, box._element)

prs.save(OUT)
print('\n'.join(REPORT))
print('saved', OUT)
