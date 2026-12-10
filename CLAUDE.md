# welding-hitl

조선소·제조공장 용접 현장용 관제 SW. AI가 제안한 용접 경로를 사람이 3D 디지털 트윈 웹앱에서 승인·수정하고, 로봇이 실행한 뒤 결과를 확인한다.
스택: R3F(웹) + MQTT(상태·명령) + USD(3D 원본) + FastAPI(엣지 서버, MIC-711D). 개발은 맥에서 Mock으로 한다.

## 구획과 문서

전체 문서: `docs/overview.md`(개요), `docs/usage.md`(사용법), `docs/architecture.md`(아키텍처 위키). 실행·구조·상태가 바뀌면 이 셋도 맞춰 고친다.

작업 전에 해당 구획의 `docs/README.md`를 먼저 읽는다. 문서는 각 구획 폴더 안의 `docs/`에 둔다. 구획을 넘는 변경은 contracts부터 고친다.

개발 순서: 디지털 트윈이 먼저다. 기능명세는 `digital-twin/docs/spec.md`, 검증 방법은 `digital-twin/docs/harness.md`.

| 구획 | 폴더 | 문서 | 무엇을 다루나 |
| --- | --- | --- | --- |
| 공통 규약 | `contracts/` | `contracts/docs/README.md` | 토픽, 메시지 스키마, 좌표·단위. 모든 구획의 단일 기준 |
| 디지털 트윈 | `digital-twin/` | `digital-twin/docs/README.md` | USD 원본 에셋, 사이트 조립, GLB 변환, prim↔토픽 매핑 |
| 서버 | `server/` | `server/docs/README.md` | 작업 상태 머신, 카메라, 경로 수렴, 안전, 저장, 어댑터, Mock |
| 프론트 | `frontend/` | `frontend/docs/README.md` | 3D 씬, 사이드 패널, 알람, 수정 모드, 메트릭. 탭 줄로 잇는 현장 대시보드(`/field`, 태블릿)·연구자 대시보드(`/admin`, 맥북)(ADR 0026) |
| 가상 학습 환경 | `sim/` | `sim/docs/README.md` | 우리 팔(SO-101 + 레이저·카메라 끝단) MuJoCo 모델, 용접 장면과 이음선 정답, 닿는 범위(ADR 0012). 시연용 가상 팔 브리지·실시간 지도·이음선 인식 학습(ADR 0015, `sim/docs/demo.md`) |
| 실물 인식 | `reality/` | `reality/docs/README.md` | 실물 팔 카메라 영상 → 깊이 모델·레이저 배율·작업판·물체 덩어리 → `map`(phase live). Spark에서 돌고, 관제 화면 `/live`가 Tesla 화면처럼 그린다(ADR 0018) |
| 연구실 서버 | `lab/` | `lab/docs/README.md` | 현장에서 가져온 작업 기록(에피소드)을 읽어 연구자 대시보드 `/admin`에 낸다. 읽기 전용, Spark에서 돈다(ADR 0014) |
| 인프라·도구 | `infra/`, `tools/` | (각 폴더 README) | 브로커 설정, 실행 스크립트, 시나리오 재생기 |
| 결정 기록 | `docs/adr/` | `NNNN-제목.md` | 왜 그렇게 설계했는지 한 장씩 |

## 폴더 구조

```
contracts/      docs/ topics.md, schemas/*.json  → frontend 타입과 server 모델을 여기서 생성
digital-twin/   docs/ assets/ sites/ pipeline/ site-config/ fixtures/ harness/
server/         docs/ app/ bus/ task/ camera/ snap/ safety/ storage/ metrics/ adapters/ mock/
frontend/       docs/ src/(app/ bus/ store/ scene/ lab/ panel/ alarms/ metrics/ admin/ live/ field/ weldfx/) public/weld-fx/(미리 계산한 외란 시연)
lab/            docs/ app/(색인·HTTP) make_fake.py pull-episodes.sh
reality/        docs/(devlog.md, devlog/, img/) perceive.py pipeline.py depth.py live.py live_world.py eval_rewatch.py world.py recon.py recon_map.py photo.py splat.py looks.py weld_fx.py report.py devfig.py devfig_pose.py devfig_look.py devfig_chase.py chase_export.py chase_ff.py wm_bench.py wm_cosmos.py wm_transfer.py wm_artifixer.py wm_neoverse.py devfig_wm.py devfig_weldfx.py devfig_rewatch.py kinematics.py real_camera.json arm_calib.json spark.sh
sim/            docs/ arm/ model/(생성물) vendor/(받아 오는 공식 모델, git 제외)
infra/          mosquitto.conf, 실행 스크립트
tools/          시나리오 재생기, 토픽 모니터
data/           task별 저장물 (git 제외)
tests/          server/(상태 머신, 경로 수렴, 작업 기록) lab/(색인·거르기·HTTP) reality/(실물 인식 기하)
docs/           adr/ (구획을 넘는 설계 결정만)
```

