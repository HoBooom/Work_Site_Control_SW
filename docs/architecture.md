# 아키텍처 위키

> 시스템이 어떻게 짜여 있고 왜 그렇게 정했는지를 한곳에 모았다. 각 절 끝의 **코드**·**상세** 링크로 근거를 따라갈 수 있다.
> 무엇을 만드는지는 [overview.md](overview.md), 실행은 [usage.md](usage.md).

목차

1. [전체 그림](#1-전체-그림)
2. [설계 원칙](#2-설계-원칙)
3. [저장소 구조](#3-저장소-구조)
4. [공통 규약(contracts)](#4-공통-규약contracts)
5. [작업 상태 머신](#5-작업-상태-머신)
6. [주요 흐름](#6-주요-흐름)
7. [구획별 내부 구조](#7-구획별-내부-구조): [서버](#71-서버-server) · [프론트](#72-프론트-frontend) · [디지털 트윈](#73-디지털-트윈-digital-twin)
8. [검증 하네스](#8-검증-하네스)
9. [확장 지점](#9-확장-지점)
10. [배포와 포트](#10-배포와-포트)
11. [설계 결정 기록(ADR)](#11-설계-결정-기록adr)
12. [알려진 한계와 열린 문제](#12-알려진-한계와-열린-문제)

---

## 1. 전체 그림

```mermaid
flowchart TB
    subgraph browser["브라우저 (노트북·태블릿)"]
      direction TB
      UI["관제 웹앱<br/>React · R3F · Zustand"]
    end

    subgraph edge["엣지 PC: MIC-711D (개발은 맥)"]
      direction TB
      BRK[("MQTT 브로커<br/>mosquitto · 개발은 aedes<br/>TCP 1883 / WS 9001")]
      subgraph srv["관제 서버 (Python, 단일 프로세스)"]
        BUS["bus<br/>계약 검증 · 셀별 연결 · LWT"]
        TASK["task<br/>상태 머신(순수) + Runtime"]
        HTTP["HTTP 8090<br/>영상 · 프레임 · API"]
        MOD["snap · safety · storage · metrics · camera"]
        ADP["adapters<br/>Camera · Vision · Robot"]
      end
    end

    subgraph dev["장비 (팀원 코드)"]
      CAM["카메라"]
      VIS["비전 모델"]
      ROB["로봇 제어기"]
    end

    subgraph build["빌드 시점 (디지털 트윈 파이프라인)"]
      USD["USD 원본 에셋"] --> GLB["GLB · URDF · site-config"]
    end

    C[("contracts/<br/>토픽 · JSON Schema")]

    UI <-->|"MQTT over WebSocket<br/>상태 수신 · cmd/* 발행 · heartbeat"| BRK
    BRK <-->|"MQTT TCP"| BUS
    UI -->|"/stream · /frames (Vite가 8090으로 넘김)"| HTTP
    BUS <--> TASK
    TASK --> MOD
    TASK --> ADP
    HTTP --> TASK
    ADP --- CAM
    ADP --- VIS
    ADP --- ROB
    GLB -->|"정적 파일"| UI
    C -.->|"생성 타입"| UI
    C -.->|"실행 중 검증"| BUS
```

- 웹과 서버는 **브로커를 거쳐서만** 말한다(영상만 HTTP). 서로의 주소를 몰라도 되고, 화면을 여러 개 띄워도 같은 상태를 본다.
- **서버가 작업 상태의 유일한 기준**이다. 웹은 명령을 보내고, 서버가 보낸 상태를 받아 화면을 그린다.
- **계약(`contracts/`)** 이 웹·서버·녹화본·검사의 공통 기준이다. 프론트는 스키마에서 타입을 생성하고, 서버는 실행 중에 스키마로 검증한다.
- 3D 장면의 정적 부분(건물·블록)은 **빌드 때** USD에서 GLB로 만든다. 실시간으로 움직이는 것(로봇 관절·용접선·알람)만 메시지를 받는다.

## 2. 설계 원칙

| 원칙 | 이유 | 어디서 지키나 |
| --- | --- | --- |
| 작업 상태의 기준은 서버다. 웹은 명령만 보내고, 화면은 서버 상태를 받은 뒤에 바꾼다 | 화면이 여러 개이거나 명령이 거부돼도 화면과 실제가 어긋나지 않는다. 용접은 되돌릴 수 없다 | `frontend/src/panel/controls.ts`(버튼은 서버 상태로만), L3 "보낸 직후 화면이 안 바뀐다" |
| 메시지 형식은 `contracts/schemas`에서만 고친다 | 웹·서버·녹화본이 한 기준을 따른다. 손으로 쓴 타입이 서로 어긋나는 일을 없앤다 | `npm run gen:types`, L0 "생성 타입 최신", 서버 `bus/contracts.py` |
| 팀원 코드(비전·로봇)는 `server/adapters/` 안에서만 import한다 | 팀원 쪽 시그니처가 바뀌어도 고칠 곳이 한 군데다 | `adapters/base.py` 인터페이스, `*_real.py` |
| 새 기능은 Mock으로 끝까지 동작시킨 뒤 실제 구현을 붙인다 | 장비 없이 맥에서 개발·검사한다. 같은 검사가 실제 구현의 합격선이 된다 | Mock 어댑터, Node Mock 서버, 녹화본 |
| 단위: 길이 mm(면 좌표), 3D 위치 m(사이트 좌표), 각도 deg, 시간 epoch ms, 영상 좌표는 원본 프레임 픽셀 | 변환 실수를 막는다. 화면 크기와 무관하게 경로를 보관한다 | [contracts/docs/README.md](../contracts/docs/README.md) |
| 사이트·로봇 이름으로 분기하지 않는다 | 사이트를 더할 때 코드를 고치지 않는다(M4에서 확인: 공장 추가 시 프론트 0줄) | lint 규칙, site-config |
| 설계를 바꾸면 ADR 한 장 | 나중에 "왜"를 묻는 사람이 코드에서 추측하지 않게 | [docs/adr/](adr/) |

## 3. 저장소 구조

```
platform/
├─ init.sh          한 번에 실행(준비 + 브로커·서버·프론트)
├─ contracts/       공통 규약: topics.json, schemas/*.schema.json, examples/(valid·invalid), gen-types.mjs
├─ digital-twin/    3D 원본과 검사 장치
│  ├─ assets/       재사용 에셋: gen/(절차적 생성기), props/(USD), robot/(URDF+STL), materials/
│  ├─ sites/        사이트 조립 USD(ship-block, factory, weld-lab)
│  ├─ pipeline/     USD 검증·GLB 빌드(Python, uv)
│  ├─ site-config/  웹이 읽는 사이트 설정(JSON)
│  ├─ fixtures/     시나리오 녹화본(JSONL)과 생성기
│  └─ harness/      check.sh, shot.sh, Playwright 검사(e2e/), 기준 이미지(golden/)
├─ server/          관제 서버(Python): app, bus, task, camera, snap, safety, storage, metrics, adapters, mock
├─ frontend/        관제 웹앱(React): app, bus, store, scene, panel, alarms, metrics, lab, admin(연구자 대시보드)
├─ lab/             연구실 서버(Python, Spark): 작업 기록 색인·HTTP, 일일 분석, 가짜 기록 생성기, 가져오기 스크립트(ADR 0014·0016)
├─ sim/             가상 학습 환경(Python, MuJoCo): 우리 팔 모델, 용접 장면, 닿는 범위(ADR 0012). 시연용 가상 팔 브리지·실시간 지도·이음선 인식 학습·MIC 측정(ADR 0015)
├─ infra/           dev.sh(실행), broker.mjs(개발 브로커), mosquitto.conf(엣지 브로커)
├─ tools/           Node Mock 서버, 녹화본 재생기, 검사용 서버 실행기
├─ tests/           server/ 서버 단위 검사, lab/ 연구실 서버 단위 검사(pytest). 가상 팔 검사는 sim/test_*.py
├─ data/            작업 기록(git 제외)
└─ docs/            overview · usage · architecture(이 문서), adr/
```

구획마다 `docs/README.md`가 입구다. 구획을 넘는 변경은 `contracts/`부터 고친다.

## 4. 공통 규약(contracts)

### 토픽

접두사 `innoworks`. `{cell}`은 **로봇 1대**(ADR 0003).

| 토픽 | 방향 | QoS | retained | 내용 |
| --- | --- | --- | --- | --- |
| `{site}/{cell}/status` | 서버→웹 | 1 | ✓ (LWT) | `online` / `offline` |
| `{site}/{cell}/task/state` | 서버→웹 | 1 | ✓ | 작업 상태 7개, `task_id` |
| `{site}/{cell}/task/proposal` | 서버→웹 | 1 | ✓ | 제안 경로: 면 mm `path` + 영상 `path_px`, `frame_id`, `frame_size`, `surface`, 신뢰도 |
| `{site}/{cell}/task/snap` | 서버→웹 | 1 | | 수렴 결과(성공·실패, 경로) |
| `{site}/{cell}/task/progress` | 서버→웹 | 0 | | 진행률 0~1 |
| `{site}/{cell}/robot/state` | 서버→웹 | 0 | | 관절각 + 이동 로봇은 몸통 자세(`base`)·발 자석(`contacts`), 10~20Hz |
| `{site}/{cell}/vision/metrics` | 서버→웹 | 0 | | 추론 지연, 신뢰도, 외란 강도 |
| `{site}/{cell}/alarm` | 서버→웹 | 1 | | `alarm_id`, 심각도, 코드, `active`, 거부된 `cmd_id` |
| `{site}/{cell}/cmd/{이름}` | 웹→서버 | 1 | | `edit_start`, `edit_cancel`, `drag`, `approve`, `confirm`, `estop`, `resume`, `scan`(작업 전 둘러보기, ADR 0019) |
| `{site}/cmd/{estop\|resume}` | 웹→서버 | 1 | | 사이트 전체 정지·재개 |
| `operator/{client_id}/heartbeat` | 웹→서버 | 0 | | 1초마다 |
| `{site}/{cell}/map` | 팔→웹 | 0 | ✓ | 실시간 3D 지도(사이트 mm 점·색·이음선 점수, base64)와 지도 위 이음선. 센서 자료라 서버를 거치지 않는다(ADR 0015). 작업 중 갱신 `phase tracking`, 점마다 지난 초 `age_s`, 손목 카메라 자세 `camera`(ADR 0017). 실물 인식은 `phase live`, 물체 `objects[]`(바닥 윤곽 + 높이, 대상·그 밖), `laser_spot_mm`, `scale_source`(ADR 0018, Spark `reality/live.py`가 낸다) |
| `{site}/{cell}/world` | Spark→웹 | 1 | ✓ | 작업 전 둘러보기 지도(map 형식, `view_poses`·`base_mm`·`objects`, ADR 0019. 2판은 `objects[].label`·`scale_source: arm`, ADR 0020. 물체 모양 `objects[].shape`, ADR 0021) |
| `{site}/env/{source}` | 센서→서버 | 0 | ✓ | 날씨·현장 센서 값(이름 → 값). 서버가 작업 기록에 남긴다. 웹은 구독하지 않는다(ADR 0013) |

규칙: "지금 값"이 중요한 것(상태·제안·연결)은 retained, 명령·이벤트는 retained 금지. 명령은 요청일 뿐이고 결과는 항상 `task/state`나 `alarm`으로 돌아온다. 모든 명령에는 웹이 만든 `cmd_id`가 있어 거부 알람과 짝을 맞춘다.

### 스키마가 흐르는 길

```mermaid
flowchart LR
    S["contracts/schemas/*.schema.json"] -->|"npm run gen:types"| T["frontend/src/contracts/messages.gen.ts<br/>(TypeScript 타입)"]
    S -->|"ajv: 받을 때 검증, 틀리면 버림"| FB["frontend/src/bus"]
    S -->|"jsonschema: 보낼 때 예외, 받은 명령이 틀리면 거부 알람"| SB["server/bus/contracts.py"]
    S -->|"L0 validate-data.mjs"| X["examples · site-config · fixtures"]
```

### 좌표

| 좌표계 | 단위 | 쓰는 곳 |
| --- | --- | --- |
| 사이트 | m, Z-up(USD와 같다) | site-config, `robot/state.base` |
| 면(surface) | mm, 면 위 XY, +Z는 로봇이 붙는 쪽 | 이동 로봇 경로(`task/proposal.path`) |
| 작업판 | mm | 고정 로봇 경로(`factory`) |
| 영상 | 원본 프레임 픽셀, 좌상단 원점 | `path_px`, `cmd/drag` |
| three.js 씬 | m, Y-up | 프론트 내부(사이트 그룹 안은 사이트 좌표 그대로) |

픽셀 → 면 mm 변환(호모그래피)은 **서버**가 한다. 로봇 어댑터는 mm 경로를 받는다.

**상세**: [contracts/docs/README.md](../contracts/docs/README.md) · **코드**: `contracts/topics.json`, `contracts/schemas/`

## 5. 작업 상태 머신

```mermaid
stateDiagram-v2
    [*] --> idle
    idle --> proposed: 비전 제안
    proposed --> editing: edit_start (프레임 정지)
    editing --> proposed: drag 수렴 성공
    editing --> editing: drag 수렴 실패 (SNAP_FAILED)
    editing --> proposed: edit_cancel
    proposed --> running: approve
    running --> completed: 로봇 완료
    completed --> idle: confirm ok
    completed --> idle: confirm fail (현장 확인 대기 WELD_FAILED)
    completed --> paused: confirm fail 연속 3건 (FAIL_STREAK)
    paused --> idle: resume (FAIL_STREAK)
    running --> paused: heartbeat 끊김 / 장면 변화
    paused --> proposed: resume (남은 경로)
    estopped --> proposed: resume (하던 작업 있음)
    estopped --> idle: resume (없음)
    note right of estopped
        estop은 어느 상태에서든 estopped로.
        명령 줄을 건너뛰고 바로 처리한다.
    end note
```

- 허용되지 않는 상태의 명령, 지난 `task_id`·`frame_id`의 명령, 계약을 어긴 명령은 **거부**(`CMD_REJECTED`, 상태 그대로).
- 명령은 받은 순서대로 하나씩 처리한다(수정 시작 → 드래그처럼 앞 결과가 필요). 긴급정지만 줄을 서지 않는다.
- 용접 중에 멈췄다가 재개하면 **남은 경로**만 다시 제안하고, 진행률은 처음 경로 기준으로 이어진다.
- 상태 머신은 **순수 함수**다. 입력(상태, 명령) → 출력(새 상태, 보낼 메시지, 할 일 목록). 실제 일(로봇 실행, 프레임 정지, 수렴, 저장)은 Runtime이 한다. 그래서 MQTT·장비 없이 모든 전이를 단위 검사한다.

알람 id는 로봇마다 고정(`{cell}-estop`, `{cell}-heartbeat`, `{cell}-snap`, `{cell}-scene`)이라, 재개·수정 종료 때 같은 id로 `active=false`를 보내 해제한다.

**상세**: [server/docs/state-machine.md](../server/docs/state-machine.md) · **코드**: `server/task/machine.py`, `tools/mock/machine.mjs`(Node Mock, 같은 표) · **검사**: `tests/server/test_machine.py`, `tools/mock/machine.test.mjs`

## 6. 주요 흐름

### 6.1 제안 → 승인 → 용접 → 확인

```mermaid
sequenceDiagram
    autonumber
    participant W as 웹
    participant B as 브로커
    participant S as 서버(Runtime)
    participant V as 비전
    participant R as 로봇
    S->>V: infer(카메라 프레임)
    V-->>S: path_px, 신뢰도, 확률 맵
    S->>S: 픽셀 → 면 mm (호모그래피)
    S->>B: task/proposal, task/state=proposed (retained)
    B->>W: 영상 위 붉은 선, 버튼 [수정][승인]
    W->>B: cmd/approve {cmd_id, task_id}
    Note over W: 화면은 아직 그대로(버튼만 잠김)
    B->>S: 명령 검증(스키마·상태·task_id)
    S->>R: execute(path_mm, surface)
    S->>B: task/state=running
    B->>W: 실행 중 배지
    loop 0.5초마다
      S->>R: progress()
      S->>B: task/progress, robot/state
    end
    S->>B: task/state=completed
    W->>B: cmd/confirm {result: ok | fail}
    S->>S: 저장(tasks, events, 작업 기록 묶음 data/episodes/)
    S->>B: task/state=idle (fail이면 확인 대기 알람, 연속 3건이면 paused)
```

### 6.2 수정: 그리기 → 수렴

```mermaid
sequenceDiagram
    autonumber
    participant W as 웹
    participant S as 서버
    participant V as 비전
    W->>S: cmd/edit_start
    S->>S: 지금 프레임을 frame_id로 보관
    S->>V: infer(멈춘 프레임) → 확률 맵
    S-->>W: task/state=editing, frame_id
    W->>W: /frames/{frame_id} 위에 손가락으로 그림(웹 혼자 그린다)
    W->>S: 손을 뗄 때 한 번 cmd/drag {frame_id, path_px}
    S->>S: livewire 수렴(그린 선 둘레 띠에서 확률 맵의 최소 비용 길)
    alt 성공
      S-->>W: task/snap ok + task/proposal(새 경로, 신뢰도 = 수렴 점수) + proposed
    else 실패(평균 확률 낮음, 끝점 근처에 용접선 없음)
      S-->>W: task/snap 실패 + alarm SNAP_FAILED, editing 유지
    end
```

수렴 알고리즘: 그린 선에서 40px 띠 안의 확률 맵을 격자로 읽고, 두 끝점 근처의 확률 최댓값을 시작·끝으로 잡아 Dijkstra(비용 `1 - 확률`)로 잇는다. 1280×720에서 0.1초 안팎. 확률 맵을 내지 않는 모델이면 제안 경로에 붙이는 단순 수렴으로 물러선다. **상세**: [server/docs/snap.md](../server/docs/snap.md)

### 6.3 안전 정지

| 조건 | 감지 | 결과 |
| --- | --- | --- |
| 긴급정지 버튼 | `cmd/estop`(로봇 한 대) 또는 `{site}/cmd/estop`(전체) | 어느 상태든 `estopped`, 로봇 `stop()`, 치명 알람. 명령 줄을 건너뛴다 |
| 운영자 화면 끊김 | heartbeat가 3초 넘게 없음(한 번도 안 왔으면 판정 안 함) | 용접 중 로봇 `paused` |
| 카메라 장면 변화 | 이웃 프레임 밝기 차이가 3장 연달아 기준 초과 | 용접 중 로봇 `paused`(실제 카메라에서만) |
| 서버 비정상 종료 | 브로커가 로봇마다 유언 `status=offline` | 웹이 버튼을 막는다. 로봇 쪽 정지는 로봇 제어기 통신 감시(팀원 확인 필요) |

소프트웨어 정지는 하드웨어 E-stop을 대신하지 않는다. 재개는 사람이 `resume`으로만 한다. **상세**: [server/docs/safety.md](../server/docs/safety.md)

### 6.4 연결이 끊겼다 붙을 때

```mermaid
sequenceDiagram
    participant W as 웹
    participant B as 브로커
    participant S as 서버
    Note over S,B: 서버는 로봇마다 MQTT 연결을 따로 열고<br/>각각 유언 status=offline(retained)을 건다
    S-xB: 서버 프로세스가 죽음
    B->>W: 유언 status=offline → 로봇 회색, 버튼 막힘
    S->>B: 다시 연결
    S->>B: status=online + task/state + task/proposal 다시 발행
    B->>W: 복구
    Note over W,B: 웹이 브로커와 끊기면 트윈을 회색으로 바꾸고 안내 띠.<br/>다시 구독하면 retained로 지금 상태를 받는다.
```

로봇마다 연결을 따로 여는 이유: MQTT 연결 하나에 유언은 하나뿐이라, 계약의 로봇별 `status`를 유언으로 지키려면 연결이 로봇 수만큼 필요하다(ADR 0004 열린 문제 → ADR 0007에서 결정).

구독 직후에는 브로커가 예전 retained 메시지를 새 실시간 메시지보다 늦게 줄 수 있다. 웹 store는 이미 받은 것보다 `ts`가 오래된 `task/state`·`task/proposal`을 버린다(`frontend/src/store/twin-store.ts`).

## 7. 구획별 내부 구조

### 7.1 서버 (`server/`)

Python 3.12+ · FastAPI + uvicorn · paho-mqtt · jsonschema · numpy. 단일 프로세스 asyncio.

```mermaid
flowchart LR
    MAIN["app/__main__<br/>옵션 · 조립 · 신호 처리"] --> RT
    MAIN --> BUS["bus/mqtt<br/>셀별 연결 · LWT · 재접속 시 재발행"]
    MAIN --> HTTP["app/http<br/>/stream /frames /health /api/*"]
    BUS -->|"검증된 명령"| RT["task/service: Runtime<br/>명령 줄 · tick · 할 일 실행"]
    RT -->|"상태·명령"| MACH["task/machine<br/>순수 상태 머신"]
    MACH -->|"메시지 + 할 일"| RT
    RT --> SNAP["snap<br/>livewire · geometry"]
    RT --> SAFE["safety<br/>heartbeat · scene"]
    RT --> STO["storage<br/>SQLite · PNG · NPY"]
    RT --> MET["metrics"]
    RT --> CAMF["camera/frames<br/>멈춘 프레임 보관"]
    RT --> ADP["adapters (Protocol)"]
    ADP --> MOCK["mock/<br/>camera · vision · robot"]
    ADP --> REAL["adapters/*_real · camera/device<br/>(팀원 코드)"]
    RT -->|"publish"| BUS
```

- **의존 방향**: `app → task → (camera, snap, safety, storage, adapters)`. 밖으로 나가는 말은 모두 `bus`를 거친다. `task`는 MQTT를 모른다.
- **상태 머신과 Runtime 분리**: `machine.py`는 `Result(accepted, 보낼 메시지, 할 일)`만 돌려준다. 할 일 종류: `execute`, `stop`, `reset`, `freeze`, `snap`, `propose`, `record`. `service.py`가 그 할 일을 실행한다.
- **주기 작업**(100ms tick): 대기 로봇에 제안, 용접 중 진행률(0.5초), heartbeat·장면 변화 감시, `robot/state` 발행. 메트릭은 1초마다.
- **시작·종료**: 준비되면 표준 출력에 `READY http=<포트>`. SIGTERM/SIGINT면 로봇마다 `offline`을 보내고 내려간다.

어댑터 인터페이스(`server/adapters/base.py`):

| 인터페이스 | 메서드 | 뜻 |
| --- | --- | --- |
| `Camera` | `cells()`, `latest(cell) → Frame`, `calibration(cell) → {surface, H}`, `close()` | 로봇별 최신 프레임과 픽셀→면 mm 호모그래피 |
| `VisionAdapter` | `infer(frame) → VisionResult(path_px, confidence, prob, latency_ms)`, `metrics(cell, now_ms)` | 용접선 제안. `prob`(확률 맵)이 있으면 livewire 수렴을 쓴다 |
| `RobotAdapter` | `execute(cell, path_mm, surface)`, `stop(cell)`, `reset(cell)`, `progress(cell) → (0~1, 끝?)`, `get_state(cell)`, `close()` | 용접 실행(바로 돌아오고 진행은 `progress`로), 정지, 자세 |

**상세**: [server/docs/README.md](../server/docs/README.md) · [mock.md](../server/docs/mock.md) · [storage.md](../server/docs/storage.md)

### 7.2 프론트 (`frontend/`)

React + Vite + TypeScript · R3F(three.js) + drei · Zustand · mqtt.js.

```mermaid
flowchart LR
    BRK[("브로커")] --> BUS["bus/<br/>연결·재연결 · 토픽 파싱 · ajv 검증"]
    BUS --> STORE["store/<br/>셀별 상태(Zustand)"]
    STORE --> SCENE["scene/<br/>3D 트윈"]
    STORE --> PANEL["panel/<br/>로봇 패널 · 영상 · 오버레이 · 버튼"]
    STORE --> AL["alarms/"]
    STORE --> MET["metrics/"]
    PANEL -->|"cmd/*"| APP["app/<br/>화면 틀 · heartbeat"]
    APP -->|"bus.publish(보내기 전 계약 검사)"| BUS
    BUS --> BRK
```

| 계층 | 하는 일 |
| --- | --- |
| `app/` | 화면 틀(상태 줄·패널·손잡이·트윈·하단 독), bus 연결, heartbeat 1초, `window.__app`(검사용) |
| `bus/` | `innoworks/{site}/#` 구독, payload를 계약으로 검사(틀리면 경고하고 버림), 명령 발행 |
| `store/` | 셀별 `task`, 제안·수렴, 진행률, 관절 샘플, 알람, 메트릭, 연결 상태 |
| `scene/` | 배경 GLB, 로봇(URDF), 면 위 용접선, 상태 램프·라벨·알람 마커, 카메라 프리셋, 선택. site-config와 store만 읽는다 |
| `panel/` | 로봇 목록·패널, 카메라 뷰 + canvas 경로, 수정 모드(Pointer Events), 상태별 버튼 표(`controls.ts`) |
| `lab/` | 개발용 화면: 트윈 랩(녹화본 재생, `window.__twin`), 로봇 랩 |

- 화면 컴포넌트는 MQTT를 직접 만지지 않는다. 의존 방향: `scene/panel/alarms/metrics → store → bus`.
- 관절각처럼 자주 오는 데이터는 React 리렌더 없이 `useFrame`에서 store를 직접 읽고 보간한다.
- 경로는 **원본 프레임 픽셀**로 보관하고 그릴 때만 화면 크기로 변환한다(화면 크기가 바뀌어도 1px 안, L3 UI-03).
- 수정 중 선은 웹 혼자 그리고 손을 뗄 때 `cmd/drag` 한 번.
- 3D 트윈의 상태 색(램프·용접선)과 2D 패널 색은 다르다. 2D는 흑백 + 멈춤만 빨강(ADR 0006).

**상세**: [frontend/docs/README.md](../frontend/docs/README.md) · [spec.md](../frontend/docs/spec.md) · 화면 양식 `frontend/DESIGN.md`

### 7.3 디지털 트윈 (`digital-twin/`)

```mermaid
flowchart LR
    GEN["assets/gen/*.py<br/>절차적 생성기"] --> PROPS["assets/props/*.usda<br/>assets/robot/ URDF+STL"]
    PROPS --> SITE["sites/{site}.usda<br/>reference로 조립"]
    SITE --> VAL["pipeline/validate.py<br/>축·단위·이름 규칙"]
    VAL --> BUILD["pipeline/build.py<br/>usd-core + numpy"]
    BUILD --> GLB["frontend/public/sites/{site}.glb"]
    BUILD --> CFG["site-config/{site}.json<br/>cells · surfaces · presets"]
    BUILD --> URDF["frontend/public/robots/"]
    FIX["fixtures/make_fixtures.py"] --> JSONL["fixtures/*.jsonl<br/>토픽 녹화본"]
```

- **두 층**: 정적 층(건물·블록·크레인)은 빌드 때만 바뀌고 데이터가 붙지 않는다. 동적 층(로봇 관절·용접선·알람·상태 색)은 메시지마다 바뀐다.
- **이름 하나로 연결**: USD prim `/ShipBlock/Spider1/Robot` = 토픽 `innoworks/ship-block/spider-1/…` = site-config `cells[id="spider-1"]`. 웹은 토픽의 `{site}/{cell}`만 보고 3D 객체를 찾는다.
- **GLB를 Python으로**(ADR 0002): Blender 없이 결정적으로 빌드해 L1에서 결과물이 최신인지 바이트로 확인한다.
- **녹화본**: 토픽 메시지를 시간 순서로 적은 JSONL. 트윈 랩 재생, 브로커 재생(`tools/play.mjs`), Mock 로봇 자세 원본으로 함께 쓴다.

| 사이트 | 내용 | 로봇 |
| --- | --- | --- |
| `ship-block` | 건조 도크 안 이중저 블록(외판·론지·늑판·거더·측면 외판), 면 2개(`bottom-shell`, `side-shell`), 주변 도크·선체·크레인·작업 장비 | 4족 자석발 이동 용접 로봇 `spider-welder` 2대 |
| `factory` | 제조공장 용접 부스 1개 | 고정형 6축 대역 |

**상세**: [digital-twin/docs/README.md](../digital-twin/docs/README.md) · [spec.md](../digital-twin/docs/spec.md) · [harness.md](../digital-twin/docs/harness.md)

### 7.4 연구실 서버 (`lab/`)

Python · FastAPI. 연구실(DGX Spark)에서 돈다. MQTT도 로봇도 모르고, 현장에서 가져온 작업 기록 폴더만 읽는다(ADR 0014).

```mermaid
flowchart LR
    MIC[("MIC<br/>data/episodes/")] -->|"lab/pull-episodes.sh<br/>(Spark가 가져감, 한 방향)"| EP[("Spark<br/>episodes/")]
    EP --> IDX["lab/app/index<br/>색인(메모리) · 계약 검사"]
    IDX --> API["lab/app/http 8091<br/>목록 · 한 건 · 프레임 (읽기만)"]
    IDX --> ANA["lab/app/analysis<br/>일일 분석(숫자는 코드, 문장은 그 숫자만)"]
    ANA --> API
    ANA --> REP[("data/reports/<br/>lab/analyze.py")]
    API --> ADM["대시보드 /admin<br/>목록 · 한 건 · 분석"]
    ADM -->|"관리자 확인<br/>POST /api/tasks/{task_id}/check"| SRV["현장 서버 8090"]
    SRV --> MIC
```

- 원본은 MIC 한쪽이다. 연구실 서버는 폴더를 고치지 않고, 관리자 확인은 현장 서버가 받아 `episode.json`에 적는다. 그 변경은 다음 가져오기 때 Spark로 온다.
- 맥 개발에서는 MIC·Spark가 같은 기기라 같은 `data/episodes/`를 바로 읽는다. 관제에서 돌린 작업이 `/admin`에 곧 보인다.
- 화면은 장면(AI 제안 / 수정 / 실행 / 완료)마다 프레임 위에 AI 제안, 사람이 그린 선, 승인한 경로를 겹쳐 보인다. 계산 규칙은 `frontend/src/admin/logic.ts`.
- 일일 분석(ADR 0016)은 순수 함수 하나를 HTTP(`/lab-api/analysis`, `/admin?view=analysis`)와 CLI(`lab/analyze.py`)가 같이 쓴다. 합격률의 분모는 판정이 난 것만, 요인은 두 비율 z 검정 + 차이 10%p 이상일 때만 "함께 나타났다"고 표시한다. 로컬 모델 문장은 선택이고, 사실에 없는 숫자가 하나라도 있으면 버린다.

### 7.5 가상 팔 시연 (`sim/`, ADR 0015)

```mermaid
flowchart LR
    SIM["sim/bridge.py<br/>MuJoCo 우리 팔 + 작업물"] -->|"arm/plan · frame · status"| BRK[("브로커")]
    BRK -->|"arm/decision · stop · result"| SIM
    SIM -->|"map (점 지도·이음선)"| BRK
    BRK <--> SRV["관제 서버<br/>adapters/arm_mqtt"]
    BRK --> WEB["관제 웹 / 트윈<br/>weld-lab · LiveMap"]
```

- 가상 팔은 실물 젯슨 팔과 같은 `arm/*`를 쓴다. 서버는 둘을 구분하지 않는다. `./init.sh sim`이 한 번에 띄운다.
- 한 작업: 훑기(시점 5~7개) → 복셀 지도(깊이 + 이음선 점수) → 지도 이음선 → 가까이 보기 → 인식(학습 U-Net, 없으면 정답 마스크) + 지도 이음선을 사전 경로로 → 제안(`h_px_to_mm`로 작업판 위에 그린다) → 승인 → 깊이로 3D 경로 → 자세 풀이 → 레이저 추종 → 추종 오차.
- 인식 모델은 Spark에서 가상 영상으로 학습하고(`make_seam_data.py`, `train_seam.py`), MIC에서 TensorRT FP32·FP16·INT8로 잰다(`edge/bench_trt.py`). 맥에서는 onnxruntime 없이 numpy로도 돈다.
- 한계: 깊이는 렌더러가 준다(실물은 다시점·단안 깊이가 들어가야 한다). 카메라 숫자는 어림값이다.
- 카메라 하나로 지도(ADR 0017): 지도 위 이음선 자리는 깊이 없이 여러 시점 투표로 찾는다(작업판 위 칸마다 모든 사진에 비춰 이음선 확률 평균, 보정한 팔에서 2.1~2.6mm). 시연의 가상 팔도 `map`의 이음선과 제안을 이 투표로 낸다(`sim/live_map.py`의 `SeamVote`). 실제 깊이 모델(Spark)은 레이저 점·작업판으로 배율·밀림을 고쳐도 4.3~18mm라 화면용 지도에만 쓴다. 레이저 점 삼각측량은 따라가기 깊이와 화면용 지도 배율에 쓴다. 둘러보기 기록 형식 `weld-scan/1`(`sim/scan.py`)을 가상·실물이 같이 쓰고 `sim/eval_map.py`가 평가한다.
- 작업 중 지도(Reality View): 가까이 보기·따라가기 중 5프레임마다 한 장을 지도에 합치고(다시 본 칸은 옛 값 ×0.6), 1초마다 `map`(phase `tracking`, `age_s`, `camera`)을 보낸다. 웹은 오래된 점을 옅게, 카메라를 사각뿔로 그리고 '따라 보기' 시점(`CameraControls` preset `chase`)을 둔다.

**상세**: [sim/docs/demo.md](../sim/docs/demo.md), [sim/docs/map-experiments.md](../sim/docs/map-experiments.md)

### 실물 인식 화면 (ADR 0018)

```mermaid
flowchart LR
  CAM["MIC weld-arm-bridge<br/>팔 카메라"] -- "arm/frame JPEG · arm/plan" --> BRK[("MIC 브로커<br/>1883 / ws 9001")]
  BRK --> RL["Spark reality/live.py<br/>MapAnything 깊이 → 작업판 평면 →<br/>레이저 배율 → 물체 덩어리 → 대상"]
  RL -- "map (phase live)" --> BRK
  BRK --> LIVE["관제 웹 /live<br/>Tesla 화면처럼(보기 전용)"]
```

- 한 장면씩 세운다(쉬는 동안 팔 자세를 모르니 여러 장을 합치지 않는다). 원점은 카메라 바로 아래 작업판, 앞은 광축(거의 바로 아래를 보면 영상 위쪽)이다. 사이트 좌표의 셀 자리에 그 장면을 놓는다.
- 배율: 레이저 점 삼각측량 `z = f·b/r`(b 28mm 어림). 점이 작업판 위면 평면이 레이저 점을 지나게, 아니면 그 자리 깊이로. 점 한가운데의 모델 깊이는 밝아서 볼록하므로 둘레 고리로 판정한다.
- 정밀도를 나눠 보낸다: 용접할 자리(경로 둘레 12mm 띠, 대상 덩어리)는 점 전부, 작업판은 3분의 1, 그 밖의 물체는 윤곽과 높이만. 솟은 덩어리는 높이와 상관없이 물체다(도구 거르기는 기본으로 끈다).
- 브리지·관제 서버는 고치지 않는다. 브리지가 이미 내는 영상을 받으니 카메라를 다시 열지 않는다. Mock: 깊이 `flat`(평면 + 상자 둘), 가짜 카메라 `--feed`(맥 브로커에서만).

**상세**: [reality/docs/README.md](../reality/docs/README.md)

### 작업 전 둘러보기 지도 (ADR 0019)

```mermaid
flowchart LR
  WEB["관제 웹 /live<br/>'주변 둘러보기'"] -- "cmd/scan" --> SRV["관제 서버<br/>팔이 쉴 때만"]
  SRV -- "arm/scan" --> BR["MIC weld-arm-bridge<br/>sts.py(우리 서보 드라이버)<br/>arm_scan.py(19자세, 감시)"]
  BR -- "arm/view<br/>영상·관절 각·레이저 점" --> WL["Spark reality/world.py<br/>관절 자세 + 시점별 깊이 →<br/>작업대 배율 → 칸 쌓기·깎기 → 덩어리"]
  WL -- "world (retained)" --> WEB
```

- 자세는 관절 각으로 계산한다(0점 `tools/arm-bridge/joint_calib.json`, 사슬 `reality/arm_chain.json` + `reality/kinematics.py`, numpy만). 가상 팔에서 진짜 자세와 1e-6 안에서 같다.
- 깊이 모델은 시점마다 배율이 틀리고 흔들린다. 작업대(z=0)로 배율을 맞추고, 칸 하나를 두 시점 넘게 맞혀야 남기고, 빛줄기가 지나간 칸은 깎는다.
- 팔 동작은 10°씩, 사이마다 서보 부하(60%)와 레이저 근접(약 48mm)을 본다. 멈추면 지나온 길로 시작 자세에 돌아간다. 작업 상태 머신은 바꾸지 않는다(둘러보기는 센서 동작).
- Mock: 가상 팔(`sim/bridge.py`)이 같은 계획을 MuJoCo에서 돌리고 렌더러 깊이·진짜 자세를 함께 싣는다.

**상세**: [ADR 0019](adr/0019-작업-전-둘러보기-지도.md), [reality/docs/README.md](../reality/docs/README.md)

### 둘러보기 지도 2판: 여러 모델 조합 (ADR 0020)

1판(깊이 모델 하나에 자세와 영상을 통째로)은 실물에서 실패했다. 2판은 일을 나눠 일마다 다른 모델·방법을 쓴다. 토픽과 흐름은 위와 같고 Spark 안의 지도 만들기만 바뀐다(`reality/recon.py`, `reality/recon_map.py`).

```mermaid
flowchart LR
  V["arm/view × 59<br/>(세 고리, 밑동 10°마다)"] --> M["대응점<br/>RoMa v2"]
  M --> C["보정<br/>관절 자세 + 에피폴라 오차<br/>+ 작업대 = 높이 0"]
  C --> T["삼각측량<br/>길이는 팔 링크에서"]
  T --> F["채우기<br/>MoGe-2 깊이·법선<br/>→ 삼각측량에 맞춤"]
  F --> O["물체<br/>Grounding DINO + SAM 2.1<br/>→ 3D에서 합치기"]
  O --> W["world (retained)<br/>objects[].label"]
```

- 둘러보는 동안에는 삼각측량 점만 낸다(`scanning`). 마지막 시점에서 채우기·물체까지 하고 `ready`를 낸다.
- 보정 값은 `reality/arm_calib.json`에 둔다. 새 둘러보기의 에피폴라 오차가 1.5px를 넘으면 그 둘러보기로 다시 맞춘다.
- 레이저 상태(`on`·`off`·`always_on`)를 `arm/status`·`arm/view`에 싣는다. 둘러보는 동안 끄고 용접 때 켠다. 스위치가 없으면 `always_on`이고 지도 쪽이 레이저 점 둘레의 대응점을 버린다.
- Mock: `world.py --depth recon-sim`(모델 없이, 가상 팔의 렌더러 깊이·진짜 자세로 대응점).

**상세**: [ADR 0020](adr/0020-둘러보기-지도-2판-여러-모델-조합.md), [reality/docs/devlog.md](../reality/docs/devlog.md)

### 둘러보기 지도 다듬기: 모양·이름·속도 (ADR 0021)

**무엇**: 2판 위에서 물체를 실제 모양의 흰 덩어리로 보여 주고(테슬라 화면처럼, 먼 곳은 안개), 틀린 이름을 없애고, 끝난 뒤 지도까지를 150초 → 13초로 줄였다.

```mermaid
flowchart LR
  V["시점이 올 때마다<br/>(둘러보는 중, 뒤에서)"] --> M["MoGe-2 · Grounding DINO · SAM 2.1"]
  M --> A["맞추기 세 겹<br/>화면 전체 → 면마다 → 윤곽마다"]
  A --> S["작업대 판정<br/>조각에 면을 맞춰서<br/>+ 느린 휨 빼기"]
  S --> O["물체<br/>이름 투표(몫 55%)<br/>4mm 높이 격자"]
  O --> W["world<br/>objects[].shape"]
  W --> UI["/live<br/>흰 덩어리 · 파란 대상 · 안개"]
```

- 맞추기: 한 장 깊이는 떨어진 면끼리의 거리 비율을 틀린다(책상 끝 시점에서 책상이 59mm 꺼졌다) → 깊이가 끊긴 면마다 따로 맞춘다.
- 작업대: 모델 법선을 작업대 법선과 바로 견주지 않는다(가까운 고리에서 통째로 16° 어긋난다). 조각에 면을 맞춰 기울기로 본다.
- 이름: 시점마다 1·2등을 모아 투표한다. 몫이 55%에 못 미치면 이름을 비운다.
- 모양: 물체마다 4mm 높이 격자를 `objects[].shape`로 싣는다. `/live`가 매끈한 흰 메시로 세운다.
- 속도: 모델 일은 팔이 움직이는 동안 뒤에서 한다(한 장 2.05초 < 팔 2.7초).

**상세**: [ADR 0021](adr/0021-둘러보기-지도-다듬기-모양-이름-속도.md), [reality/docs/devlog.md](../reality/docs/devlog.md)(처리된 영상·데이터 시트·해석)

### 둘러보기 지도: 시점마다 자세 다듬기 (ADR 0022)

**무엇**: 먼 작업대가 뜨고 대상(연결핀)의 등이 낮고 평평하던 것을 고쳤다. 팔 보정(장착 값 8개)이 못 잡는 **시점마다의 자세 오차**(서보 유격·처짐, 0.3°·1.6mm쯤)를 시점마다 6개 값으로 더 푼다. 팔 동작은 그대로다.

```mermaid
flowchart LR
  M["대응점<br/>(지도 구역 안의 것만)"] --> R["시점마다 자세 다듬기<br/>① 에피폴라<br/>② 작업대 대응점 = 높이 0<br/>③ 레이저 점 = 작업대 위"]
  J["관절 자세 + 장착 값"] --> R
  L["레이저 점의 자리"] --> B["레이저 줄기 보정<br/>x = x∞ + b / z"] --> R
  O["물체 윤곽"] -- "작업대 후보에서 뺀다" --> R
  R --> T["삼각측량"]
  T --> S["작업대 휨<br/>(물체 픽셀의 점은 빼고)"]
  T --> SH["물체 모양<br/>윤곽 안 삼각측량 점"]
```

- 원인: 쌍마다 삼각측량한 작업대가 쌍 안에서는 3mm 안인데 쌍끼리 −7~+10mm 떠 있었다. 시차 부족이 아니라 그 시점의 자세다.
- 작업대 점은 쌍마다 '가장 낮은 넓은 면'으로 고른다. 책상 밖 바닥·의자의 대응점(40%)은 쓰지 않는다.
- 레이저 줄기를 그 둘러보기로 스스로 보정한다(간격 29.9~31.1mm). 흰 종이 위의 가까운 시점은 레이저 점이 유일한 높이 근거다.
- 대상의 모양은 한 장 깊이 대신 윤곽 안 삼각측량 점(약 15만 개)으로 세운다.
- 실물 다섯: 맨 책상 350~520mm ±3mm 안 53~69% → 95~99%, 핀 등 평균 38.9 → 42.5mm(실제 42.7), 둘러보기마다 39.7~44.4mm로 흩어진다.

**상세**: [ADR 0022](adr/0022-시점마다-자세-다듬기와-삼각측량-모양.md), [reality/docs/devlog.md](../reality/docs/devlog.md)의 '먼 작업대와 핀의 둥근 등'

### 둘러보기 지도의 보이는 모습 두 안 (ADR 0023)

**무엇**: 인식(`world`)은 그대로 두고 **보이는 모습**만 실제처럼 만든다. 두 안을 모두 만들어 `/live`에서 버튼으로 바꿔 본다. 채택은 사용자가 정한다.

```mermaid
flowchart LR
  W["world.py<br/>지도(world) 16초"] --> L["looks.py<br/>뒤쪽 스레드"]
  L --> A["A 사진 입히기 photo.py<br/>위에서 본 사진 지도 1mm 칸<br/>numpy 4초 · 0.1MB"]
  L --> B["B 가우시안 스플랫 splat.py<br/>gsplat 2000걸음<br/>GPU 40초 · 4MB"]
  A -- "world/photo" --> V["/live<br/>인식 그대로 · 사진 입히기 · 스플랫"]
  B -- "world/splat" --> V
  W -- "world" --> V
```

- 재료는 같다: 둘러보기 영상, 다듬은 시점 자세(ADR 0022), 삼각측량에 맞춘 시점별 깊이(ADR 0021).
- A는 인식한 윗면(작업대 0 + 물체 높이 격자)의 칸마다 그 칸을 본 시점의 색을 가져온다. 가림은 깊이로 판정하고, 못 본 칸은 같은 종류끼리만 메운다(메운 몫을 알린다).
- B는 지도 점에서 시작해 자세를 고정하고, 삼각측량 깊이를 정답으로 주고, 구역 밖은 '비어야 함'으로 가르친다.
- 두 메시지는 `map_id`로 어느 `world`의 것인지 밝힌다. 화면은 지금 `world`와 같은 것만 쓴다.
- 실물 셋, 남겨 둔 시점(같은 픽셀): A 25.1dB, B 27.8~28.1dB. B는 둘러보지 않은 각도(바로 위, 낮게)에서 얼룩지고 형태가 인식과 2~6mm 어긋난다. A는 물체 옆면이 평균 색이다.

**상세**: [ADR 0023](adr/0023-보이는-모습-두-안-사진-입히기와-가우시안-스플랫.md), [개발 기록](../reality/docs/devlog/2026-12-09-보이는-모습-두-안.md)

### 뒤 위에서 보는 혼합 장면 (ADR 0024)

**무엇**: 둘러보기 바깥(팔 뒤 위)에서 내려다보는 화면. 스플랫 하나로는 넘어가면 무너지므로, 아는 것은 아는 대로·모르는 곳은 깔개와 안개·팔은 모델로 한 장면을 짓는다.

```mermaid
flowchart LR
  W["world<br/>인식한 형태·표시"] --> H["/live ?look=hybrid&view=chase"]
  P["world/photo<br/>사진 판(아래에 깐다)"] --> H
  S["world/splat<br/>깊이에서 촘촘히 시작<br/>11만 개 · 3.2MB"] --> R["Spark 렌더러<br/>한 번의 정렬 · 깊이 검사"] --> H
  U["우리 팔 URDF<br/>관절 각 또는 카메라 자세에서 거꾸로"] --> H
  E["devfig_chase.py<br/>고리·부채꼴 통째 빼기"] -. 재는 것 .-> S
```

- 평가를 먼저 바꿨다: 여덟마다 하나(보간)가 아니라 고리·부채꼴을 통째로 빼고, 배운 시점이 본 자리에서만 잰다. 전 스플랫은 보간 24.6dB → 먼 고리 21.7dB.
- 스플랫 손질(깊이에서 촘촘히 시작, 늘리기 끔)은 화질은 그대로, 뒤 위에서 본 형태가 인식과 3.5 → 1.7mm.
- 뒤 위 카메라가 보는 책상의 34~43%만 둘러보기가 받친다. 높은 줄(책상 위 296mm, `preset: chase`)을 더해도 +0.4~0.8%p. 그 줄의 사진은 평가의 정답으로 쓴다: 손질한 스플랫 25.3dB, 사진 책상 20.9dB → 혼합의 책상은 스플랫.
- 생성 모델 셋(한 걸음 보정기, 물체 뒷면, 한 번에 내는 모델)은 재 보고 넣지 않았다.

**상세**: [ADR 0024](adr/0024-뒤-위에서-보는-혼합-장면과-넘어가기-평가.md), [개발 기록](../reality/docs/devlog/2026-12-09-뒤-위에서-보는-혼합-장면.md)

### 월드 모델 접목: 출처 표시와 작업 자세 미리 보기 (ADR 0025)

**무엇**: 둘러보기 지도를 월드 모델로 쓴다. 화면은 지도가 어디를 봤는지 칠하고(출처), 대상 위로 갈 팔 자세와 그 손목 카메라가 볼 것을 지도로 미리 그린다. 생성 월드 모델(Cosmos 3)은 같은 자로 재 보고 화면에 넣지 않았다.

```mermaid
flowchart LR
  M["둘러보기 지도<br/>(월드 모델)"] --> PH["world/photo<br/>+ support_png 출처"]
  M --> SP["world/splat"]
  PH --> T["/live 출처 겹 + 범례<br/>?trust=1"]
  IK["approachPose<br/>대상 위 팔 자세"] --> G["유령 팔 ?preview=1"]
  IK --> V["미리 보기 ?view=preview"]
  SP --> V
  B["wm_bench.py<br/>뺀 고리 · 출처 등급별"] -. 재는 것 .-> M
  B -. 재는 것 .-> C["Cosmos3-Edge<br/>(학습 없이, 버림)"]
```

- 지도 그림은 셋 넘게 본 곳이 못 본 곳보다 3.8~4.9dB 낫다(실물 다섯 에피소드) → 출처 표시는 실제 오차 지도다.
- Cosmos3-Edge(camera_pose 9D, 가드레일 끔, Spark 16장 3~4초)는 뺀 고리에서 9.9~12.9dB로 첫 장 그대로(10.1~10.7)와 같고 지도(23.0~25.3)보다 12~15dB 낮다. 두 묶음부터 다른 세계를 지어낸다.
- 지도 그림을 고치는 Sim-Transfer(흐림 21.2~22.7 · 윤곽 7.2~11.5dB)와 ArtiFixer 1.3B(22.2~23.6dB, 위쪽은 흰 벽)도 지도보다 나빠 버렸다. NeoVerse(한 장 8.4~14.4 · 실제 영상 17장 + 우리 자세 15.1~18.1dB, 스스로 추정한 자세가 어긋나 두 겹)도 버렸다. FixAnything은 받아 두고 재지 않았다.

**상세**: [ADR 0025](adr/0025-월드-모델-접목-출처-표시와-작업-자세-미리-보기.md), [개발 기록](../reality/docs/devlog/2026-12-09-월드-모델-접목.md), [조사](../reports/2026%20월드%20모델%20접목%20조사.md)

### 현장 대시보드와 연구자 대시보드 (ADR 0026)

- **탭 줄** `frontend/src/app/ModeNav.tsx`가 모든 화면 위에 있다: 현장 대시보드(태블릿: 작업 화면 `/field` · 로봇 트윈 `/`)와 연구자 대시보드(맥북: 실시간 디버그 · 작업 기록 · 분석 · 개발 기록 `/admin?view=…` · 인식 실험 `/live`).
- **현장 작업 화면** `/field`: 실물 인식 피드(`live/use-live-feed.ts`, `/live`와 같은 훅) + 작업 bus(`connectBus` + `twin-store`). 다섯 단계는 서버 작업 상태 > 팔 단계 > 지도로만 정한다(`field/field-steps.ts`). 버튼은 `controlsFor`, 긴급정지는 늘 보인다. 실물·시연이 같은 토픽이라 `/field?site=weld-lab`도 그대로 돈다.
- **실시간 디버그** `admin/Debug.tsx`: `innoworks/{site}/#`를 받기만 해서 흐름도(장비 사이 토픽마다 신선도)·인식 요약·토픽 표를 낸다.
- **개발 기록** `admin/DevLog.tsx`: 개발 기록·보고서·ADR 글을 빌드 때 묶고, 그림은 개발 서버가 저장소 파일을 그대로 준다.

```
태블릿 /field ─┬─ use-live-feed ── map·world·world/photo·world/splat·world/live·arm/frame·arm/status (Spark·MIC)
               └─ connectBus ───── task/*·alarm·status ← 관제 서버,  cmd/approve·reject·confirm·resume·estop → 관제 서버
맥북 /admin?view=debug ── innoworks/{site}/# (받기만)
```

**상세**: [ADR 0026](adr/0026-현장-대시보드와-연구자-대시보드-탭으로-잇기.md)

### 용접 외란과 지도 복원 (ADR 0027)

- 실물 팔은 레이저로 용접을 흉내 내서 아크·연기가 없다. `reality/exp/weld_fx.py`가 둘러보기의 깊이·자세·지도로 **3D 외란**을 입힌다: 아크(점광원·법선·거리²·핀 그림자·번짐), 연기(밀도장 행진·앞 산란), 불꽃, 자동 노출·잡음. 깨끗한 원본이 정답으로 남는다.
- 되살리기: 영상만 보정 · **지도로 복원**(그 시점을 빼고 배운 스플랫으로 빛·노출 배율을 재서 나누고, 연기·포화·어둠 잡음만 지도로 메움) · 노출 둘(짧은·긴, HDR-NSFF 방식) + 지도 · 지도 그림만.
- 재는 자: PSNR과 **이음선 경계**(대상 핀 밑동 둘레가 0.5mm 안에 남은 몫). 실물 셋(시점 20), 보통 세기: 외란 그대로 13.8dB · 36% → 노출 둘 + 지도 24.2dB · 50%, 지도 그림만 24.4dB · 27%. 세게는 모두 24~28%.
- 화면은 미리 계산한 결과(`frontend/public/weld-fx/`): 현장 `/field`의 '용접 외란 시연', 연구자 `/admin?view=weldfx`. 계약은 그대로.

```
둘러보기(영상·깊이·자세) ─┬─ 외란 생성기 ── 짧은·긴 노출 ─┬─ 영상만 보정
                         └─ 스플랫(뺀 시점 없이) ─────────┴─ 지도로 복원 / 노출 둘 + 지도 ── PSNR · 이음선 ── public/weld-fx → /field · /admin
```

**상세**: [ADR 0027](adr/0027-용접-외란을-3D로-입히고-지도로-되살리기.md), [개발 기록](../reality/docs/devlog/2026-12-10-용접-외란과-지도-복원.md)

### 화각 칸 다시 보기와 지도 바뀜 (ADR 0028)

- 둘러보기 지도는 한 번 세우면 그대로라, 지도는 '한 번 본 기억'(회색)으로 두고 손목 카메라가 **지금 보는 칸만** 다시 본다. 바뀐 곳은 `world`를 고치지 않고 `world/live`의 겹으로 낸다.
- Spark `reality/live.py`가 장마다 `reality/live_world.py`로: 카메라 자세(관절 각 → 둘러보기 시작 자세 + 닮음 검사 → 가상 팔 진짜 자세) → 지도 높이 격자 위 빛줄기 행진(지도 깊이) → 모델 깊이 맞추기(배율 하나 → 화면 4×3 조각) → 칸(4mm)마다 지금 높이·색 → 솟음·꺼짐 3장 연달음 = 바뀜(기준 max(15mm, 2.5 × 그 장의 오차), 오차가 15mm를 넘는 장은 판단을 쉼, 없어짐은 물체 단위).
- 화면은 지도(점·사진·스플랫)를 회색으로 칠하고, 화각 칸을 지금 색을 입힌 높이 격자로, 바뀜을 주황 덩어리(새로 생김)·빨간 점선(없어짐)으로 그린다. 없어진 world 물체는 감춘다.
- 실물 평가(둘러보기 셋, 지도를 일부러 고침): 가짜 상자 9/9, 거짓 경보 1.6만~2.5만 mm²(대부분 지도 쪽 오류), 판단한 장 47~56%.

```
arm/frame · arm/status(관절) · arm/depth(가상만) ─▶ live.py ─▶ live_world: 자세 → 지도 깊이 → 맞추기 → 칸 → 바뀜 ─▶ world/live(retained)
world(둘러보기 지도, retained) ──────────────────────▲                                                         ▼
                                                                                         /live · /field: 지도 회색 + 화각 컬러 + 바뀜
```

**상세**: [ADR 0028](adr/0028-화각-칸-다시-보기와-지도-바뀜.md), [개발 기록](../reality/docs/devlog/2026-12-10-화각-칸-다시-보기.md)

### 둘러보기 뒤 대상을 바라보는 자세 (ADR 0029)

- 둘러보기는 시작 자세(쉬는 자세)로 끝나는데, 거기서는 연결핀이 화면 밖이다. 지도가 끝나면 핀이 손목 카메라 가운데에 오는 자세로 옮긴다.
- Spark `world.py` → `recon_map.look_message` → `look_pose.solve`(보정한 팔·카메라, 둘러보기 범위 안, 190mm·45° 바람) → `world/look`(retained).
- 서버 `ArmRobot.look`: 자기가 시킨 둘러보기(15분 안)이고 팔이 쉬고 작업이 없을 때 한 번 `arm/look`. 상태 머신은 바꾸지 않는다(둘러보기처럼 센서 동작).
- 브리지 `Scanner.goto`: 둘러보기와 같은 길(서기 → 밑동 → 그 자세)·같은 감시, 그동안 `scanning`·`step look`, 닿으면 `searching`과 모델 관절 각(실시간 인식이 쓴다).

```
world.py(지도 끝) ─▶ look_pose ─▶ world/look ─▶ 서버(내 둘러보기? 팔 쉼? 작업 없음?) ─▶ arm/look ─▶ 브리지 goto ─▶ arm/status(joints_deg)
                                                                                                    └▶ /live·/field: '대상 바라보는 자세로'
```

**상세**: [ADR 0029](adr/0029-둘러보기-뒤-대상을-바라보는-자세.md), [개발 기록](../reality/docs/devlog/2026-12-10-대상-바라보기-자세.md)

### 지도로 낸 이음선 경로를 레이저로 따라가기 (ADR 0030)

- 팀원 선 따라가기(follow5)는 종이 위 표시 선용이라 둥근 핀에서 경로를 내지 못한다. 핀의 칼라 이음선은 지도·바라보기 영상·팔 모델로 푼다.
- 브리지가 바라보기 자세에 닿으면 `arm/view`(ring `look`) 한 장 → Spark `world.weld_from_look` → `weld_path`(레이저 줄기 맞추기, 원기둥 윤곽, 칼라의 굵은 구간 두 끝, 끝 둘레 점마다 관절 풀기) → `world/weld`(retained).
- 서버 `ArmRobot.weld_plan`: 자기가 시킨 둘러보기이고 그 바라보기를 보냈고 30분 안, 팔이 쉬고 작업이 없을 때 제안(`map-seam/1`)으로 든다. 승인하면 `arm/decision.trace`(관절 경로). `WELD_MAP_SEAM=0`이면 끈다.
- 브리지 `Scanner.trace`: 첫 점(10°씩) → 눈금 3 안에 서기 → 점마다 → 바라보기 자세로. 점마다 영상·관절·레이저 점을 `data/robot/weld-traces/`에. 보드 리셋 중에도 1초마다 상태.
- 실물(열린 고리): 레이저 점은 모델 이음선에서 −0.5mm, 진짜 칼라 끝에서 +6.7mm(바라보기 영상의 칼라 끝 찾기 약 2mm + 팔 자세 약 4mm). 가상 팔 0.2mm. 다음은 손목 카메라로 재 옮기는 닫힌 고리.

```
arm/view(look) ─▶ Spark weld_path ─▶ world/weld ─▶ 서버(내 둘러보기? 바라보기? 팔 쉼?) ─▶ 제안 ─▶ 사람 승인 ─▶ arm/decision+trace ─▶ 브리지 trace ─▶ weld-traces/
```

**상세**: [ADR 0030](adr/0030-지도로-낸-이음선-경로를-레이저로-따라가기.md), [개발 기록](../reality/docs/devlog/2026-12-10-연결핀-이음선-레이저-따라가기.md)

### 대상이 사라지면 스스로 다시 둘러보기 (ADR 0031)

- Spark `live.py`가 장마다 `live_world.target_status`로 지도의 대상이 제자리에 있나를 `world/target`(present·lost·unknown·no_target)으로 낸다. 바뀔 때와 5초마다.
- lost: 물체 단위 '없어짐'이 대상에 걸리거나, 카메라가 300mm 안일 때 대상 몸통의 20%가 세 장 연달아 꺼져 보일 때. 화면의 절반이 바뀌어 판단을 쉬는 장은 배율을 최빈값에서 다시 맞춰 몸통의 꺼짐만 따로 센다.
- 서버 `TaskService.target_message` → `ArmRobot.target_lost`(20초 안의 판단, 팔 쉼, 작업 없음·제안 중, 연달아 두 번까지) → 제안 거두기 + `arm/scan`(reason target_lost, preset refind) + 알람 `TARGET_LOST`.
- 뒤는 그대로: 브리지 둘러보기(20곳) → Spark 지도 → `world/look` → `arm/look` → `arm/view`(look) → `world/weld` → 제안. 새 지도에서 대상이 보이면 알람을 내린다.
- 지도 비교: `snap_export.py`가 화면 토픽을 `data/snaps/`에 떠 두고, 피드 훅(`use-live-feed.ts`)이 `?snap=`이면 브로커 대신 그것을 같은 길로 넣는다. `/admin?view=compare`가 두 화면을 나란히.

```
arm/frame ─▶ Spark live(화각 다시 보기) ─▶ world/target lost ─▶ 서버(신선? 팔 쉼? 횟수?) ─▶ 제안 거둠 + arm/scan(refind) ─▶ 브리지 ─▶ arm/view ×22 ─▶ world ─▶ world/look ─▶ arm/look ─▶ world/weld ─▶ 새 제안
```

**상세**: [ADR 0031](adr/0031-대상이-사라지면-스스로-다시-둘러보기.md), [개발 기록](../reality/docs/devlog/2026-12-10-대상-사라짐과-다시-세팅.md)

### 둘러보기를 서지 않고 지나며 찍기 (ADR 0032)

- `arm/scan.motion: sweep`이면 브리지(`arm_scan.runs`·`Scanner.sweep`)가 같은 고리의 이어진 시점들을 한 줄로 묶어, 처음·끝은 서서 찍고 사이는 밑동을 줄 끝까지 한 번에 보내며(기본 15°/s) 찍는다. 길은 서서 찍을 때와 같고 감시는 영상마다.
- 그 시점의 `arm/view`는 `motion: sweep` + `joint_rate_deg_s`(찍는 순간 빠르기)를 싣는다. 관절 각은 영상 앞뒤로 읽은 값의 사이 값.
- Spark 지도(`recon.time_offset` → `ReconWorld._time_fix`)가 맨 앞에서 영상 ↔ 관절 시각 차이 dt 하나를 푼다: 관절 각 = 읽은 값 + 빠르기 × dt, 빠르기가 다른 쌍의 에피폴라 오차가 가장 작은 dt. 줄마다 도는 방향이 반대라야 풀린다.
- 서버 `WELD_SCAN_MOTION`·`WELD_RESCAN_MOTION`·`WELD_SCAN_SWEEP_DEG_S`(기본 stop). 가상 팔 `--scan-lag-ms`·`--real-pace`.
- 지나는 동안 서보 목표는 12° 앞까지만. 지도는 움직이며 찍은 둘러보기로 장착 값을 다시 맞추지 않는다.
- 실물 팔 한 번(2026-12-10): 팔 147 → 92초, 풀린 시각 차이 +112ms(서보 읽기 50ms × 5의 가운데 시각 탓), 이음선이 서서 찍은 지도와 1mm. 지도까지는 그대로(Spark 시점마다 모델 일 1.9초 × 57이 밀린다).

```
arm/scan(motion sweep) ─▶ 브리지: [서서] ─ 밑동 15°/s, 지나며 ─ [서서] ─▶ arm/view(motion, joint_rate_deg_s) ─▶ Spark: dt 풀기 → 관절 각 고침 → (그대로) 보정 · 다듬기 · 삼각측량 ─▶ world
```

**상세**: [ADR 0032](adr/0032-둘러보기를-서지-않고-지나며-찍기.md), [개발 기록](../reality/docs/devlog/2026-12-10-지나며-찍는-둘러보기.md), [실물 첫 실행](../reality/docs/devlog/2026-12-10-지나며-찍는-둘러보기-실물.md)

**상세**: [lab/docs/README.md](../lab/docs/README.md)

## 8. 검증 하네스

`digital-twin/harness/check.sh` 하나로 돈다. 서버·브로커·로봇 없이 돈다(검사가 빈 포트에 브로커와 서버를 스스로 띄운다).

| 단계 | 무엇 | 도구 |
| --- | --- | --- |
| L0 정적 | 타입, lint, 생성 타입·녹화본이 최신인지, 예시·site-config·녹화본이 계약을 지키는지 | tsc, eslint, ajv |
| L1 에셋 | USD 규칙, GLB 예산, 빌드 결과가 USD와 같은지 | usd-core |
| L2 단위 | 좌표·보간·버튼 표, Node Mock 상태 머신, 서버 상태 머신·수렴·저장, 연구실 서버 색인·거르기 | Vitest, node --test, pytest |
| L3 시나리오 | 트윈 장면 상태, 관제 흐름 UI-01~10. 관제 흐름은 **Node Mock과 파이썬 서버 둘 다**로 돈다. 연구자 대시보드(목록·한 건·관리자 확인, 가짜 기록 + 연구실 서버 + 관제 서버) | Playwright + `window.__twin`·`__app` |
| L4 스크린샷 | 승인된 기준 이미지와 비교(픽셀 0.5% 허용) | Playwright |
| L5 성능 | fps, 드로우 콜, 삼각형, 로딩 시간 예산(`budget.json`) | Playwright |
| H 사람 | 태블릿 터치, 3D 품질 | 사람 |

- 검사는 화면 픽셀이 아니라 **상태 값**(`window.__twin`, `window.__app`)으로 단언한다. 픽셀은 L4만 본다.
- 같은 L3를 두 서버가 통과한다는 것이 "서버가 Mock과 같은 규칙을 지킨다"는 근거다(`tools/server-under-test.mjs`가 `WELD_SERVER=python`이면 파이썬 서버를 자식 프로세스로 띄운다).
- 기준 이미지는 사람이 승인해야 바뀐다(`--candidates` → 승인 → `--update-golden`).

**상세**: [digital-twin/docs/harness.md](../digital-twin/docs/harness.md)

## 9. 확장 지점

### 실제 장비 붙이기

```mermaid
flowchart LR
    A["1. 팀원 패키지 설치<br/>server/pyproject.toml"] --> B["2. *_real.py 채우기<br/>팀원 출력 → VisionResult 등"]
    B --> C["3. 캘리브레이션<br/>server/calib/{site}.json"]
    C --> D["4. MOCK에서 빼고 실행<br/>MOCK=robot,camera ./init.sh"]
    D --> E["5. 관제 L3로 확인<br/>같은 검사가 합격선"]
```

| 붙일 것 | 파일 | 할 일 |
| --- | --- | --- |
| 비전 모델 | `server/adapters/vision_real.py` | 모델 로드, `infer`에서 출력을 `VisionResult`로(`path_px`는 원본 픽셀, `prob`가 있으면 수렴 정확도가 오른다) |
| 로봇 제어 | `server/adapters/arm_mqtt.py` | **연결됨(ADR 0011)**: 젯슨 팔과 MQTT `arm/*`. 팔이 경로·영상·상태를 보내고, 서버는 승인(경로)·거부·정지·확인 결과를 보낸다. 팔 실패·무응답은 `ROBOT_FAULT` 일시정지 |
| 카메라 | `server/camera/device.py` | OpenCV 장치, `server/calib/{site}.json`에 로봇별 장치·호모그래피 |
| 젯슨 팔 브리지 | `tools/arm-bridge/` | 젯슨에서 팀원 python3로: 팀원 선 인식으로 경로를 찾아 `arm/plan`, 영상 `arm/frame`, 승인되면 `follow5.py` 실행. 팀원 코드는 고치지 않는다. 작업 전 둘러보기는 우리 서보 드라이버(`sts.py`)와 `arm_scan.py`가 직접 돌린다(ADR 0019) |

각 파일 머리말에 연결 순서를 적어 두었다. 비전 패키지 이름(`weld_vision`)과 시그니처는 아직 확인 전이다.

### 사이트 추가 · 계약 변경

- 사이트: 에셋 생성기 → `sites/{site}.usda` → `build.py` → 녹화본 → 검사 장면 → 기준 이미지 승인. 프론트 코드는 고치지 않는다. [digital-twin/docs/README.md](../digital-twin/docs/README.md) "사이트 추가하기"
- 계약: 예시(valid·invalid) → 스키마(선택 필드로 더하면 `v`는 그대로) → `npm run gen:types` → L0. [contracts/docs/README.md](../contracts/docs/README.md) "스키마를 바꿀 때"

## 10. 배포와 포트

| | 개발(맥) | 엣지(MIC-711D, 예정) |
| --- | --- | --- |
| 브로커 | aedes(`infra/broker.mjs`, Node) | mosquitto(`infra/mosquitto.conf`, retained 영속) |
| 서버 | `server/.venv`, Mock 장비 | 같은 코드, 실제 어댑터 |
| 웹 | Vite 개발 서버 5173(`/stream`·`/frames`를 8090으로 넘김) | `frontend/dist`를 서버가 `/`로 정적 서빙 |
| 실행 | `./init.sh` | `infra/edge.sh`. 맥에서 `./init.sh edge 사용자@엣지주소`가 웹 빌드 → rsync → ssh 실행 → 맥 Vite를 엣지에 붙인다(`VITE_BROKER_URL`, `WELD_MEDIA_URL`) |

| 포트 | 누가 | 쓰는 쪽 |
| --- | --- | --- |
| 1883 | 브로커 TCP | 서버, 도구 |
| 9001 | 브로커 WebSocket | 브라우저 |
| 8090 | 서버 HTTP | 영상, 프레임, API |
| 8091 | 연구실 서버 HTTP(`lab/`) | 연구자 대시보드 `/admin`(개발은 Vite가 `/lab-api`를 넘김) |
| 5173 | Vite 개발 서버 | 브라우저(개발) |

## 11. 설계 결정 기록(ADR)

| ADR | 결정 | 한 줄 이유 |
| --- | --- | --- |
| [0001](adr/0001-디지털-트윈-우선-개발.md) | 디지털 트윈을 먼저, 녹화본으로 개발 | 가리킬 대상(사이트·로봇)과 이름 규칙이 먼저 있어야 패널·서버를 만든다 |
| [0002](adr/0002-GLB-변환을-파이썬으로.md) | GLB 변환을 Blender 대신 Python으로 | 결정적 빌드, 맥에 Blender 불필요, L1에서 최신 여부 확인 |
| [0003](adr/0003-이동형-4족-용접-로봇으로-전환.md) | 고정형 셀 로봇 → 이동형 4족 자석발 로봇 | 블록 내부는 좁아 로봇이 걸어 들어가야 한다. `{cell}` = 로봇 1대 |
| [0004](adr/0004-MQTT-연결과-개발용-브로커.md) | 웹은 MQTT over WebSocket, 개발 브로커는 aedes | 시스템 설치 없이 맥·CI에서 검사가 브로커를 스스로 띄운다 |
| [0005](adr/0005-서버-전-프론트와-MQTT-Mock-서버.md) | 서버 전에 프론트, 서버 자리에 MQTT Mock 서버 | 웹 규칙(명령만 보내고 상태로 그린다)을 처음부터 지킨다. 상태 표 = 서버 명세 초안 |
| [0006](adr/0006-관제-화면-디자인-양식.md) | 화면 디자인: Welding Control v3, 파랑은 주 동작·빨강은 멈춤만 | 현장에서 멈춤은 빨강이어야 한다. 터치 크기 기준 |
| [0007](adr/0007-파이썬-관제-서버와-Mock-어댑터.md) | 관제 서버를 Python으로, Mock 어댑터로 같은 L3 통과 | 기획 스택(FastAPI, 엣지 MIC-711D)대로. Node Mock과 같은 검사가 실제 구현의 합격선 |
| [0009](adr/0009-실제-로봇-팔-연결과-엣지-실행.md) | 팀원 팔 코드를 자식 프로세스로, 엣지 실행은 `./init.sh edge` | 팀원 코드는 시스템 python3·장치 독점. 고치지 않고 표준 출력으로 상태를 읽는다 |
| [0011](adr/0011-젯슨-팔-제어와-MQTT-승인-연동.md) | 팔 제어는 젯슨, 서버는 MQTT `arm/*`로 승인·확인만. `cmd/reject` | 같은 팔·카메라를 둘이 잡으면 부딪힌다. 0009·0010의 서버 쪽 팔 제어를 대체 |
| [0010](adr/0010-팔-카메라-영상과-선-인식-제안.md) | 팔 카메라 영상과 팀원 선 인식을 그 로봇의 영상·제안 경로로 | 카메라 하나를 미리보기와 `follow5.py`가 번갈아 잡는다. `task/proposal.live_overlay` |
| [0012](adr/0012-가상-학습-환경과-우리-팔-모델.md) | 가상 학습 환경 `sim/`, 팔은 공식 SO-101 모델 + 우리 끝단 | 출력한 부품이 공식과 같다. 맥 MuJoCo → Spark Isaac Sim → MIC 순서로 간다 |
| [0013](adr/0013-판정-ok-fail과-작업-기록-묶음.md) | 판정은 ok·fail, 작업마다 기록 묶음(에피소드), 환경 값 토픽, 모델 버전 기록 | 현장은 한 번 누르기만, 분석·학습은 연구실(Spark)에서. 실패를 다시 볼 자료가 남아야 모델을 고친다 |
| [0014](adr/0014-연구실-서버와-연구자-대시보드.md) | 새 구획 `lab/`(읽기 전용 연구실 서버), 대시보드 `/admin`, 관리자 확인은 현장 서버에, 원인 분류는 정해진 값 | Spark에서 로봇·브로커 코드를 띄우지 않는다. 원본은 MIC 한쪽, 복사는 한 방향 |
| [0015](adr/0015-가상-팔-시연과-실시간-지도.md) | 가상 팔이 실물과 같은 `arm/*`로 관제에 붙는다. 실시간 3D 지도 토픽 `map`, 시연 사이트 `weld-lab`, `h_px_to_mm`, 가상 영상으로 학습한 인식 모델과 MIC 측정 | 실물이 흔들려도 같은 흐름을 시연한다. 실물로 갈 때 브리지만 바꾼다 |
| [0016](adr/0016-일일-분석.md) | 일일 분석: 숫자는 연구실 서버의 순수 함수가, 문장은 그 숫자만(로컬 모델은 선택, 숫자 검사) | 연구자가 하루 추이와 함께 나타난 조건을 본다. 지어낸 숫자가 보고서에 들어가지 않게 |
| [0017](adr/0017-카메라-하나로-3D-지도와-작업-중-지도.md) | 카메라 하나로 지도: 이음선 자리는 깊이 없이 여러 시점 투표, 깊이 모델은 화면용(Spark), 기록 형식 `weld-scan/1`, 작업 중 지도(`map`의 `tracking`·`age_s`·`camera`)와 따라 보기, 가상 팔 자세 오차, 실물 보정 계산 | 실물에는 깊이 센서가 없다. 실제 깊이 모델은 근접 거리에서 배율·모양을 크게 틀렸고(레이저·작업판으로 고쳐도 4.3~18mm), 팔 자세를 아는 여러 시점 투표가 보정한 팔에서 판단선(5mm) 안에 들었다 |
| [0018](adr/0018-실물-카메라-실시간-인식-화면.md) | 실물 인식 화면 `/live`: Spark `reality/live.py`가 MIC 영상을 받아 한 장마다 세계를 세우고 `map`(phase live, `objects`·`laser_spot_mm`·`scale_source`)으로 낸다. 용접할 자리는 정확히, 주변 물체는 덩어리, 도구는 뺀다 | 실제 카메라가 본 세계를 사람이 실시간으로 지켜보는 화면(Tesla 자율주행 화면 기준). 쉬는 동안 팔 자세가 없어 한 장씩 세운다 |
| [0023](adr/0023-보이는-모습-두-안-사진-입히기와-가우시안-스플랫.md) | 둘러보기 지도의 보이는 모습 두 안: A 사진 입히기(위에서 본 사진 지도, 4초·0.1MB) · B 가우시안 스플랫(gsplat, 40초·4MB). 토픽 `world/photo`·`world/splat`, `/live`에서 전환. 남겨 둔 시점 A 25.1dB · B 28.1dB. 채택은 사용자 |
| [0025](adr/0025-월드-모델-접목-출처-표시와-작업-자세-미리-보기.md) | 월드 모델 접목: 둘러보기 지도가 월드 모델, 평가 틀 `wm_bench.py`, 출처 `world/photo.support_png`·`/live` 출처 겹, 작업 자세 미리 보기(유령 팔·손목 카메라 시야). Cosmos3-Edge 학습 없이는 첫 장 그대로와 같아 버림 |
| [0028](adr/0028-화각-칸-다시-보기와-지도-바뀜.md) | 화각 칸 다시 보기: 지도는 회색, 손목 카메라가 지금 보는 칸만 지금 색·높이로, 지도와 달라진 곳은 `world/live`의 바뀜(added·removed)으로 남긴다. 깊이는 화면 조각마다 지도에 맞추고, 오차가 큰 장은 판단을 쉰다. 가상 팔 `arm/depth` |
| [0029](adr/0029-둘러보기-뒤-대상을-바라보는-자세.md) | 둘러보기 뒤 대상(연결핀)을 바라보는 자세: Spark가 지도에서 풀어 `world/look`, 서버가 자기가 시킨 둘러보기이고 팔이 쉴 때만 `arm/look`, 팔은 둘러보기와 같은 길·같은 감시. 범위는 둘러보기가 다닌 곳 |
| [0030](adr/0030-지도로-낸-이음선-경로를-레이저로-따라가기.md) | 지도로 낸 이음선 경로: 바라보기 한 장으로 Spark가 칼라 끝 둘레의 관절 경로를 풀어 `world/weld`, 서버가 제안으로 들고 승인하면 `arm/decision.trace`, 팔은 그대로 따라간다(열린 고리, 실물 +6.7mm·가상 0.2mm) |
| [0031](adr/0031-대상이-사라지면-스스로-다시-둘러보기.md) | 대상이 사라지면 다시 세팅: `world/target` lost → 서버가 사람 없이 짧게 다시 둘러보게(`refind` 20곳, 연달아 두 번까지) → 지도 → 바라보기 → 이음선 경로 제안. 시간 재기 `eval_retarget.py`, 떠 둔 화면을 나란히 보는 '지도 비교' |
| [0033](adr/0033-지도는-제-색으로-스플랫은-본-곳에만.md) | 지도는 제 색으로(화각 칸 다시 보기의 회색은 `?grey=1`), 스플랫은 출처 칸이 세 시점 넘게 본 곳에만(`?seen=3|1|0`). 화면만 |
| [0032](adr/0032-둘러보기를-서지-않고-지나며-찍기.md) | 둘러보기를 서지 않고 지나며 찍기: `arm/scan.motion: sweep`, 줄의 처음·끝만 서고, 영상 ↔ 관절 시각 차이는 지도가 푼다. 기본은 서서 찍기(실물 팔 확인 전) |
| [0027](adr/0027-용접-외란을-3D로-입히고-지도로-되살리기.md) | 용접 외란(아크광·연기·불꽃)을 둘러보기의 깊이로 3D로 입히고, 지도를 길잡이로 못 믿을 픽셀만 메워 되살린다. 재는 자는 PSNR + 이음선 경계 0.5mm. 화면은 미리 계산한 시연(`/field` 단추, `/admin?view=weldfx`) |
| [0026](adr/0026-현장-대시보드와-연구자-대시보드-탭으로-잇기.md) | 탭 줄로 현장 대시보드(태블릿: `/field` 실물 인식 위의 다섯 단계·승인·결과·긴급정지, `/` 로봇 트윈)와 연구자 대시보드(맥북: 실시간 디버그·작업 기록·분석·개발 기록·인식 실험)를 잇는다. `/live`·`/field`는 같은 피드 훅 |
| [0024](adr/0024-뒤-위에서-보는-혼합-장면과-넘어가기-평가.md) | 뒤 위에서 보는 혼합 장면: 넘어가기 평가(고리·부채꼴 통째 빼기), 스플랫을 깊이에서 촘촘히 시작, `/live` 혼합 모습·뒤 위 카메라·Spark 렌더러, 둘러보기 높은 줄(`preset: chase`)·밑동 범위. 생성 모델 셋은 재 보고 버림 |
| [0022](adr/0022-시점마다-자세-다듬기와-삼각측량-모양.md) | 둘러보기 지도: 시점마다 자세 다듬기(에피폴라 + 작업대 높이 0 + 레이저 점), 레이저 줄기 스스로 보정, 휨은 물체 픽셀을 빼고, 물체 모양은 삼각측량 점으로. 맨 책상 ±3mm 안 53~69% → 95~99%, 핀 등 38.9 → 42.5mm |
| [0021](adr/0021-둘러보기-지도-다듬기-모양-이름-속도.md) | 둘러보기 지도 다듬기: 맞추기 세 겹(화면·면·윤곽), 조각 면으로 작업대 판정, 작업대 휨 빼기, 이름 투표(갈리면 비움), 물체 모양 `objects[].shape`, 모델 일을 둘러보는 동안(끝난 뒤 13초), `/live` 흰 덩어리·안개 |
| [0020](adr/0020-둘러보기-지도-2판-여러-모델-조합.md) | 둘러보기 지도 2판: 59장 촘촘히, 레이저 상태를 계약에, RoMa v2 대응점 → 팔 보정 → 삼각측량 → MoGe-2 채우기 → Grounding DINO + SAM 2.1 이름표(`objects[].label`, `scale_source: arm`) | 1판은 실물에서 실패(물체 높이 190~214mm, 대상 못 찾음). 깊이 모델 하나에 길이·자세·모양을 다 맡긴 것이 원인이었다 |
| [0019](adr/0019-작업-전-둘러보기-지도.md) | 작업 전 둘러보기 지도: 서버 `cmd/scan` → MIC 우리 서보 드라이버로 19자세 → Spark `reality/world.py`가 관절 자세 + 깊이로 `world` 지도 |

## 12. 알려진 한계와 열린 문제

| 항목 | 지금 | 할 일 |
| --- | --- | --- |
| 실제 장비 | 젯슨 팔은 MQTT 승인 연동(ADR 0011, 실기 승인→실행 미확인), 비전·카메라(다른 로봇)는 Mock | 서보 보드 응답 문제 해결 뒤 실제 팔로 승인 → 실행 확인 |
| 카메라 캘리브레이션 | Mock 그림의 대응점 4쌍 | `server/calib/{site}.json` 형식과 절차 문서 |
| 엣지 실행 | `infra/edge.sh`·`./init.sh edge` 작성, 맥에서 가짜 팔로만 확인 | Jetson(MIC-711D)에서 mosquitto와 함께 실행 확인 |
| 트윈 로봇 모델 | 시연 사이트 `weld-lab`에 우리 팔(`so101-weld`)과 작업대(ADR 0015). 조선소·공장 사이트는 대역 로봇 | 실물 팔의 실측 치수로 끝단·카메라 고치기 |
| 가상 시연의 깊이 | 렌더러가 깊이를 준다(`depth_source: sim-render`), 카메라 숫자는 어림값 | 실물: 위치를 아는 다시점 삼각측량이나 단안 깊이, 카메라 보정 |
| 인증·보안 | 현장 LAN 안 익명 접속, 운영자 로그인 없음(브라우저마다 id). 관리자 확인(`POST …/check`)도 권한 확인이 없다 | 사용자·ACL·TLS. 관리자 구분은 모델 배포 단계(4단계)에서 |
| 연구실 쪽 | 일일 분석(3단계)까지. 색인은 메모리, MIC → Spark 가져오기·분석은 손으로 돌린다 | 모델 버전·롤백, 학습 버튼, 가져오기·분석 자동 실행, MIC 오래된 기록 지우기 |
| 로봇 쪽 안전 | 서버 정지 명령 + 유언 | 서버가 죽었을 때 로봇 제어기의 통신 감시(팀원 확인), 하드웨어 E-stop은 별도 |
| 곡면 | 면 계약이 평면 | 곡면 외판이 필요하면 면 계약 확장 |
| 이동 경로 표시 | 로봇 자세만 보인다 | 이동 계획 메시지(계약 없음) |
| 태블릿 | L3·L4·L5(low 등급) 통과 | 실제 태블릿에서 터치 조작 사람 확인 |
| 이름 | `cell` = 로봇(호환을 위해 이름 유지) | 필요해지면 `unit`으로 바꾼다 |
| 기준 이미지 | 개발용 맥(M1 Max)에서만 유효 | 다른 기기에서 L4가 실패할 수 있다 |
