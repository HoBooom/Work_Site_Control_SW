"""Feetech STS3215 서보 버스(우리 구현, ADR 0019). pyserial만 쓴다. MIC 시스템 python3(3.8)로 돈다.

패킷: FF FF ID LEN INST PARAM... CHK,  CHK = ~(ID + LEN + INST + ΣPARAM) & 0xFF,  LEN = PARAM 수 + 2
응답: FF FF ID LEN ERR DATA... CHK.  여러 바이트 값은 리틀엔디언(STS 계열).

서보 보드(CH343, 1a86:55d3)는 USB를 다시 잡은 직후의 첫 연결만 확실하다(tools/arm-bridge/README.md).
그래서 연결은 한 번 열어 한 동작(둘러보기 한 번)을 끝까지 쓰고 닫는다. 열기 전에 arm_preview.reset_servo_board로 리셋한다.
"""
from __future__ import annotations

import glob
import os
import time

USB_VID, USB_PID = "1a86", "55d3"
BAUD = 1000000

TORQUE_ENABLE = 40
ACCELERATION = 41
GOAL_POSITION = 42
GOAL_SPEED = 46
PRESENT_POSITION = 56
PRESENT_LOAD = 60
MOVING = 66
PRESENT_CURRENT = 69  # STS3215: 2바이트, 15번 비트 = 부호, 한 칸 6.5mA

PING, READ, WRITE, SYNC_WRITE = 0x01, 0x02, 0x03, 0x83
BROADCAST = 0xFE


class ServoError(RuntimeError):
    pass