## 지켜야 할 규칙

- 작업 상태의 기준은 서버다. 웹은 명령만 보내고, 화면은 서버가 보낸 상태를 받은 뒤에 바꾼다.
- 메시지 형식은 `contracts/schemas`에서만 고친다. frontend·server에 타입을 직접 쓰지 않는다.
- 팀원 코드(비전 모델, 로봇 제어)는 `server/adapters/` 안에서만 import한다.
- 새 기능은 Mock으로 먼저 끝까지 동작시킨 뒤 실제 구현을 붙인다.
- 단위: 길이 mm(작업판 좌표), 각도 deg, 시간 epoch ms, 영상 좌표는 원본 프레임 픽셀.
- 설계를 바꾸면 `docs/adr/`에 한 장 남긴다.
- 개발 기록은 큰 작업마다 새 파일로 쓴다(`reality/docs/devlog/날짜-제목.md`, 목록 `reality/docs/devlog/README.md`). 있던 기록 파일에 이어 쓰지 않는다.

## 실행 (맥, Mock)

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

프론트(서버 전): 기능명세 `frontend/docs/spec.md`, F0~F3 완료(ADR 0005, 화면 디자인 ADR 0006). F4는 메트릭·태블릿 기준 화면까지, 태블릿 사람 확인이 남았다.

화면: 실물 인식 `http://localhost:5173/live`(Tesla 화면처럼 실제 카메라가 본 세계, ADR 0018), 연구자 대시보드 `http://localhost:5173/admin`(연구실 서버 `lab/`, ADR 0014, 분석 `/admin?view=analysis`), 시연 `http://localhost:5173/?site=weld-lab`(`./init.sh sim`), 관제 `http://localhost:5173/`(기본 사이트 ship-block, 브로커·Mock 서버. 디자인 시안 Welding Control v3 + `frontend/DESIGN.md`, ADR 0006), 트윈 랩 `/lab`(픽스처) 또는 `/lab?site=ship-block&source=mqtt`(브로커), 로봇 랩 `/lab/robot`.

서버(ADR 0007): Python FastAPI, Mock 어댑터(vision·robot·camera)로 끝까지 동작하고 관제 L3를 Node Mock 서버와 같이 통과한다. 팔 로봇(팀원 5축 팔, github.com/nth0709/Adventech-Aiot `follow5.py`)은 젯슨이 제어하고, 서버는 MQTT `arm/*`로 경로 승인·거부·진행·완료 확인만 한다(ADR 0011, 젯슨 쪽 예시 `tools/arm-bridge`). 실제 팔로 승인 → 실행 확인이 남았다.

현장 데이터 → 모델 개선(ADR 0013): 판정은 `ok`·`fail`(재작업 없음, 불합격은 관리자 현장 확인 대기, 연속 3건이면 그 로봇 일시정지). 작업마다 기록 묶음을 `data/episodes/`에 남긴다(형식 `contracts/schemas/episode.schema.json`, 구성 `server/docs/storage.md`). 분석·대시보드·학습은 연구실(DGX Spark)에서 한다. 2단계 연구자 대시보드 완료(ADR 0014): 연구실 서버 `lab/`가 기록 폴더를 읽고, `/admin`에서 성공·false·확인 대기·그 밖의 신호로 나눠 보고, 한 건을 다시 보고, 불합격 건의 관리자 확인(원인 6종 + 메모)을 현장 서버에 적는다. 3단계 일일 분석 완료(ADR 0016): `/admin?view=analysis`와 `lab/analyze.py`(하루 보고서 `data/reports/`), 숫자는 코드가 세고 문장은 그 숫자만 옮긴다(로컬 모델은 선택, 숫자 검사). 남은 단계: 모델 버전·롤백, 학습 버튼. 대시보드·분석 화면의 L4 기준 이미지는 아직 없다(사람 승인 뒤 추가).

