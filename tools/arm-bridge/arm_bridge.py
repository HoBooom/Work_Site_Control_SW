"""젯슨 팔 브리지(ADR 0011): 팔 카메라와 팀원 follow5.py를 관제 서버와 MQTT arm/*로 잇는다. 젯슨에서 팀원 python3(3.8)로 돈다.

팔 제어는 젯슨이 하고, 관제 서버는 카메라·경로 승인·진행 확인·완료 확인만 한다.

--camera-only  영상만: 카메라 화면(선 인식을 그린 것) → arm/frame. 서보 포트를 열지 않고, 경로 제안·follow5 실행도 하지 않는다.
               팔은 젯슨에서 평소처럼 제어한다. 팀원 코드(follow5.py 등)가 돌기 시작하면 0.2초 안에 카메라를 내주고,
               그 프로그램이 --snap /tmp/arm_snap.jpg로 쓰는 화면이 있으면 그것을 보낸다. 끝나면 카메라를 다시 잡는다.

기본(승인 연동):
  searching  카메라로 선을 찾는다(팀원 line_detect·marks·laser_spot). 영상 → arm/frame(초당 5장)
  waiting    시작점(파랑)·끝점(빨강)이 둘 다 보이는 같은 선이 1초 이어지면 경로를 고정하고 arm/plan을 2초마다 같은 plan_id로 보낸다.
             팔은 움직이지 않는다(--line-only면 점 없이 선만으로도 제안)
  ── arm/decision approve=true ──→ running: 카메라를 놓고 follow5.py를 띄운다(--snap 영상 → arm/frame)
  ── arm/decision approve=false ─→ 10초 쉬고 searching
  running    follow5 출력 → arm/status(step·관절). 끝나면 done / failed(까닭), arm/stop이면 SIGTERM → stopped

서보 보드(CH343)는 이 젯슨에서 USB를 다시 잡은 직후의 첫 연결만 확실히 된다(한 번 쓰고 나면 'servos did not respond').
그래서 팔을 쓰기 직전(승인받아 follow5.py를 돌릴 때, --observe로 올릴 때)에 소프트웨어로 USB를 리셋한다(arm_preview.reset_servo_board).
그 밖에는 서보 포트를 열지 않는다.

  python3 -u arm_bridge.py --camera-only                          # 카메라만
  python3 -u arm_bridge.py --site ship-block --cell spider-1      # 승인 연동
  python3 -u arm_bridge.py --video ~/aiot/laser_tracker/runs/z_run11.avi --fake-follow5 --line-only   # 팔 없이 시험

paho-mqtt 1.x(젯슨 apt)와 2.x 둘 다 된다. 토픽·형식: contracts/topics.json arm_topics, contracts/schemas/arm-*.schema.json.
"""
import argparse
import glob
import importlib
import json
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import arm_preview as AP  # noqa: E402  같은 폴더: 인식·그리기·자세 이동
import arm_scan as SC  # noqa: E402  같은 폴더: 작업 전 둘러보기(ADR 0019)
import laser as LZ  # noqa: E402  같은 폴더: 레이저 스위치(둘러보기 때 끄고 용접 때 켠다)
import sts  # noqa: E402  같은 폴더: 우리 서보 드라이버(STS3215)
import scan_record as SR  # noqa: E402  같은 폴더: 둘러보기 연속 녹화(영상 모두 + 관절 기록)

STOP = False
TICKS_PER_REV = 4096
Q_RE = re.compile(r"q=\[([-\d,\s]+)\]")
REJECT_HOLD_S = 10.0
DARK_MEAN = 4.0  # 평균 밝기가 이보다 낮으면(0~255) 빛이 안 들어오는 것으로 본다
PLAN_LOST_S = 5.0  # 보낸 경로(선)가 이만큼 안 보이면 거둔다
STABLE_S = 1.0  # 같은 선이 이만큼 이어져야 경로를 고정한다
FRAME_EVERY_S = 0.2
CAMERA_STALL_S = 6.0  # 새 영상이 이만큼 안 오면 카메라가 멈춘 것으로 본다
SERVO_HEALTH_S = 15.0
REST_FILE = os.path.join(os.path.expanduser("~"), "data", "robot", "rest_q.json")  # 마지막 둘러보기의 시작(쉬는) 자세  # 쉬는 동안 이만큼마다 쥐고 있는 서보 연결에 PING(답이 없으면 뒤에서 다시 잡는다)


def reload_scan():
    """arm_scan.py를 다시 읽는다. 고친 파일에 오류가 있으면 앞의 것을 그대로 쓴다"""
    global SC
    try:
        SC = importlib.reload(SC)
    except Exception as e:  # noqa: BLE001
        log("arm_scan 다시 읽기 실패(앞의 것을 쓴다):", e)


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def now_ms():
    return int(time.time() * 1000)


def ticks_to_deg(t):
    return round((t - TICKS_PER_REV / 2) * 360 / TICKS_PER_REV, 2)


def parse_line(s):
    """follow5.py 출력 한 줄 → 바뀐 것(서버에 있던 adapters/robot_real.py와 같은 규칙)"""
    s = s.strip()
    out = {}
    if s.startswith("moving to observe pose"):
        out["step"] = "observe"
    elif "calibration needed" in s or s.startswith("measuring calibration grid"):
        out["step"] = "calibrating"
    elif s.startswith("at START"):
        out["step"] = "travel"
    elif s.startswith("reached END"):
        out["step"] = "arrived"
    elif s.startswith("result:"):
        r = s[len("result:"):].strip()
        out["end"] = "done" if r == "completed" else "failed"
        out["result"] = r
    m = Q_RE.search(s)
    if m:
        try:
            out["q"] = [int(v) for v in m.group(1).split(",") if v.strip()]
        except ValueError:
            pass
    return out


def similar(a, b, tol=25.0, either=False):
    """두 경로의 양 끝이 tol 픽셀 안이면 같은 선으로 본다. either면 방향이 뒤집힌 것도 같은 선"""
    if not a or not b:
        return False
    d = lambda p, q: ((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2) ** 0.5  # noqa: E731
    if d(a[0], b[0]) < tol and d(a[-1], b[-1]) < tol:
        return True
    return either and d(a[0], b[-1]) < tol and d(a[-1], b[0]) < tol


class Mqtt:
    def __init__(self, host, port, site, cell):
        import paho.mqtt.client as mqtt

        self.base = "innoworks/%s/%s/arm/" % (site, cell)
        self.inbox = queue.Queue()
        try:
            import warnings

            warnings.filterwarnings("ignore", category=DeprecationWarning)  # paho 2.x: 1.x 콜백을 그대로 쓴다
            self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1, client_id="arm-bridge-%s" % cell)
        except AttributeError:  # paho 1.x
            self.c = mqtt.Client(client_id="arm-bridge-%s" % cell)
        self.c.on_connect = self._on_connect
        self.c.on_message = lambda _c, _u, m: self.inbox.put((m.topic[len(self.base):], m.payload))
        self.c.reconnect_delay_set(1, 5)
        self.c.connect_async(host, port, keepalive=10)
        self.c.loop_start()

    def _on_connect(self, c, _u, _f, rc):
        log("MQTT 연결" if rc == 0 else "MQTT 연결 실패 %s" % rc)
        for t in ("decision", "stop", "result", "scan", "look", "camera", "servo"):
            c.subscribe(self.base + t, qos=1)

    def send(self, name, body, qos=0):
        payload = dict(v=1, ts=now_ms(), **body)
        self.c.publish(self.base + name, json.dumps(payload, ensure_ascii=False), qos=qos)

    def frame(self, jpg):
        self.c.publish(self.base + "frame", jpg, qos=0)

    def close(self):
        self.c.loop_stop()
        self.c.disconnect()


