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
| 프론트 | `frontend/` | `frontend/docs/README.md` | 3D 씬, 사이드 패널, 알람, 수정 모드, 메트릭 |
| 가상 학습 환경 | `sim/` | `sim/docs/README.md` | 우리 팔(SO-101 + 레이저·카메라 끝단) MuJoCo 모델, 용접 장면과 이음선 정답, 닿는 범위(ADR 0012). 시연용 가상 팔 브리지·실시간 지도·이음선 인식 학습(ADR 0015, `sim/docs/demo.md`) |
| 연구실 서버 | `lab/` | `lab/docs/README.md` | 현장에서 가져온 작업 기록(에피소드)을 읽어 연구자 대시보드 `/admin`에 낸다. 읽기 전용, Spark에서 돈다(ADR 0014) |
| 인프라·도구 | `infra/`, `tools/` | (각 폴더 README) | 브로커 설정, 실행 스크립트, 시나리오 재생기 |
| 결정 기록 | `docs/adr/` | `NNNN-제목.md` | 왜 그렇게 설계했는지 한 장씩 |

## 폴더 구조

```
contracts/      docs/ topics.md, schemas/*.json  → frontend 타입과 server 모델을 여기서 생성
digital-twin/   docs/ assets/ sites/ pipeline/ site-config/ fixtures/ harness/
server/         docs/ app/ bus/ task/ camera/ snap/ safety/ storage/ metrics/ adapters/ mock/
frontend/       docs/ src/(app/ bus/ store/ scene/ lab/ panel/ alarms/ metrics/ admin/)
lab/            docs/ app/(색인·HTTP) make_fake.py pull-episodes.sh
sim/            docs/ arm/ model/(생성물) vendor/(받아 오는 공식 모델, git 제외)
infra/          mosquitto.conf, 실행 스크립트
tools/          시나리오 재생기, 토픽 모니터
data/           task별 저장물 (git 제외)
tests/          server/(상태 머신, 경로 수렴, 작업 기록) lab/(색인·거르기·HTTP)
docs/           adr/ (구획을 넘는 설계 결정만)
```

## 지켜야 할 규칙

- 작업 상태의 기준은 서버다. 웹은 명령만 보내고, 화면은 서버가 보낸 상태를 받은 뒤에 바꾼다.
- 메시지 형식은 `contracts/schemas`에서만 고친다. frontend·server에 타입을 직접 쓰지 않는다.
- 팀원 코드(비전 모델, 로봇 제어)는 `server/adapters/` 안에서만 import한다.
- 새 기능은 Mock으로 먼저 끝까지 동작시킨 뒤 실제 구현을 붙인다.
- 단위: 길이 mm(작업판 좌표), 각도 deg, 시간 epoch ms, 영상 좌표는 원본 프레임 픽셀.
- 설계를 바꾸면 `docs/adr/`에 한 장 남긴다.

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
uv run --project lab python lab/analyze.py    # 일일 분석 보고서 → data/reports/
lab/pull-episodes.sh 사용자@MIC주소            # Spark에서: MIC의 작업 기록을 가져온다(지우지 않는다)
uv run --project sim python sim/make_model.py # 가상 팔·용접 장면 생성(먼저 sim/fetch_so101.py 한 번. 명령은 sim/docs/README.md)
digital-twin/harness/check.sh                 # 트윈·관제·서버 검사 L0~L4 (/twin-check)
digital-twin/harness/shot.sh "<랩 주소 인자>"   # 장면 한 장 (/twin-shot)
```

프론트(서버 전): 기능명세 `frontend/docs/spec.md`, F0~F3 완료(ADR 0005, 화면 디자인 ADR 0006). F4는 메트릭·태블릿 기준 화면까지, 태블릿 사람 확인이 남았다.

화면: 연구자 대시보드 `http://localhost:5173/admin`(연구실 서버 `lab/`, ADR 0014, 분석 `/admin?view=analysis`), 시연 `http://localhost:5173/?site=weld-lab`(`./init.sh sim`), 관제 `http://localhost:5173/`(기본 사이트 ship-block, 브로커·Mock 서버. 디자인 시안 Welding Control v3 + `frontend/DESIGN.md`, ADR 0006), 트윈 랩 `/lab`(픽스처) 또는 `/lab?site=ship-block&source=mqtt`(브로커), 로봇 랩 `/lab/robot`.

