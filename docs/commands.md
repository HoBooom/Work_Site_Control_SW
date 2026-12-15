# 명령 모음

자주 쓰는 실험은 `./x`로 돌린다(`./x help`). 아래는 그 밑의 원래 명령이다. 더 긴 설명은 `docs/usage.md`.

## 실험 실행기 `./x`

```
./x help                 # 명령 목록
./x status               # MIC·Spark 서비스, 최근 둘러보기, 브로커 주소
./x sync                 # 맥의 reality/·tools/arm-bridge/ 코드를 Spark로(지우지 않는다)
./x scans                # Spark의 둘러보기 목록(최근 10)
./x map <scan> [옵션]    # Spark에서 지도 다시 계산(저장해 둔 모델 결과 사용) → 요약 + data/rebuild/<scan>.npz
./x map <scan> --publish # 위 + 화면(world·world/photo·world/splat)에 낸다. world/look·weld는 내지 않는다
./x frame [scan…]        # 지도 점을 프레임 실측과 견준다(표 + data/rebuild/frame-map.png). 화면의 각재는 지도 계산이 스스로 낸다(world.frame)
# 화면: http://localhost:5174/ = 작업 화면 · 로봇 트윈(왼쪽 패널에 인지 맵, ADR 0042) · /admin?view=prescan = 폰 영상 올려 사전 스캔 다시 만들기
./x demo                # 최종 시연(이 맥만으로, http://localhost:5173/, ADR 0050): 스스로 돌아봄 → 구역 하나 제안(바라보며 대기) → 승인·거부·다른 구역 → 용접 → 결과 → /admin
                        #   팔 · Spark 자리는 가상 코너 팔(sim/corner_arm.py: 실물 기록 재생). CORNER_ARGS="--scan-speed 1" · PATROL_AUTO=0(스스로 돌지 않음). npm run demo:corner도 같다
./x demo joints [떠 둔 화면]   # 예전 시연: 연결부 A·B·C 중 C 제안 → 승인 → 트윈의 스파이더 용접 → 완료 알림(http://localhost:5173/?snap=frame-demo, ADR 0043)
node tools/mock/record_demo.mjs   # ./x demo가 떠 있을 때: 제안 → 승인 → 용접 → 완료 → 합격을 1920×1080으로 녹화(data/demo/joint-demo.mp4)
./x prescan <영상> [--name 이름] [--scan latest] [--local-only]   # 폰 영상 → 사전 스캔 바탕(팔 지움, 우리 좌표). 현장 절차 docs/prescan-site.md
./x joints <녹화> [--loop]   # 녹화된 관절 기록을 화면에만 흘린다(팔 모델이 따라 움직이는지)
./x orbit [scan]         # 네 방법을 같은 둘러보기·같은 서라운드 길로 견주는 영상 셋(완성본 · 만들어지는 과정 · Ours 스플랫) → data/wm/orbit/
#   글씨 없는 판(편집용): orbit_compare.py final|progress|splat ... --clean [--loops 2] → data/wm/orbit/clean/ (방법마다 파일 하나씩도)
./x thin [scan] [몫,…]   # 시점을 덜어 내며(100,75,…,15%) 지도·프레임이 버티는지와 시간(ADR 0038)
./x opt <peak|profile|bench|vit|maps|fig>   # 모델 넷 빠르게 하기 실험(정밀도 · TensorRT · 코드 고침) → data/rebuild/opt/. 지도 계산에 켜기: RECON_OPT=half,msda
./x video <녹화> [도]    # 둘러보기 녹화 → 다시 돌리기 형식(기본 6°마다 = 약 108시점) → Spark로
./x scan [preset] [--record] [--stop]   # 실물 팔 둘러보기 신호(arm/scan). 팔이 움직인다: 물어본 뒤 보낸다
./x live                 # 실물 화면(맥 프론트 5174, MIC 브로커)
./x sim                  # 가상 팔 시연(./init.sh sim)
./x test [reality|sim|server|lab|all]
./x docs                 # 문서 지도(docs/INDEX.md)의 목차를 다시 만든다
```

