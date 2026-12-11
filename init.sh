#!/usr/bin/env bash
# welding-hitl 한 번에 실행: 준비(필요한 것만 설치) → 브로커 + 관제 서버 + 프론트.
#
#   ./init.sh                      준비하고 실행(사이트 ship-block, 서버는 Mock 어댑터)
#   ./init.sh server factory       다른 사이트로 실행
#   ./init.sh mock                 파이썬 서버 대신 Node Mock 서버(파이썬 환경이 없어도 된다)
#   ./init.sh play ship-block-weld 서버 대신 픽스처를 반복 재생(명령에는 답하지 않는다)
#   ./init.sh sim                  시연: 가상 팔(MuJoCo)이 훑기 → 실시간 3D 지도 → 이음선 인식 → 승인 → 레이저 추종(사이트 weld-lab, ADR 0015)
#   LAN=1 ./init.sh                같은 네트워크의 태블릿에서 http://<맥 IP>:5173/ 로 연다
#   MOCK=robot,camera ./init.sh    Mock으로 쓸 장비를 고른다(빠진 것은 실제 어댑터)
#   ./init.sh edge 사용자@엣지주소   실제 로봇: 코드를 MIC-711D로 보내 브로커·서버(팔)를 띄우고, 이 맥의 프론트를 거기에 붙인다
#   DEPLOY=0 ./init.sh edge …      보내기·띄우기 없이 이미 돌고 있는 엣지에 프론트만 붙인다
#   ./init.sh --setup              설치만 하고 실행하지 않는다
#   ./init.sh --check              무엇이 준비됐는지만 본다(설치·실행 없음)
#   ./init.sh --help
#
# 실행 부분은 infra/dev.sh(맥), infra/edge.sh(엣지)가 맡는다. 이 스크립트는 그 앞의 준비와 점검을 더한다.
# 끝낼 때는 Ctrl+C. 브로커·서버·프론트가 함께 내려간다(edge 모드는 엣지 쪽도).
set -euo pipefail
cd "$(dirname "$0")"

bold=$'\033[1m'; red=$'\033[31m'; yellow=$'\033[33m'; green=$'\033[32m'; dim=$'\033[2m'; reset=$'\033[0m'
[ -t 1 ] || { bold=; red=; yellow=; green=; dim=; reset=; }
ok()   { echo "  ${green}✓${reset} $*"; }
warn() { echo "  ${yellow}!${reset} $*"; }
fail() { echo "  ${red}✗${reset} $*"; }
step() { echo; echo "${bold}$*${reset}"; }

action=run
case "${1:-}" in
  -h|--help) sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
  --setup) action=setup; shift ;;
  --check) action=check; shift ;;
esac
mode="${1:-server}"
site="${2:-$([ "$mode" = sim ] && echo weld-lab || echo ship-block)}"
case "$mode" in
  server|mock|play|sim) ;;
  edge)
    edge="${2:-${EDGE:-}}"; site="${3:-ship-block}"
    [ -n "$edge" ] || { echo "엣지 주소가 없다: ./init.sh edge 사용자@엣지주소 [사이트]  (예: ./init.sh edge nvidia@192.168.0.50)" >&2; exit 2; }
    ;;
  *) echo "모르는 모드: $mode (server, sim, mock, play, edge). ./init.sh --help" >&2; exit 2 ;;
esac
need_python=0; { [ "$mode" = server ] || [ "$mode" = sim ]; } && need_python=1

lan_host() { ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || hostname -I 2>/dev/null | awk '{print $1}' || true; }

