"""서보 드라이버(tools/arm-bridge/sts.py)의 응답 읽기. 실물 포트 없이 pyserial과 같은 규칙의 가짜 직렬 포트로 본다:
read(n)은 n바이트가 찰 때까지 또는 timeout까지 기다린다. 넉넉히 읽으면(read(64)) 읽을 때마다 timeout을 다 기다린다"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "arm-bridge"))
import sts  # noqa: E402


class _Serial:
    """가짜 직렬 포트. 쓰면 서보의 응답이 들어오고, 읽기는 pyserial처럼 모자라면 timeout만큼 기다린다(가짜 시계로 센다)"""

    def __init__(self, reply, timeout=0.05, junk=b"", chunks=None):
        self.reply, self.timeout, self.junk, self.chunks = reply, timeout, junk, chunks
        self.buf, self.waited, self.reads = b"", 0.0, 0

    def reset_input_buffer(self):
        self.buf = b""

    def write(self, pkt):
        sid, inst = pkt[2], pkt[4]
        r = self.reply(sid, inst, pkt[5:-1])
        self.buf = b"" if r is None else self.junk + r

    def read(self, n):
        self.reads += 1
        if self.chunks:  # 응답이 조각나 온다
            n = min(n, self.chunks)
        out, self.buf = self.buf[:n], self.buf[n:]
        if len(out) < n:
            self.waited += self.timeout  # 모자라면 timeout을 다 기다린 것
        return out


def _reply(sid, data, err=0):
    body = bytes([sid, len(data) + 2, err]) + bytes(data)
    return b"\xff\xff" + body + bytes([sts.checksum(body)])


def _bus(serial):
    b = sts.Bus(ids=(1, 2, 3, 4, 5), port="fake", timeout=serial.timeout)
    b.s = serial
    return b


def test_reads_do_not_wait_for_the_timeout():
    """자리 다섯 + 부하 다섯을 읽는 데 timeout을 한 번도 기다리지 않는다(전에는 읽기마다 50ms = 0.5초)"""
    s = _Serial(lambda sid, inst, p: _reply(sid, [0x34, 0x08] if p[1] == 2 else [1]))
    b = _bus(s)
    assert b.positions() == [0x0834] * 5 and len(b.loads()) == 5 and b.moving() is True
    assert s.waited == 0.0 and s.reads <= 2 * 11


def test_reply_in_pieces_or_after_junk_is_still_read():
    for kw in ({"chunks": 1}, {"chunks": 3}, {"junk": b"\x00"}, {"junk": b"\x7f\xff"}):
        s = _Serial(lambda sid, inst, p: _reply(sid, [0x10, 0x02]), **kw)
        assert _bus(s).position(3) == 0x0210, kw
        assert s.waited == 0.0, kw


def test_write_reply_and_silence():
    s = _Serial(lambda sid, inst, p: _reply(sid, []))  # 쓰기의 응답은 6바이트
    _bus(s).write(2, sts.GOAL_SPEED, [1, 0])
    assert s.waited == 0.0
    quiet = _Serial(lambda sid, inst, p: None)
    with pytest.raises(sts.ServoError):
        _bus(quiet).position(1)
    assert not _bus(_Serial(lambda sid, inst, p: None)).ping(1)
    wrong = _Serial(lambda sid, inst, p: _reply(sid + 1, [0, 0]))
    with pytest.raises(sts.ServoError):
        _bus(wrong).position(1)
