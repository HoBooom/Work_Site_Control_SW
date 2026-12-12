"""둘러보기 연속 녹화: 카메라가 낸 영상 모두 + 서보에서 읽은 관절 각 모두를 각자 받은 시각과 함께 남긴다.

둘러보기(arm/scan)의 시점 영상(arm/view)은 59장뿐이다. 월드 모델을 되풀이해 다시 만들려면(같은 한 번의 둘러보기로
방법만 바꿔 가며) 그 사이 영상과 관절 기록이 다 있어야 한다. 그래서 arm/scan에 record: true가 오면
  <out>/frames/000000.jpg …   카메라 읽기 스레드가 새로 낸 영상 하나하나(번호가 오른 것만)
  <out>/frames.jsonl          {"i", "cam_seq", "t_ms"}: 영상을 받은 시각(브리지 시계)
  <out>/joints.jsonl          {"t_ms", "dt_read_ms", "ticks", "deg"}: 스캐너가 서보 자리를 읽을 때마다(읽기 앞뒤의 가운데 시각)
  <out>/meta.json             둘러보기 id·줄·움직임·시작 자세·영상 수·초당 장수·관절 기록 수
를 남긴다. 관절은 스캐너가 이미 읽는 값만 받아 적는다(서보 버스를 두 스레드가 같이 쓰지 않는다).
영상이 찍힌 때와 받은 때의 차이는 모른다: 지도 쪽이 시각 차이 하나를 푼다(ADR 0032 recon.time_offset).
"""
import json
import os
import threading
import time


def now_ms():
    return int(time.time() * 1000)


class Recorder:
    def __init__(self, out_dir, latest, to_deg, quality=90, clock=time.time, encode=None, log=print):
        """latest(seq, timeout) → (새 번호, 영상)  번호가 seq보다 오른 영상을 기다려 준다(없으면 TimeoutError).
        to_deg(ticks) → 관절 각 목록(모델 각, deg)"""
        self.out, self.latest, self.to_deg, self.q, self.clock, self.log = out_dir, latest, to_deg, quality, clock, log
        self.encode = encode or _jpeg
        self.n_frames, self.n_joints, self.t0, self.t1 = 0, 0, None, None
        self.lock, self.run_flag, self.th = threading.Lock(), False, None
        self.first_q, self.last_q, self.errors = None, None, 0

    def start(self, meta):
        os.makedirs(os.path.join(self.out, "frames"), exist_ok=True)
        self.meta = dict(meta)
        self.fj = open(os.path.join(self.out, "joints.jsonl"), "w")
        self.ff = open(os.path.join(self.out, "frames.jsonl"), "w")
        self.t0, self.run_flag = self.clock(), True
        self.th = threading.Thread(target=self._loop, name="scan-record", daemon=True)
        self.th.start()
        return self

    def _loop(self):
        seq = None
        while self.run_flag:
            try:
                seq, frame = self.latest(seq, 1.0)
            except TimeoutError:
                continue
            except Exception as e:  # noqa: BLE001  카메라가 닫히는 중 등
                self.errors += 1
                if self.errors > 50:
                    self.log("녹화: 카메라 읽기 실패가 잦아 영상 녹화를 멈춘다:", e)
                    return
                time.sleep(0.05)
                continue
            t = self.clock()
            if frame is None:
                continue
            data = self.encode(frame, self.q)
            if data is None:
                continue
            i = self.n_frames
            with open(os.path.join(self.out, "frames", "%06d.jpg" % i), "wb") as f:
                f.write(data)
            with self.lock:
                self.ff.write(json.dumps({"i": i, "cam_seq": seq, "t_ms": int(t * 1000)}) + "\n")
                self.n_frames += 1

    def joints(self, t_before, t_after, ticks):
        q = [round(float(v), 3) for v in self.to_deg(ticks)]
        t = 0.5 * (t_before + t_after)
        with self.lock:
            if not self.run_flag:
                return
            self.fj.write(json.dumps({"t_ms": int(t * 1000), "dt_read_ms": round((t_after - t_before) * 1000, 1),
                                      "ticks": [int(v) for v in ticks], "deg": q}) + "\n")
            self.n_joints += 1
            self.first_q = self.first_q or q
            self.last_q = q

    def stop(self, ok=None, why=None):
        if not self.run_flag:
            return self.meta
        with self.lock:
            self.run_flag = False
        if self.th:
            self.th.join(timeout=3.0)
        self.t1 = self.clock()
        with self.lock:
            self.fj.close()
            self.ff.close()
        dur = max(self.t1 - self.t0, 1e-3)
        self.meta.update({
            "frames": self.n_frames, "joint_reads": self.n_joints, "duration_s": round(dur, 2),
            "fps": round(self.n_frames / dur, 2), "joint_hz": round(self.n_joints / dur, 2),
            "start_ms": int(self.t0 * 1000), "end_ms": int(self.t1 * 1000),
            "first_joints_deg": self.first_q, "last_joints_deg": self.last_q,
            "completed": ok, "why": why, "camera_errors": self.errors,
        })
        with open(os.path.join(self.out, "meta.json"), "w") as f:
            json.dump(self.meta, f, ensure_ascii=False, indent=1)
        self.log("녹화 끝: 영상 %d장(%.1f장/초), 관절 %d번(%.1f번/초), %.1f초 → %s" % (
            self.n_frames, self.meta["fps"], self.n_joints, self.meta["joint_hz"], dur, self.out))
        return self.meta


class JointTap:
    """서보 버스를 감싸 positions()를 읽을 때마다 Recorder에 적는다. 나머지는 그대로 넘긴다"""

    def __init__(self, bus, rec, clock=time.time):
        self._bus, self._rec, self._clock = bus, rec, clock

    def positions(self):
        a = self._clock()
        pos = self._bus.positions()
        b = self._clock()
        try:
            self._rec.joints(a, b, pos)
        except Exception:  # noqa: BLE001  녹화가 팔 동작을 막지 않는다
            pass
        return pos

    def __getattr__(self, name):
        return getattr(self._bus, name)


def _jpeg(frame, quality):
    import cv2

    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, int(quality)])
    return buf.tobytes() if ok else None