# ── edge 모드: 실제 로봇은 MIC-711D에서, 이 맥은 프론트만 ─────────────────
if [ "$mode" = edge ]; then
  problems=0
  edge_dir="${EDGE_DIR:-welding-hitl}"   # 엣지 홈 아래
  ssh_opts=(-o BatchMode=yes -o ConnectTimeout=5)
  # ssh 별칭(~/.ssh/config)도 받는다: 실제 주소는 ssh -G로 푼다
  edge_ip="$(ssh -G "$edge" 2>/dev/null | awk '/^hostname /{print $2; exit}')"; edge_ip="${edge_ip:-${edge#*@}}"

  step "1. 필요한 도구"
  for t in node ssh rsync curl; do
    if command -v "$t" >/dev/null 2>&1; then ok "$t"; else fail "$t가 없다"; problems=$((problems + 1)); fi
  done
  if [ "$problems" -gt 0 ]; then echo; echo "${red}도구가 모자라 멈춘다.${reset}"; exit 1; fi

  step "2. 의존성"
  if [ -d node_modules ] && [ -f node_modules/.package-lock.json ] && [ ! package-lock.json -nt node_modules/.package-lock.json ]; then ok "node_modules 최신"
  elif [ "$action" = check ]; then warn "node_modules 설치·갱신 필요(npm install)"; problems=$((problems + 1))
  else echo "  npm install …"; npm install --no-audit --no-fund; ok "node_modules 설치"; fi

  step "3. 엣지 연결 ($edge → $edge_ip)"
  if ssh "${ssh_opts[@]}" "$edge" true 2>/dev/null; then ok "ssh 접속"
  else
    fail "ssh $edge 에 비밀번호 없이 접속하지 못했다"
    echo "     ${dim}같은 네트워크인지 확인하고, 키를 한 번 등록한다: ssh-copy-id $edge${reset}"
    problems=$((problems + 1))
  fi
  if lsof -nP -iTCP:5173 -sTCP:LISTEN -t >/dev/null 2>&1; then warn "5173 사용 중. 프론트는 다음 빈 포트(5174…)로 뜬다"; else ok "5173 비어 있음"; fi
  if [ "$action" != run ]; then
    echo; if [ "$problems" = 0 ]; then echo "${green}준비됐다.${reset} ./init.sh edge $edge"; else echo "${yellow}위의 ${problems}가지를 먼저 해결한다.${reset}"; fi
    exit 0
  fi
  if [ "$problems" -gt 0 ]; then echo; echo "${red}엣지에 붙지 못해 멈춘다.${reset}"; exit 1; fi

  pids=()
  cleanup() { for p in ${pids[@]+"${pids[@]}"}; do kill "$p" 2>/dev/null || true; done; }
  trap cleanup EXIT INT TERM

  if [ "${DEPLOY:-1}" != 0 ]; then
    step "4. 엣지로 보내기"
    echo "  웹 빌드(엣지 8090에서 태블릿이 바로 열 수 있게) …"
    VITE_DEFAULT_SITE="$site" npm run build -w frontend >/dev/null
    ok "frontend/dist"
    # 서버가 읽는 것만 보낸다: server·contracts·site-config·픽스처·Mock 사이트·웹 빌드. 엣지의 .venv·data는 지우지 않는다
    rsync -az --delete \
      --exclude .git --exclude node_modules --exclude .venv --exclude data --exclude __pycache__ --exclude .pytest_cache \
      --exclude digital-twin/pipeline --exclude digital-twin/harness --exclude digital-twin/assets \
      --exclude frontend/public --exclude frontend/src --exclude test-results --exclude playwright-report --exclude .DS_Store \
      ./ "$edge:$edge_dir/"
    ok "rsync → $edge:~/$edge_dir"

    step "5. 엣지 실행 (브로커 + 서버 + 실제 로봇)"
    remote_env=""
    for v in MOCK WELD_ROBOT_CELL WELD_ARM_TRAVEL_S WELD_SCAN_PRESET WELD_SCAN_OUTER_PAN; do
      if [ -n "${!v:-}" ]; then remote_env+="$v=$(printf %q "${!v}") "; fi
    done
    # -tt: 이 창에서 Ctrl+C하거나 ssh가 끊기면 엣지 쪽도 내려간다(infra/edge.sh가 HUP을 받는다)
    ssh -tt "$edge" "cd $edge_dir && ${remote_env}exec bash infra/edge.sh $(printf %q "$site")" &
    pids+=($!)
  else
    step "4. 엣지 실행은 건너뛴다(DEPLOY=0): 이미 돌고 있는 엣지에 붙는다"
  fi

  echo "  엣지 서버를 기다린다(처음에는 Python·패키지 설치로 몇 분) …"
  for _ in $(seq 300); do
    curl -sf -m 2 "http://$edge_ip:8090/health" >/dev/null 2>&1 && break
    if [ "${DEPLOY:-1}" != 0 ] && ! kill -0 "${pids[0]}" 2>/dev/null; then echo; echo "${red}엣지 실행이 끝났다. 위의 [edge] 줄을 본다.${reset}"; exit 1; fi
    sleep 1
  done
  if ! curl -sf -m 2 "http://$edge_ip:8090/health" >/dev/null 2>&1; then echo "${red}5분 안에 엣지 서버(http://$edge_ip:8090/health)가 뜨지 않았다.${reset}"; exit 1; fi
  ok "엣지 서버 http://$edge_ip:8090/health"

  host=localhost
  if [ "${LAN:-0}" = 1 ]; then host="$(lan_host)"; host="${host:-localhost}"; fi
  step "6. 이 맥의 프론트 → 엣지 브로커·서버"
  echo
  echo "  ${bold}관제 화면${reset}   http://$host:5173/?site=$site     ${dim}(맥 개발 서버, 고치면 바로 바뀐다)${reset}"
  echo "  엣지 화면    http://$edge_ip:8090/?site=$site   ${dim}(맥 없이 엣지가 직접 준다. 태블릿은 이것도 된다)${reset}"
  echo "  서버 API     http://$edge_ip:8090/api/docs  ·  /api/tasks"
  echo
  echo "  ${dim}끝내려면 Ctrl+C(엣지 쪽도 내려간다).${reset}"
  echo
  export VITE_BROKER_URL="ws://$edge_ip:9001" WELD_MEDIA_URL="http://$edge_ip:8090" VITE_DEFAULT_SITE="$site"
  if [ "${LAN:-0}" = 1 ]; then npm run dev -w frontend -- --host & else npm run dev -w frontend & fi
  pids+=($!)
  wait
  exit 0