def find_port():
    """서보 보드의 tty(이름이 바뀔 수 있어 VID:PID로 찾는다). 없으면 None"""
    for link in sorted(glob.glob("/dev/serial/by-id/*1a86*")):
        return os.path.realpath(link)
    for dev in sorted(glob.glob("/dev/ttyACM*") + glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyCH343USB*")):
        path = os.path.realpath("/sys/class/tty/%s/device" % os.path.basename(dev))
        for _ in range(4):
            try:
                vid = open(os.path.join(path, "idVendor")).read().strip()
                pid = open(os.path.join(path, "idProduct")).read().strip()
                if (vid, pid) == (USB_VID, USB_PID):
                    return dev
                break
            except OSError:
                path = os.path.dirname(path)
    return None


def checksum(body):
    return (~sum(body)) & 0xFF


def packet(sid, inst, params=b""):
    body = bytes([sid, len(params) + 2, inst]) + bytes(params)
    return b"\xff\xff" + body + bytes([checksum(body)])


def reply_start(buf):
    """응답 머리(ff ff)의 자리, 없으면 -1. 앞에 잡음 ff가 붙어 ff ff ff …로 오면 마지막 ff ff를 머리로 본다(서보 id는 ff가 아니다)"""
    i = buf.find(b"\xff\xff")
    while i >= 0 and len(buf) > i + 2 and buf[i + 2] == 0xFF:
        i += 1
    return i


def parse_reply(buf, sid):
    """응답 바이트 → (err, data). 형식이 틀리면 ServoError"""
    i = reply_start(buf)
    if i < 0 or len(buf) < i + 6:
        raise ServoError("응답이 짧다(%d바이트)" % len(buf))
    rid, n, err = buf[i + 2], buf[i + 3], buf[i + 4]
    end = i + 4 + n
    if len(buf) < end:
        raise ServoError("응답이 덜 왔다")
    data, chk = buf[i + 5:end - 1], buf[end - 1]
    if rid != sid:
        raise ServoError("다른 서보(%d)의 응답" % rid)
    if checksum(buf[i + 2:end - 1]) != chk:
        raise ServoError("응답 검사합이 틀리다")
    return err, data


class Bus:
    def __init__(self, ids=(1, 2, 3, 4, 5), port=None, timeout=0.05):
        self.ids = tuple(ids)
        self.port = port
        self.timeout = timeout
        self.s = None

    def open(self, attempts=3):
        import serial  # noqa: PLC0415  MIC에만 있다

        self.port = self.port or find_port()
        if not self.port:
            raise ServoError("서보 보드(USB 1a86:55d3)가 안 보인다")
        self.s = serial.Serial(self.port, BAUD, timeout=self.timeout)
        time.sleep(0.1)
        missing = list(self.ids)
        for _ in range(attempts):
            missing = [i for i in missing if not self.ping(i)]
            if not missing:
                return self
            time.sleep(0.2)
        self.close()
        raise ServoError("서보 %s가 응답하지 않는다(보드를 리셋한 직후의 첫 연결만 확실하다)" % missing)

    def close(self):
        if self.s is not None:
            try:
                self.s.close()
            finally:
                self.s = None

    def _txrx(self, sid, inst, params=b"", reply=True, tries=3):
        last = None
        for _ in range(tries):
            self.s.reset_input_buffer()
            self.s.write(packet(sid, inst, params))
            if not reply:
                return b""
            # 응답은 6~8바이트다. 모자란 만큼만 읽는다: read(64)처럼 넉넉히 읽으면 pyserial이 매번 timeout(50ms)을 다 기다려
            # 서보 다섯의 자리 읽기가 0.25초, 부하까지 0.5초였다(실물 2026-12-10: 지나며 찍는 고리가 영상마다 0.53초에 한 번 돌았다)
            buf = b""
            t_end = time.time() + self.timeout * 2
            while time.time() < t_end:
                j = reply_start(buf)
                if j >= 0 and len(buf) >= j + 4:
                    need = j + 4 + buf[j + 3] - len(buf)  # 머리(ff ff id 길이) 뒤로 '길이'바이트
                    if need <= 0:
                        break
                else:
                    need = (6 if j < 0 else j + 4) - len(buf)  # 가장 짧은 응답은 6바이트
                buf += self.s.read(max(1, need))
            try:
                err, data = parse_reply(buf, sid)
                return data
            except ServoError as e:
                last = e
        raise ServoError("서보 %d: %s" % (sid, last))

    def ping(self, sid):
        try:
            self._txrx(sid, PING, tries=1)
            return True
        except ServoError:
            return False

    def read(self, sid, addr, n):
        return self._txrx(sid, READ, bytes([addr, n]))

    def write(self, sid, addr, data):
        self._txrx(sid, WRITE, bytes([addr]) + bytes(data))

    def sync_write(self, addr, values):
        """values: {id: [바이트...]} (길이가 같아야 한다). 응답 없음"""
        n = len(next(iter(values.values())))
        params = bytes([addr, n])
        for sid, data in values.items():
            params += bytes([sid]) + bytes(data)
        self._txrx(BROADCAST, SYNC_WRITE, params, reply=False)

    # ── 값 ──
    @staticmethod
    def u16(b):
        return b[0] | (b[1] << 8)

    def position(self, sid):
        return self.u16(self.read(sid, PRESENT_POSITION, 2))

    def positions(self):
        return [self.position(i) for i in self.ids]

    def load_pct(self, sid):
        v = self.u16(self.read(sid, PRESENT_LOAD, 2))
        return (v & 0x3FF) / 10.0 * (-1 if v & 0x400 else 1)

    def loads(self):
        return [self.load_pct(i) for i in self.ids]

    def current_ma(self, sid):
        v = self.u16(self.read(sid, PRESENT_CURRENT, 2))
        return (v & 0x7FFF) * 6.5 * (-1 if v & 0x8000 else 1)

    def moving(self):
        return any(self.read(i, MOVING, 1)[0] for i in self.ids)

    def torque_on(self):
        """지금 자리를 목표로 둔 뒤 토크를 켠다(켜는 순간 튀지 않는다)"""
        for i in self.ids:
            p = self.position(i)
            self.write(i, GOAL_POSITION, [p & 0xFF, p >> 8])
            self.write(i, TORQUE_ENABLE, [1])

    def torque_state(self):
        return [bool(self.read(i, TORQUE_ENABLE, 1)[0]) for i in self.ids]

    def torque_off(self, ids=None):
        for i in ids or self.ids:
            self.write(i, TORQUE_ENABLE, [0])

    def set_speed(self, speed=300, accel=20):
        for i in self.ids:
            self.write(i, ACCELERATION, [accel])
            self.write(i, GOAL_SPEED, [speed & 0xFF, (speed >> 8) & 0xFF])

    def set_speeds(self, speeds):
        """관절마다 다른 빠르기(ids 순서, 눈금/초). 한꺼번에(동기 쓰기): 모든 관절이 같이 닿게 할 때"""
        self.sync_write(GOAL_SPEED, {i: [int(s) & 0xFF, (int(s) >> 8) & 0xFF] for i, s in zip(self.ids, speeds)})

    def goal(self, ticks):
        """ticks: ids 순서 목표 눈금. 한꺼번에(동기 쓰기)"""
        self.sync_write(GOAL_POSITION, {i: [int(t) & 0xFF, (int(t) >> 8) & 0xFF] for i, t in zip(self.ids, ticks)})

    def hold(self):
        """그 자리에 세운다(목표 = 지금 자리)"""
        self.goal(self.positions())
