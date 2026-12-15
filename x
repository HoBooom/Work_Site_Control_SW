#!/usr/bin/env bash
# 실험 실행기: 자주 쓰는 실험·확인을 명령 하나로 돌린다. 설명은 ./x help, 원래 명령은 docs/commands.md.
# 기계 주소는 infra/machines.env(git 제외)에서 읽는다. 본보기: infra/machines.env.example
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$PWD"
[ -f infra/machines.env ] && . infra/machines.env
MIC_SSH="${MIC_SSH:-}"; SPARK_SSH="${SPARK_SSH:-}"; BROKER="${BROKER:-}"
SITE="${SITE:-ship-block}"; CELL="${CELL:-spider-1}"
MIC_DIR="${MIC_DIR:-welding-hitl}"; SPARK_DIR="${SPARK_DIR:-welding-hitl}"
SPARK_ENV="${SPARK_ENV:-\$HOME/env_depth/bin:/usr/local/cuda/bin}"
TOPIC="innoworks/$SITE/$CELL"
SSH="ssh -o BatchMode=yes -o ConnectTimeout=8"
PY="uv run --project sim --with scipy --with pillow --with matplotlib --with opencv-python-headless python"

need() { for v in "$@"; do [ -n "${!v}" ] || { echo "infra/machines.env에 $v 가 없다(본보기 infra/machines.env.example)"; exit 2; }; done; }
say() { printf '\033[1m▸ %s\033[0m\n' "$*"; }

spark_ok() {  # Spark에 바로 닿는가(10초 안). Tailscale이 다시 인증을 요구하면 ssh가 멈춰 서므로 시간을 잰다
  need SPARK_SSH
  local out; out="$(mktemp)"
  ( $SSH "$SPARK_SSH" 'echo spark-ok' >"$out" 2>&1 & pid=$!; for _ in $(seq 20); do kill -0 $pid 2>/dev/null || break; sleep 0.5; done; kill $pid 2>/dev/null || true )
  if grep -q spark-ok "$out"; then rm -f "$out"; return 0; fi
  if grep -q "Tailscale SSH requires" "$out"; then echo "Spark가 Tailscale 인증을 다시 요구한다: 터미널에서 ssh $SPARK_SSH 를 한 번 열어 나오는 주소로 인증한다"
  else echo "Spark에 닿지 않는다($SPARK_SSH): 네트워크·Tailscale을 본다"; fi
  rm -f "$out"; return 1
}

latest_scan() {  # Spark의 가장 최근 둘러보기 폴더 이름
  need SPARK_SSH
  $SSH "$SPARK_SSH" "cd $SPARK_DIR/data/scans && ls -td scan-* | head -1"
}