시연(ADR 0015): 가상 팔(`sim/bridge.py`, MuJoCo)이 실물과 같은 MQTT `arm/*`로 관제에 붙어 훑기 → 실시간 3D 지도(셀 토픽 `map`) → 이음선 인식 → 승인 → 레이저 추종을 되풀이한다. 시연 사이트 `weld-lab`(우리 팔 `so101-weld`, `sim/export_urdf.py`). 인식 모델은 Spark에서 가상 영상으로 학습(`sim/make_seam_data.py`, `sim/train_seam.py`)하고 MIC에서 TensorRT로 잰다(`sim/edge/bench_trt.py`). 깊이는 렌더러가 준다(실물은 다시점이 남았다). weld-lab 화면의 L4 기준 이미지는 사람 승인 뒤. 명령·결과는 `sim/docs/demo.md`, 발표 대본 `docs/demo.md`.

카메라 하나로 지도(ADR 0017): 지도 위 이음선 자리는 깊이 없이 여러 시점 투표로 찾고(팔 자세를 아니까. 보정한 팔에서 2.1~2.6mm), 깊이 모델은 화면용 지도에만 쓴다. Spark에서 실제 깊이 모델(DA3, MapAnything)을 돌려 보니 근접 거리 깊이를 3~7배 멀게 내고, 레이저 점·작업판으로 고쳐도 지도 이음선 4.3~18mm였다(실험 3). 추종 1mm 안에는 관절 0.2°·핸드-아이 0.5°/1mm 안이 필요(실험 1). 둘러보기 기록 `weld-scan/1`(`sim/scan.py`), 평가 `sim/eval_map.py`, 실험 `sim/exp_pose_noise.py`·`sim/exp_map_depth.py`, 실물 보정 계산 `sim/real_calib.py`. 작업 중에도 지도를 쌓아(`map`의 `tracking`·`age_s`·`camera`) 관제에서 '따라 보기'로 손목 카메라 뒤를 따라간다. 깊이 모델은 Spark에만 둔다(맥은 관제 서버로만: `bash sim/spark/depth.sh all` → 맥에서 `sim/spark/pull-results.sh`). 시연의 지도 이음선도 투표로 낸다(`sim/bridge.py --seam-source vote`, 기본). 남은 것: 실물 보정·둘러보기(팔 옆에서). 실험 기록 `sim/docs/map-experiments.md`.

실물 인식 화면(ADR 0018): MIC 브리지가 내는 팔 카메라 영상(`arm/frame`)을 Spark의 `reality/live.py`가 받아 한 장마다 세계를 세운다(MapAnything 깊이, 레이저 삼각측량 배율, 작업판 평면, 솟은 점 덩어리, 경로에 가장 가까운 것이 대상). 결과는 `map`(phase live, `objects`·`laser_spot_mm`·`scale_source`)이고, `/live`가 그린다. 용접할 자리는 제 색 점과 이음선, 주변 물체는 회색 덩어리, 우리 카메라와 레이저, 원본 영상, 지연. 실물에서 초당 2.6~3장, 지연 0.5~0.7초. 맥 Mock은 `--depth flat --feed`. 남은 것: 레이저-카메라 간격 실물 보정(지금 28mm 어림), 투표 지도와 합치기.

작업 전 둘러보기 지도(ADR 0019): `/live`의 '주변 둘러보기' → `cmd/scan` → 서버(팔이 쉴 때만) → `arm/scan` → MIC 브리지가 우리 서보 드라이버(`tools/arm-bridge/sts.py`, 팀원 코드 없이)로 팔을 19자세(가까운·먼 고리 밑동 ±90°, 위쪽 셋, 시작 자세로 돌아오기) 돌리며 `arm/view`(영상·보정한 관절 각·레이저 점)를 낸다(`arm_scan.py`, 10°씩·부하·레이저 근접 감시, 멈추면 되짚어 돌아간다). Spark `reality/world.py`가 관절 자세(0점 `tools/arm-bridge/joint_calib.json`, 사슬 `reality/arm_chain.json`)와 시점별 깊이(작업대로 배율, 시점 수·빛줄기로 깎기)로 주변 지도 `world`(retained)를 내고 `/live`가 바탕으로 그린다. Mock: `./init.sh sim` + `uv run --project sim python reality/world.py --broker localhost --site weld-lab`(가상 팔이 둘레 물체 셋을 둔다). Spark: `BROKER=<MIC>:1883 bash reality/spark.sh start world`. 결과: 렌더러 깊이로 물체 25mm 안, 실제 깊이 모델로는 가까운 작업물·원기둥 30mm 안(먼 물체는 놓친다). 실물 첫 둘러보기(6/19장에서 끊김)를 따져 고쳤다: 실물 카메라는 광축 둘레로 180° 돌아 달렸고(`reality/real_camera.json`), 실물 지도는 모든 시점을 관절 자세와 함께 한 번에 넣는 `mapanything-mv` + 작업대 기울기·배율 맞추기로 만든다(점 194 → 5,429, 연결핀 높이 38~48mm). 실패 화면 모음 `world.py --replay … --report`, 개발 기록 `reality/docs/devlog.md`. 실물 19장 둘러보기 완주(2026-12-08 밤, 처음·끝 0.2mm): `/live`에 주변 지도(점 15,349, 대상 핀 39mm). 먼 고리는 작업대 너머 바닥·의자 면을 작업대로 잡아서, 이 둘러보기의 작업대 비율(모델 거리 ÷ 카메라 높이, 실물 약 1.85) 둘레 면만 고른다. 다시 계산해 화면에 내기 `world.py --replay data/scans/<id> --depth mapanything-mv --broker <MIC>:1883 --publish`. 남은 것: 시점끼리 핀 약 35mm 어긋남(핀이 세 조각), 체커보드 K 보정(사람).

