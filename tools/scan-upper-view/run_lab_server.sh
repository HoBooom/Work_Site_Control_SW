#!/usr/bin/env bash
# MIC에서 연구실 서버(lab/, ADR 0014)를 코너 서버의 작업 기록 폴더 위에 띄운다(ADR 0046 뒤 2026-12-15).
# 현장 대시보드에서 결과를 확인(합격·불합격)하면 코너 서버가 ~/corner-hitl/data/episodes에 쓰고,
# 이 서버가 그 폴더를 바로 읽어 연구자 대시보드(/admin)가 몇 초 안에(5초 자동 새로 고침) 보인다. 가져오기(rsync)가 필요 없다.
#   run_lab_server.sh start|stop|status|logs
# 팀원 서비스와 따로: ~/corner-hitl에서 팀원 가상환경의 python으로. 포트 8091(0.0.0.0), 관리자 확인은 코너 서버(8090)로 보낸다.
set -u
D="$HOME/corner-hitl"; PIDF="$D/lab.pid"; LOG="$D/lab.log"
PY="$HOME/welding-hitl/server/.venv/bin/python"
# 연구실 네트워크(192.168.*) 주소가 먼저: 브라우저가 관리자 확인을 보낼 곳이다(Tailscale 100.* 은 그다음)
HOST_IP="$(hostname -I | tr ' ' '\n' | grep -m1 '^192\.168\.' || hostname -I | awk '{print $1}')"
running() { [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF")" 2>/dev/null; }
case "${1:-status}" in
  start)
    if running; then echo "연구실 서버 이미 돈다 pid $(cat "$PIDF")"; exit 0; fi
    cd "$D/lab"
    setsid nohup "$PY" -u -m app --episodes "$D/data/episodes" --http 8091 --host 0.0.0.0 \
      --site-api "ship-block=http://$HOST_IP:8090" >>"$LOG" 2>&1 </dev/null &
    echo $! >"$PIDF"; echo "연구실 서버 pid $(cat "$PIDF") · http://$HOST_IP:8091" ;;
  stop)
    if running; then kill "$(cat "$PIDF")"; echo "연구실 서버 내림"; else echo "연구실 서버 안 돈다"; fi
    rm -f "$PIDF" ;;
  status) if running; then echo "연구실 서버 돈다 pid $(cat "$PIDF")"; else echo "연구실 서버 안 돈다"; fi ;;
  logs) tail -n 40 "$LOG" ;;
  *) echo "run_lab_server.sh start|stop|status|logs"; exit 2 ;;
esac
