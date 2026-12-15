#!/usr/bin/env bash
# 코너 찾기 서비스(ADR 0044, kim 계정, Spark). 팀원 world.py(hobong, spider-1)가 남긴 둘러보기 폴더를 읽어 world/corners를 낸다.
#   bash ~/scan-upper-view/tools/scan-upper-view/corner.sh start | stop | status | logs
set -u
cd "$HOME/scan-upper-view"; mkdir -p data/reality
ENV=/home/hobong/env_depth; PIDF=data/reality/corner.pid; LOG=data/reality/corner.log
running() { [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF")" 2>/dev/null; }
case "${1:-status}" in
  start)
    running && { echo "이미 돈다 pid $(cat "$PIDF")"; exit 0; }
    PATH="$ENV/bin:/usr/local/cuda/bin:$PATH" nohup "$ENV/bin/python" -u reality/corner_service.py --broker "${BROKER:?BROKER=<MIC 주소>:1883 을 준다(기계 주소는 저장소에 적지 않는다. 예: BROKER=… bash corner.sh start)}" \
      --site ship-block --cell "${CELL:-spider-1}" --scans "${SCANS:-/home/hobong/welding-hitl/data/scans}" \
      --weights data/seam-dataset/merged-1213/model/real_seam_unet.pt --out-dir data/corner-fits >>"$LOG" 2>&1 &
    echo $! >"$PIDF"; echo "코너 찾기 pid $(cat "$PIDF")" ;;
  stop) running && kill "$(cat "$PIDF")" && echo "코너 찾기 내림"; rm -f "$PIDF" ;;
  status) running && echo "코너 찾기 돈다 pid $(cat "$PIDF")" || echo "코너 찾기 안 돈다"; tail -n 2 "$LOG" 2>/dev/null ;;
  logs) tail -n "${N:-40}" "$LOG" ;;
esac