둘러보기 지도 2판(ADR 0020): 사용자가 1판을 실패로 판정했다(같은 59장에서 물체 높이 190~214mm, 대상 못 찾음). 원인은 깊이 모델 하나에 길이·자세·모양을 다 맡긴 것. 2판은 일을 나눈다: 둘러보기 59장(가까운·가운데·먼 고리, 밑동 10°마다. 예전 19장은 preset `sparse`) → RoMa v2 대응점 → 팔 보정(관절 자세 + 에피폴라 오차 + '작업대 = 높이 0', 장착·초점거리·렌즈 휨 8개만. 관절 0점은 풀지 않는다) → 삼각측량(길이는 팔 링크에서) → MoGe-2로 빈 곳 채우기(영상을 바로 세워 넣고, 삼각측량에 맞추고, 평평한 곳은 작업대에 붙인다) → MM-Grounding-DINO + SAM 2.1로 물체 이름표(세 시점 넘게 본 것만, 3D에서 합친다). 코드 `reality/recon.py`·`reality/recon_map.py`, 보정 값 `reality/arm_calib.json`, Spark 기본 `WORLD_DEPTH=recon`(1판은 `mapanything-mv`), 맥 Mock `world.py --depth recon-sim`. 계약: `map.objects[].label`·`seen_views`, `scale_source: arm`, `arm/status`·`arm/view`의 `laser`(`on`·`off`·`always_on`). 실물 결과: 에피폴라 25px → 1.1px, 작업대 기울기 0.5°·높이 0.6mm, 연결핀 44mm(실제 43~49mm)·7시점, 의자·전선 이름표, 흰 종이 평평. 레이저는 둘러보기 때 끄고 용접 때 켜게 했지만(`tools/arm-bridge/laser.py`) 실물은 Mega가 답하지 않고 레이저가 상시 전원이라 `always_on`이다(배선은 사람 손). 남은 것: 레이저 배선, 밑동에서 350mm보다 먼 작업대 높이(−14~+17mm, 점 9.5%가 12~30mm 아래), 낮고 무늬 없는 물체, 체커보드 K. 기록 `reality/docs/devlog.md`의 '지도 2판'.

둘러보기 지도 다듬기(ADR 0021): 사용자 요청(틀린 이름, 윤곽 안 깊이, 테슬라 화면 같은 흰 형태와 안개, 속도)으로 2판을 다듬었다. 맞추기를 세 겹으로(화면 전체 → 깊이가 끊긴 면마다 `align_segments` → 윤곽마다 `refine_in_mask`), 작업대는 조각에 면을 맞춰 판정하고(`table_snap`: 모델 법선을 작업대 법선과 바로 견주지 않는다) 느린 휨을 재서 뺀다(`table_surface`). 이름은 구문마다 점수를 내 시점들이 투표하고, 몫 55%에 못 미치면 비운다. 물체 모양은 4mm 높이 격자로 계약에 싣는다(`map.objects[].shape`, 10mm보다 낮은 종이는 화면에 안 낸다). 모델 일은 둘러보는 동안 뒤에서 돌려 끝난 뒤 지도까지 150초 → 13초. `/live`는 흰 덩어리·파란 대상·옅은 바닥 무늬·안개(0.38~0.54m)·그림자로 그린다. 실물 넷에서 같은 숫자: 책상 끝 시점의 책상 −59 → +1~4mm, 가까운 고리 작업대 붙은 몫 22 → 60%, 재단기는 이름 없음, 핀 40~41mm·9~10시점. 다시 돌리기 `world.py --replay … --cache`(14초), 개발 기록 그림 `reality/devfig.py`. 개발 기록은 처리된 영상 → 구조 → 그림 + 데이터 시트 → 해석 순서로 쓴다(`reality/docs/devlog.md`의 '지도 다듬기'). 남은 것: 밑동 350mm 너머 작업대(±3mm 안 24~43%), 핀의 둥근 등(꼭대기 3mm 낮음), 이름 없는 덩어리 11~14개, 레이저는 상시 켜짐 그대로(사용자 결정).

