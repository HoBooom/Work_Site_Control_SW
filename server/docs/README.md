# 서버 개요

MIC-711D(Jetson)에서 도는 관제 서버다. 작업 상태의 기준을 들고, 카메라·비전 모델·로봇을 묶어 웹에 내보낸다. Python + FastAPI, 단일 프로세스(asyncio).

현재(2026-11-20): Mock 어댑터(vision·robot·camera)로 끝까지 동작한다. 관제 화면 L3 검사(`app.spec.ts`)를 Node Mock 서버와 같이 통과한다(ADR 0007). 실제 비전·로봇·카메라는 팀원 코드가 오면 `adapters/*_real.py`, `camera/device.py`에 붙인다.

2026-12-07: 판정이 `ok`·`fail`로 바뀌었고(재작업 없음), 불합격은 관리자의 현장 확인 대기로 쌓이며 연속 3건이면 그 로봇을 멈춘다. 작업마다 기록 묶음(에피소드)을 `data/episodes/`에 자동으로 남기고, 환경 값(`env/{source}`)과 모델 버전을 같이 적는다(ADR 0013). 분석·대시보드·학습은 연구실(Spark)에서 이 폴더를 읽어서 한다.

2026-11-30: 팔 로봇 한 대는 젯슨이 제어하고, 서버는 MQTT `arm/*`로 경로 승인·거부·진행·완료 확인만 한다(`adapters/arm_mqtt.py`, ADR 0011). 그 로봇의 영상·제안 경로도 팔이 보낸다. 젯슨 쪽 예시는 `tools/arm-bridge`. 실제 팔로 승인 → 실행은 아직 해 보지 않았다.

2026-12-07: 가상 팔(`sim/bridge.py`, ADR 0015)이 같은 `arm/*`로 붙는다. 서버 코드는 실물 팔과 같고 `--mock vision,camera`로 띄운다(`npm run dev -- sim`). 팔이 `arm/plan`에 `h_px_to_mm`(픽셀 → 작업판 mm)를 실으면 `ArmCamera.calibration`이 그것을 돌려줘 제안 경로가 작업판 위 제자리에 그려진다.

## 실행

```
uv sync --project server                    # 처음 한 번(server/.venv)
npm run dev                                 # 브로커 + 이 서버(Mock 어댑터) + 프론트
npm run server -- --site ship-block         # 서버만(브로커가 떠 있어야 한다). 옵션은 mock.md
npm run test:server                         # 단위 검사(pytest, tests/server/)
WELD_SERVER=python npx playwright test -c digital-twin/harness/playwright.config.ts app.spec.ts   # 관제 화면 검사를 이 서버로
```

구역 순찰(ADR 0053)로 띄우는 환경 값은 `server/adapters/arm_mqtt.py` 머리말에 있다: `WELD_CORNER_PATHS` · `WELD_CORNER_PREMAP=1` · `WELD_PATROL=1`(· `WELD_PATROL_AUTO` · `WELD_PATROL_SWEEP`).
이 맥에서는 `./x demo`가 그 값으로 서버를 띄우고 팔 자리에 가상 코너 팔(`sim/corner_arm.py`)을 붙인다.

## 책임

- 작업 상태 머신을 유일한 기준으로 관리한다
- 카메라를 독점하고 같은 프레임을 스트리밍과 추론에 넘긴다
- 웹의 명령을 검증해서 받아들이거나 거부한다
- 드래그 경로를 용접선으로 수렴시킨다
- 연결이 끊기거나 이상이 생기면 로봇을 멈춘다
- 작업 데이터를 저장한다. 작업마다 기록 묶음(제안·수정·승인 경로, 실행 영상·관절, 환경 값, 모델 버전, 판정)을 남긴다
- 불합격을 관리자의 현장 확인 대기로 쌓고, 이어지면 로봇을 멈춘다

## 외부와의 연결

| 채널 | 용도 |
| --- | --- |
| MQTT | 상태·명령·알람·메트릭 전부. 브로커는 개발 때 맥의 Mosquitto, 데모 때 Jetson. 환경 값 `env/{source}`도 여기로 받는다 |
| HTTP | 영상(`/stream/{cell}`: 실제 카메라는 MJPEG, Mock은 PNG 한 장), 멈춘 프레임(`/frames/{frame_id}`), `/health`, 작업 기록(`/api/tasks`), 불합격의 현장 확인(`/api/checks`, `POST /api/tasks/{task_id}/check`), API 문서(`/api/docs`), 웹 빌드 정적 서빙(`frontend/dist`가 있으면 `/`) |
| 어댑터 | 팀원의 비전 모델은 같은 프로세스에서 import. 젯슨 팔은 MQTT `arm/plan·frame·status`를 받고 `arm/decision·stop·result`를 보낸다(서버는 장치를 열지 않는다) |