def cast_joints(bus, mqtt, to_deg, clock=time.time):
    """서보 버스가 자리를 읽을 때마다 모델 관절 각을 arm/joints로도 내게 한다(초당 10번까지, ADR 0041). 화면의 팔 모델이 따라 움직인다.
    읽는 횟수를 늘리지 않는다: 둘러보기·바라보기·따라가기가 이미 읽는 값만 낸다. 내기가 실패해도 팔 동작을 막지 않는다.
    버스를 감싸지 않고 읽기 함수만 바꿔 끼운다: 버스는 같은 물건이라 다른 코드가 그대로 쓴다"""
    if mqtt is None:
        return bus
    read, last = bus.positions, [0.0]

    def positions(*a, **k):
        pos = read(*a, **k)
        t = clock()
        if t - last[0] >= JOINTS_EVERY_S:
            last[0] = t
            try:
                q = list(to_deg(pos))
                if abs(q[4]) > 360:  # 손목 돌림이 눈금 이음매 너머로 읽힌 것(2873° = 약 −7°)은 모델 각으로
                    q[4] = (q[4] + 180.0) % 360.0 - 180.0
                mqtt.send("joints", {"joints_deg": {n: round(float(v), 2) for n, v in zip(SC.JOINTS, q)}, "source": "servo"})
            except Exception:  # noqa: BLE001
                pass
        return pos

    bus.positions = positions
    return bus


JOINTS_EVERY_S = 0.1