둘러보기 지도, 시점마다 자세 다듬기(ADR 0022): 사용자 요청("둘다 고쳐": 350mm 너머 작업대, 핀의 둥근 등). 원인을 다시 재니 둘 다 앞의 가설과 달랐다. 먼 작업대는 시차 부족이 아니라 쌍마다 통째로 −7~+10mm 떠 있었고(쌍 안은 3mm) = 시점마다의 자세 오차(서보 유격·처짐, 0.3°·1.6mm쯤)였다. 핀이 낮은 것은 작업대 휨 면이 핀 옆 칸막이 받침에 들려 2.8mm를 뺀 탓이었다. '재단기'라 부르던 것은 책상 칸막이고 그 밑의 검은 전선 홈은 실제로 책상보다 낮다(지표는 맨 책상 부채꼴로 잰다). 고친 것: 시점마다 6개 값을 더 푼다(`recon.refine_views`: 에피폴라 + '작업대 대응점 = 높이 0' + '레이저 점 = 작업대 위', 관절 자세에서 0.5°·3mm로 묶음, 지도 구역 안의 대응점만, 물체 픽셀은 작업대 후보에서 뺌), 레이저 줄기를 그 둘러보기로 스스로 보정(`fit_beam`, 간격 29.9~31.1mm. 어림값은 28mm), 휨은 물체 픽셀의 점을 빼고 재고, 물체 모양은 윤곽 안 삼각측량 점으로(`ReconWorld._shape`). 팔 동작은 그대로다. 풀이는 BLAS 한 스레드로(Spark 20코어에 나누면 6.3초, 한 스레드 1.8초). 실물 다섯: 맨 책상 350~520mm ±3mm 안 53~69% → 95~99%, 안 쓴 검증 쌍의 작업대 높이 3.0~4.0 → 1.1~1.9mm, 에피폴라 1.1 → 0.5px, 핀 등 평균 38.9 → 42.5mm(실제 42.7), 끝난 뒤 지도까지 13.4 → 16.4초(온라인 6번). 그림·표 `reality/devfig_pose.py` → `reality/docs/img/v4/`, 개발 기록 `reality/docs/devlog.md`의 '먼 작업대와 핀의 둥근 등'. 남은 것: 핀 높이가 둘러보기마다 39.7~44.4mm로 흩어짐(가까운 시점은 흰 종이라 높이 근거가 레이저 점 하나), 핀 둘레로 번진 채운 점, 450mm 너머 쌍마다 ±3mm 안 61%, `live.py`는 아직 레이저 간격 28mm 어림.

둘러보기 지도의 보이는 모습 두 안(ADR 0023): 사용자 요청(인식은 그대로 두고 화면을 실제처럼, 두 안을 모두 만들어 결과를 보고 채택). `world` 뒤에 뒤쪽 스레드(`reality/looks.py`)가 둘을 만들어 따로 낸다(retained, `map_id`로 짝짓기). **A 사진 입히기**(`reality/photo.py` → `world/photo`): 인식한 윗면(작업대 0 + 물체 높이 격자)의 1mm 칸마다 그 칸을 본 시점의 색(깊이로 가림 판정, 무게⁴, 시점 밝기 배율, 같은 종류끼리만 메우고 메운 몫을 알림). numpy 4초, 0.1MB. **B 가우시안 스플랫**(`reality/splat.py` → `world/splat`, gsplat 1.5.3은 Spark `~/env_depth`에만): 지도 점에서 시작, 자세 고정, 삼각측량 깊이를 정답으로, 구역 밖은 '비어야 함', 시점 밝기 배율, 바늘 누르기, 2000걸음 40초, 약 9만 5천 개·4MB(`splat32`: 하나 32바이트). `/live` 오른쪽 아래 '보이는 모습'(인식 그대로 · 사진 입히기 · 스플랫, `?look=photo|splat`, `?view=top|free`. `frontend/src/live/live-look.ts`·`LiveLook3D.tsx`). 대상·이음선·높이 숫자는 어느 모습에서나 인식 값이다. 실물 셋에서 남겨 둔 시점(여덟마다 하나, 두 안이 모두 그린 픽셀): A 25.1dB · B 27.8~28.1dB. B는 둘러보지 않은 각도(바로 위·낮게)에서 얼룩지고 형태가 인식과 2.3~6.4mm 어긋난다. A는 물체 옆면이 평균 색이고 본 칸 48%·메운 칸 9%. 그림·표 `reality/devfig_look.py` → `reality/docs/img/v5/`, 개발 기록 `reality/docs/devlog/2026-12-09-보이는-모습-두-안.md`. 다시 만들기 `world.py --replay data/scans/<id> --depth recon --cache --looks photo,splat --broker <MIC>:1883 --publish`. 함께 고친 것: MIC 카메라가 멈추면 팀원 `Camera.read()`가 마지막 영상을 계속 돌려줘 둘러보기 7번이 같은 한 장 59시점으로 나갔다. 브리지는 번호가 오른 영상만 받고, 새 영상이 없으면 팔을 움직이지 않고, 6초 멈추면 스스로 끝나 서비스가 다시 띄운다(`tools/arm-bridge/README.md`). 남은 것: **채택(사용자)**, A의 물체 옆면·네모난 대상, B의 안 본 각도 얼룩·태블릿 속도·4MB, 스플랫 점박이 원인은 가설.

