"""팔 카메라 선 인식·그리기·자세 이동(젯슨 브리지가 쓴다, ADR 0011). 팀원 python3(엣지는 3.8)로 돈다.

  - detect(frame): 팀원 line_detect·marks·laser_spot으로 선·파란 시작점·빨간 끝점·레이저를 찾고,
    선을 시작점 → 끝점 꺾은선(원본 프레임 픽셀)으로 잇는다
  - draw(frame, det, fps): 인식 결과를 그린 영상
  - move_to("observe" | "rest"): 팀원 follow5의 자세 파일·느린 이동. 서보 포트는 옮긴 뒤 바로 닫는다
  - use_camera(code): 카메라 번호를 이름(Arducam)으로 찾아 팀원 config에 넣는다(다시 꽂으면 video1이 된다)

혼자 돌리면 미리보기만 한다(MQTT 없음):
  python3 -u arm_preview.py --code ~/aiot/laser_tracker --out DIR [--pose observe]   # 카메라 → DIR/arm_raw.jpg·arm_vis.jpg
  python3 -u arm_preview.py --code ... --out DIR --video run.avi                     # 녹화 영상으로
  python3 -u arm_preview.py --code ... --pose rest --once                            # 쉬는 자세로 내리고 토크 끄기
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import signal
import sys
import time
from collections import deque

STOP = False


def _stop(*_):
    global STOP
    STOP = True


def say(**kw):
    print(json.dumps(kw, ensure_ascii=False), flush=True)


def find_camera(name=None):
    """팔 카메라 번호를 장치 이름으로 찾는다(다시 꽂으면 video0 → video1처럼 바뀐다). 못 찾으면 None(팀원 config 그대로)"""
    name = (name or os.environ.get("WELD_ARM_CAMERA_NAME") or "Arducam").lower()
    found = []
    for d in glob.glob("/sys/class/video4linux/video*"):
        try:
            label = open(os.path.join(d, "name")).read().strip().lower()
            node = int(open(os.path.join(d, "index")).read().strip())  # 0 = 영상 노드(1은 메타데이터)
            num = int(os.path.basename(d)[len("video"):])
        except (OSError, ValueError):
            continue
        if node == 0 and name in label:
            found.append(num)
    return min(found) if found else None


def use_camera(code):
    """팀원 config.CAMERA_INDEX를 찾은 번호로 바꾼다. vision을 import하기 전에 불러야 기본값에 들어간다"""
    idx = find_camera()
    if idx is None or not os.path.exists(os.path.join(code, "config.py")):
        return None
    import config as C  # noqa: E402  팀원 코드

    C.CAMERA_INDEX = idx
    return idx


USBDEVFS_RESET = 21780  # _IO('U', 20)
RESET_RULE = 'SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{idVendor}=="1a86", ATTR{idProduct}=="55d3", MODE="0664", GROUP="dialout"'


def servo_tty():
    """서보 보드(CH343, 1a86:55d3)의 tty. 없으면 None.
    cdc_acm이 잡으면 /dev/ttyACM*(by-id 링크 있음), 제조사 드라이버(usb_ch343)가 잡으면 /dev/ttyCH343USB*(링크 없음)라 sts.find_port로 찾는다"""
    import sts  # noqa: PLC0415  같은 폴더

    return sts.find_port()


def reset_servo_board(wait_s=8.0, reenum_wait_s=90.0):
    """서보 보드를 소프트웨어로 다시 꽂는다(USBDEVFS_RESET, 팀원 usbreset.py와 같다). (됐는가, 설명)

    이 젯슨에서 서보 보드는 USB를 다시 잡은 직후의 첫 연결만 확실히 된다. 한 번 쓰고 닫은 뒤에는
    'servos did not respond'가 이어진다(2026-11-30 커널 로그: 팀원도 실행마다 다시 꽂았다). 그래서 팔을 쓰기 직전에 리셋한다.
    USB 장치 노드에 쓸 권한이 있어야 한다(RESET_RULE을 udev에 한 번 넣는다. 아두이노에는 팀원이 이미 넣어 두었다)."""
    import fcntl

    tty = servo_tty()
    if tty is None:
        return False, "서보 보드(1a86:55d3)가 안 보인다"
    try:
        dev = os.path.realpath("/sys/class/tty/%s/device/.." % os.path.basename(tty))
        node = "/dev/bus/usb/%03d/%03d" % (int(open(dev + "/busnum").read()), int(open(dev + "/devnum").read()))
    except (OSError, ValueError) as e:
        return False, "USB 노드를 못 찾았다: %s" % e
    if not os.access(node, os.W_OK):
        return False, "리셋 권한이 없다(%s). 젯슨에서 한 번: echo '%s' | sudo tee -a /etc/udev/rules.d/99-ch343.rules && sudo udevadm control --reload && sudo udevadm trigger" % (node, RESET_RULE)
    slow = False
    try:
        fd = os.open(node, os.O_WRONLY)
        try:
            fcntl.ioctl(fd, USBDEVFS_RESET, 0)
        finally:
            os.close(fd)
    except OSError as e:
        if e.errno != 19:  # ENODEV: 리셋하다 장치가 빠졌다(다시 잡히는 중). 2026-12-08 실물: 커널이 포트 전원을 껐다 켜 1분 뒤 돌아왔다
            return False, "리셋 실패: %s" % e
        slow = True
    time.sleep(1.0)
    deadline = time.time() + (reenum_wait_s if slow else wait_s)
    while time.time() < deadline:  # tty가 다시 잡힐 때까지(이름이 바뀔 수 있다)
        t = servo_tty()
        if t and os.access(t, os.R_OK | os.W_OK):
            time.sleep(1.5 if slow else 0.5)
            return True, "서보 보드 리셋(%s%s)" % (t, ", 장치가 빠졌다 %.0f초 만에 다시 잡혔다" % (time.time() - deadline + reenum_wait_s) if slow else "")
        time.sleep(0.2)
    return False, "리셋 뒤 서보 보드가 다시 잡히지 않았다"


def move_to(pose):
    """팀원 follow5의 자세 파일·느린 이동을 그대로 쓴다"""
    import follow5 as F  # noqa: E402  팀원 코드(--code 폴더)

    path = F.OBSERVE_FILE if pose == "observe" else F.REST_FILE
    q = F.load_pose(path)
    if q is None:
        raise RuntimeError(f"{os.path.basename(path)}가 없다(follow5.py --teach / --save-rest)")
    bus = F.T.ServoBus(ids=F.IDS).connect()
    try:
        bus.torque(True)  # 지금 자리를 잡고(goal = 현재) 천천히 옮긴다
        F.move_slow(bus, q)
        if pose == "rest":
            bus.torque(False)
    finally:
        bus.close()


# ── 인식 ──
def order_line(mask, start=None, end=None, step=3, shrink=2):
    """선 마스크(축소 해상도)를 시작 → 끝 꺾은선으로. start/end는 같은 해상도 점(없으면 선의 양 끝).
    파이썬 BFS라 화소 수에 비례한다: 마스크를 shrink배 더 줄여서 잇는다(젯슨 230ms → 수십 ms)"""
    import cv2
    import numpy as np

    if shrink > 1:  # 가는 선이 끊기지 않게 살짝 굵힌 뒤 줄인다
        mask = cv2.resize(cv2.dilate(mask, np.ones((3, 3), np.uint8)), None, fx=1 / shrink, fy=1 / shrink, interpolation=cv2.INTER_NEAREST)
        start = None if start is None else (start[0] / shrink, start[1] / shrink)
        end = None if end is None else (end[0] / shrink, end[1] / shrink)
    n, lab, st, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if n <= 1:
        return None
    ys, xs = np.nonzero(lab)
    if start is not None:  # 시작점에 가장 가까운 덩어리, 없으면 가장 큰 덩어리
        d = (xs - start[0]) ** 2 + (ys - start[1]) ** 2
        comp = lab[ys[int(np.argmin(d))], xs[int(np.argmin(d))]]
    else:
        comp = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
    on = lab == comp
    ys, xs = np.nonzero(on)
    if len(xs) < 30 // shrink:
        return None
    idx = -np.ones(on.shape, np.int32)
    idx[ys, xs] = np.arange(len(xs))
    H, W = on.shape

    def bfs(seed):
        dist = -np.ones(len(xs), np.int32)
        prev = -np.ones(len(xs), np.int32)
        dist[seed] = 0
        q = deque([seed])
        while q:
            i = q.popleft()
            x, y = xs[i], ys[i]
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                u, v = x + dx, y + dy
                if 0 <= u < W and 0 <= v < H:
                    j = idx[v, u]
                    if j >= 0 and dist[j] < 0:
                        dist[j] = dist[i] + 1
                        prev[j] = i
                        q.append(j)
        return dist, prev

    def nearest(p):
        return int(np.argmin((xs - p[0]) ** 2 + (ys - p[1]) ** 2))

    if start is not None:
        s = nearest(start)
    else:  # 아무 점에서 가장 먼 점 = 한쪽 끝. 왼쪽 끝을 시작으로
        d0, _ = bfs(0)
        a = int(np.argmax(d0))
        da, _ = bfs(a)
        b = int(np.argmax(da))
        s = a if xs[a] <= xs[b] else b
    dist, prev = bfs(s)
    e = nearest(end) if end is not None else int(np.argmax(dist))
    if dist[e] < 0:
        e = int(np.argmax(dist))
    chain = []
    i = e
    while i >= 0:
        chain.append((float(xs[i]), float(ys[i])))
        i = prev[i]
    chain.reverse()
    if len(chain) < 2:
        return None
    pts = np.array(chain[::step] + [chain[-1]], np.float32).reshape(-1, 1, 2)
    simple = cv2.approxPolyDP(pts, 1.5, False).reshape(-1, 2) * shrink
    return simple if len(simple) >= 2 else None


def detect(frame, prev=None):
    """{'path','blue','red','laser','conf','mask','sheet'}: 점은 원본 픽셀. prev가 있으면 선 순서 잇기를 건너뛰고 그 경로를 쓴다.
    follow5.py와 같은 방식으로 본다: 흰 종이 영역(sheet_region) 안의 선과 점만 센다(책상의 전선·빨간 물건은 무시)"""
    import cv2
    import config as C  # noqa: E402  팀원 코드
    import line_detect  # noqa: E402
    import marks  # noqa: E402
    from laser_spot import find_laser  # noqa: E402

    s = C.PROC_SCALE
    mask = line_detect.line_mask(frame)
    region = None
    try:
        from sheet import sheet_region  # noqa: E402  팀원 코드(없는 판도 있다)

        region = sheet_region(frame)
    except ImportError:
        pass
    if region is not None:
        mask = cv2.bitwise_and(mask, cv2.resize(region, (mask.shape[1], mask.shape[0]), interpolation=cv2.INTER_NEAREST))
    laser, _ = find_laser(frame)
    blue, red = marks.find_marks(frame, laser, exclude_r=14, region=region, exclude_blue=0, line_mask=mask)
    if prev is not None:
        path = prev
    else:
        path = order_line(mask, None if blue is None else (blue[0] * s, blue[1] * s), None if red is None else (red[0] * s, red[1] * s))
        if path is not None:
            path = [[round(float(x) / s, 1), round(float(y) / s, 1)] for x, y in path]
    conf = 0.0 if path is None else 0.5 + 0.25 * (blue is not None) + 0.25 * (red is not None)

    def pt(p):
        return None if p is None else [round(float(p[0]), 1), round(float(p[1]), 1)]

    return {"path": path, "blue": pt(blue), "red": pt(red), "laser": pt(laser), "conf": round(conf, 2), "mask": mask, "sheet": region is not None}


def draw(frame, det, fps):
    import cv2
    import numpy as np

    vis = frame.copy()
    h, w = vis.shape[:2]
    m = cv2.resize(det["mask"], (w, h), interpolation=cv2.INTER_NEAREST) > 0
    vis[m] = (0.5 * vis[m] + (0, 90, 0)).astype(np.uint8)
    if det["path"]:
        p = np.array(det["path"], np.int32).reshape(-1, 1, 2)
        cv2.polylines(vis, [p], False, (0, 220, 255), 2, cv2.LINE_AA)
    if det["blue"]:
        cv2.circle(vis, tuple(int(v) for v in det["blue"]), 14, (255, 0, 0), 2)
    if det["red"]:
        cv2.circle(vis, tuple(int(v) for v in det["red"]), 14, (255, 0, 255), 2)
    if det["laser"]:
        cv2.circle(vis, tuple(int(v) for v in det["laser"]), 16, (0, 255, 255), 1)
    txt = "SHEET %s  LINE %s  START %s  END %s  %.0f fps" % ("ok" if det.get("sheet") else "-", "ok" if det["path"] else "-", "ok" if det["blue"] else "-", "ok" if det["red"] else "-", fps)
    cv2.putText(vis, "VISION  " + txt, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 4, cv2.LINE_AA)
    cv2.putText(vis, "VISION  " + txt, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0) if det["path"] else (0, 0, 255), 2, cv2.LINE_AA)
    return vis


def write(path, img, cv2):
    ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
    if ok:
        with open(path + ".tmp", "wb") as f:
            f.write(jpg.tobytes())
        os.replace(path + ".tmp", path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", required=True, help="팀원 laser_tracker 폴더")
    ap.add_argument("--out", default=".")
    ap.add_argument("--pose", choices=["observe", "rest"])
    ap.add_argument("--once", action="store_true", help="자세만 옮기고 끝낸다")
    ap.add_argument("--video", help="카메라 대신 녹화 영상(반복)")
    ap.add_argument("--fps", type=float, default=10.0, help="영상 파일·인식 주기")
    ap.add_argument("--path-every", type=float, default=0.5, help="선 순서 잇기 주기(초). 사이 프레임은 앞 경로를 쓴다")
    args = ap.parse_args()
    code = os.path.abspath(os.path.expanduser(args.code))
    os.chdir(code)
    sys.path.insert(0, code)
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    if not args.video:
        idx = use_camera(code)
        if idx is not None:
            say(event="camera", index=idx)

    if args.pose:
        try:
            move_to(args.pose)
            say(event="pose", pose=args.pose)
        except Exception as e:  # noqa: BLE001  자세를 못 옮겨도 미리보기는 한다
            say(event="error", where="pose", error=str(e))
    if args.once:
        return

    import cv2  # noqa: E402

    if args.video:
        cap = cv2.VideoCapture(args.video)
        if not cap.isOpened():
            say(event="error", where="camera", error="영상을 열 수 없다: " + args.video)
            sys.exit(2)

        def read():
            ok, f = cap.read()
            if not ok:
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ok, f = cap.read()
            return f if ok else None

        close = cap.release
    else:
        import vision  # noqa: E402  팀원 카메라(백그라운드로 최신 프레임)

        try:
            cam = vision.Camera()
        except Exception as e:  # noqa: BLE001
            say(event="error", where="camera", error=str(e))
            sys.exit(2)

        def read():
            return cam.read(timeout=2.0)[1]

        close = cam.close

    os.makedirs(args.out, exist_ok=True)
    raw_path, vis_path = os.path.join(args.out, "arm_raw.jpg"), os.path.join(args.out, "arm_vis.jpg")
    period, fps, t_fps, n = 1.0 / args.fps, 0.0, time.time(), 0
    last_path, t_path = None, 0.0
    try:
        while not STOP:
            t0 = time.time()
            try:
                frame = read()
            except Exception as e:  # noqa: BLE001
                say(event="error", where="camera", error=str(e))
                sys.exit(2)
            if frame is None:
                continue
            fresh = t0 - t_path >= args.path_every
            det = detect(frame, None if fresh else last_path)
            if fresh:
                last_path, t_path = det["path"], t0
            ms = (time.time() - t0) * 1000
            n += 1
            if t0 - t_fps >= 1.0:
                fps, n, t_fps = n / (t0 - t_fps), 0, t0
            write(raw_path, frame, cv2)
            write(vis_path, draw(frame, det, fps), cv2)
            h, w = frame.shape[:2]
            say(event="det", ts=int(time.time() * 1000), w=w, h=h, path=det["path"], blue=det["blue"], red=det["red"],
                laser=det["laser"], conf=det["conf"], ms=round(ms, 1), fps=round(fps, 1))
            time.sleep(max(0.0, period - (time.time() - t0)))
    finally:
        close()


if __name__ == "__main__":
    main()