기획서 초안의 WebSocket 채널은 MQTT로 바꾼다. 메시지 종류는 그대로이고 토픽으로 나뉠 뿐이다.

## 모듈

```
server/
├─ app/        __main__(시작점, 옵션), http(라우트), paths
├─ bus/        contracts(토픽 조립·스키마 검증), mqtt(셀별 연결 + LWT, 재접속 시 상태 재발행)
├─ task/       machine(상태 머신, 순수), service(명령 줄, 부수 효과 처리)
├─ camera/     frames(멈춘 프레임 보관), mjpeg, device(실제 카메라, OpenCV)
├─ snap/       livewire(확률 맵 수렴), geometry(호모그래피, 꺾은선)
├─ safety/     heartbeat 감시, scene(장면 변화)
├─ storage/    db(SQLite + PNG·NPY), episodes(작업 기록 묶음)
├─ metrics/    collector(추론 지연·신뢰도·외란)
├─ adapters/   base(인터페이스), vision_real, arm_mqtt(젯슨 팔: 로봇·카메라·비전을 MQTT arm/*로)
└─ mock/       camera, frames, vision, robot
```

의존 방향: `app → task → (camera, snap, safety, storage, adapters)`, 모두가 `bus`를 통해서만 밖으로 말한다. `task`는 MQTT를 직접 알지 못한다.

## 데이터 흐름

```
카메라 ─ camera ─┬─ MJPEG ───────────────────────────→ 웹
                 └─ adapters.vision.infer ─→ task ─ bus ─→ task/proposal
웹 cmd/approve ─→ bus ─ task(검증) ─ adapters.robot.execute
                              └─ bus ─→ task/state, task/progress, alarm
adapters.robot.get_joints ─ bus ─→ robot/state (10~20Hz)
```

## 핵심 규칙

- 상태 전이는 `task/`에서만 일어난다. 허용되지 않는 상태에서 온 명령은 거부하고 알람을 낸다.
- `task/state`는 retained로 발행한다. 웹이 새로 접속해도 현재 상태를 바로 받는다.
- 서버가 죽으면 브로커가 `status = offline`을 대신 발행한다(LWT).
- 웹 heartbeat가 끊기면 작업 중인 로봇을 pause한다.
- 추론은 매 프레임이 아니라 경로 제안이 필요할 때만 부른다.
- Mock과 실제 구현은 같은 인터페이스를 쓰고 실행 옵션으로 바꾼다.
- 둘러보기를 서지 않고 지나며 찍게 하려면(ADR 0032) `WELD_SCAN_MOTION=sweep`(사람이 누른 둘러보기까지) 또는 `WELD_RESCAN_MOTION=sweep`(스스로 다시 둘러볼 때만), 빠르기 `WELD_SCAN_SWEEP_DEG_S`(기본은 팔이 정한 15°/s). 기본은 stop이다(실물 검증 전).
- 대상이 사라졌다는 판단(`world/target` lost, ADR 0031)이 오면 서버가 사람 없이 다시 둘러보게 한다: 20초 안의 판단, 팔이 쉬고, 작업이 없거나 제안 중일 때만. 승인 대기 중이던 제안은 거두고, 그 지도의 이음선 경로는 더 들지 않는다. 연달아 두 번까지(`WELD_RESCAN_MAX`), 넘으면 알람 `TARGET_LOST`로 사람을 부른다. 줄은 `WELD_RESCAN_PRESET`(기본 refind 20곳), 끄기 `WELD_AUTO_RESCAN=0`. 코드 `task/service.py`의 `target_message`, `adapters/arm_mqtt.py`의 `target_lost`.

## 작업 순서

1. `bus/` + 스키마 검증, 빈 서버가 `status`를 발행 — 완료
2. `mock/` 세 개 + `camera/` MJPEG — 완료
3. `task/` 상태 머신 + 테스트(모든 전이와 거부 케이스) — 완료
4. 제안 → 승인 → 실행 → 완료 흐름을 Mock으로 끝까지 — 완료(L3)
5. `snap/` 경로 수렴 + 수정 흐름 — 완료
6. `safety/` (estop, heartbeat, 장면 변화) — 완료(장면 변화는 실제 카메라에서 확인 필요)
7. `storage/`, `metrics/` — 완료
9. 판정 ok·fail, 작업 기록 묶음, 환경 값(ADR 0013) — 완료(Mock). 실제 팔·센서로는 아직
8. `adapters/` 실제 구현 연결 — 자리만(팀원 코드 대기)

## 세부 문서

- [state-machine.md](state-machine.md) 상태와 전이 표
- [snap.md](snap.md) 수렴 알고리즘과 파라미터
- [safety.md](safety.md) 정지 조건
- [storage.md](storage.md) 저장 구조
- [mock.md](mock.md) 실행 옵션과 Mock 어댑터
