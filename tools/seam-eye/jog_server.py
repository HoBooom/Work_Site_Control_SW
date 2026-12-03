"""MIC: 서보 보드에 한 번만 연결해 두고 명령을 받아 팔을 천천히 조금씩 움직인다(관절 0점 맞추기·자동 보정용).

서보 보드(CH343)는 USB를 다시 꽂은 뒤 첫 연결만 확실해서, 연결을 열어 둔 채 명령 파일(FIFO)로 받는다.
    nohup python3 -u ~/seam-eye/jog_server.py > ~/seam-eye/jog.log 2>&1 &
    echo "read" > ~/seam-eye/jog.fifo            # 결과는 jog.log
명령:
    read                     지금 틱·부하·토크
    hold                     지금 자리를 목표로 두고 토크 켬(튀지 않는다)
    jog <id> <틱>            한 관절을 틱만큼(한 번에 |틱| ≤ 150 ≈ 13°). 느린 속도
    goto <id>:<틱>,...       절대 자리로(지금에서 관절마다 ≤ 300틱일 때만)
    release                  토크 끔(팔이 중력으로 내려간다: 받치고 나서)
    quit                     연결을 닫고 끝(토크는 그대로 둔다)
안전: 속도 150틱/s, 가속 10. 움직인 뒤 부하가 LOAD_STOP %를 넘으면 그 자리에 세운다.
"""
import os
import sys
import time

sys.path.insert(0, os.path.expanduser("~/so101_arm"))
from servo_bus import ServoBus  # noqa: E402

IDS = (1, 2, 3, 4, 5)
FIFO = os.path.expanduser("~/seam-eye/jog.fifo")
MAX_JOG, MAX_GOTO, LOAD_STOP = 150, 300, 70.0


def say(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def state(bus):
    st = bus.status()
    return {i: (s["position"], s["load_pct"], int(s["torque"])) for i, s in st.items()}


def guarded_move(bus, targets):
    bus.move(targets, wait=True, timeout=6.0)
    st = state(bus)
    worst = max(abs(v[1]) for v in st.values())
    if worst > LOAD_STOP:
        bus.move({i: st[i][0] for i in targets}, wait=False)
        say("부하가 커서 멈춤", st)
    return st


def main():
    if not os.path.exists(FIFO):
        os.mkfifo(FIFO)
    bus = ServoBus(ids=IDS).connect()
    bus.set_speed(speed=150, accel=10)
    say("연결됨", bus.port, state(bus))
    while True:
        with open(FIFO) as f:
            lines = [ln.strip() for ln in f if ln.strip()]
        for ln in lines:
            say(">", ln)
            p = ln.split()
            try:
                if p[0] == "read":
                    say(state(bus))
                elif p[0] == "hold":
                    bus.torque(True)
                    say("토크 켬(지금 자리 유지)", state(bus))
                elif p[0] == "jog":
                    i, dt = int(p[1]), int(p[2])
                    if i not in IDS or abs(dt) > MAX_JOG:
                        say("거절: id 1~5, |틱| ≤", MAX_JOG)
                        continue
                    cur = bus.position(i)
                    say("움직임", i, cur, "→", cur + dt, guarded_move(bus, {i: cur + dt}))
                elif p[0] == "goto":
                    tg = {int(k): int(v) for k, v in (kv.split(":") for kv in p[1].split(","))}
                    cur = bus.positions()
                    bad = {i: t for i, t in tg.items() if i not in IDS or abs(t - cur[i]) > MAX_GOTO}
                    if bad:
                        say("거절(너무 멀다):", bad, "지금", cur)
                        continue
                    say("이동", tg, guarded_move(bus, tg))
                elif p[0] == "release":
                    bus.torque(False)
                    say("토크 끔", state(bus))
                elif p[0] == "quit":
                    bus.close()
                    say("끝")
                    return
                else:
                    say("모르는 명령")
            except Exception as e:  # noqa: BLE001
                say("오류:", repr(e))


if __name__ == "__main__":
    main()