fi

problems=0

# ── 1. 도구 ────────────────────────────────────────────────
step "1. 필요한 도구"
if command -v node >/dev/null 2>&1; then
  node_major="$(node -p 'process.versions.node.split(".")[0]')"
  if [ "$node_major" -ge 20 ]; then ok "Node $(node -v)"; else fail "Node $(node -v): 20 이상이 필요하다"; problems=$((problems + 1)); fi
else
  fail "Node가 없다. https://nodejs.org 에서 20 LTS를 설치한다(맥: brew install node@20)"; problems=$((problems + 1))
fi
if command -v uv >/dev/null 2>&1; then
  ok "uv $(uv --version | awk '{print $2}')"
elif [ "$need_python" = 1 ]; then
  fail "uv가 없다(파이썬 서버 환경 관리). 맥: brew install uv  ·  그 밖: https://docs.astral.sh/uv/  ·  서버 없이 보려면 ./init.sh mock"
  problems=$((problems + 1))
else
  warn "uv가 없다. $mode 모드에는 필요 없다"
fi
if [ "$problems" -gt 0 ]; then echo; echo "${red}도구가 모자라 멈춘다.${reset}"; exit 1; fi

# ── 2. 의존성 ──────────────────────────────────────────────
step "2. 의존성"
# 저장소 루트 + frontend 워크스페이스. 잠금 파일이 설치본보다 새것이면 다시 설치한다.
npm_stale=0
if [ ! -d node_modules ] || [ ! -f node_modules/.package-lock.json ]; then npm_stale=1
elif [ package-lock.json -nt node_modules/.package-lock.json ]; then npm_stale=1; fi
if [ "$npm_stale" = 0 ]; then ok "node_modules 최신"
elif [ "$action" = check ]; then warn "node_modules 설치·갱신 필요(npm install)"; problems=$((problems + 1))
else echo "  npm install …"; npm install --no-audit --no-fund; ok "node_modules 설치"; fi