cmd_help() {
  cat <<'EOF'
./x <명령>            실험 실행기 (원래 명령: docs/commands.md)

  보기
    status                MIC 팔 서비스 · Spark 인식 서비스 · 최근 둘러보기
    scans [n]             Spark의 둘러보기 목록(최근 n, 기본 10)
    log [mic|world|live]  기록 끝 40줄(-f를 붙이면 따라 본다)
    live                  실물 화면(맥 프론트 5174 ↔ MIC 브로커) → / (작업 화면 · 로봇 트윈), /admin, /live
    sim                   가상 팔 시연(./init.sh sim)

  지도 (Spark에서 계산, 맥은 시키기만)
    sync                  맥의 reality/ · tools/arm-bridge/ · sim/arm 코드를 Spark로
    map [scan|latest] [--publish] [--recal] [--fresh]
                          지도 다시 계산 → 요약 + data/rebuild/<scan>.npz
                          --publish 화면에 낸다(world/look·weld는 안 냄)  --recal 장착 다시 맞춤  --fresh 저장해 둔 모델 결과 안 씀
    frame [npz…]          지도 점을 프레임 실측과 견준 표 + data/rebuild/frame-map.png (기본: 가장 최근 npz)
    orbit [scan]          네 방법을 같은 둘러보기·같은 서라운드 길로 견주는 영상 셋(완성본 · 만들어지는 과정 · Ours 스플랫)
    thin [scan] [몫,…]    시점을 덜어 내며(기본 100,75,60,50,40,30,25,20,15%) 지도·프레임이 버티는지와 시간
    opt <peak|profile|bench|vit|maps|fig>   모델 넷 빠르게 하기 실험(정밀도 · TensorRT · 코드 고침). ./x opt 로 사용법
    video <녹화> [도]     둘러보기 녹화 → 다시 돌리기 형식(밑동 몇 도마다, 기본 6) → Spark로
    pull                  MIC의 둘러보기 녹화를 맥 data/scan-videos/로
    prescan <영상> [--name 이름] [--scan 둘러보기|latest] [--steps N] [--local-only] [--redo]
                          폰으로 돌며 찍은 영상 → 사전 스캔 바탕(팔을 지우고 우리 좌표에 맞춰 /live에 놓는다). 절차 docs/prescan-site.md
    prescan use <이름>    만들어 둔 사전 스캔으로 바꾸기
    joints <녹화> [--loop] 녹화된 관절 기록을 화면에 다시 흘린다(팔은 안 움직인다)
    demo                  최종 시연(이 맥만으로, ADR 0050): 로봇이 스스로 돌아봄 → 구역 A·B·C 중 하나 제안(바라보며 대기)
                          → 승인·거부·다른 구역 → 용접 → 결과 → 연구자 대시보드. 팔은 가상 코너 팔(실물 기록 재생)
    demo joints [떠 둔 화면]   예전 시연(ADR 0043): 트윈의 스파이더가 연결부 C를 용접(기본 frame-demo)

  팔 (MIC가 움직인다. 맥은 신호만)
    scan [preset] [--record] [--stop] [--yes]
                          둘러보기 신호 arm/scan. preset 기본 frame_top, 기본은 지나며 찍기(--stop이면 서서)
                          팔이 움직이므로 물어본 뒤 보낸다(--yes면 묻지 않음)

  검사 · 문서
    test [reality|sim|server|lab|all]   단위 검사(기본 reality)
    docs                  문서 지도(docs/INDEX.md)의 목차를 다시 만든다
EOF
}

cmd_status() {
  need MIC_SSH SPARK_SSH
  say "MIC 팔 서비스"
  $SSH "$MIC_SSH" 'export XDG_RUNTIME_DIR=/run/user/$(id -u); echo "서비스 weld-arm-bridge: $(systemctl --user is-active weld-arm-bridge)"; echo 도는 브리지:; pgrep -af "^[^ ]*python3 .*arm_bridge\.py" | sed -E "s/.*--cell ([a-z0-9-]+).*/  cell \\1/" ; tail -3 ~/'"$MIC_DIR"'/data/robot/arm-bridge.log | cut -c1-160' 2>&1 | grep -v -e WARNING -e "store now" -e upgraded || true
  say "Spark 인식 서비스"
  $SSH "$SPARK_SSH" "cd $SPARK_DIR && bash reality/spark.sh status 2>&1 | head -6; echo; echo 최근 둘러보기:; ls -td data/scans/scan-* | head -3" || true
}

cmd_scans() {
  need SPARK_SSH
  $SSH "$SPARK_SSH" "cd $SPARK_DIR/data/scans && for d in \$(ls -td scan-* | head -${1:-10}); do n=\$(wc -l < \$d/views.jsonl 2>/dev/null || echo 0); c=; [ -d \$d/cache ] && c=' · 모델 결과 있음'; echo \"\$d  시점 \$n\$c\"; done"
}

cmd_log() {
  local which="${1:-mic}"; shift || true
  local tail="tail -40"; [ "${1:-}" = "-f" ] && tail="tail -f"
  case "$which" in
    mic) need MIC_SSH; $SSH "$MIC_SSH" "$tail ~/$MIC_DIR/data/robot/arm-bridge.log" ;;
    world|live) need SPARK_SSH; $SSH "$SPARK_SSH" "$tail ~/$SPARK_DIR/data/reality/$which.log" | cut -c1-300 ;;
    *) echo "log [mic|world|live] [-f]"; exit 2 ;;
  esac
}

cmd_live() { need BROKER; say "http://localhost:5174/  (작업 화면 · 로봇 트윈)  ·  /admin  ·  /live"; VITE_BROKER_URL="ws://$BROKER:9001" npm run dev -w frontend -- --port 5174 --strictPort; }
cmd_sim() { ./init.sh sim "$@"; }

