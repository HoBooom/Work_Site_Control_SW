#!/usr/bin/env bash
# 내 둘러보기 지도(kim 계정, spider-up 토픽). 팀원 world.py(hobong, spider-1)와 따로 돈다.
#   bash ~/scan-upper-view/world.sh start | stop | status | logs
set -u
cd "$HOME/scan-upper-view"; mkdir -p data/reality
ENV=/home/hobong/env_depth; PIDF=data/reality/world.pid; LOG=data/reality/world.log
running() { [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF")" 2>/dev/null; }
case "${1:-status}" in
  start)
    running && { echo "이미 돈다 pid $(cat "$PIDF")"; exit 0; }
    PATH="$ENV/bin:/usr/local/cuda/bin:$PATH" nohup "$ENV/bin/python" -u reality/world.py --broker "${BROKER:?BROKER=<MIC 주소>:1883 을 준다(기계 주소는 저장소에 적지 않는다. 예: BROKER=… bash world.sh start)}" --depth recon \
      --site ship-block --cell spider-1 --topic-cell spider-up --save-dir data/scans --looks "${LOOKS-photo,splat}" >>"$LOG" 2>&1 &
    echo $! >"$PIDF"; echo "내 지도 pid $(cat "$PIDF")" ;;
  stop) running && kill "$(cat "$PIDF")" && echo "내 지도 내림"; rm -f "$PIDF" ;;
  status) running && echo "내 지도 돈다 pid $(cat "$PIDF")" || echo "내 지도 안 돈다"; tail -n 2 "$LOG" 2>/dev/null ;;
  logs) tail -n "${N:-40}" "$LOG" ;;
esac