뒤 위에서 보는 혼합 장면(ADR 0024): 사용자 판단("테슬라처럼 팔을 위에서 바라보는 느낌이 아니다")으로 2026년 방법을 조사하고(`reports/2026 스플랫 새 시점 합성 조사.md`) 시험 0~8번을 모두 만들어 쟀다. **평가**(`reality/devfig_chase.py`): 여덟마다 하나(보간) 대신 먼 고리·부채꼴·높은 줄을 통째로 빼고, 배운 시점 둘 이상이 본 자리에서만 잰다. 정답 사진이 없는 뒤 위 시점은 인식한 지도와 견준다(구멍·형태 차이·책상에서 뜸·둘러보기가 받치는 몫). 전 스플랫은 보간 24.6 → 먼 고리 21.7 · 부채꼴 20.5dB. **스플랫 손질**(`looks.SPLAT_OPTS`, `splat.dense_init`): 시점마다의 깊이에서 촘촘히 시작(2.5mm 칸, 납작한 원판 11만 개), 늘리기 끔 → 24.0 · 22.1 · 21.0dB, 뒤 위 형태 3.5 → 1.7mm, 3.2MB·46초. **화면**: `/live?look=hybrid`(깔개·안개 + 스플랫 + 인식한 형태 + 우리 팔 URDF, `frontend/src/live/live-hybrid.ts`·`live-arm.ts`·`LiveHybrid3D.tsx`), `?view=chase`(팔 뒤 위. 손목 따라 보기는 `?view=follow`), 책상은 스플랫이 맡고 `?desk=photo`로 견준다(높은 줄 사진으로 잰 화면: 스플랫 25.3dB · 사진 책상 20.9dB). 렌더러는 Spark(`@sparkjsdev/spark` 2.4.0, 한 번의 정렬·깊이 검사, `splat32` 그대로). **둘러보기**: `preset: chase` = 59장 + 높은 줄 10장(책상 위 296mm), `outer_pan_deg`로 먼 고리·높은 줄의 밑동 범위(서버 `WELD_SCAN_PRESET`·`WELD_SCAN_OUTER_PAN`). 실물 60장 완주, 받치는 몫은 +0.4~0.8%p뿐이라 기본은 `around` 그대로다. **재 보고 버린 것**: 한 걸음 보정기(Difix3D+·Fixer: 뒤 위에서 참조 사진의 방을 지어 넣음), 물체 뒷면(TripoSG: 캡슐 도형보다 못함), 한 번에 내는 모델(ReSplat: +0.5dB, 형태는 나쁨). 개발 기록 `reality/docs/devlog/2026-12-09-뒤-위에서-보는-혼합-장면.md`, 보고서 `reports/2026 혼합 장면 최종 보고.md`. 남은 것: **채택(사용자: 혼합을 기본으로 할지)**, 화면 아래 절반은 본 적 없는 곳(팔 밖 카메라가 있어야 한다), 팔 자세는 맞춘 값, 태블릿 속도, 하네스 L4 기준 이미지 12장이 앞선 커밋의 카메라 변경 뒤로 어긋나 있다(사람 승인 뒤 갱신).