cmd_sync() {
  need SPARK_SSH
  rsync -a --exclude __pycache__ --exclude docs reality/ "$SPARK_SSH:$SPARK_DIR/reality/"
  rsync -a --exclude __pycache__ tools/arm-bridge/ "$SPARK_SSH:$SPARK_DIR/tools/arm-bridge/"
  rsync -a sim/arm/ "$SPARK_SSH:$SPARK_DIR/sim/arm/"
  rsync -a --exclude __pycache__ --exclude data tests/reality/ "$SPARK_SSH:$SPARK_DIR/tests/reality/"
  say "Spark로 보냈다(reality · tools/arm-bridge · sim/arm · tests/reality). 서비스는 다시 띄우지 않았다"
}

cmd_map() {
  need SPARK_SSH
  local scan="latest" publish="" env="HF_HUB_OFFLINE=1" cache="--cache"
  while [ $# -gt 0 ]; do case "$1" in
    --publish) publish=1 ;; --recal) env="$env WORLD_SWEEP_RECAL=1" ;; --fresh) cache="" ;;
    -*) echo "모르는 옵션: $1"; exit 2 ;; *) scan="$1" ;; esac; shift; done
  [ "$scan" = latest ] && scan="$(latest_scan)"
  scan="${scan##*/}"
  local extra=""
  if [ -n "$publish" ]; then need BROKER; extra="--looks photo,splat --broker $BROKER:1883 --publish --no-look"; fi
  say "Spark에서 지도 다시 계산: $scan ${publish:+(화면에 낸다)}"
  local t0=$SECONDS
  $SSH "$SPARK_SSH" "cd $SPARK_DIR && mkdir -p data/rebuild && export PATH=$SPARK_ENV:\$PATH $env && python -u reality/world.py --replay data/scans/$scan --site $SITE --cell $CELL --depth recon $cache --save-dir data/scans --dump data/rebuild/$scan.npz $extra > data/rebuild/$scan.log 2>&1; tail -c 400 data/rebuild/$scan.log | grep -a '냈다\|Traceback\|Error' || true"
  mkdir -p data/rebuild
  rsync -a "$SPARK_SSH:$SPARK_DIR/data/rebuild/$scan.npz" data/rebuild/ || { echo "지도가 나오지 않았다. 기록: ./x log world 또는 Spark data/rebuild/$scan.log"; exit 1; }
  $PY - "data/rebuild/$scan.npz" <<'EOF'
import json, sys, numpy as np
z = np.load(sys.argv[1]); r = json.loads(str(z["report"]))
vr, tb, to = r.get("view_refine") or {}, r.get("table") or {}, r.get("time_offset") or {}
print(f"  시점 {r.get('views')} · 쌍 {r.get('pairs')} · 점 {len(z['P']):,}")
print(f"  에피폴라 {r.get('sampson_px')}px → 다듬은 뒤 {vr.get('sampson_px_after')}px" + (f" · 시각 차이 {to.get('dt_ms')}ms" if to.get("moving_views") else ""))
if r.get("recalibrated"): print(f"  장착 다시 맞춤: {r['recalibrated']['sampson_px']}px")
if r.get("recalibrate_skipped"): print(f"  장착 다시 맞추기 건너뜀({r['recalibrate_skipped']}). 맞추려면 --recal")
print(f"  작업대 기울기 {tb.get('tilt_deg')}° · 높이 {tb.get('z_mm')}mm · rms {tb.get('rms_mm')}mm")
print("  물체: " + ", ".join(f"{o.get('label') or '이름 없음'} {o.get('height_mm'):.0f}mm" for o in (r.get("objects") or [])[:8]))
print(f"  계산 {(r.get('seconds') or {}).get('total')}초")
EOF
  say "끝 $((SECONDS - t0))초 → data/rebuild/$scan.npz   (프레임 치수: ./x frame)"
}