기계 주소는 `infra/machines.env`(git 제외, 본보기 `infra/machines.env.example`)에서 읽는다.

## 원래 명령

디지털 트윈 M0~M5 완료(ADR 0003 이동 로봇, ADR 0004 MQTT). 지금 동작하는 명령:

```
./init.sh                                     # 한 번에: 도구 점검 + 의존성 설치(필요할 때만) + 포트 점검 + 아래 npm run dev
./init.sh --check                             # 점검만. 인자는 infra/dev.sh와 같다(./init.sh mock, LAN=1 ./init.sh …)
npm install                                   # 저장소 루트에서 한 번
uv sync --project server                      # 서버 가상환경(server/.venv) 한 번
npm run dev                                   # infra/dev.sh: 브로커(aedes, 1883/9001) + 관제 서버(server/, Mock 어댑터) + 프론트
npm run dev -- mock                           # 서버 대신 Node Mock 서버(tools/mock-server.mjs)
npm run dev -- play ship-block-weld           # 서버 대신 픽스처를 반복 재생
./init.sh sim                                 # 시연: 가상 팔이 훑기·지도·인식·레이저 추종(사이트 weld-lab, ADR 0015). npm run demo도 같다
LAN=1 npm run dev                             # 같은 네트워크의 태블릿에서 http://<맥 IP>:5173/ 로 연다
./init.sh edge 사용자@엣지주소                   # 실제 로봇 팔: MIC-711D로 보내 브로커·서버(infra/edge.sh)를 띄우고 맥 프론트를 붙인다. 팔은 MIC가 돌린다: 상주 서비스 weld-arm-bridge(tools/arm-bridge/install-service.sh)가 MQTT 신호를 받아 실행한다(ADR 0011)
npm run play -- <픽스처> [--speed 2]           # 픽스처 한 번 재생(브로커가 떠 있어야 한다)
npm run dev -w frontend                       # 프론트만(픽스처 트윈 랩)
npm run server -- --site ship-block           # 서버만(옵션 server/docs/mock.md)
npm run mock:env                              # 환경 값 Mock(날씨·현장 센서 → env/{source}). npm run dev가 함께 띄운다
npm run test:server                           # 서버 단위 검사(pytest)
uv sync --project lab                         # 연구실 서버 가상환경(lab/.venv) 한 번. ./init.sh가 함께 한다
LAB=fake npm run dev                          # 연구자 대시보드(/admin)를 가짜 기록(data/fake/episodes)으로. LAB=0이면 연구실 서버를 띄우지 않는다
npm run lab -- --episodes ../data/episodes    # 연구실 서버만(8091, 옵션 lab/docs/README.md). npm run lab:fake는 가짜 기록으로
npm run test:lab                              # 연구실 서버 단위 검사(pytest)
npm run test:sim                              # 가상 팔 검사(카메라 기하·지도·map 계약)
npm run test:reality                          # 실물 인식 검사(레이저·작업판·물체 덩어리·map 계약, 둘러보기 지도 1·2판과 팔 보정)
bash reality/spark.sh start                   # Spark에서: 실물 인식(live)·둘러보기 지도(world) 서비스(BROKER=<MIC>:1883). world는 지도 뒤에 보이는 모습 둘도 낸다(WORLD_LOOKS=photo,splat, ADR 0023). 화면은 맥 VITE_BROKER_URL=ws://<MIC>:9001 npm run dev -w frontend → /live
uv run --project lab python lab/analyze.py    # 일일 분석 보고서 → data/reports/
lab/pull-episodes.sh 사용자@MIC주소            # Spark에서: MIC의 작업 기록을 가져온다(지우지 않는다)
uv run --project sim python sim/make_model.py # 가상 팔·용접 장면 생성(먼저 sim/fetch_so101.py 한 번. 명령은 sim/docs/README.md)
digital-twin/harness/check.sh                 # 트윈·관제·서버 검사 L0~L4 (/twin-check)
digital-twin/harness/shot.sh "<랩 주소 인자>"   # 장면 한 장 (/twin-shot)
```