월드 모델 접목(ADR 0025): 사용자 요청("월드 모델도 2026년 버전들로 조사하고 실험, 완성까지")으로 자율주행·드론·로봇 월드 모델을 조사하고(`reports/2026 월드 모델 접목 조사.md`) 재 봤다. 결론: **둘러보기 지도가 우리의 월드 모델**이다. 평가 틀 `reality/wm_bench.py`(먼 고리·높은 줄을 통째로 빼고 첫 장 = 문맥, 카메라 자세 = 행동, 실제 영상 = 정답. 기준선 copy·warp·지도, 바깥 모델은 `--export` → `--pred`). 출처를 계약에 싣는다: `world/photo.support_png`(255 셋 넘게 봄 · 192 한두 시점 · 128 메움 · 64 생성 · 0 못 봄)·`seen3_pct`·`generated_pct`(`photo.support_grid`). `/live`의 '출처 표시'(`?trust=1`, 빗금 겹 + 범례)와 '작업 자세'(`?preview=1`, 대상 위 8cm로 갈 팔을 파랗게 비침, `live-arm.approachPose`) · 보기 '미리 보기'(`?view=preview`, 그 손목 카메라 자리에서 지도를 그림). 명령은 보내지 않는다. 실물 다섯 에피소드: 지도 그림은 셋 넘게 본 곳이 못 본 곳보다 3.8~4.9dB 낫다(23.2~25.7 vs 18.8~21.9dB). Cosmos3-Edge(camera_pose 9D, 가드레일 끔, Spark `~/env_cosmos`, 16장 3~4초)는 학습 없이 9.9~12.9dB = 첫 장 그대로(10.1~10.7)와 같고 지도(23.0~25.3)보다 12~15dB 낮아 버렸다(행동은 읽지만 방향 일치 cos 0.0~0.3, 두 묶음부터 손·다른 방을 지어냄). 그림 `reality/devfig_wm.py` → `reality/docs/img/v8/`, 개발 기록 `reality/docs/devlog/2026-12-09-월드-모델-접목.md`. 지도 그림을 고치는 생성 모델 둘도 재고 버렸다: Sim-Transfer 흐림(`reality/wm_transfer.py`, Spark cosmos-framework 환경) 셋 넘게 본 책상 21.2~22.7dB · 윤곽 7.2~11.5dB(다른 방을 지음), ArtiFixer 1.3B(`reality/wm_artifixer.py`, `~/env_af`, 장면은 `wm_bench.py --export … --artifixer`) 22.2~23.6dB에 위쪽은 흰 벽. 지도는 23.2~25.7dB. 남은 것: FixAnything(받아 둠, 재지 않음), 우리 팔로 미세 조정하려면 연속 영상 + 자세 기록이 먼저. NeoVerse(재구성 → 생성)도 재고 버렸다(`reality/wm_neoverse.py`, Spark `~/env_neo`): 한 장이면 로봇 팔·다른 사무실을 지어내고(8.4~14.4dB), 실제 영상 17장 + 우리 자세 사전 정보로도 15.1~18.1dB(스스로 추정한 자세가 1.0~3.1° 어긋나 두 겹). 기록 `reality/docs/devlog/2026-12-10-NeoVerse-4D-월드-모델.md`.

현장·연구자 대시보드(ADR 0026): 사용자 요청(현장관리자용 태블릿 대시보드, 연구자용 맥북 대시보드, 실물 주변 인식을 현장 화면에 올리기, 시연 시스템은 그대로, 탭으로 오가기). 모든 화면 위에 탭 줄(`frontend/src/app/ModeNav.tsx`): **현장 대시보드** = 작업 화면 `/field`(실물 인식 위의 다섯 단계·카드·승인·결과·둘러보기·긴급정지, `frontend/src/field/`) · 로봇 트윈 `/`. **연구자 대시보드** = 실시간 디버그 `/admin?view=debug`(흐름도·토픽 표·인식 요약) · 작업 기록 · 분석 · 개발 기록 `/admin?view=devlog`(개발 기록·보고서·ADR, 그림은 개발 서버만) · 인식 실험 `/live`. `/live`와 `/field`는 같은 피드 훅(`frontend/src/live/use-live-feed.ts`). 시연은 `/field?site=weld-lab`(띠가 '시연 · 가상 팔'). 계약은 그대로. 확인: 가상 팔로 승인 → 추종 → 결과 확인까지 단계가 바뀜, 브라우저 검사 L3 42개·단위 177개 통과. 남은 것: 태블릿 실물 확인(사람), 관제(`/`) 머리가 탭 줄로 바뀌어 L4 기준 이미지가 더 어긋남(사람 승인 뒤 갱신).

