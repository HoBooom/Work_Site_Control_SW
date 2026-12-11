"""따라가기 전 모서리 맞추기(MIC, numpy + OpenCV만, 2026-12-11 scan-upper-view).

기준 영상(레이블링한 모서리 영상, 그때 관절 각 q_ref)과 지금 바라보기 영상을 마디 둘레 창에서 견줘 영상이 어긋난 양을 잰다
(밝기 기울기 크기 + 위상 상관: 마카칠·테이프로 색이 바뀌어도 바 테두리가 남는다).
어긋남 − 관절 각 차이로 생긴 몫(J·Δq) = 세상(프레임·팔 받침)이 움직인 몫. 그만큼 마디가 되돌아오게 밑동·손목 굽힘을 고친다.
"""
import numpy as np


def no_red(bgr):
    """레이저 점·번짐(빨간 화소)을 둘레 회색으로 메운다: 기준 영상에는 없거나 다른 자리에 있어 맞추기를 흔든다"""
    import cv2

    x = bgr.astype(np.int16)
    red = (x[..., 2] - np.maximum(x[..., 0], x[..., 1])) > 40
    lamp = x.min(axis=2) > 225  # 천장 조명: 멀어서 가까운 모서리와 다르게 움직이는데 테두리가 가장 세다
    m = (red | lamp).astype(np.uint8)
    if not m.any():
        return bgr
    m = cv2.dilate(m, np.ones((9, 9), np.uint8))
    return cv2.inpaint(bgr, m, 5, cv2.INPAINT_TELEA)


def grad(gray):
    import cv2

    g = cv2.GaussianBlur(gray.astype(np.float32), (0, 0), 2.0)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    m = cv2.magnitude(gx, gy)
    return m / (m.mean() + 1e-6)


def shift(ref_bgr, cur_bgr, center, half=160, prior=(0.0, 0.0)):
    """cur가 ref에 견줘 어긋난 양 (dx, dy) px와 상관 세기. 마디 둘레 (2·half)² 창.
    prior = 미리 아는 어긋남(관절 각 차이로 생긴 몫): cur 창을 그만큼 옮겨 놓고 남은 것만 잰다(큰 어긋남에서 엉뚱한 봉우리를 잡지 않게)"""
    import cv2

    h, w = ref_bgr.shape[:2]

    def win_at(img, c):
        cx = int(round(min(max(c[0], half), w - half)))
        cy = int(round(min(max(c[1], half), h - half)))
        return grad(cv2.cvtColor(no_red(img), cv2.COLOR_BGR2GRAY))[cy - half:cy + half, cx - half:cx + half], (cx, cy)
    a, ca = win_at(ref_bgr, center)
    b, cb = win_at(cur_bgr, (center[0] + prior[0], center[1] + prior[1]))
    win = cv2.createHanningWindow((2 * half, 2 * half), cv2.CV_32F)
    (dx, dy), resp = cv2.phaseCorrelate(a, b, win)
    return float(dx + cb[0] - ca[0]), float(dy + cb[1] - ca[1]), float(resp)


def predicted(align, q_now):
    """관절 각 차이로 생기는 어긋남(px)"""
    J = np.array(align["J_px_per_deg"], float)
    return J @ (np.array(q_now[:4], float) - np.array(align["q_ref"][:4], float))


def correction(align, q_now, measured, max_deg=6.0):
    """measured = (dx, dy) 지금 영상 − 기준 영상. q_now = 지금 관절 각 5개.
    돌려주는 값: {world_px, world_mm, d_pan, d_wrist, ok, why}"""
    J = np.array(align["J_px_per_deg"], float)  # 2×4
    dq = np.array(q_now[:4], float) - np.array(align["q_ref"][:4], float)
    world = np.array(measured, float) - J @ dq
    J2 = J[:, [0, 3]]
    d = np.linalg.solve(J2, -world)
    out = {"world_px": [round(float(v), 1) for v in world], "world_mm": round(float(np.linalg.norm(world)) * align["mm_per_px"], 1),
           "d_pan": round(float(d[0]), 2), "d_wrist": round(float(d[1]), 2), "ok": True, "why": None}
    if max(abs(d[0]), abs(d[1])) > max_deg:
        out.update(ok=False, why="고칠 각이 너무 크다(%.1f°, %.1f°): 프레임·받침이 많이 움직였다. 다시 둘러보기" % (d[0], d[1]))
    return out


def apply(path, d_pan, d_wrist):
    return [[q[0] + d_pan, q[1], q[2], q[3] + d_wrist, q[4]] for q in path]
