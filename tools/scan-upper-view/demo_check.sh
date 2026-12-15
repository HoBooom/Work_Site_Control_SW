#!/usr/bin/env bash
# 시연 준비 확인(MIC에서): 누르면 바로 움직일 수 있나. 모두 OK면 준비 완료.
#   bash ~/scan-upper-view/demo_check.sh
set -u
B=innoworks/ship-block/spider-up
SPARK=${SPARK:?SPARK=<Spark 주소> 를 준다(기계 주소는 저장소에 적지 않는다. 예: SPARK=… bash demo_check.sh)}
ok=0; ng=0
say() { if [ "$1" = OK ]; then ok=$((ok+1)); printf "  [OK] %s\n" "$2"; else ng=$((ng+1)); printf "  [NG] %s\n" "$2"; fi; }
echo "시연 준비 확인 $(date +%T)"
pgrep -f "arm_bridge.py --site ship-block --cell spider-up" >/dev/null && say OK "브리지(spider-up) 돈다" || say NG "브리지가 없다: bash ~/scan-upper-view/bridge.sh start"
ST=$(timeout 4 mosquitto_sub -h localhost -t "$B/arm/status" -C 1 2>/dev/null)
SV=$(echo "$ST" | python3 -c "import sys,json;d=json.load(sys.stdin);print(d.get('servo','?'),d.get('phase','?'))" 2>/dev/null)
case "$SV" in
  "ready searching"|"ready waiting") say OK "서보 연결 잡힘, 팔 쉼($SV)" ;;
  connecting*) say NG "서보 보드 리셋 중(1~2분 기다린다): $SV" ;;
  *) say NG "서보·단계 확인 필요: ${SV:-상태 없음}" ;;
esac
N=$(timeout 3 mosquitto_sub -h localhost -t "$B/arm/frame" -C 5 2>/dev/null | wc -c)
[ "${N:-0}" -gt 10000 ] && say OK "카메라 영상 온다(3초에 ${N}B)" || say NG "카메라 영상이 안 온다(${N:-0}B)"
J=$(timeout 3 mosquitto_sub -h localhost -t "$B/world/joints/ready" -C 1 2>/dev/null)
[ -n "$J" ] && say OK "Spark 이음부 찾기 서비스 떠 있음" || say NG "Spark 이음부 찾기 서비스 신호 없음(joints.sh start)"
RTT=$(tailscale ping -c 1 "$SPARK" 2>/dev/null | grep -o "in [0-9]*ms" | grep -o "[0-9]*")
[ -n "$RTT" ] && [ "$RTT" -lt 150 ] && say OK "MIC↔Spark ${RTT}ms" || say NG "MIC↔Spark 느리거나 끊김(${RTT:-응답 없음}ms)"
echo "결과: OK $ok · NG $ng"
[ "$ng" -eq 0 ] && echo "준비 완료" || echo "준비 안 됨"