cmd_frame() {
  local files=("$@")
  if [ ${#files[@]} -eq 0 ]; then files=("$(ls -t data/rebuild/*.npz | head -1)"); fi
  for i in "${!files[@]}"; do [ -f "${files[$i]}" ] || files[$i]="data/rebuild/${files[$i]%.npz}.npz"; done
  $PY reality/exp/eval_frame.py "${files[@]}" --out data/rebuild
  say "그림 data/rebuild/frame-map.png"
}

cmd_prescan() {  # 폰으로 돌며 찍은 영상 → 사전 스캔 바탕(ADR 0040·0041). 현장 세팅용: docs/prescan-site.md
  need SPARK_SSH
  if [ "${1:-}" = use ]; then  # 만들어 둔 것으로 바꾸기
    local f="data/phone/${2:?./x prescan use <이름>}/prescan-splat.json"
    [ -f "$f" ] || { echo "없다: $f"; exit 1; }
    mkdir -p frontend/public/prescan && cp "$f" frontend/public/prescan/splat.json && echo "$2" > frontend/public/prescan/name.txt
    say "바탕을 $2 로 바꿨다 → /live?look=splat&view=free&prescan=1"; return
  fi
  local video="${1:?./x prescan <영상 파일> [--name 이름] [--scan 둘러보기|latest] [--steps 15000] [--local-only] [--redo]}"; shift
  local name="" scan="" steps=15000 local_only="" redo=""
  while [ $# -gt 0 ]; do case "$1" in
    --name) name="$2"; shift ;; --scan) scan="$2"; shift ;; --steps) steps="$2"; shift ;;
    --local-only) local_only=1 ;; --redo) redo=1 ;;
    *) echo "모르는 옵션: $1"; exit 2 ;; esac; shift; done
  [ -f "$video" ] || { echo "영상이 없다: $video"; exit 1; }
  [ -n "$name" ] || name="$(basename "${video%.*}" | tr ' ' '_')"
  local D="data/phone/$name" R="$SPARK_DIR/data/phone/$name" t0=$SECONDS
  local SP="set -o pipefail; cd $SPARK_DIR && export PATH=$SPARK_ENV:\$PATH HF_HUB_OFFLINE=1 &&"
  [ -n "$local_only" ] || spark_ok || { echo "  찍은 것이 쓸 만한지만 먼저 보려면: ./x prescan \"$video\" --name $name --local-only (맥에서 사진·자세까지)"; exit 1; }
  if [ -f "$D/sfm.json" ] && [ -z "$redo" ]; then
    say "1~2/6 사진·카메라 자세는 만들어 둔 것을 쓴다($D, 다시 하려면 --redo)"
  else
    mkdir -p "$D/images"
    say "1/6 사진 뽑기(초당 3장)"
    rm -f "$D"/images/*.jpg "$D/sfm.json"
    ffmpeg -y -loglevel error -i "$video" -vf fps=3 -q:v 2 "$D/images/%04d.jpg"
    echo "  $(ls "$D/images" | wc -l | tr -d ' ')장"
    say "2/6 카메라 자세(맥, 약 2분)"
    uv run --with pycolmap --with numpy python reality/exp/phone_sfm.py "$D" 2>&1 | grep -v "^[IW][0-9]" | tail -1
    [ -f "$D/sfm.json" ] || { echo "카메라 자세를 구하지 못했다: 더 천천히, 겹치게 다시 찍는다"; exit 1; }
  fi
  if [ -n "$local_only" ]; then
    say "여기까지(--local-only). 자세를 구한 사진이 뽑은 사진의 90% 아래면 다시 찍는다. 이어서: ./x prescan \"$video\" --name $name${scan:+ --scan $scan}"
    return
  fi
  [ -f data/phone/arm_links.npz ] || uv run --project sim python reality/exp/arm_assets.py data/phone/arm_links.npz | tail -1
  say "3/6 Spark로 보내고 스플랫 맞추기($steps 걸음, 15000이면 약 22분)"
  cmd_sync >/dev/null
  $SSH "$SPARK_SSH" "mkdir -p $SPARK_DIR/data/phone"
  rsync -a --exclude colmap "$D" "$SPARK_SSH:$SPARK_DIR/data/phone/"
  rsync -a data/phone/arm_links.npz "$SPARK_SSH:$SPARK_DIR/data/phone/"
  $SSH "$SPARK_SSH" "$SP python -u reality/exp/phone_splat.py train data/phone/$name --steps $steps 2>&1 | tail -1"
  say "4/6 우리 좌표에 맞추기"
  local map=""
  if [ -n "$scan" ]; then
    [ "$scan" = latest ] && scan="$(latest_scan)"; scan="${scan##*/}"
    $SSH "$SPARK_SSH" "[ -f $SPARK_DIR/data/rebuild/$scan.npz ]" || cmd_map "$scan" >/dev/null
    map="data/rebuild/$scan.npz"
  fi
  if [ -n "$map" ] && $SSH "$SPARK_SSH" "$SP python -u reality/exp/phone_splat.py align data/phone/$name --map $map 2>&1 | tail -1"; then
    echo "  프레임으로 맞췄다(가장 정확). 팔 자세를 맞춘다"
    $SSH "$SPARK_SSH" "$SP python -u reality/exp/prescan_arm.py fit data/phone/$name 2>&1 | tail -1"
  else
    echo "  프레임 없이: 스캔에 찍힌 팔로 맞춘다${map:+ + 로봇 지도의 점}(정확도 약 2cm)"
    $SSH "$SPARK_SSH" "$SP python -u reality/exp/prescan_arm.py align data/phone/$name ${map:+--map $map} 2>&1 | tail -1"
  fi
  say "5/6 팔을 지우고 화면 형식으로"
  $SSH "$SPARK_SSH" "$SP python -u reality/exp/phone_splat.py export data/phone/$name --no-arm --out data/phone/$name/prescan-splat.json 2>&1 | tail -1"
  say "6/6 대시보드에 놓기"
  rsync -a "$SPARK_SSH:$R/prescan-splat.json" "$SPARK_SSH:$R/align.json" "$SPARK_SSH:$R/train.json" "$SPARK_SSH:$R/arm_fit.json" "$D/"
  mkdir -p frontend/public/prescan && cp "$D/prescan-splat.json" frontend/public/prescan/splat.json && echo "$name" > frontend/public/prescan/name.txt
  $PY reality/exp/prescan_arm.py summary "$D"
  say "끝 $(( (SECONDS - t0) / 60 ))분 → ./x live 뒤 http://localhost:5174/live?look=splat&view=free&prescan=1  (각재 테두리가 실물 프레임에 겹치는지 본다)"
}

