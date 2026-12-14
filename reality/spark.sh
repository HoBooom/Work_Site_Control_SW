#!/usr/bin/env bash
# 실물 인식 서비스를 Spark에서 띄우고 내린다. 모델은 Spark에만 둔다(ADR 0017).
#   live  = reality/live.py   팔 카메라 한 장마다 세계를 세운다(map, phase live, ADR 0018)
#   world = reality/world.py  작업 전 둘러보기 시점(arm/view)을 모아 주변 지도(world, ADR 0019). 만드는 법은 2판(ADR 0020, WORLD_DEPTH=recon)
# Spark의 저장소 폴더(루트)에서:
#   bash reality/spark.sh setup                       # 한 번: ~/env_depth에 paho-mqtt(작은 패키지 하나). 모델은 sim/spark/depth.sh setup이 깐다
#   BROKER=<MIC 주소> bash reality/spark.sh start      # 둘 다 뒤에서 돌린다. start live / start world로 하나만
#   bash reality/spark.sh status | logs [live|world] | stop [live|world]
# 기록 data/reality/{live,world}.log, 둘러보기 시점 원본 data/scans/<scan_id>/(다시 돌리기: world.py --replay)
set -euo pipefail

ENV="${DEPTH_ENV:-$HOME/env_depth}"
BROKER="${BROKER:-localhost:1883}"
DEPTH="${DEPTH:-mapanything}"             # live: 한 장씩
LIVE_ENV="${LIVE_ENV:-$ENV}"              # live만 다른 가상환경으로: Depth Pro 2는 LIVE_ENV=$HOME/env_dp2 DEPTH=depthpro2-b LIVE_FOV=50.8
LIVE_FOV="${LIVE_FOV:-}"                  # live: K를 내지 않는 모델의 세로 화각(도). 빈 값이면 live.py 기본
WORLD_DEPTH="${WORLD_DEPTH:-recon}"       # world: 2판(ADR 0020: RoMa v2 + 팔 보정 삼각측량 + MoGe-2 + Grounding DINO·SAM 2.1). 1판은 mapanything-mv
WORLD_LOOKS="${WORLD_LOOKS-photo,splat}"   # world: 지도 뒤에 만드는 보이는 모습(ADR 0023: 사진 지도, 가우시안 스플랫). 빈 값이면 안 만든다
SITE="${SITE:-ship-block}"
CELL="${CELL:-spider-1}"
RATE="${RATE:-3}"

[ -f reality/live.py ] || { echo "저장소 루트에서 돌린다(reality/live.py가 안 보인다)" >&2; exit 2; }
mkdir -p data/reality

pidf() { echo "data/reality/$1.pid"; }
logf() { echo "data/reality/$1.log"; }
running() { [ -f "$(pidf "$1")" ] && kill -0 "$(cat "$(pidf "$1")")" 2>/dev/null; }

start_one() {
  local s="$1"
  # 받아 둔 모델만 쓴다: 온라인 확인이 MoGe-2 캐시의 refs/main을 model.pt가 없는 새 커밋으로 바꿔 404가 났다(2026-12-12)
  export HF_HUB_OFFLINE="${HF_HUB_OFFLINE:-1}"
  if running "$s"; then echo "$s: 이미 돈다(pid $(cat "$(pidf "$s")")). 다시 띄우려면 stop $s 먼저"; return 0; fi
  case "$s" in
    live)  nohup "$LIVE_ENV/bin/python" -u reality/live.py --broker "$BROKER" --depth "$DEPTH" --site "$SITE" --cell "$CELL" --rate "$RATE" ${LIVE_FOV:+--fov "$LIVE_FOV"} >>"$(logf live)" 2>&1 & ;;
    world) PATH="$ENV/bin:/usr/local/cuda/bin:$PATH" nohup "$ENV/bin/python" -u reality/world.py --broker "$BROKER" --depth "$WORLD_DEPTH" --site "$SITE" --cell "$CELL" --save-dir data/scans --looks "$WORLD_LOOKS" >>"$(logf world)" 2>&1 & ;;
  esac
  echo $! >"$(pidf "$s")"
  echo "$s: 띄웠다(pid $(cat "$(pidf "$s")")), 브로커 $BROKER, 모델 $([ "$s" = world ] && echo "$WORLD_DEPTH" || echo "$DEPTH"). 기록: $(logf "$s")"
}

stop_one() {
  local s="$1"
  if running "$s"; then kill "$(cat "$(pidf "$s")")"; echo "$s: 내렸다(pid $(cat "$(pidf "$s")"))"; else echo "$s: 돌고 있지 않다"; fi
  rm -f "$(pidf "$s")"
}

which_ones() {
  case "${1:-all}" in
    all) echo "live world" ;;
    live|world) echo "$1" ;;
    *) echo "모르는 서비스: $1 (live, world)" >&2; exit 2 ;;
  esac
}

case "${1:-status}" in
  setup)
    "$ENV/bin/python" -m pip install "paho-mqtt>=2.1"
    "$ENV/bin/python" -c "import paho.mqtt, mapanything; print('paho-mqtt', paho.mqtt.__version__, '· mapanything import 됨')"
    ;;
  start) for s in $(which_ones "${2:-all}"); do start_one "$s"; done ;;
  stop)  for s in $(which_ones "${2:-all}"); do stop_one "$s"; done ;;
  status)
    for s in live world; do
      if running "$s"; then echo "$s: 돈다(pid $(cat "$(pidf "$s")"))"; tail -n 2 "$(logf "$s")" 2>/dev/null || true; else echo "$s: 돌고 있지 않다"; fi
    done
    ;;
  logs)
    for s in $(which_ones "${2:-all}"); do echo "── $s"; tail -n "${N:-40}" "$(logf "$s")" 2>/dev/null || true; done
    ;;
  *)
    echo "쓰는 법: bash reality/spark.sh setup|start|stop|status|logs [live|world]" >&2; exit 2
    ;;
esac