용접 외란과 지도 복원(ADR 0027): 사용자 요청(HDR-NSFF처럼 아크광·연기를 가상으로 입히고 개선하는 모습, "네 단계 모두"). 실물 팔은 레이저라 아크·연기가 없어, `reality/weld_fx.py`가 둘러보기의 깊이·자세·지도로 3D 외란을 입힌다(아크 점광원·법선·거리²·핀 그림자·번짐, 연기 밀도장 행진·앞 산란, 불꽃, 자동 노출·잡음, 짧은·긴 노출 두 장). 깨끗한 원본이 정답이다. 되살리기는 영상만 보정 · 지도로 복원(그 시점을 빼고 배운 스플랫으로 빛·노출 배율을 두 크기로 재서 나누고, 연기·포화·어둠 잡음만 지도로 메움) · 노출 둘 + 지도 · 지도 그림만. 재는 자는 PSNR + 이음선 경계(대상 핀 밑동 둘레가 0.5mm 안에 남은 몫). 실물 셋(시점 20), 보통 세기: 외란 그대로 13.8dB · 36% → 노출 둘 + 지도 24.2dB · 50%, 지도 그림만 24.4dB · 27%(곱지만 경계를 잃는다), 영상만 보정 11.6dB · 34%. 세게는 모두 24~28%. 유도 필터식 복원은 PSNR −3dB로 버렸다. 화면: 현장 `/field`의 '용접 외란 시연'(원본·용접 중·영상만 보정·지도로 복원 + 세기 + 숫자 둘), 연구자 `/admin?view=weldfx`(탭 '용접 외란'), 자료는 미리 계산한 `frontend/public/weld-fx/`(계약 그대로). 그림 `reality/devfig_weldfx.py` → `reality/docs/img/v9/`, 개발 기록 `reality/docs/devlog/2026-12-10-용접-외란과-지도-복원.md`. 남은 것: 실제 용접 영상으로 세기 맞추기, MIC 카메라 노출 번갈아 찍기(가정), 세게의 이음선, 시연 가상 팔의 2D 외란을 3D 생성기로 바꾸기.

화각 칸 다시 보기와 지도 바뀜(ADR 0028): 사용자 요청("월드 모델을 한번 구축해 놓고 현장 변화를 인지하지 못한다. 카메라 화각만 컬러로, 그 밖은 월드 구축 뒤 회색, 실시간으로 보는 영역은 반영", "끝까지"). Spark `reality/live.py`가 장마다 `reality/live_world.py`로 계산해 새 토픽 `world/live`(retained)를 낸다: 카메라 자세(관절 각 → 둘러보기 시작 자세, 그때 영상 `000.jpg`와 닮음 검사 → 가상 팔은 `arm/depth`의 진짜 자세), world 물체 높이 격자 위로 빛줄기 행진한 지도 깊이에 모델 깊이를 맞추고(배율 하나 → 화면 4×3 조각마다), 칸(4mm)마다 지금 높이·색을 잰다. 지도보다 솟음·꺼짐이 3장 연달으면 바뀜(`changes`: added·removed, 카메라가 떠나도 남음), 기준은 max(15mm, 2.5 × 그 장의 높이 오차 중앙값), 오차가 15mm를 넘는 장은 판단을 쉰다(`stats.judged`). 없어짐은 물체 단위(확정 칸의 60%). 화면 `/live`·`/field`: 지도(점·사진·스플랫)는 회색, 화각 칸만 지금 색을 입힌 높이 격자, 새로 생김 주황 덩어리·없어짐 빨간 점선과 이름표, 없어진 world 물체는 감춘다('실시간 화각' 단추, `?fov=0` 끔. `frontend/src/live/live-rewatch.ts`). Mock: 가상 팔이 `arm/depth`(렌더러 깊이 + 자세)를 내고 둘러보기 뒤 원기둥을 옮긴다(`SIM_ARGS="--change-after-scan 25" ./init.sh sim` + `world.py --depth recon-sim` + `live.py --depth sim`) → 새로 생김 70mm·없어짐 50mm. 실물 평가 `reality/eval_rewatch.py`(Spark, 지도를 일부러 고침): 둘러보기 셋 172장에서 가짜 상자 40mm 9/9(자리 0~4.5mm), 지도 그대로의 거짓 경보 8.3만~16.8만 → 1.6만~2.5만 mm²(대부분 핀 둘레로 번진 지도 칸과 밑동 앞 300~340mm의 되풀이되는 덩어리), 판단한 장 47~56%, 장면 190~220ms. 그림 `reality/devfig_rewatch.py` → `reality/docs/img/v10/`, 개발 기록 `reality/docs/devlog/2026-12-10-화각-칸-다시-보기.md`. Spark 서비스는 새 코드로 다시 띄웠다(실물 팔이 선 찾는 중이라 `pose_mismatch`, 칸을 고치지 않는 게 바른 동작). 남은 것: 실물 팔이 일하는 동안의 관절 각(브리지가 이미 읽는 값만), 지도의 번진 핀 둘레, 새로 생김의 실물 시험(사람이 물체를 놓는다), 색만 바뀐 것.
