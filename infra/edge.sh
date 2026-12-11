#!/usr/bin/env bash
# 엣지(MIC-711D, Jetson) 실행: MQTT 브로커 + 관제 서버 + 웹(frontend/dist를 서버가 8090에서 준다).
# 맥에서는 보통 직접 부르지 않는다: ./init.sh edge <사용자@엣지주소> 가 코드를 보내고 이것을 ssh로 띄운다.
#
# 팔은 이 스크립트가 돌리지 않는다(ADR 0011). 팔은 이 장비의 상주 서비스(weld-arm-bridge)가 돌리고,
# 서버는 MQTT arm/*로 경로 승인·거부·정지 신호만 보낸다. 맥의 창을 꺼도 그 서비스는 계속 돈다.
# 서비스 등록(이 장비에서 한 번): bash tools/arm-bridge/install-service.sh
#
#   infra/edge.sh [사이트]            기본 ship-block. 팔 = 사이트의 첫 로봇(arm/*), 비전·카메라는 Mock
#   MOCK=vision,camera,robot …       Mock으로 쓸 것(robot을 넣으면 팔 없이 전부 Mock)
#   WELD_ROBOT_CELL=spider-1         팔이 맡는 로봇 id
#   WELD_SCAN_PRESET=chase           둘러보기에 높은 줄 10곳을 더한다(ADR 0024. 기본 around)
#   WELD_SCAN_OUTER_PAN=-90,30       바깥·높은 줄은 이 밑동 범위만 돈다(한쪽에 의자 등이 가까울 때)
#   WELD_SCAN_LOOK=0                 둘러보기 뒤 대상 바라보기 자세로 보내지 않는다(ADR 0029. 기본 보낸다)
#   WELD_MAP_SEAM=0                  지도로 낸 이음선 경로(world/weld)를 제안으로 들지 않는다(ADR 0030. 기본 든다)
#   WELD_AUTO_RESCAN=0               대상이 사라져도(world/target lost) 스스로 다시 둘러보지 않는다(ADR 0031. 기본 둘러본다)
#   WELD_RESCAN_PRESET=around        스스로 다시 둘러볼 때의 줄(기본 refind: 가까운·가운데 줄 20곳. around면 59곳)
#   WELD_RESCAN_MAX=2                사람 없이 연달아 다시 둘러보는 횟수(넘으면 알람으로 사람을 부른다)
#   WELD_SCAN_MOTION=sweep           둘러보기를 서지 않고 지나며 찍는다(ADR 0032. 기본 stop: 시점마다 선다). 실물 검증 전이라 기본은 stop
#   WELD_RESCAN_MOTION=sweep         스스로 다시 둘러볼 때만 지나며 찍는다(기본: WELD_SCAN_MOTION과 같다)
#   WELD_SCAN_SWEEP_DEG_S=15         지나며 찍을 때 밑동 빠르기(deg/s. 없으면 팔이 정한 15)
# 끝낼 때는 Ctrl+C(ssh가 끊겨도 같이 내려간다. 팔 서비스는 그대로 돈다).
set -eu
cd "$(dirname "$0")/.."
site="${1:-ship-block}"
export MOCK="${MOCK:-vision,camera}"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"   # systemctl --user(팔 서비스 상태를 본다)

say()  { echo "[edge] $*"; }
die()  { echo "[edge] ✗ $*" >&2; exit 1; }
busy() { (ss -ltn 2>/dev/null || netstat -ltn 2>/dev/null) | awk '{print $4}' | grep -qE "[:.]$1\$"; }

