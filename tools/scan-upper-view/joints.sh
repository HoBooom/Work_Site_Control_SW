#!/usr/bin/env bash
# 프레임 이음부 찾기 상주 서비스(kim 계정, spider-up 토픽). 모델을 한 번 올려 두고 시점마다 바로 처리한다.
#   bash ~/scan-upper-view/joints.sh start | stop | status | logs
set -u
cd "$HOME/scan-upper-view"; mkdir -p data/reality
ENV=/home/hobong/env_depth; PIDF=data/reality/joints.pid; LOG=data/reality/joints.log
running() { [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF")" 2>/dev/null; }
case "${1:-status}" in
  start)
    running && { echo "이미 돈다 pid $(cat "$PIDF")"; exit 0; }
    PATH="$ENV/bin:$PATH" nohup "$ENV/bin/python" -u reality/frame_joints_live.py --broker "${BROKER:?BROKER=<MIC 주소>:1883 을 준다(기계 주소는 저장소에 적지 않는다. 예: BROKER=… bash joints.sh start)}" \
      --site ship-block --cell spider-up --save-dir data/scans >>"$LOG" 2>&1 </dev/null &
    echo $! >"$PIDF"; echo "이음부 찾기 pid $(cat "$PIDF")" ;;
  stop) running && kill "$(cat "$PIDF")" && echo "이음부 찾기 내림"; rm -f "$PIDF" ;;
  status) running && echo "이음부 찾기 돈다 pid $(cat "$PIDF")" || echo "이음부 찾기 안 돈다"; tail -n 2 "$LOG" 2>/dev/null ;;
  logs) tail -n "${N:-40}" "$LOG" ;;
esac