cmd_demo() {  # 최종 시연(ADR 0050): 서버는 실물과 같은 설정(구역 순찰), 팔 · Spark 자리는 가상 코너 팔. 이 맥만으로 돈다
  if [ "${1:-}" != joints ]; then
    say "http://localhost:5173/   (스파이더 1을 누른다: 스스로 돌아봄 → 구역 제안 → 승인 · 거부 · 다른 구역 → 용접 → 결과)"
    say "사전 준비(지도 다시 만들기) /scan · 설정(사진 같은 3D 지도) /settings · 연구자 대시보드 /admin"
    exec infra/dev.sh corner "${SITE:-ship-block}"
  fi
  shift
  # 예전 시연(ADR 0043): 프레임 연결부 A·B·C 중 C를 제안 → 승인 → 트윈의 스파이더가 용접 → 완료 알림
  local snap="${1:-frame-demo}"
  [ -d "data/snaps/$snap" ] || { echo "떠 둔 화면이 없다: data/snaps/$snap (실물 지도가 브로커에 있을 때: uv run --project sim --with paho-mqtt python reality/snap_export.py --broker <MIC>:1883 --name $snap)"; exit 1; }
  say "http://localhost:5173/?snap=$snap   (왼쪽: 로봇이 본 지도와 연결부 A·B·C · 오른쪽: 트윈의 스파이더 1 · 승인은 패널에서)"
  # 용접 한 번 = 현장 영상 길이(팔 카메라 영상이 제 속도로 흐른다)
  local run; run="$(python3 -c 'import json;d=json.load(open("digital-twin/demo/frame-joints.json"));print(int((d.get("video") or {}).get("duration_s",20)*1000))')"
  DEMO=frame-joints RUN_MS="${RUN_MS:-$run}" infra/dev.sh server ship-block
}

cmd_joints() {  # 녹화된 관절 기록을 화면에 다시 흘린다(팔은 움직이지 않는다). 화면의 팔 모델이 따라 움직이는지 볼 때
  need BROKER
  local rec="${1:?./x joints <녹화 이름 또는 경로> [--loop]}"; shift || true
  [ -d "$rec" ] || rec="data/scan-videos/$rec"
  uv run --with paho-mqtt python tools/arm-bridge/joints_replay.py "$rec" --broker "$BROKER" --site "$SITE" --cell "$CELL" "$@"
}