if [ "$need_python" = 1 ]; then
  # uv가 잠금 파일(server/uv.lock)과 설치본을 비교한다. 바꿀 것이 없으면 아무것도 하지 않는다
  if [ -x server/.venv/bin/python ] && uv sync --project server --locked --check >/dev/null 2>&1; then
    ok "server/.venv 최신 ($(server/.venv/bin/python -V))"
  elif [ "$action" = check ]; then
    warn "server/.venv 설치·갱신 필요(uv sync --project server)"; problems=$((problems + 1))
  else
    echo "  uv sync --project server …"; uv sync --project server --locked; ok "server/.venv 준비 ($(server/.venv/bin/python -V))"
  fi
fi
# 가상 팔(sim/, ADR 0012·0015). sim 모드에서만: 환경과 공식 팔 모델(받아 오는 파일)이 있어야 한다
if [ "$mode" = sim ]; then
  if [ -x sim/.venv/bin/python ] && uv sync --project sim --locked --check >/dev/null 2>&1; then
    ok "sim/.venv 최신"
  elif [ "$action" = check ]; then
    warn "sim/.venv 설치·갱신 필요(uv sync --project sim)"; problems=$((problems + 1))
  else
    echo "  uv sync --project sim …"; uv sync --project sim --locked; ok "sim/.venv 준비"
  fi
  if [ -f sim/model/weld_arm.xml ]; then ok "가상 팔 모델 있음(sim/model/weld_arm.xml)"
  else
    warn "가상 팔 모델이 없다: uv run --project sim python sim/fetch_so101.py 한 번, 그다음 uv run --project sim python sim/make_model.py"
    problems=$((problems + 1))
  fi
  if [ -f sim/model/seam_unet.onnx ]; then ok "이음선 인식 모델 있음(sim/model/seam_unet.onnx)"
  else warn "이음선 인식 모델이 없다: 정답 마스크(oracle)로 돈다. 학습은 sim/docs/demo.md"; fi
fi
# 연구실 서버(lab/, 연구자 대시보드 /admin, ADR 0014). uv가 있으면 함께 준비한다. 없어도 관제는 돈다
if [ "$mode" != play ] && command -v uv >/dev/null 2>&1; then
  if [ -x lab/.venv/bin/python ] && uv sync --project lab --locked --check >/dev/null 2>&1; then
    ok "lab/.venv 최신"
  elif [ "$action" = check ]; then
    warn "lab/.venv 설치·갱신 필요(uv sync --project lab). 없으면 /admin만 비어 있다"
  else
    echo "  uv sync --project lab …"; uv sync --project lab --locked; ok "lab/.venv 준비"
  fi
fi

