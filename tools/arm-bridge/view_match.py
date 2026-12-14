"""가르친 사진과 지금 사진을 견줘 장면이 몇 px 밀렸나(2026-12-12, 손으로 가르친 막대기 경로 보정).
막대기는 카메라에 붙어 두 사진에서 같은 자리에 있으니 지우고(inpaint) 끝 둘레의 장면만 견준다.
원본 프레임 픽셀(카메라가 180° 돌아 달린 그대로)."""
import cv2
import numpy as np


def rod_mask(shape, tip, direction, length=700, w0=22, w1=70, tip_r=22):
    h, w = shape[:2]
    d = np.array(direction, float)
    d /= np.linalg.norm(d)
    n = np.array([-d[1], d[0]])
    t = np.array(tip, float)
    far = t + d * length
    poly = np.array([t + n * w0, far + n * w1, far - n * w1, t - n * w0], np.int32)
    m = np.zeros((h, w), np.uint8)
    cv2.fillPoly(m, [poly], 255)
    cv2.circle(m, (int(t[0]), int(t[1])), tip_r, 255, -1)
    return m


def _prep(bgr, mask):
    g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    g = cv2.inpaint(g, mask, 5, cv2.INPAINT_TELEA)
    g = cv2.GaussianBlur(g, (0, 0), 1.5).astype(np.float32)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    return cv2.magnitude(gx, gy)


def scene_shift(ref, cur, tip, direction, center=(520, 260), half=110, search=200):
    """ref의 center 둘레(2·half 네모, 막대기는 지움)가 cur에서 어디로 갔나 → (dx, dy, 점수). 점수 0.5 아래면 믿지 않는다.
    끝 바로 둘레는 화면 아래 끝이라 찾는 범위가 잘린다(15:37 실물에서 75px에 걸림): 화면 가운데 쪽 장면으로 잰다"""
    m = rod_mask(ref.shape, tip, direction)
    a, b = _prep(ref, m), _prep(cur, m)
    h, w = a.shape
    cx, cy = int(center[0]), int(center[1])
    x0, y0 = max(0, cx - half), max(0, cy - half)
    x1, y1 = min(w, cx + half), min(h, cy + half)
    tpl = a[y0:y1, x0:x1]
    sx0, sy0 = max(0, x0 - search), max(0, y0 - search)
    sx1, sy1 = min(w, x1 + search), min(h, y1 + search)
    win = b[sy0:sy1, sx0:sx1]
    r = cv2.matchTemplate(win, tpl, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(r)
    # 한 칸 아래 정밀(포물선)
    lx, ly = loc
    fx = fy = 0.0
    if 0 < lx < r.shape[1] - 1:
        l, c, rr = r[ly, lx - 1], r[ly, lx], r[ly, lx + 1]
        den = l - 2 * c + rr
        fx = 0.5 * (l - rr) / den if den else 0.0
    if 0 < ly < r.shape[0] - 1:
        u, c, dd = r[ly - 1, lx], r[ly, lx], r[ly + 1, lx]
        den = u - 2 * c + dd
        fy = 0.5 * (u - dd) / den if den else 0.0
    dx = sx0 + lx + fx - x0
    dy = sy0 + ly + fy - y0
    return float(dx), float(dy), float(score)


def joint_fix(J, shift, damp=2.0, max_deg=3.0):
    """장면이 shift(px)만큼 밀렸다 → 되돌릴 관절 고침(4개, deg). J: 2×4 px/deg(장면의 그 점이 관절 1°에 화면에서 움직이는 양)"""
    J = np.asarray(J, float)
    e = -np.asarray(shift, float)
    dq = J.T @ np.linalg.solve(J @ J.T + damp * np.eye(2), e)
    s = np.abs(dq).max()
    if s > max_deg:
        dq *= max_deg / s
    return dq