cmd_thin() {  # 시점을 덜어 내며 지도가 버티는지(ADR 0038)
  need SPARK_SSH
  local scan="${1:-latest}" keep="${2:-100,75,60,50,40,30,25,20,15}"
  [ "$scan" = latest ] && scan="$(latest_scan)"
  scan="${scan##*/}"
  say "Spark에서 시점 덜어 내기: $scan · 남길 몫 $keep%"
  $SSH "$SPARK_SSH" "cd $SPARK_DIR && mkdir -p data/rebuild && export PATH=$SPARK_ENV:\$PATH HF_HUB_OFFLINE=1 && python -u reality/exp/eval_thin.py data/scans/$scan --keep $keep --site $SITE --cell $CELL --out data/rebuild/thin-$scan.json"
  mkdir -p data/rebuild
  rsync -a "$SPARK_SSH:$SPARK_DIR/data/rebuild/thin-$scan.json" data/rebuild/
  say "표 원본 data/rebuild/thin-$scan.json"
}

cmd_orbit() {  # 네 방법을 같은 둘러보기·같은 서라운드 길로 견주는 영상 셋(ADR 0025): 완성본 · 만들어지는 과정 · Ours 스플랫
  need SPARK_SSH BROKER
  local scan="${1:-latest}"
  [ "$scan" = latest ] && scan="$(latest_scan)"
  scan="${scan##*/}"
  local O=data/wm/orbit E=reality/exp/orbit_compare.py
  [ -f "data/rebuild/$scan.npz" ] || cmd_map "$scan"
  mkdir -p data/scans
  rsync -a --exclude cache --exclude matches.npz --exclude map_v2.npz "$SPARK_SSH:$SPARK_DIR/data/scans/$scan/" "data/scans/$scan/"
  say "서라운드 길 내보내기"
  $PY $E export "data/scans/$scan" "data/rebuild/$scan.npz" $O
  cmd_sync >/dev/null
  $SSH "$SPARK_SSH" "mkdir -p $SPARK_DIR/$O"
  rsync -a --delete $O/cosmos_in $O/neo_in "$SPARK_SSH:$SPARK_DIR/$O/"
  rsync -a $O/path.json $O/splat_path.json "$SPARK_SSH:$SPARK_DIR/$O/"
  say "Spark: 1판 → Ours(+스플랫) → Cosmos3 → NeoVerse → Ours 처음부터(시간). 약 15분. NeoVerse 동안 지도·실시간 서비스를 내렸다가 다시 띄운다"
  $SSH "$SPARK_SSH" "cd $SPARK_DIR && R=\$HOME/$SPARK_DIR/$O && W='--replay data/scans/$scan --site $SITE --cell $CELL' && export HF_HUB_OFFLINE=1 && \
    rm -rf \$R/cosmos_out \$R/neo_out_all \$R/steps_v1 \$R/steps_ours \$R/steps_ours_fresh \$R/splat_full; \
    PATH=$SPARK_ENV:\$PATH python -u reality/world.py \$W --depth mapanything-mv --dump-steps \$R/steps_v1 --out data/rebuild/v1-$scan.json > \$R/v1.log 2>&1; \
    PATH=$SPARK_ENV:\$PATH python -u reality/world.py \$W --depth recon --cache --save-dir data/scans --dump-steps \$R/steps_ours --dump data/rebuild/$scan.npz --splat-path \$R/splat_path.json --splat-out \$R/splat_full > \$R/ours.log 2>&1; \
    \$HOME/env_cosmos/bin/python reality/exp/wm_cosmos.py \$R/cosmos_in \$R/cosmos_out --rings orbit --variants true > \$R/cosmos.log 2>&1; \
    export BROKER=$BROKER:1883 LIVE_ENV=\$HOME/env_dp2 DEPTH=depthpro2-b LIVE_FOV=50.8 RATE=10; \
    bash reality/spark.sh stop live; bash reality/spark.sh stop world; \
    (cd \$HOME/src/wm/NeoVerse && \$HOME/env_neo/bin/python \$HOME/$SPARK_DIR/reality/exp/wm_neoverse.py \$R/neo_in \$R/neo_out_all --chase \$R/neo_in --context 75 --prior > \$R/neo.log 2>&1); \
    bash reality/spark.sh start world; bash reality/spark.sh start live; \
    PATH=$SPARK_ENV:\$PATH python -u reality/world.py \$W --depth recon --dump-steps \$R/steps_ours_fresh > \$R/ours_fresh.log 2>&1; echo Spark 끝" | tail -3
  rsync -a "$SPARK_SSH:$SPARK_DIR/$O/cosmos_out" "$SPARK_SSH:$SPARK_DIR/$O/neo_out_all" "$SPARK_SSH:$SPARK_DIR/$O/steps_v1" "$SPARK_SSH:$SPARK_DIR/$O/steps_ours" "$SPARK_SSH:$SPARK_DIR/$O/splat_full" $O/
  mkdir -p $O/steps_ours_fresh && rsync -a "$SPARK_SSH:$SPARK_DIR/$O/steps_ours_fresh/timing.json" $O/steps_ours_fresh/
  rsync -a "$SPARK_SSH:$SPARK_DIR/data/rebuild/v1-$scan.json" "$SPARK_SSH:$SPARK_DIR/data/rebuild/$scan.npz" data/rebuild/
  $PY $E times $O "data/scans/$scan"
  $PY $E render $O --ours "data/rebuild/$scan.npz" --v1 "data/rebuild/v1-$scan.json"
  $PY $E final $O --out $O/1-orbit-final.mp4
  $PY $E progress $O "data/scans/$scan" --ours "data/rebuild/$scan.npz" --out $O/2-orbit-progress.mp4
  $PY $E splat $O --out $O/3-ours-splat.mp4
  say "영상 셋: $O/1-orbit-final.mp4 · 2-orbit-progress.mp4 · 3-ours-splat.mp4"
}