class Bridge:
    def __init__(self, args):
        self.a = args
        self.code = os.path.abspath(os.path.expanduser(args.code))
        os.chdir(self.code)
        sys.path.insert(0, self.code)
        self.m = Mqtt(args.broker, args.port, args.site, args.cell)
        self.phase, self.msg = "searching", None
        # 레이저: 둘러보기 때만 끈다. 그 밖(선 찾기·용접 실행)은 켠다(팀원 선 인식·follow5가 레이저 점을 본다)
        fake = bool(args.video or args.fake_follow5)
        self.laser = LZ.make("none" if args.camera_only else ("fake" if fake and args.laser == "auto" else args.laser), log=log)
        self.laser.set(True)
        self.plan = None  # 고정한 경로 {plan_id, path_px, frame_size, ...}
        self.cand, self.cand_t = None, 0.0  # 아직 고정하지 않은 후보
        self.task = None
        self.hold_until = 0.0
        self.posed, self.pose_tried = False, False
        self._bus = None  # 우리 서보 드라이버 연결. 한 번 열면 쥐고 있는다(servo_bus)
        self._bus_lock = threading.Lock()  # 서보 연결 열기(리셋 1~2분)는 한 번에 하나: 미리 잡기 스레드와 둘러보기가 겹치지 않게
        self.servo_state = "none"  # none·connecting·ready·error: arm/status.servo(시연 준비 확인)
        self._t_health = 0.0
        self.so101 = os.path.expanduser("~/so101_arm")
        self.last_status = 0.0
        self.joints = None
        try:
            with open(REST_FILE) as f:
                self.rest_q = [float(v) for v in json.load(f)]
        except (OSError, ValueError):
            self.rest_q = None
        self.model_q = None  # 우리 서보 드라이버로 세운 자세(모델 관절 이름, 보정한 각). 둘러보기·바라보기 뒤에만, follow5가 돌면 지운다
        self.snap = os.path.join("/tmp", "arm-bridge-%s.jpg" % args.cell)
        self.dark = False
        self.lost_t = None
        self.reset_hint = None
        self.recent = {}  # 최근에 보낸 경로 plan_id → path_px(번호가 바뀐 직후의 결정을 알아본다)
        self.log_dir = os.path.abspath(os.path.expanduser(args.log_dir))

    # ── 보내기 ──
    def status(self, force=False, **extra):
        t = time.time()
        if not force and t - self.last_status < 0.5:
            return
        self.last_status = t
        body = {"phase": self.phase}
        if self.plan:
            body["plan_id"] = self.plan["plan_id"]
        if self.task:
            body["task_id"] = self.task
        if self.msg:
            body["message"] = self.msg[:500]
        if self.model_q and self.phase != "scanning":
            body["joints_deg"] = self.model_q  # 지금 선 자리를 안다: 실시간 인식(live.py)이 이 각으로 카메라 자세를 낸다(ADR 0028·0029)
        elif self.joints:
            body["joints_deg"] = self.joints
        body["laser"] = self.laser.state
        if not self.a.camera_only:
            body["servo"] = self.servo_state
        body.update(extra)
        self.m.send("status", body)

    def set_phase(self, phase, msg=None, **extra):
        if phase != self.phase:
            log("단계:", self.phase, "→", phase, msg or "")
        self.phase, self.msg = phase, msg
        self.status(force=True, **extra)

    # ── 받기 ──
    def inbox(self):
        out = []
        while True:
            try:
                name, raw = self.m.inbox.get_nowait()
            except queue.Empty:
                return out
            try:
                out.append((name, json.loads(raw)))
            except ValueError:
                pass

    # ── 대기: 카메라로 선 찾기 ──
    def other_user(self):
        """팀원 팔 코드로 도는 다른 파이썬 프로세스(follow5.py 등). 있으면 카메라를 내준다: 팔 제어가 먼저다"""
        if self.a.video or not os.path.isdir("/proc"):
            return None
        me = os.getpid()
        for d in os.listdir("/proc"):
            if not d.isdigit() or int(d) == me:
                continue
            try:
                with open("/proc/%s/cmdline" % d, "rb") as f:
                    cmd = f.read().replace(b"\0", b" ").decode("utf-8", "ignore").strip()
                if "python" not in cmd or "arm_bridge" in cmd or "arm-bridge" in cmd:
                    continue
                cwd = os.readlink("/proc/%s/cwd" % d)
            except OSError:
                continue
            if cwd.startswith(self.code) or self.code in cmd or cwd.startswith(self.so101) or self.so101 in cmd:
                return cmd[:80]
        return None

    def yielded(self, who, last_vis):
        """다른 프로그램이 카메라를 쓰는 동안: 그 프로그램이 쓰는 --snap JPEG가 있으면 그것을, 없으면 마지막 화면을 어둡게 해 보낸다"""
        import cv2

        log("카메라를 내준다:", who)
        self.release_servo("다른 팔 프로그램: %s" % who)
        held, gone_since, t_send, snap_mt = None, None, 0.0, 0.0
        if last_vis is not None:
            held = (last_vis * 0.35).astype(last_vis.dtype)
            cv2.putText(held, "ARM PROGRAM IS USING THE CAMERA", (30, held.shape[0] // 2), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2, cv2.LINE_AA)
            ok, jpg = cv2.imencode(".jpg", held, [cv2.IMWRITE_JPEG_QUALITY, 70])
            held = jpg.tobytes() if ok else None
        while not STOP:
            t = time.time()
            if self.other_user():
                gone_since = None
            else:
                gone_since = gone_since or t
                if t - gone_since >= 1.5:  # 끝났다: 장치가 풀릴 틈을 주고 다시 잡는다
                    break
            sent = False
            for path in (self.a.watch, self.snap):
                try:
                    mt = os.path.getmtime(path)
                except OSError:
                    continue
                if t - mt < 3.0:
                    if mt != snap_mt:
                        snap_mt = mt
                        with open(path, "rb") as f:
                            self.m.frame(f.read())
                    sent = True
                    break
            if not sent and held and t - t_send >= 1.0:
                t_send = t
                self.m.frame(held)
            self.msg = "팔 프로그램이 카메라를 쓰는 중: %s" % who
            self.status()
            self.inbox()  # 쌓이지 않게 비운다(이 동안의 결정은 따르지 않는다)
            time.sleep(0.2)
        self.msg = None
        log("카메라를 다시 잡는다")

    def search(self):
        import cv2

        who = self.other_user()
        if who:
            self.yielded(who, None)
            return
        cam = self.open_camera()
        if cam is None:
            self.set_phase("searching", "카메라를 열 수 없다")
            time.sleep(3)
            return
        read, close = cam
        last_frame, prev_path, t_path, t_check, vis = 0.0, None, 0.0, 0.0, None
        t_got, got_any = time.time(), False  # 마지막으로 새 영상을 받은 때, 이번에 한 장이라도 받았나
        try:
            while not STOP:
                if time.time() - t_check >= 0.2:
                    t_check = time.time()
                    who = self.other_user()
                    if who:
                        close()
                        close = lambda: None  # noqa: E731
                        self.yielded(who, vis)
                        return
                self.ensure_pose()
                frame = read()
                if frame is None:
                    stalled = time.time() - t_got
                    if stalled >= CAMERA_STALL_S:
                        self.set_phase("searching", "카메라 영상이 %d초째 멈췄다(%s)" % (stalled, "다시 띄운다" if got_any else "USB·전원을 본다"))
                        if got_any and not self.a.video:
                            # 잘 오다가 멈춘 것: 읽기 스레드가 장치 안에서 막혀 있어 여기서 닫으면 OpenCV가 죽을 수 있다.
                            # 프로세스를 끝내고 서비스(Restart=on-failure)가 카메라를 새로 열게 한다. 처음부터 안 오면 되풀이하지 않는다
                            log("카메라 영상이 %.0f초째 멈췄다: 브리지를 끝내고 서비스가 다시 띄우게 한다" % stalled)
                            close = lambda: None  # noqa: E731
                            time.sleep(0.3)  # 위의 상태 메시지가 나가게
                            sys.stdout.flush()
                            os._exit(3)  # 정리 없이 끝낸다: 막힌 읽기 스레드를 기다리거나 장치를 놓다가 멈추지 않게
                    continue
                t = time.time()
                t_got, got_any = t, True
                fresh = t - t_path >= 0.5  # 선 순서 잇기는 0.5초마다(젯슨에서 무겁다)
                det = AP.detect(frame, None if fresh else prev_path)
                if fresh:
                    prev_path, t_path = det["path"], t
                if not self.a.camera_only:
                    self.track(det, frame.shape)
                if t - last_frame >= FRAME_EVERY_S:
                    last_frame = t
                    vis = AP.draw(frame, det, 1.0 / FRAME_EVERY_S)
                    dark = float(frame[::8, ::8].mean()) < DARK_MEAN
                    if dark:  # 영상은 오는데 빛이 없다: 관제 화면에서 바로 알 수 있게
                        for i, txt in enumerate(("CAMERA OK, IMAGE IS DARK", "lens cap / lights off / arm folded (rest pose)?")):
                            cv2.putText(vis, txt, (30, vis.shape[0] // 2 + 40 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 200, 255), 2, cv2.LINE_AA)
                    self.dark = dark
                    if self.plan:
                        import numpy as np

                        p = np.array(self.plan["path_px"], np.int32).reshape(-1, 1, 2)
                        cv2.polylines(vis, [p], False, (255, 255, 255), 2, cv2.LINE_AA)
                    ok, jpg = cv2.imencode(".jpg", vis, [cv2.IMWRITE_JPEG_QUALITY, 75])
                    if ok:
                        self.m.frame(jpg.tobytes())
                if self.plan and t - self.plan.get("_sent", 0) >= 2.0:
                    self.plan["_sent"] = t
                    self.m.send("plan", {k: v for k, v in self.plan.items() if not k.startswith("_")}, qos=1)
                if self.phase == "searching" and not self.plan:
                    self.msg = "카메라는 정상인데 영상이 어둡다(렌즈 가림·조명·팔이 접힌 자세?)" if self.dark else None
                self.status()
                if self.phase in ("searching", "waiting"):
                    self.servo_health()
                for name, msg in self.inbox():
                    if name == "scan":
                        self.jog_q = None
                        self.scan(msg, read)
                        continue
                    if name == "look":
                        self.jog_q = None
                        self.look(msg, read)
                        continue
                    if name == "servo":  # 서보 하나만 힘 빼기·주기(손으로 줄 풀기, 2026-12-11). 팔은 움직이지 않는다
                        self.servo_cmd(msg)
                        continue
                    if name == "camera":  # 노출 바꾸기 + 원본 한 장(arm/snapshot). 팔은 움직이지 않는다(2026-12-11 레이저 번짐)
                        self.camera_cmd(msg, read)
                        continue
                    if name == "decision" and msg.get("trace"):  # 지도로 낸 이음선 경로(ADR 0030): follow5 대신 우리 서보 드라이버로
                        self.jog_q = None
                        self.weld(msg, read)
                        continue
                    if not self.a.camera_only and self.on_message(name, msg):
                        return  # 승인: 카메라를 놓고 follow5로
                if self.a.video:
                    time.sleep(0.05)
        finally:
            close()

    def track(self, det, shape):
        """같은 선이 STABLE_S 이어지면 경로를 고정(waiting). 거부 뒤에는 잠시 쉰다"""
        t = time.time()
        path = det["path"]
        if self.plan:
            # 기다리는 동안 그 선이 화면에서 사라지면(팔·종이가 움직였다) 경로를 거둔다. 서버도 제안을 닫는다.
            # 선만 보면 된다: 시작점·끝점 인식은 프레임마다 흔들리고, 시작점을 놓치면 선의 방향이 뒤집혀 나온다
            if path and similar(self.plan["path_px"], path, tol=80.0, either=True):
                self.lost_t = None
            else:
                self.lost_t = self.lost_t or t
                if t - self.lost_t >= PLAN_LOST_S:
                    log("경로가 화면에서 사라졌다:", self.plan["plan_id"])
                    self.plan, self.cand, self.lost_t = None, None, None
                    self.set_phase("searching", "경로가 화면에서 사라졌다")
            return
        if t < self.hold_until:
            return
        # 제안 조건: 흰 종이 위의 선 + 파란 시작점(선의 방향이 정해진다). 끝점은 없어도 된다(follow5.py도 선의 끝을 도착으로 본다).
        # 종이 밖은 detect가 이미 걸렀다(책상의 전선). --line-only면 시작점 없이도 제안
        if path and not self.a.line_only and not (det.get("sheet") and det["blue"]):
            path = None
        if not path:
            self.cand = None
            if self.phase != "searching":
                self.set_phase("searching")
            return
        if not similar(self.cand, path):
            self.cand, self.cand_t = path, t
            return
        if t - self.cand_t < STABLE_S:
            return
        h, w = shape[:2]
        clip = lambda p: [min(max(p[0], 0.0), w - 1.0), min(max(p[1], 0.0), h - 1.0)]  # noqa: E731
        self.plan = {"plan_id": "p-" + uuid.uuid4().hex[:8], "path_px": [clip(p) for p in path], "frame_size": [w, h], "confidence": det["conf"]}
        if self.a.model_version:
            self.plan["model_version"] = self.a.model_version  # 서버가 작업 기록에 남긴다(ADR 0013)
        if det["blue"]:
            self.plan["start_px"] = clip(det["blue"])
        if det["red"]:
            self.plan["end_px"] = clip(det["red"])
        self.recent[self.plan["plan_id"]] = self.plan["path_px"]
        for old in list(self.recent)[:-6]:
            del self.recent[old]
        self.set_phase("waiting", "경로 %d점, 승인을 기다린다" % len(path))

    def on_message(self, name, msg):
        """True면 follow5를 시작한다"""
        if name == "decision":
            pid = msg.get("plan_id")
            if self.plan and pid != self.plan["plan_id"] and similar(self.recent.get(pid), self.plan["path_px"], tol=80.0, either=True):
                # 화면이 본 것은 조금 전 번호지만 같은 선이다(인식이 흔들려 번호만 바뀌었다): 지금 경로의 결정으로 받는다
                log("이전 번호(%s)의 결정을 같은 선(%s)의 것으로 받는다" % (pid, self.plan["plan_id"]))
            elif not self.plan or pid != self.plan["plan_id"]:
                log("모르는 경로의 %s: %s" % ("승인" if msg.get("approve") else "거부(이미 닫힌 경로, 무시)", msg.get("plan_id")))
                if msg.get("approve"):  # 서버가 기다리지 않게 바로 실패를 알린다
                    self.m.send("status", {"phase": "failed", "task_id": msg.get("task_id"), "message": "모르는 경로(plan_id %s)" % msg.get("plan_id")}, qos=1)
                return False
            if not msg.get("approve"):
                log("거부:", self.plan["plan_id"])
                self.plan, self.cand = None, None
                self.hold_until = time.time() + REJECT_HOLD_S
                self.set_phase("searching", "거부됨. %d초 뒤 다시 찾는다" % REJECT_HOLD_S)
                return False
            self.task = msg.get("task_id")
            log("승인:", self.plan["plan_id"], self.task, "(사람이 고친 경로)" if msg.get("edited") else "")
            return True
        if name == "result":
            log("확인 결과:", msg.get("task_id"), msg.get("result"))
        return False

    # ── 작업 전 둘러보기(ADR 0019): 우리 서보 드라이버로 직접 ──
    def scan(self, msg, read):
        import cv2

        reload_scan()  # 둘러보기 설정(arm_scan.py)을 바꿔도 브리지를 다시 띄우지 않는다(다시 띄우면 서보 보드 리셋 1~2분)

        scan_id, preset = msg.get("scan_id") or "scan-%d" % now_ms(), msg.get("preset") or "around"
        if self.a.camera_only or self.phase not in ("searching", "waiting"):
            log("둘러보기 거절(%s):" % ("영상만" if self.a.camera_only else self.phase), scan_id)
            self.status(force=True)
            return
        self.plan, self.cand = None, None  # 팔이 움직이면 지금 경로는 쓸모없다
        log("레이저:", self.laser.set(False), "(둘러보기)")  # 끄고 둘러본다. 스위치가 없으면 always_on(지도 쪽이 점을 지운다)
        self.set_phase("scanning", None, progress=0.0, step="start")
        bus = None
        stop = {"why": None}

        def publish(body, frame):
            self.m.send("view", body, qos=1)
            small = frame.copy()
            cv2.putText(small, "SCAN %s %d/%d" % (body["ring"], body["seq"] + 1, body["total"]), (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 255, 0), 2, cv2.LINE_AA)
            ok, jpg = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 75])
            if ok:
                self.m.frame(jpg.tobytes())
            self.joints = {"so101_%d" % (i + 1): v for i, v in enumerate(body["joints_deg"].values())}

        def status(phase, progress, step):
            self.status(force=True, progress=round(min(1.0, max(0.0, progress)), 3), step=step[:64])

        def stop_requested():
            if STOP:
                return "브리지 종료"
            for name, m in self.inbox():
                if name == "stop":
                    stop["why"] = "정지 명령(%s)" % m.get("reason")
            return stop["why"]

        ok, why, sc, rec = False, None, None, None
        try:
            bus = self.servo_bus()
            if msg.get("record"):
                rec, bus = self.start_record(scan_id, preset, msg, bus)
            sc = SC.Scanner(bus, SC.Calib(), read, publish, status, stop_requested, log=log, beat=lambda: self.status(),
                            laser_state=lambda: self.laser.state)
            self.rest_q = sc.q_now()  # 쉬는 자세: 바라보기 뒤 돌아올 때 범위를 이 자리까지 넓힌다(Scanner.goto rest)
            try:  # 브리지를 다시 띄워도 남게
                os.makedirs(os.path.dirname(REST_FILE), exist_ok=True)
                with open(REST_FILE, "w") as f:
                    json.dump([round(v, 2) for v in self.rest_q], f)
            except OSError:
                pass
            ok, why = sc.run(scan_id, preset, msg.get("outer_pan_deg"), motion=msg.get("motion") or "stop", sweep_deg_s=msg.get("sweep_deg_s"))
        except Exception as e:  # noqa: BLE001  서보 연결 실패 등
            why = "둘러보기 실패: %s" % e
            log(why)
            self.release_servo("둘러보기 중 오류")
        finally:
            self.laser.set(True)
            if rec:
                rec.stop(ok, why)
        log("둘러보기 끝:", scan_id, "완료" if ok else why)
        self.posed = False
        self.model_q = getattr(sc, "last_q", None) if ok else None
        self.set_phase("searching", None if ok else (why or "둘러보기 그만둠")[:500])

    def start_record(self, scan_id, preset, msg, bus):
        """arm/scan.record: 둘러보기 내내 영상 모두 + 관절 기록을 data/robot/scan-videos/<scan_id>/에 남긴다"""
        latest = getattr(self, "cam_latest", None)
        if latest is None:
            log("녹화: 이 카메라는 영상 번호를 주지 않아 녹화하지 않는다")
            return None, bus
        cal = SC.Calib()
        out = os.path.join(self.a.record_dir, scan_id)
        rec = SR.Recorder(out, latest, cal.to_deg, log=log)
        try:
            q0 = [round(v, 2) for v in cal.to_deg(bus.positions())]
        except Exception:  # noqa: BLE001
            q0 = None
        rec.start({"scan_id": scan_id, "preset": preset, "motion": msg.get("motion") or "stop", "sweep_deg_s": msg.get("sweep_deg_s"),
                   "outer_pan_deg": msg.get("outer_pan_deg"), "cell": self.m.base, "joints": list(SC.JOINTS), "start_joints_deg": q0,
                   "camera": {"note": "팀원 vision.Camera(config FRAME_W/H/FPS), 받은 영상 그대로(돌림 없음)"}})
        log("녹화 시작:", out)
        return rec, SR.JointTap(bus, rec)

    # ── 대상 바라보기 자세(ADR 0029): 둘러보기 지도가 정한 자세로, 둘러보기와 같은 길·같은 감시로 ──
    def look(self, msg, read):
        reload_scan()
        q = msg.get("joints_deg") or {}
        label = (msg.get("label") or "대상")[:32]
        if self.a.camera_only or self.phase not in ("searching", "waiting") or not all(n in q for n in SC.JOINTS):
            log("바라보기 자세 거절(%s):" % ("영상만" if self.a.camera_only else self.phase if self.phase not in ("searching", "waiting") else "관절 각 없음"),
                msg.get("scan_id"))
            self.status(force=True)
            return
        goal = [float(q[n]) for n in SC.JOINTS]
        self.plan, self.cand = None, None  # 팔이 움직이면 지금 경로는 쓸모없다
        self.set_phase("scanning", "%s 바라보는 자세로" % label, progress=0.0, step="look")
        stop = {"why": None}

        def status(phase, progress, step):
            self.status(force=True, progress=round(min(1.0, max(0.0, progress)), 3), step=step[:64])

        def stop_requested():
            if STOP:
                return "브리지 종료"
            for name, m in self.inbox():
                if name == "stop":
                    stop["why"] = "정지 명령(%s)" % m.get("reason")
            return stop["why"]

        ok, why, sc = False, None, None
        try:
            bus = self.servo_bus()
            sc = SC.Scanner(bus, SC.Calib(), read, lambda *_: None, status, stop_requested, log=log, beat=lambda: self.status(),
                            laser_state=lambda: self.laser.state)
            ok, why = sc.goto(goal, "look", rest=getattr(self, "rest_q", None))
            self.model_q = SC.joints_dict(sc.q_now())
            if ok and msg.get("scan_id"):  # 닿은 자리에서 한 장(ring look): 지도가 이것으로 이음선 경로를 낸다(ADR 0030)
                sc.publish = lambda body, frame: self.m.send("view", body, qos=1)
                sc.shoot(msg["scan_id"], 0, 1, "look", True)
        except Exception as e:  # noqa: BLE001
            why = "바라보기 자세 실패: %s" % e
            log(why)
            self.model_q = None
            self.release_servo("바라보기 중 오류")
        log("바라보기 자세:", msg.get("scan_id"), "닿음" if ok else why, self.model_q)
        self.set_phase("searching", ("%s 바라보는 중" % label) if ok else (why or "바라보기 자세 그만둠")[:500])

    # ── 지도로 낸 이음선 경로(ADR 0030): 서버가 승인한 관절 경로를 우리 서보 드라이버로 ──
    def weld(self, msg, read):
        import cv2

        tr = msg["trace"]
        label = (tr.get("label") or "연결핀")[:32]
        path = [[float(v) for v in q] for q in tr["joints_path"]]
        back = [float(v) for v in tr["return_deg"]]
        if self.a.camera_only or self.phase not in ("searching", "waiting") or len(path) < 2 or any(len(q) != 5 for q in path + [back]):
            log("이음선 경로 거절(%s):" % ("영상만" if self.a.camera_only else self.phase), msg.get("plan_id"))
            self.m.send("status", {"phase": "failed", "task_id": msg.get("task_id"), "message": "이음선 경로를 받을 수 없다(%s)" % self.phase}, qos=1)
            return
        self.task = msg.get("task_id")
        self.plan, self.cand = None, None
        self.laser.set(True)
        self.set_phase("running", "%s 이음선 따라가기" % label, progress=0.0, step="start")
        stop = {"why": None}
        rec_dir = os.path.join(self.log_dir, "weld-traces", "%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), msg.get("plan_id") or "plan"))
        os.makedirs(rec_dir, exist_ok=True)
        rows = open(os.path.join(rec_dir, "trace.jsonl"), "a")

        def status(phase, progress, step):
            self.status(force=True, progress=round(min(1.0, max(0.0, progress)), 3), step=step[:64])

        def stop_requested():
            if STOP:
                return "브리지 종료"
            for name, m in self.inbox():
                if name == "stop":
                    stop["why"] = "정지 명령(%s)" % m.get("reason")
            return stop["why"]

        expect = tr.get("laser_px")  # 점마다 레이저 점이 보여야 할 자리(프레임 따라가기, 2026-12-11). 있으면 빨간 점·레이저 선으로 찾는다
        max_miss = int(tr.get("max_laser_miss", 0) or 0)  # 이만큼 연달아 레이저 점이 없으면 그만둔다(천장으로 나감). 0이면 보지 않는다
        miss = {"n": 0}
        beam_line = tr.get("beam_px") or SC.load_laser_line()  # 꺾은선(이번 보정한 줄기)이 있으면 그것

        arc = tr.get("arc")  # 닿아 있는 동안 막대기 끝에 가짜 아크광(팀원 arc_filter.ArcSim, 2026-12-12). weak·medium·strong
        live = {"f": None, "run": True, "sc": None, "n_on": 0}
        pump = None
        if arc:
            import threading

            def pump_loop():
                sys.path.insert(0, os.path.expanduser("~/Adventech-Aiot/laser_tracker"))
                from arc_filter import ArcSim, PRESETS
                sim = None
                li = None
                # 녹화(camera·arc·arc_live mp4)는 따로 스레드에서 쓴다: 화면(arm/frame)이 녹화를 기다리지 않게(2026-12-15 실물: 화면이 팔보다 늦었다).
                # 큐가 차면(녹화가 못 따라오면) 그 장은 녹화에서만 빠진다
                recq = queue.Queue(maxsize=8)
                rec = {"drop": 0}

                def rec_loop():
                    vw, vr, vl = None, None, None
                    try:
                        while True:
                            item = recq.get()
                            if item is None:
                                break
                            raw, arcf, lif = item
                            h, w = raw.shape[:2]
                            if vr is None:  # 카메라가 본 그대로(아크 없이, 바로 세워)
                                vr = cv2.VideoWriter(os.path.join(rec_dir, "camera.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 15.0, (w, h))
                            vr.write(raw)
                            if vw is None:
                                vw = cv2.VideoWriter(os.path.join(rec_dir, "arc.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 15.0, (w, h))
                            vw.write(arcf)
                            if lif is not None:
                                if vl is None:
                                    vl = cv2.VideoWriter(os.path.join(rec_dir, "arc_live.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (w, h))
                                vl.write(lif)
                    finally:
                        for v in (vw, vr, vl):
                            if v is not None:
                                v.release()

                writer = threading.Thread(target=rec_loop, daemon=True)
                writer.start()
                if tr.get("live_interp"):  # 아크 화면만 보고 실시간 보간(2026-12-13): 계획 경로·지금 설정점·토치 자취를 그린다
                    from live_interp import LiveInterp
                    lo = tr["live_interp"]
                    li = LiveInterp(lo.get("photos"), lo.get("ratio"), int(lo.get("n_steps", 12)), float(lo.get("step_s", 0.25)), from_photo=lo.get("from_photo"), vec=lo.get("vec"))
                try:
                    while live["run"]:
                        f = read()
                        if f is None:
                            continue
                        live["f"] = f
                        sc = live["sc"]
                        on = bool(sc is not None and sc.contact)
                        up = cv2.rotate(f, cv2.ROTATE_180)  # 카메라가 거꾸로 달려 있다: 바로 세워 입혀야 불꽃이 아래로 떨어진다
                        h, w = up.shape[:2]
                        if sim is None:
                            sim = ArcSim(w, h, **PRESETS[arc])
                        raw = up.copy()
                        if on:
                            live["n_on"] += 1
                            up = sim.apply(up, (int(w - 1 - 588 * w / 960.0), int(h - 1 - 381 * h / 600.0)))
                        arcf = up
                        lif = None
                        if li is not None:
                            gl = bool(sc is not None and getattr(sc, "_gliding", False))
                            arcf = up.copy()  # 보간 그림이 아크 영상 위에 덧그려지지 않게
                            up = lif = li.update(up, on, gl, time.time(), progress=getattr(sc, "glide_prog", None) if gl else None)
                        ok, jpg = cv2.imencode(".jpg", cv2.rotate(up, cv2.ROTATE_180), [cv2.IMWRITE_JPEG_QUALITY, 75])
                        if ok:
                            self.m.frame(jpg.tobytes())  # 화면 먼저
                        try:
                            recq.put_nowait((raw, arcf, lif))
                        except queue.Full:
                            rec["drop"] += 1
                except Exception as e:  # noqa: BLE001
                    log("아크광 화면 멈춤:", e)
                finally:
                    recq.put(None)
                    writer.join(timeout=10)
                    if rec["drop"]:
                        log("녹화에서 빠진 장:", rec["drop"])
                    if li is not None:
                        for line in li.summary():
                            log("실시간 보간:", line)

            pump = threading.Thread(target=pump_loop, daemon=True)
            pump.start()

        def grab():
            if pump is None:
                return read()
            t0 = time.time()
            while live["f"] is None and time.time() - t0 < 2.0:
                time.sleep(0.02)
            return live["f"]

        def record(k, n, q_target, q_read):
            frame = None
            for _ in range(1 if pump else 2):  # 버퍼의 옛 영상을 하나 버린다
                frame = grab()
            if expect and beam_line is not None and k < len(expect):
                spot = SC.find_laser_red(frame, beam_line, expect=expect[k]) if frame is not None else None
                miss["n"] = 0 if spot is not None else miss["n"] + 1
            else:
                spot = SC.find_laser(frame) if frame is not None else None
            rows.write(json.dumps({"k": k, "n": n, "t": now_ms(), "target": [round(v, 2) for v in q_target], "read": [round(v, 2) for v in q_read],
                                   "laser_px": None if spot is None else [round(spot[0], 1), round(spot[1], 1)]}) + "\n")
            rows.flush()
            self.joints = {"so101_%d" % (i + 1): round(v, 2) for i, v in enumerate(q_read)}
            self.model_q = SC.joints_dict(q_read)
            if max_miss and miss["n"] >= max_miss:
                if frame is not None:
                    cv2.imwrite(os.path.join(rec_dir, "%03d.jpg" % k), frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
                raise SC.Abort("레이저 점이 %d점 연달아 보이지 않는다(용접선에서 벗어나 천장 쪽으로 나갔다)" % miss["n"])
            if frame is not None and pump is not None:
                cv2.imwrite(os.path.join(rec_dir, "%03d.jpg" % k), frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
            elif frame is not None:
                cv2.imwrite(os.path.join(rec_dir, "%03d.jpg" % k), frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
                vis = frame.copy()
                cv2.putText(vis, "WELD %d/%d" % (k + 1, n), (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 140, 255), 2, cv2.LINE_AA)
                ok, jpg = cv2.imencode(".jpg", vis, [cv2.IMWRITE_JPEG_QUALITY, 75])
                if ok:
                    self.m.frame(jpg.tobytes())

        ok, why = False, None
        exposure = tr.get("exposure")  # 따라가는 동안만 노출을 낮춘다: 레이저 점이 하얗게 타서 번지지 않고 천장 조명은 어두워진다
        try:
            if exposure not in (None, "auto"):
                self.set_exposure(exposure)
                t_e = time.time()
                while time.time() - t_e < 0.8:
                    grab()
            bus = self.servo_bus()
            sc = SC.Scanner(bus, SC.Calib(), grab, lambda *_: None, status, stop_requested, log=log, beat=lambda: self.status(),
                            laser_state=lambda: self.laser.state)
            live["sc"] = sc
            look = tr.get("look_deg")
            if look and len(look) == 5:  # 프레임 코너(ADR 0044): 먼저 그 코너를 바라보는 자세로(둘러보기와 같은 길·감시)
                sc.status = lambda phase, progress, step: status(phase, 0.03 * progress, "look")
                okl, whyl = sc.goto([float(v) for v in look], "look", rest=getattr(self, "rest_q", None))
                sc.status = status
                if not okl:
                    raise RuntimeError("바라보기 자세로 못 갔다: %s" % whyl)
            ok, why = sc.trace(path, back, step_s=int(tr.get("step_ms", 330)) / 1000.0, dwell_s=int(tr.get("dwell_ms", 1200)) / 1000.0,
                               label=label, record=record, smooth=bool(tr.get("smooth")), rec_every=int(tr.get("rec_every", 6)), waypoint=bool(tr.get("waypoint")), vis=tr.get("vis"), dwell=tr.get("dwell_s"), descend=tr.get("descend"), glide=tr.get("glide"), glide_lead=tr.get("glide_lead"))
            rest = tr.get("rest_deg")
            if ok and rest and len(rest) == 5:  # 끝나면 쉬는 자세로(다음 둘러보기·코너를 거기서 시작한다, ADR 0044)
                sc.status = lambda phase, progress, step: status(phase, 0.99, "rest")
                okr, whyr = sc.goto([float(v) for v in rest], "look", rest=getattr(self, "rest_q", None))
                sc.status = status
                if not okr:
                    log("쉬는 자세로 못 돌아감:", whyr)
            self.model_q = SC.joints_dict(sc.q_now())
        except Exception as e:  # noqa: BLE001
            why = "이음선 따라가기 실패: %s" % e
            log(why)
            self.model_q = None
            self.release_servo("이음선 따라가기 중 오류")
        finally:
            live["run"] = False
            if pump is not None:
                pump.join(timeout=3.0)
                log("아크광: 켜진 영상 %d장, 영상 %s" % (live["n_on"], os.path.join(rec_dir, "arc.mp4")))
            rows.close()
            if exposure not in (None, "auto"):
                self.set_exposure("auto")
        log("이음선 따라가기:", msg.get("plan_id"), "끝" if ok else why, "기록", rec_dir)
        if ok:
            self.set_phase("done", None, progress=1.0)
        elif stop["why"]:
            self.set_phase("stopped", why[:500])
        else:
            self.set_phase("failed", (why or "이음선 따라가기 그만둠")[:500])
        self.task = None
        time.sleep(1.0)
        self.set_phase("searching", "%s 이음선 따라가기 %s · 바라보기 자세" % (label, "끝" if ok else "그만둠"))

    def set_exposure(self, v):
        """v = 'auto' 또는 노출 시간(UVC exposure_time_absolute, 100µs 단위). 바꾼 뒤 장치가 알려 주는 값"""
        import cv2

        cap = getattr(self, "cam_cap", None)
        if cap is None:
            return None
        if v in (None, "auto"):
            # 자동으로 돌리기: OpenCV·장치마다 값이 달라(V4L2 3, 옛 방식 0.75, 이 카메라는 처음 읽으면 0) 읽어 보며 차례로
            for av in (3, 0.75, 0):
                cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, av)
                if cap.get(cv2.CAP_PROP_AUTO_EXPOSURE) != 1.0:
                    break
        else:
            cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 1)  # 수동
            cap.set(cv2.CAP_PROP_EXPOSURE, float(v))
        got = {"auto": cap.get(cv2.CAP_PROP_AUTO_EXPOSURE), "exposure": cap.get(cv2.CAP_PROP_EXPOSURE)}
        log("카메라 노출:", v, "→", got)
        return got

    def servo_cmd(self, msg):
        """{"id": 5, "torque": false|true}. 쉬는 중(searching·waiting)에만. 힘을 줄 때는 그 자리를 목표로 먼저 적어 움직이지 않게.
        {"jog": [관절 번호 0~4, deg]}: 힘을 준 채 한 관절을 조금(±5° 안) 움직인다(막대기 끝을 손 대신 버튼으로 대기, 2026-12-12)"""
        import sts as STS

        if "jog" in msg or "jog_q" in msg:
            return self.jog(msg)

        sid, on = int(msg.get("id", 0)), bool(msg.get("torque"))
        if self.phase not in ("searching", "waiting") or sid not in (1, 2, 3, 4, 5):
            log("서보 명령 거절:", msg, self.phase)
            return
        bus = self.servo_bus()
        if on:
            pos = bus.read(sid, STS.PRESENT_POSITION, 2) if hasattr(STS, "PRESENT_POSITION") else None
            if pos is not None:
                bus.write(sid, STS.GOAL_POSITION, list(pos))
            bus.write(sid, STS.TORQUE_ENABLE, [1])
        else:
            bus.write(sid, STS.TORQUE_ENABLE, [0])
        q = SC.Calib().to_deg(bus.positions())
        log("서보 %d 힘 %s, 지금 관절 각 %s" % (sid, "줌" if on else "뺌", [round(v, 1) for v in q]))
        self.m.send("servo_state", {"id": sid, "torque": on, "joints_deg": [round(v, 2) for v in q]}, qos=1)

    def jog(self, msg):
        """버튼 한 번 = 한 관절 조금. 목표는 앞 jog 목표에 더한다(읽은 각은 처짐만큼 덜 가 있어 더하면 조금씩 기어간다).
        앞 목표가 지금 읽은 각과 3° 넘게 다르면(그새 다른 동작·손) 읽은 각에서 다시 시작"""
        if self.phase not in ("searching", "waiting"):
            log("jog 거절:", msg, self.phase)
            return
        multi = msg.get("jog_q")  # 막대기 끝 조이스틱(tip_jog.py): 관절 1~4를 한 번에 조금씩(각 ±3°)
        if multi is not None:
            try:
                dq = [max(-3.0, min(3.0, float(v))) for v in list(multi)[:4]]
            except (ValueError, TypeError):
                return
            j, d = -1, 0.0
        else:
            try:
                j, d = int(msg["jog"][0]), max(-5.0, min(5.0, float(msg["jog"][1])))
            except (KeyError, ValueError, TypeError, IndexError):
                return
            if j not in range(5):
                return
        bus = self.servo_bus()
        cal = SC.Calib()
        q_read = cal.to_deg(bus.positions())
        base = getattr(self, "jog_q", None)
        # 위팔은 무게로 목표보다 1~2° 덜 가 있다(닿으면 더): 위팔만 문턱을 넓혀 버튼이 계속 먹게(2026-12-12 사용자: 너무 제한됨)
        # 팔꿈치도 무게로 3°쯤 처진다(A 자리, 2026-12-13): 3°로 두면 읽은 각에서 다시 시작해 누를 때마다 내려갔다. 다른 동작 뒤에는 look·weld가 jog_q를 지운다
        lim = [8.0, 8.0, 8.0, 8.0]
        if base is None or any(abs(a - b) > m for a, b, m in zip(base[:4], q_read[:4], lim)):
            base = list(q_read)
        cal.allow(q_read)
        goal = list(base)
        if multi is not None:
            for i, v in enumerate(dq):
                goal[i] += v
        else:
            goal[j] += d
        goal = cal.clamp(goal)
        import sts as STS

        bus.set_speed(200, 20)
        ticks = cal.to_ticks(goal)
        # 손목 돌림(5번)은 건드리지 않는다: 돌림 눈금은 가끔 엉뚱하게 읽혀(2872°) 그 값을 목표로 쓰면 경계로 돈다
        bus.sync_write(STS.GOAL_POSITION, {i: [int(t) & 0xFF, (int(t) >> 8) & 0xFF] for i, t in list(zip(bus.ids, ticks))[:4]})
        self.jog_q = goal
        time.sleep(0.25 if multi is not None else 0.5)
        q = cal.to_deg(bus.positions())
        self.model_q = SC.joints_dict(q)
        log("jog 관절 %d %+.1f° → 목표 %s 읽음 %s" % (j, d, [round(v, 1) for v in goal[:4]], [round(v, 1) for v in q[:4]]))
        self.m.send("servo_state", {"jog": [j, d] if multi is None else {"q": dq, "id": msg.get("jog_id")}, "goal_deg": [round(v, 2) for v in goal], "joints_deg": [round(v, 2) for v in q]}, qos=1)

    def camera_cmd(self, msg, read):
        import cv2

        got = self.set_exposure(msg.get("exposure", "auto"))
        t0 = time.time()
        frame = None
        while time.time() - t0 < float(msg.get("settle_s", 0.8)):  # 노출이 바뀐 영상이 올 때까지 버린다
            f = read()
            frame = f if f is not None else frame
        if frame is None:
            return
        d = os.path.join(self.log_dir, "camera-snaps")
        os.makedirs(d, exist_ok=True)
        name = "%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), str(msg.get("snap_id") or "snap")[:40])
        cv2.imwrite(os.path.join(d, name + ".jpg"), frame, [cv2.IMWRITE_JPEG_QUALITY, 95])
        json.dump({"cmd": msg, "got": got, "joints_deg": self.model_q}, open(os.path.join(d, name + ".json"), "w"), ensure_ascii=False)
        ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 92])
        if ok:
            self.m.c.publish(self.m.base + "snapshot", jpg.tobytes(), qos=1)

    def open_camera(self):
        self.cam_cap = None
        if self.a.video:
            import cv2

            cap = cv2.VideoCapture(self.a.video)
            lock, box = threading.Lock(), {"n": 0}

            def read():
                with lock:
                    ok, f = cap.read()
                    if not ok:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        ok, f = cap.read()
                    box["n"] += 1
                return f if ok else None

            def latest(seq, timeout):  # 녹화 시험용: 30장/초로 다음 장
                time.sleep(1 / 30.0)
                f = read()
                return box["n"], f

            self.cam_latest = latest if cap.isOpened() else None
            return (read, cap.release) if cap.isOpened() else None
        AP.use_camera(self.code)
        import vision  # noqa: E402  팀원 카메라

        try:
            cam = vision.Camera()
        except Exception as e:  # noqa: BLE001
            log("카메라:", e)
            return None
        self.cam_cap = cam.cap

        def close():
            self.cam_cap = None
            self.cam_latest = None
            cam.running = False  # 읽기 스레드가 멈춘 뒤에 장치를 놓는다(읽는 중에 놓으면 OpenCV가 죽을 수 있다)
            time.sleep(0.15)
            cam.cap.release()

        seen = {"seq": None}

        def latest(seq, timeout):  # 녹화용: 번호가 seq보다 오른 영상(read()의 번호와 따로 센다)
            return cam.read(newer_than=seq, timeout=timeout)

        self.cam_latest = latest

        def read():
            # 팀원 Camera.read()는 읽기 스레드가 멈춰도(V4L2 select() timeout) 마지막 영상을 그대로 돌려준다.
            # 그대로 믿으면 멈춘 영상이 새 영상인 척 나간다(2026-12-09 둘러보기 7번: 59시점이 모두 같은 한 장이었다).
            # 그래서 번호(seq)가 오른 영상만 받는다. 2초 안에 새 영상이 없으면 None
            try:
                seen["seq"], f = cam.read(newer_than=seen["seq"], timeout=2.0)
            except TimeoutError:
                return None
            return f

        return read, close

    def ensure_pose(self):
        """--observe일 때만 관측 자세로(종이를 보게). 한 번만 해 본다: 서보 포트(CH343)는 여닫기를 되풀이하면 멈춘다"""
        if self.posed or self.pose_tried or self.a.video or not self.a.observe or self.a.camera_only:
            return
        self.pose_tried = True
        self.release_servo("팀원 코드로 관측 자세")
        self.reset_board()
        try:
            AP.move_to("observe")
            self.posed, self.msg = True, None
            log("관측 자세")
        except Exception as e:  # noqa: BLE001
            self.msg = "팔을 관측 자세로 못 올렸다(다시 하려면 브리지를 다시 띄운다): %s" % e
            log(self.msg)

    def servo_bus(self):  # noqa: D401
        """우리 서보 드라이버(sts.Bus) 연결. 브리지가 한 번 열고 계속 쥐고 있는다: 이 보드는 닫았다 다시 열면 서보가 답하지 않을 때가 있어
        예전에는 팔을 쓸 때마다 USB를 리셋했는데, 그 리셋이 가끔 130초 걸렸다(2026-12-10, 14번에 6번).
        쥐고 있던 연결이 답하지 않으면(보드가 빠졌다 등) 그때만 놓고 리셋해서 다시 연다"""
        if self.a.video or self.a.fake_follow5:
            return SC.FakeBus()
        with self._bus_lock:  # 미리 잡는 중이면(warm_servo) 끝날 때까지 기다린다
            b = self._bus
            if b is not None:
                if all(b.ping(i) for i in b.ids):
                    return b
                log("쥐고 있던 서보 연결이 답하지 않는다: 놓고 리셋해서 다시 연다")
                self.release_servo()
            self.servo_state = "connecting"
            self.status(force=True)
            if not self.reset_board():
                log("서보 보드 리셋 못 함: 그래도 연결해 본다")
            try:
                b = cast_joints(sts.Bus(ids=SC.Calib().ids), getattr(self, "m", None), SC.Calib().to_deg)  # 읽을 때마다 arm/joints(ADR 0041)
                b.open()
            except Exception:
                self.servo_state = "error"
                raise
            self._bus = b
            self.servo_state = "ready"
            log("서보 연결을 열었다(%s): 이제 쥐고 있는다" % b.port)
            self.status(force=True)
            return b

    def warm_servo(self):
        """시연 준비(2026-12-11): 서보 보드 리셋(가끔 1~2분)을 '누른 뒤'가 아니라 브리지를 띄운 직후 뒤에서 끝내 둔다.
        카메라가 멈춰 브리지가 다시 떠도 여기서 바로 다시 잡는다. 둘러보기가 그 사이에 오면 servo_bus가 잠금에서 기다린다"""
        if self.a.camera_only or self.a.video or self.a.fake_follow5 or not getattr(self.a, "warm_servo", False):
            return

        def go():
            try:
                self.servo_bus()
            except Exception as e:  # noqa: BLE001
                self.servo_state = "error"
                log("서보 미리 잡기 실패:", e)
                self.status(force=True)

        threading.Thread(target=go, daemon=True).start()

    def servo_health(self):
        """쉬는 동안 SERVO_HEALTH_S마다: 쥐고 있는 연결에 PING. 답이 없으면 놓고 뒤에서 다시 잡는다(누르기 전에 미리)"""
        if not getattr(self.a, "warm_servo", False) or self.a.camera_only or self.a.video or self.a.fake_follow5:
            return
        t = time.time()
        if t - self._t_health < SERVO_HEALTH_S:
            return
        self._t_health = t
        if not self._bus_lock.acquire(blocking=False):
            return  # 지금 잡는 중
        try:
            b = self._bus
            if b is None:
                need = self.servo_state != "connecting"
            else:
                need = not all(b.ping(i) for i in b.ids)
                if need:
                    log("쉬는 동안 서보가 답하지 않는다: 뒤에서 다시 잡는다")
                    self.release_servo()
        except Exception as e:  # noqa: BLE001
            log("서보 PING 오류:", e)
            self.release_servo()
            need = True
        finally:
            self._bus_lock.release()
        if need:
            self.warm_servo()

    def release_servo(self, why=None):
        """서보 연결을 놓는다(팀원 코드가 서보 포트를 쓸 때, 연결이 의심스러울 때, 끝낼 때). 다음에 쓸 때 리셋해서 다시 연다"""
        b, self._bus = self._bus, None
        self.servo_state = "none"
        if b is not None:
            try:
                b.close()
            except Exception:  # noqa: BLE001
                pass
            if why:
                log("서보 연결을 놓았다:", why)

    def reset_board(self):
        """팔을 쓰기 직전에 서보 보드를 소프트웨어로 다시 꽂는다(이 보드는 그 직후의 첫 연결만 확실히 된다)"""
        if self.a.video or self.a.fake_follow5:
            return True
        # 보드가 USB에서 빠졌다가 다시 잡히기까지 1분 넘게 걸릴 때가 있다(2026-12-10 64초). 그동안 상태를 계속 내야
        # 서버가 '팔 응답 없음'(5초)으로 일시정지하지 않는다. 리셋은 뒤 스레드에서, 여기서는 1초마다 살아 있음을 알린다
        box = {}
        th = threading.Thread(target=lambda: box.update(r=AP.reset_servo_board()), daemon=True)
        th.start()
        t0 = time.time()
        while th.is_alive():
            th.join(1.0)
            if th.is_alive():
                self.status(force=True, step="servo board %ds" % int(time.time() - t0))
        ok, why = box.get("r", (False, "서보 보드 리셋이 값을 내지 않았다"))
        log(why)
        self.reset_hint = None if ok else why
        return ok

    # ── 실행: follow5.py ──
    def run(self):
        self.release_servo("follow5가 서보 포트를 쓴다")
        self.laser.set(True)  # 용접 실행: 레이저를 켠다
        self.model_q = None  # follow5가 팔을 움직인다: 우리가 세운 자세는 더 맞지 않다
        self.set_phase("running", None, step="start", progress=0.0)
        if self.a.fake_follow5:
            cmd = [sys.executable, "-u", "-c", FAKE_FOLLOW5, "--snap", self.snap]
        else:
            launch = os.path.join(HERE, "follow5_launch.py")
            cmd = [sys.executable, "-u", launch, "--code", self.code, "--"] + self.a.follow5_args.split() + ["--snap", self.snap]
        os.makedirs(self.log_dir, exist_ok=True)
        log_path = os.path.join(self.log_dir, "follow5-%s.log" % time.strftime("%Y%m%d-%H%M%S"))
        logf = open(log_path, "a")
        log("follow5 출력:", log_path)
        proc = None
        for attempt in range(1, 5):  # 서보 포트가 열리지 않으면(CH343) 다시(팀원 run.sh와 같다)
            self.reset_board()
            logf.write("=== attempt %d: %s\n" % (attempt, " ".join(cmd)))
            logf.flush()
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, bufsize=1, start_new_session=True)
            lines = queue.Queue()

            def pump(p=proc, q=lines):
                for ln in p.stdout:
                    q.put(ln)
                q.put(None)  # 끝

            threading.Thread(target=pump, daemon=True).start()
            started, end, result, t_frame, t_start = False, None, None, 0.0, time.time()
            stopped, tail = False, []
            while True:
                try:
                    line = lines.get(timeout=0.1)
                except queue.Empty:
                    line = ""
                if line is None:
                    break
                if line:
                    logf.write(line)
                    logf.flush()
                    tail = (tail + [line.strip()])[-5:]
                    ch = parse_line(line)
                    if "q" in ch:
                        self.joints = {"so101_%d" % (i + 1): ticks_to_deg(q) for i, q in enumerate(ch["q"])}
                    if "step" in ch:
                        started = True
                        extra = {"step": ch["step"]}
                        if ch["step"] == "arrived":
                            extra["progress"] = 0.97
                        self.status(force=True, **extra)
                    if "end" in ch:
                        end, result = ch["end"], ch["result"]
                if not started and time.time() - t_start > 10 and proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGKILL)  # 포트가 멈췄다
                for name, msg in self.inbox():
                    if name == "stop" and not stopped:
                        stopped = True
                        log("정지:", msg.get("reason"))
                        os.killpg(proc.pid, signal.SIGTERM)  # follow5가 그 자리에 멈춘 뒤 쉬는 자세로
                if STOP and not stopped:
                    stopped = True
                    os.killpg(proc.pid, signal.SIGTERM)
                if time.time() - t_frame >= 0.5 and os.path.exists(self.snap):
                    t_frame = time.time()
                    with open(self.snap, "rb") as f:
                        self.m.frame(f.read())
                self.status()
            proc.wait()
            if not started and not stopped and attempt < 4:
                log("follow5가 시작하지 못했다(시도 %d/4): %s" % (attempt, tail[-1] if tail else "출력 없음"))
                time.sleep(1)
                continue
            break
        logf.close()
        if stopped:
            # 경로는 그대로 둔다: 서버에서 재개 → 다시 승인하면 같은 plan_id로 온다(follow5는 처음부터 다시 따라간다)
            self.set_phase("stopped", result or "정지 명령")
            self.task = None
        elif end == "done":
            self.set_phase("done", None, progress=1.0)
            self.plan, self.cand, self.task = None, None, None
        else:
            why = result or "follow5 종료: %s" % (tail[-1] if tail else "?")
            if not started and self.reset_hint:  # 서보에 붙지도 못했다: 리셋을 못 한 까닭을 함께 알린다
                why = "%s / %s" % (why, self.reset_hint)
            self.set_phase("failed", why)
            self.plan, self.cand, self.task = None, None, None
        self.posed, self.pose_tried = False, False  # follow5가 쉬는 자세로 내렸다
        time.sleep(1)

    def loop(self):
        self.warm_servo()
        log("브리지 시작:", self.m.base, "(카메라: %s%s)" % (self.a.video or "팔", ", 영상만: 팔·서보는 건드리지 않는다" if self.a.camera_only else ""))
        while not STOP:
            self.search()
            if STOP:
                break
            if self.task:
                self.run()
                self.set_phase("searching")
        self.set_phase("searching", "브리지 종료")
        self.release_servo()
        if self.posed and not self.a.video:
            try:
                AP.move_to("rest")
            except Exception as e:  # noqa: BLE001
                log("쉬는 자세로 못 내렸다:", e)
        self.m.close()


FAKE_FOLLOW5 = r"""
import sys, time, os
snap = sys.argv[sys.argv.index('--snap') + 1]
import cv2, numpy as np
print('moving to observe pose [2048, 2048, 2048, 2048, 2048]', flush=True); time.sleep(0.5)
print('at START (blue) -> travelling along the line', flush=True)
for i in range(8):
    img = np.full((600, 960, 3), 50, np.uint8); cv2.putText(img, 'FAKE FOLLOW5 %d' % i, (60, 300), 0, 2, (0, 0, 255), 3)
    cv2.imwrite(snap + '.tmp.jpg', img); os.replace(snap + '.tmp.jpg', snap)
    print('TRAVEL q=[%d, 1900, 2048, 3000, 2048]' % (2000 + 20 * i), flush=True); time.sleep(0.5)
print('reached END (red)', flush=True)
print('result: completed', flush=True)
"""


def main():
    ap = argparse.ArgumentParser(description="젯슨 팔 ↔ 관제 서버 MQTT 브리지")
    ap.add_argument("--broker", default="localhost")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--site", default="ship-block")
    ap.add_argument("--cell", default="spider-1")
    ap.add_argument("--code", default="~/aiot/laser_tracker", help="팀원 laser_tracker 폴더")
    ap.add_argument("--follow5-args", default="", help='follow5.py에 더 줄 인자(예: "--arc weak")')
    ap.add_argument("--camera-only", action="store_true", help="카메라 영상만 관제에 보낸다. 서보 포트를 열지 않고, 경로 제안·follow5 실행도 하지 않는다")
    ap.add_argument("--warm-servo", action="store_true", help="브리지를 띄우자마자 서보 보드를 리셋해 연결을 잡아 두고, 쉬는 동안 15초마다 확인한다(시연 준비)")
    ap.add_argument("--observe", action="store_true", help="대기 때 이 브리지가 팔을 관측 자세로 올린다(기본: 팔을 건드리지 않는다)")
    ap.add_argument("--watch", default="/tmp/arm_snap.jpg", help="다른 프로그램이 카메라를 쓰는 동안 이 JPEG가 새로 쓰이면 그것을 보낸다(follow5.py --snap 경로)")
    ap.add_argument("--log-dir", default=os.path.join(HERE, "..", "..", "data", "robot"), help="follow5.py 출력을 남길 폴더")
    ap.add_argument("--line-only", action="store_true", help="시작점·끝점이 안 보여도 선만으로 경로를 제안한다(기본: 둘 다 보여야 제안)")
    ap.add_argument("--video", help="카메라 대신 녹화 영상(팔 없이 시험)")
    ap.add_argument("--record-dir", default=os.path.join(HERE, "..", "..", "data", "robot", "scan-videos"),
                    help="arm/scan.record일 때 연속 녹화를 둘 곳(둘러보기 id마다 폴더)")
    ap.add_argument("--fake-follow5", action="store_true", help="follow5 대신 가짜(팔 없이 시험)")
    ap.add_argument("--laser", default="absent",
                    help="레이저: absent(달려 있지 않다 = 막대 끝단, ADR 0034. 기본) | auto(Mega를 찾아 보고 없으면 상시 켜짐) | mega[:포트] | none(스위치 없이 상시 켜짐) | fake (laser.py)")
    ap.add_argument("--model-version", default=os.environ.get("WELD_MODEL_VERSION", "rule-line-1"), help="경로를 낸 모델(정책) 버전. arm/plan에 실어 서버가 작업 기록에 남긴다. 지금은 팀원 규칙 기반 선 인식")
    args = ap.parse_args()

    def bye(*_):
        global STOP
        STOP = True

    signal.signal(signal.SIGTERM, bye)
    signal.signal(signal.SIGINT, bye)
    Bridge(args).loop()


if __name__ == "__main__":
    main()