서버(ADR 0007): Python FastAPI, Mock 어댑터(vision·robot·camera)로 끝까지 동작하고 관제 L3를 Node Mock 서버와 같이 통과한다. 팔 로봇(팀원 5축 팔, github.com/nth0709/Adventech-Aiot `follow5.py`)은 젯슨이 제어하고, 서버는 MQTT `arm/*`로 경로 승인·거부·진행·완료 확인만 한다(ADR 0011, 젯슨 쪽 예시 `tools/arm-bridge`). 실제 팔로 승인 → 실행 확인이 남았다.

현장 데이터 → 모델 개선(ADR 0013): 판정은 `ok`·`fail`(재작업 없음, 불합격은 관리자 현장 확인 대기, 연속 3건이면 그 로봇 일시정지). 작업마다 기록 묶음을 `data/episodes/`에 남긴다(형식 `contracts/schemas/episode.schema.json`, 구성 `server/docs/storage.md`). 분석·대시보드·학습은 연구실(DGX Spark)에서 한다. 2단계 연구자 대시보드 완료(ADR 0014): 연구실 서버 `lab/`가 기록 폴더를 읽고, `/admin`에서 성공·false·확인 대기·그 밖의 신호로 나눠 보고, 한 건을 다시 보고, 불합격 건의 관리자 확인(원인 6종 + 메모)을 현장 서버에 적는다. 3단계 일일 분석 완료(ADR 0016): `/admin?view=analysis`와 `lab/analyze.py`(하루 보고서 `data/reports/`), 숫자는 코드가 세고 문장은 그 숫자만 옮긴다(로컬 모델은 선택, 숫자 검사). 남은 단계: 모델 버전·롤백, 학습 버튼. 대시보드·분석 화면의 L4 기준 이미지는 아직 없다(사람 승인 뒤 추가).

시연(ADR 0015): 가상 팔(`sim/bridge.py`, MuJoCo)이 실물과 같은 MQTT `arm/*`로 관제에 붙어 훑기 → 실시간 3D 지도(셀 토픽 `map`) → 이음선 인식 → 승인 → 레이저 추종을 되풀이한다. 시연 사이트 `weld-lab`(우리 팔 `so101-weld`, `sim/export_urdf.py`). 인식 모델은 Spark에서 가상 영상으로 학습(`sim/make_seam_data.py`, `sim/train_seam.py`)하고 MIC에서 TensorRT로 잰다(`sim/edge/bench_trt.py`). 깊이는 렌더러가 준다(실물은 다시점이 남았다). weld-lab 화면의 L4 기준 이미지는 사람 승인 뒤. 명령·결과는 `sim/docs/demo.md`, 발표 대본 `docs/demo.md`.

카메라 하나로 지도(ADR 0017): 지도 위 이음선 자리는 깊이 없이 여러 시점 투표로 찾고(팔 자세를 아니까. 보정한 팔에서 2.1~2.6mm), 깊이 모델은 화면용 지도에만 쓴다. Spark에서 실제 깊이 모델(DA3, MapAnything)을 돌려 보니 근접 거리 깊이를 3~7배 멀게 내고, 레이저 점·작업판으로 고쳐도 지도 이음선 4.3~18mm였다(실험 3). 추종 1mm 안에는 관절 0.2°·핸드-아이 0.5°/1mm 안이 필요(실험 1). 둘러보기 기록 `weld-scan/1`(`sim/scan.py`), 평가 `sim/eval_map.py`, 실험 `sim/exp_pose_noise.py`·`sim/exp_map_depth.py`, 실물 보정 계산 `sim/real_calib.py`. 작업 중에도 지도를 쌓아(`map`의 `tracking`·`age_s`·`camera`) 관제에서 '따라 보기'로 손목 카메라 뒤를 따라간다. 깊이 모델은 Spark에만 둔다(맥은 관제 서버로만: `bash sim/spark/depth.sh all` → 맥에서 `sim/spark/pull-results.sh`). 시연의 지도 이음선도 투표로 낸다(`sim/bridge.py --seam-source vote`, 기본). 남은 것: 실물 보정·둘러보기(팔 옆에서). 실험 기록 `sim/docs/map-experiments.md`.