# ── 점검 ──
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"   # uv 기본 설치 위치
command -v uv >/dev/null 2>&1 || die "uv가 없다. 엣지에서 한 번: curl -LsSf https://astral.sh/uv/install.sh | sh"
# 다른 ./init.sh edge가 이미 돌고 있으면 새 서버는 8090을 못 잡고 죽는데, 맥의 확인은 옛 서버가 대답해 통과해 버린다
busy 8090 && die "8090에 이미 서버가 돈다(다른 ./init.sh edge 창?). 그 창을 Ctrl+C로 끄고 다시. 지금 도는 것: $(pgrep -af 'python -m app' | head -1)"
case ",$MOCK," in
  *,robot,*) say "로봇: Mock" ;;
  *)
    say "로봇: 젯슨 팔(${WELD_ROBOT_CELL:-첫 로봇}) ← MQTT innoworks/$site/<로봇>/arm/*"
    # 팔 브리지는 이 장비의 서비스다. 여기서는 띄우지 않고 상태만 본다
    if systemctl --user is-active -q weld-arm-bridge 2>/dev/null; then
      if pgrep -f "[f]ollow5" >/dev/null; then
        say "팔 서비스(weld-arm-bridge): 도는 중, 팔이 실행 중이라 그대로 둔다"
      else
        systemctl --user restart weld-arm-bridge && say "팔 서비스(weld-arm-bridge): 새 코드로 다시 시작했다"
      fi
    elif pgrep -f "[a]rm_bridge\.py" >/dev/null; then
      say "팔 브리지: 손으로 띄운 것이 돌고 있다($(pgrep -af '[a]rm_bridge\.py' | head -1 | cut -c1-80))"
    else
      say "! 팔 서비스가 안 돈다. 이 장비에서 한 번: bash ~/welding-hitl/tools/arm-bridge/install-service.sh (안 돌면 팔 로봇은 제안 없이 기다린다)"
    fi
    ;;
esac
say "서버 환경 준비(uv sync, 처음에는 Python 내려받기로 몇 분)…"
uv sync --project server --locked -q

pids=()
cleanup() { for p in ${pids[@]+"${pids[@]}"}; do kill "$p" 2>/dev/null || true; done; wait 2>/dev/null || true; }
trap cleanup EXIT INT TERM HUP

# ── 브로커 ──
if busy 1883; then
  # 시스템 mosquitto가 이미 돌면 그대로 쓴다. 웹 화면은 웹소켓 9001로 붙으므로 그것도 열려 있어야 한다
  busy 9001 || die "1883에 브로커가 있는데 웹소켓 9001이 없다. 엣지에서 한 번:
  sudo tee /etc/mosquitto/conf.d/lan.conf <<'EOF'
listener 1883 0.0.0.0
listener 9001 0.0.0.0
protocol websockets
allow_anonymous true
EOF
  sudo systemctl restart mosquitto"
  say "브로커: 이미 도는 것(1883 / ws 9001)을 그대로 쓴다"
elif command -v mosquitto >/dev/null 2>&1; then
  conf="$(mktemp)"
  mkdir -p data/mosquitto
  # 저장소 설정 그대로, 영속 위치만 쓸 수 있는 곳으로(/var/lib/mosquitto는 root 전용)
  sed "s#^persistence_location .*#persistence_location $PWD/data/mosquitto/#" infra/mosquitto.conf > "$conf"
  mosquitto -c "$conf" & pids+=($!)
  say "브로커: mosquitto (1883 / ws 9001)"
elif command -v node >/dev/null 2>&1 && [ -d node_modules/aedes ]; then
  node infra/broker.mjs & pids+=($!)
  say "브로커: aedes (Node)"
else
  die "브로커가 없다. 엣지에서 한 번: sudo apt install -y mosquitto && sudo systemctl disable --now mosquitto"
fi
sleep 1

# ── 서버(웹도 함께) ──
[ -f frontend/dist/index.html ] || say "! frontend/dist가 없다. 8090에서 화면은 안 나온다(맥 ./init.sh edge가 빌드해서 보낸다)"
(cd server && exec .venv/bin/python -m app --site "$site" --mock "$MOCK") & pids+=($!)
# 공유기 주소(사설망)를 먼저, Tailscale(100.x)·도커(172.17)는 뒤로
ip="$(hostname -I 2>/dev/null | tr ' ' '\n' | grep -E '^(192\.168|10)\.' | head -1)"
[ -n "$ip" ] || ip="$(hostname -I 2>/dev/null | awk '{print $1}')"
say "관제 화면 http://${ip:-<엣지 IP>}:8090/?site=$site  (태블릿은 이 주소를 바로 열어도 된다)"
wait