# ── 3. 포트 ────────────────────────────────────────────────
step "3. 포트"
# 1883 브로커(TCP) · 9001 브로커(브라우저 WebSocket) · 8090 서버 영상·API · 5173 프론트
busy() { lsof -nP -iTCP:"$1" -sTCP:LISTEN -t 2>/dev/null | head -1; }
port_names=("1883:브로커 TCP" "9001:브로커 WebSocket" "8090:서버 영상·API" "8091:연구실 서버(/admin)" "5173:프론트")
for entry in "${port_names[@]}"; do
  port="${entry%%:*}"; name="${entry#*:}"
  [ "$mode" = play ] && [ "$port" = 8090 ] && continue
  [ "$mode" = play ] && [ "$port" = 8091 ] && continue
  pid="$(busy "$port" || true)"
  if [ -z "$pid" ]; then ok "$port $name 비어 있음"; continue; fi
  cmd="$(LC_ALL=en_US.UTF-8 ps -o command= -p "$pid" 2>/dev/null | sed "s#^$HOME#~#; s# $HOME/# ~/#g")"
  if [ "$port" = 5173 ]; then
    front_busy=1
    warn "$port 사용 중(PID $pid: $cmd). 프론트는 다음 빈 포트(5174…)로 뜬다"
  else
    fail "$port $name 사용 중(PID $pid: $cmd)"
    echo "     ${dim}이미 npm run dev나 ./init.sh가 돌고 있으면 그 창을 쓰거나 Ctrl+C로 끈다. 남은 프로세스면: kill $pid${reset}"
    problems=$((problems + 1))
  fi
done

if [ "$action" = check ]; then
  echo
  if [ "$problems" = 0 ]; then echo "${green}준비됐다.${reset} ./init.sh 로 실행한다."; else echo "${yellow}위의 ${problems}가지를 먼저 해결한다.${reset}"; fi
  exit 0
fi
if [ "$action" = setup ]; then
  echo; echo "${green}설치 끝.${reset} 실행: ./init.sh"
  [ "$problems" -gt 0 ] && echo "${yellow}포트 ${problems}개가 사용 중이다. 실행 전에 비운다.${reset}"
  exit 0
fi
if [ "$problems" -gt 0 ]; then echo; echo "${red}포트가 사용 중이라 멈춘다.${reset}"; exit 1; fi

# ── 4. 실행 ────────────────────────────────────────────────
host=localhost
if [ "${LAN:-0}" = 1 ]; then
  lan_ip="$(lan_host)"
  [ -n "$lan_ip" ] && host="$lan_ip"
fi
step "4. 실행 (모드 $mode, $([ "$mode" = play ] && echo "픽스처" || echo "사이트") $site)"
case "$mode" in
  server) echo "  브로커(1883/9001) + 파이썬 관제 서버(Mock: ${MOCK:-vision,robot,camera}) + 프론트" ;;
  mock)   echo "  브로커(1883/9001) + Node Mock 서버 + 프론트" ;;
  play)   echo "  브로커(1883/9001) + 픽스처 반복 재생 + 프론트(명령 버튼은 응답이 없다)" ;;
  sim)    echo "  브로커(1883/9001) + 파이썬 관제 서버(팔 = 가상 팔) + 가상 팔(sim/bridge.py ${SIM_ARGS:-}) + 프론트" ;;
esac
# play 모드의 인자는 픽스처 이름이다(factory-…, ship-block-…). 사이트는 그 앞부분
lab_site="$site"
if [ "$mode" = play ]; then case "$site" in factory*) lab_site=factory ;; *) lab_site=ship-block ;; esac; fi
cat <<EOF

  ${bold}관제 화면${reset}   http://$host:5173/?site=$lab_site
  트윈 랩     http://$host:5173/lab?site=$lab_site&source=mqtt
  로봇 랩     http://$host:5173/lab/robot
  작업 기록   http://$host:5173/admin   ${dim}(연구자 대시보드. 가짜 기록으로 보려면 LAB=fake ./init.sh)${reset}
EOF
if [ "$mode" = server ] || [ "$mode" = sim ]; then echo "  서버 API    http://localhost:8090/api/docs  ·  /health  ·  /api/tasks"; fi
if [ "${front_busy:-0}" = 1 ]; then echo "  ${yellow}5173이 사용 중이다. 위 주소의 5173 대신 아래 Vite가 찍는 Local 주소의 포트를 쓴다${reset}"; fi
echo
echo "  ${dim}처음 뜨는 데 5~10초. 끝내려면 Ctrl+C.${reset}"
echo
exec infra/dev.sh "$mode" "$site"
