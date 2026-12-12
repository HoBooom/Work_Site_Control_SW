"""레이저 스위치: 둘러보기 때는 끄고(인식 모델이 붉은 점·반사를 보지 않게), 용접 실행 때 켠다. MIC 시스템 python3(3.8).

  make(spec)      "absent" | "auto" | "mega[:/dev/ttyACM0]" | "none" | "fake"
absent: 레이저가 달려 있지 않다(막대 끝단, ADR 0034). 상태 none
  sw.set(on)      켠다/끈다 → 상태 "on" | "off" | "always_on"(스위치가 없다)
  sw.state        지금 상태(arm/status·arm/view의 laser)

mega: 팀원 펌웨어(Adventech-Aiot laser_tracker_fw.ino)가 올라간 아두이노 Mega. 줄 명령 "L 1"/"L 0" → "OK".
      펌웨어 감시(1초 동안 명령이 없으면 레이저를 끈다) 때문에 켜 둔 동안 0.4초마다 다시 보낸다.
none: 스위치가 없다(레이저가 상시 전원에 물려 있다). 2026-12-08 실물: Mega가 PING·L에 답하지 않고, Mega를 리셋해도 레이저가 켜져 있었다.
      이때 상태는 always_on이고, 둘러보기 영상의 레이저 점은 지도 만드는 쪽(reality)이 지워서 쓴다.
서보 포트(CH343)는 건드리지 않는다.
"""
from __future__ import annotations

import glob
import os
import threading
import time

KEEPALIVE_S = 0.4


class NoSwitch:
    kind = "none"

    def __init__(self, why="스위치 없음"):
        self.why, self.state = why, "always_on"

    def set(self, on):
        return self.state

    def close(self):
        pass


class Absent:
    """레이저가 달려 있지 않다(막대 끝단, ADR 0034). 상태는 늘 none: 둘러보기는 레이저 점을 찾지 않고 레이저 근접 감시도 하지 않는다"""
    kind = "absent"

    def __init__(self):
        self.why, self.state = "레이저 없음(막대 끝단)", "none"

    def set(self, on):
        return self.state

    def close(self):
        pass


class FakeSwitch:
    """팔 없이 시험(브리지 --video, 검사)"""
    kind = "fake"

    def __init__(self, on=True):
        self.state, self.log = ("on" if on else "off"), []

    def set(self, on):
        self.state = "on" if on else "off"
        self.log.append(self.state)
        return self.state

    def close(self):
        pass


class MegaSwitch:
    kind = "mega"

    def __init__(self, port, baud=115200, boot_s=2.5):
        import serial  # MIC에 있다

        self.s = serial.Serial(port, baud, timeout=0.3, write_timeout=0.5)
        time.sleep(boot_s)  # 포트를 열면 Mega가 리셋된다
        self.s.reset_input_buffer()
        self.lock, self.on, self.state, self.stop = threading.Lock(), False, "off", False
        if not self._cmd("PING").startswith("PONG"):
            self.s.close()
            raise RuntimeError("Mega가 PING에 답하지 않는다(%s)" % port)
        self._cmd("L 0")
        self.t = threading.Thread(target=self._keep, daemon=True)
        self.t.start()

    def _cmd(self, line):
        with self.lock:
            self.s.write((line + "\n").encode())
            t0, buf = time.time(), b""
            while time.time() - t0 < 0.5 and not buf.endswith(b"\n"):
                buf += self.s.read(64)
            return buf.decode("ascii", "replace").strip()

    def _keep(self):
        while not self.stop:
            if self.on:
                try:
                    self._cmd("L 1")
                except Exception:  # noqa: BLE001  포트가 빠지면 펌웨어 감시가 끈다
                    pass
            time.sleep(KEEPALIVE_S)

    def set(self, on):
        self.on = bool(on)
        ok = self._cmd("L 1" if on else "L 0").startswith("OK")
        self.state = ("on" if on else "off") if ok else "always_on"
        return self.state

    def close(self):
        self.stop = True
        try:
            self._cmd("L 0")
            self.s.close()
        except Exception:  # noqa: BLE001
            pass


def make(spec="auto", log=print):
    spec = (spec or "auto").strip()
    if spec == "fake":
        return FakeSwitch()
    if spec == "none":
        return NoSwitch()
    if spec == "absent":
        return Absent()
    kind, _, port = spec.partition(":")
    ports = [port] if port else sorted(glob.glob("/dev/serial/by-id/*Arduino*")) or sorted(glob.glob("/dev/ttyACM*"))
    if not port:
        # 서보 보드(CH343)도 ttyACM*으로 붙을 수 있다(MIC 다시 켠 뒤 cdc_acm). 거기에 PING을 쓰면 서보 버스가 엉켜
        # 첫 동작 때 보드 리셋이 2분쯤 걸렸다(2026-12-12 20:31 'Write timeout' → 20:34 '장치가 빠졌다 64초'). 서보 보드 포트는 건드리지 않는다
        try:
            import sts

            servo = sts.find_port()
        except Exception:  # noqa: BLE001
            servo = None
        if servo:
            ports = [q for q in ports if os.path.realpath(q) != os.path.realpath(servo)]
    for p in ports:
        try:
            sw = MegaSwitch(p)
            log("레이저 스위치: Mega", p)
            return sw
        except Exception as e:  # noqa: BLE001
            log("레이저 스위치 없음(%s): %s" % (p, e))
    if kind == "mega":
        log("레이저 스위치(mega)를 못 찾았다 → 상시 켜짐으로 본다")
    return NoSwitch("Mega 응답 없음" if ports else "Mega 없음")
