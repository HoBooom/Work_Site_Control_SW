#!/usr/bin/env bash
# 맥 개발 실행: MQTT 브로커(aedes, tcp 1883 / ws 9001) + 프론트 개발 서버 + 서버.
#   infra/dev.sh                     브로커 + 관제 서버(server/, Mock 어댑터: vision·robot·camera, ship-block) + 환경 값 Mock + 프론트
#   infra/dev.sh server factory      서버 사이트를 바꾼다
#   infra/dev.sh mock [사이트]        서버 대신 Node Mock 서버(tools/mock-server.mjs)
#   MOCK=robot,camera infra/dev.sh   Mock으로 쓸 어댑터를 고른다(빼면 실제 어댑터, server/adapters/)
#   infra/dev.sh play ship-block-weld  Mock 서버 대신 픽스처를 반복 재생(명령에는 답하지 않는다)
#   infra/dev.sh sim                 시연: 관제 서버(weld-lab, 팔 = 가상 팔) + 가상 팔(sim/bridge.py: 훑기·지도·인식·레이저 추종, ADR 0015)
#   SIM_ARGS="--scene pin --smoke 0.3" infra/dev.sh sim   가상 팔 옵션(sim/bridge.py --help)
#   infra/dev.sh corner              최종 시연(ADR 0053): 관제 서버(구역 순찰 모드, 팔 = 가상 코너 팔) + 가상 코너 팔(sim/corner_arm.py: 실물 기록 재생)
#                                    스스로 좌우로 돌아봄 → 구역 하나 제안(그 구역을 바라보며 대기) → 승인·거부·다른 구역 → 용접 → 결과 → 연구자 대시보드
#   CORNER_ARGS="--scan-speed 1" infra/dev.sh corner   가상 코너 팔 옵션(sim/corner_arm.py --help). PATROL_AUTO=0이면 스스로 돌지 않는다
#   LAN=1 infra/dev.sh               같은 네트워크의 태블릿에서 열 수 있게 프론트를 모든 주소에 연다(http://<맥 IP>:5173/)
#   LAB=fake infra/dev.sh            연구자 대시보드가 가짜 기록(data/fake/episodes, 없으면 만든다)을 읽는다. LAB=0이면 연구실 서버를 띄우지 않는다
# 관제 화면: http://localhost:5173/?site=ship-block   트윈 랩(실시간): /lab?site=ship-block&source=mqtt
# 연구자 대시보드: http://localhost:5173/admin (연구실 서버 lab/, 8091. server 모드에서 방금 돌린 작업이 보인다, ADR 0014)
set -eu
cd "$(dirname "$0")/.."
mode="${1:-server}"
arg="${2:-$([ "$mode" = sim ] && echo weld-lab || echo ship-block)}"
pids=()
cleanup() { for p in "${pids[@]}"; do kill "$p" 2>/dev/null || true; done; }
trap cleanup EXIT INT TERM

node infra/broker.mjs &
pids+=($!)
sleep 1
if { [ "$mode" = server ] || [ "$mode" = sim ] || [ "$mode" = corner ]; } && [ ! -x server/.venv/bin/python ]; then
  echo "server/.venv가 없다: uv sync --project server 를 먼저 한다(그 전에는 infra/dev.sh mock)" >&2; exit 2
fi
if { [ "$mode" = sim ] || [ "$mode" = corner ]; } && [ ! -x sim/.venv/bin/python ]; then
  echo "sim/.venv가 없다: uv sync --project sim, 그리고 공식 팔 모델 한 번: uv run --project sim python sim/fetch_so101.py" >&2; exit 2
fi
case "$mode" in
  server)
    # DEMO=frame-joints: 프레임 연결부 A·B·C 중 하나를 제안 → 승인 → 스파이더가 용접(ADR 0043). RUN_MS = 용접 한 번 시간
    (cd server && exec .venv/bin/python -m app --site "$arg" --mock "${MOCK:-vision,robot,camera}" ${DEMO:+--demo "$DEMO"} ${RUN_MS:+--run-ms "$RUN_MS"}) & pids+=($!)
    node tools/mock-env.mjs --site "$arg" & pids+=($!)  # 날씨·현장 센서 값(작업 기록에 남는다, ADR 0013)
    ;;
  sim)
    # 팔은 가상 팔이 맡는다(robot을 Mock에서 뺀다 → 서버의 arm/* 어댑터, ADR 0011). 서버·화면은 실제 팔과 같은 길로 돈다
    (cd server && exec .venv/bin/python -m app --site "$arg" --mock "${MOCK:-vision,camera}") & pids+=($!)
    node tools/mock-env.mjs --site "$arg" & pids+=($!)
    # shellcheck disable=SC2086
    (cd sim && exec .venv/bin/python -u bridge.py --site "$arg" ${SIM_ARGS:-}) & pids+=($!)
    ;;
  corner)
    # 실물과 같은 서버 설정(MIC의 코너 서버와 같다) + 순찰 모드. 팔과 Spark 자리는 가상 코너 팔이 실물 기록으로 대신한다(ADR 0053)
    cell="${CELL:-spider-1}"
    (cd server && WELD_ROBOT_CELL="$cell" WELD_ONLY_CELLS="$cell" WELD_CORNER_PREMAP=1 WELD_PATROL=1 WELD_PATROL_AUTO="${PATROL_AUTO:-1}" \
      WELD_CORNER_PATHS="${CORNER_PATHS:-../tools/scan-upper-view/jogdab-20261212/ABC_final.json}" WELD_REST_Q=../sim/corner_assets/rest_q.json \
      exec .venv/bin/python -m app --site "$arg" --mock "${MOCK:-vision,camera}") & pids+=($!)
    node tools/mock-env.mjs --site "$arg" & pids+=($!)
    # shellcheck disable=SC2086
    (exec sim/.venv/bin/python -u sim/corner_arm.py --site "$arg" --cell "$cell" ${CORNER_ARGS:-}) & pids+=($!)
    ;;
  mock) node tools/mock-server.mjs --site "$arg" & pids+=($!) ;;
  play) node tools/play.mjs "$arg" --loop & pids+=($!) ;;
  *) echo "모르는 모드: $mode (server, sim, corner, mock, play)" >&2; exit 2 ;;
esac
# 연구실 서버(lab/, 읽기 전용): 이 맥의 data/episodes를 그대로 읽는다. 관리자 확인은 이 맥의 관제 서버(8090)로 간다
if [ "${LAB:-1}" != 0 ] && [ "$mode" != play ]; then
  if [ ! -x lab/.venv/bin/python ]; then
    echo "lab/.venv가 없어 연구자 대시보드(/admin)는 비어 있다: uv sync --project lab" >&2
  elif [ "${LAB:-1}" = fake ]; then
    [ -d data/fake/episodes ] || (cd lab && .venv/bin/python make_fake.py)
    (cd lab && exec .venv/bin/python -m app --episodes ../data/fake/episodes) & pids+=($!)
  elif [ "$mode" = server ] || [ "$mode" = sim ] || [ "$mode" = corner ]; then
    (cd lab && exec .venv/bin/python -m app --site-api "$arg=http://localhost:8090") & pids+=($!)
  else
    (cd lab && exec .venv/bin/python -m app) & pids+=($!)
  fi
fi
# 관제 화면 기본 사이트를 서버 사이트와 맞춘다(재생 모드는 frontend/.env 기본값)
if [ "$mode" != play ]; then export VITE_DEFAULT_SITE="$arg"; fi
if [ "${LAN:-0}" = 1 ]; then
  npm run dev -w frontend -- --host &
else
  npm run dev -w frontend &
fi
pids+=($!)
wait