cmd_thin() {  # 시점을 덜어 내며 지도가 버티는지(ADR 0038)
  need SPARK_SSH
  local scan="${1:-latest}" keep="${2:-100,75,60,50,40,30,25,20,15}"
  [ "$scan" = latest ] && scan="$(latest_scan)"
  scan="${scan##*/}"
  say "Spark에서 시점 덜어 내기: $scan · 남길 몫 $keep%"
  $SSH "$SPARK_SSH" "cd $SPARK_DIR && mkdir -p data/rebuild && export PATH=$SPARK_ENV:\$PATH HF_HUB_OFFLINE=1 && python -u reality/exp/eval_thin.py data/scans/$scan --keep $keep --site $SITE --cell $CELL --out data/rebuild/thin-$scan.json"
  mkdir -p data/rebuild
  rsync -a "$SPARK_SSH:$SPARK_DIR/data/rebuild/thin-$scan.json" data/rebuild/
  say "표 원본 data/rebuild/thin-$scan.json"
}

cmd_video() {
  need SPARK_SSH
  local rec="${1:?./x video <녹화 이름 또는 경로> [도]}" deg="${2:-6}"
  [ -d "$rec" ] || rec="data/scan-videos/$rec"
  $PY reality/video_scan.py "$rec" --every-deg "$deg"
  local out="data/scans/$(basename "$rec")-video"
  rsync -a "$out" "$SPARK_SSH:$SPARK_DIR/data/scans/"
  say "Spark로 보냈다. 지도: ./x map $(basename "$out") --recal"
}

cmd_pull() {
  need MIC_SSH
  mkdir -p data/scan-videos
  rsync -a "$MIC_SSH:$MIC_DIR/data/robot/scan-videos/" data/scan-videos/
  ls -t data/scan-videos | head -5
}

