#!/usr/bin/env bash
# MIC-711D(젯슨)에서 한 번 실행: 팔 브리지를 이 장비의 상주 서비스로 등록한다(ADR 0011).
#
# 팔은 MIC가 돌린다. 맥(관제 화면)은 승인·거부·정지 신호만 MQTT로 보내고, 이 서비스가 그 신호를 받아
# 이 장비에서 follow5.py를 실행한다. 맥의 ./init.sh edge 창을 꺼도 이 서비스는 계속 돈다.
#
#   bash tools/arm-bridge/install-service.sh                       # 등록 + 시작(ship-block, spider-1, 승인 연동)
#   bash tools/arm-bridge/install-service.sh --camera-only         # 영상만(팔은 건드리지 않는다)
#   bash tools/arm-bridge/install-service.sh --site S --cell C …   # 브리지 인자를 그대로 준다(arm_bridge.py --help)
#   bash tools/arm-bridge/install-service.sh --remove              # 끄고 지운다
#
#   systemctl --user status weld-arm-bridge        상태
#   systemctl --user restart weld-arm-bridge       다시 시작(코드를 바꾼 뒤)
#   tail -f ~/welding-hitl/data/robot/arm-bridge.log   로그(follow5.py 출력은 같은 폴더 follow5-*.log)
#
# sudo가 필요 없다(사용자 서비스). 로그인해 있는 동안 돈다. 부팅 때부터 돌리려면: sudo loginctl enable-linger $USER
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
unit=weld-arm-bridge.service
dir="$HOME/.config/systemd/user"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"

if [ "${1:-}" = --remove ]; then
  systemctl --user disable --now "$unit" 2>/dev/null || true
  rm -f "$dir/$unit"
  systemctl --user daemon-reload
  echo "지웠다: $unit"
  exit 0
fi

python3 -c 'import cv2, numpy, paho.mqtt' 2>/dev/null || { echo "✗ python3에 opencv·numpy·paho-mqtt가 없다: sudo apt install python3-paho-mqtt" >&2; exit 1; }
# 손으로 띄워 둔 브리지가 있으면 끈다(카메라는 하나만 잡을 수 있다)
pkill -TERM -f '[a]rm_bridge\.py' 2>/dev/null && sleep 2 || true

args="$*"
case " $args " in *" --site "*) ;; *) args="--site ship-block $args" ;; esac
case " $args " in *" --cell "*) ;; *) args="--cell spider-1 $args" ;; esac

mkdir -p "$dir" "$root/data/robot"
logfile="$root/data/robot/arm-bridge.log"
cat > "$dir/$unit" <<EOF
[Unit]
Description=welding-hitl arm bridge: MQTT arm/* <-> follow5.py (runs the arm on this machine)
After=network.target

[Service]
WorkingDirectory=$root
ExecStart=/usr/bin/python3 -u $here/arm_bridge.py $args
StandardOutput=append:$logfile
StandardError=append:$logfile
Restart=on-failure
RestartSec=3
KillSignal=SIGTERM
TimeoutStopSec=40

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable "$unit" >/dev/null 2>&1 || true
systemctl --user restart "$unit"
sleep 3
systemctl --user --no-pager status "$unit" 2>&1 | head -6
echo
echo "등록했다. 이 장비가 팔 브리지를 돌린다: arm_bridge.py $args"
echo "로그: tail -f $logfile"
