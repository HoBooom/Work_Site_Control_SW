#!/usr/bin/env bash
# 위를 보는 둘러보기용 내 브리지(spider-up 토픽). 팀원 서비스 weld-arm-bridge는 파일을 건드리지 않고 잠깐 멈췄다가 되살린다.
# 브리지는 카메라가 멈추면 스스로 끝난다(서비스가 다시 띄우는 설계): 여기서는 감싼 고리가 2초 뒤 다시 띄운다.
#   bash ~/scan-upper-view/bridge.sh start | stop | status | logs
set -u
D="$HOME/scan-upper-view"; PIDF="$D/bridge.pid"; LOG="$D/bridge.log"
running() { [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF")" 2>/dev/null; }
case "${1:-status}" in
  start)
    running && { echo "이미 돈다 pid $(cat "$PIDF")"; exit 0; }
    systemctl --user stop weld-arm-bridge && echo "팀원 브리지 멈춤"
    sleep 2
    cd "$D"
    setsid nohup bash -c 'while true; do /usr/bin/python3 -u tools/arm-bridge/arm_bridge.py --site ship-block --cell ${CELL:-spider-up} --warm-servo; echo "$(date +%T) 브리지 끝남, 2초 뒤 다시"; sleep 2; done' >>"$LOG" 2>&1 </dev/null &
    echo $! >"$PIDF"; echo "내 브리지(다시 띄우는 고리) pid $(cat "$PIDF"), 토픽 innoworks/ship-block/spider-up/arm/*" ;;
  stop)
    if running; then kill -- -"$(cat "$PIDF")" 2>/dev/null || kill "$(cat "$PIDF")"; sleep 3; pkill -u "$USER" -f "arm-bridge/arm_bridge.py --site ship-block --cell ${CELL:-spider-up}"; echo "내 브리지 내림"; fi
    rm -f "$PIDF"
    systemctl --user start weld-arm-bridge && echo "팀원 브리지 되살림: $(systemctl --user is-active weld-arm-bridge)" ;;
  status) running && echo "내 브리지 돈다 pid $(cat "$PIDF")" || echo "내 브리지 안 돈다"; echo "팀원 서비스: $(systemctl --user is-active weld-arm-bridge)" ;;
  logs) tail -n "${N:-30}" "$LOG" ;;
esac