cmd_scan() {
  need MIC_SSH
  local preset="frame_top" motion="sweep" record="false" yes=""
  while [ $# -gt 0 ]; do case "$1" in
    --record) record="true" ;; --stop) motion="stop" ;; --yes) yes=1 ;;
    -*) echo "모르는 옵션: $1"; exit 2 ;; *) preset="$1" ;; esac; shift; done
  say "실물 팔 둘러보기: preset $preset · $( [ $motion = sweep ] && echo 지나며 찍기 || echo 서서 찍기 ) · 녹화 $record"
  echo "  팔이 움직인다. 팔 둘레를 비우고, 멈추려면 관제 화면의 긴급정지를 쓴다."
  if [ -z "$yes" ]; then read -r -p "  보낼까? [y/N] " a; [ "$a" = y ] || [ "$a" = Y ] || { echo "  보내지 않았다"; exit 0; }; fi
  if ! $SSH "$MIC_SSH" "pgrep -f '^[^ ]*python3 .*arm_bridge\\.py.*--cell $CELL( |\$)' >/dev/null" 2>/dev/null; then
    echo "  MIC에 cell $CELL 브리지가 돌지 않는다(./x status). 보내지 않았다"; exit 1
  fi
  local tag=""; [ "$record" = true ] && tag="-rec"
  $SSH "$MIC_SSH" 'ID=scan-'"$CELL"'-$(TZ=Asia/Seoul date +%Y%m%d-%H%M%S)'"$tag"'; TS=$(($(date +%s%N)/1000000)); mosquitto_pub -h localhost -q 1 -t "'"$TOPIC"'/arm/scan" -m "{\"v\":1,\"ts\":$TS,\"scan_id\":\"$ID\",\"preset\":\"'"$preset"'\",\"motion\":\"'"$motion"'\",\"sweep_deg_s\":15,\"record\":'"$record"',\"message\":\"./x scan\"}"; echo "  보냈다: $ID"' 2>&1 | grep -v -e WARNING -e "store now" -e upgraded
  say "진행: ./x log mic -f   ·   끝난 뒤 지도: ./x map latest$( [ $record = true ] && echo '   ·   녹화 가져오기: ./x pull' )"
}

cmd_test() {
  case "${1:-reality}" in
    reality) npm run -s test:reality ;; sim) npm run -s test:sim ;; server) npm run -s test:server ;; lab) npm run -s test:lab ;;
    all) npm run -s test:reality && npm run -s test:sim && npm run -s test:server && npm run -s test:lab ;;
    *) echo "test [reality|sim|server|lab|all]"; exit 2 ;;
  esac
}

cmd_opt() {  # 시점마다의 모델 넷을 빠르게 하는 실험(2026-12-13): 모델별 판 · 프로파일 · 지도로 견주기 · 그림
  need SPARK_SSH
  local sub="${1:-help}"; shift || true
  local env="cd $SPARK_DIR && export PATH=$SPARK_ENV:\$PATH HF_HUB_OFFLINE=1 PYTHONPATH=\$HOME/opt/trt"
  case "$sub" in
    peak|profile|bench) $SSH "$SPARK_SSH" "$env && python -u reality/exp/opt_bench.py $sub $* 2>&1 | grep -a -v -i warn" ;;
    vit) $SSH "$SPARK_SSH" "$env && python -u reality/exp/trt_vit.py 2>&1 | grep -a '^입력\|^pytorch\|^inductor\|^tensorrt\|남김'" ;;
    maps) local scan="$(latest_scan)"; $SSH "$SPARK_SSH" "$env && python -u reality/exp/eval_opt.py data/scans/$scan --runs '${1:-base=;keep=half,msda}' --out data/rebuild/opt/maps.json" ;;
    fig) mkdir -p data/rebuild/opt
         rsync -a --exclude '*.pkl' --exclude scans --exclude '*.npz' --exclude '*.log' "$SPARK_SSH:$SPARK_DIR/data/rebuild/opt/" data/rebuild/opt/
         python3 reality/exp/devfig_opt.py ;;
    *) echo "opt peak | profile [--models mono,det] | bench <mono|det|seg|roma> <판,…> | vit | maps ['이름=RECON_OPT[@RoMa];…'] | fig"
       echo "  판 예: ref · halfw · halfw+lowcopy · msda16+halfw · compile · trt · tfp8 · tnvfp4 · tint8 · bf16w · vitb · fast"; exit 2 ;;
  esac
}

cmd_docs() { python3 tools/docs-index.py; }

c="${1:-help}"; shift || true
case "$c" in
  help|-h|--help) cmd_help ;;
  status|scans|log|live|sim|sync|map|frame|thin|opt|orbit|video|pull|prescan|joints|demo|scan|test|docs) "cmd_$c" "$@" ;;
  *) echo "모르는 명령: $c"; cmd_help; exit 2 ;;
esac
