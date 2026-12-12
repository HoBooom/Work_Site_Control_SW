# 사용법

> 설치부터 화면 조작, 검사, 문제 해결까지. 무엇을 만드는지는 [overview.md](overview.md), 내부 구조는 [architecture.md](architecture.md).
> 명령은 모두 **저장소 루트**에서 실행한다.

목차: [1. 실행](#1-실행) · [2. 화면 구성](#2-화면-구성) · [3. 운영자 작업 따라 하기](#3-운영자-작업-따라-하기) · [4. 태블릿에서 열기](#4-태블릿에서-열기) · [5. 개발용 화면](#5-개발용-화면) · [6. 서버 단독 실행과 API](#6-서버-단독-실행과-api) · [7. 검사](#7-검사) · [8. 자주 하는 개발 작업](#8-자주-하는-개발-작업) · [9. 문제 해결](#9-문제-해결)

## 1. 실행

### 준비물

| 도구 | 버전 | 왜 | 설치(맥) |
| --- | --- | --- | --- |
| Node.js | 20 이상(개발은 20.17) | 프론트, 브로커, 검사 | `brew install node@20` |
| uv | 아무 최신 | 파이썬 서버 환경(Python 3.12~3.13을 알아서 받는다) | `brew install uv` |
| git | — | 저장소 | 맥 기본 |

uv가 없어도 `./init.sh mock`(Node Mock 서버)으로 화면은 볼 수 있다.

### 한 번에 실행

```bash
./init.sh
```

`init.sh`가 하는 일:

1. **도구 점검**: Node 20 이상, uv가 있는지 본다. 없으면 설치 방법을 알려 주고 멈춘다.
2. **의존성 설치**: `node_modules`가 없거나 잠금 파일보다 오래됐으면 `npm install`, 파이썬 환경(관제 서버 `server/.venv`, 연구실 서버 `lab/.venv`)이 잠금 파일과 다르면 `uv sync`. 최신이면 건너뛴다.
3. **포트 점검**: 1883·9001(브로커), 8090(서버), 8091(연구실 서버), 5173(프론트)을 누가 쓰고 있으면 PID와 함께 알려 준다.
4. **실행**: 브로커 + 관제 서버(Mock 장비) + 연구실 서버 + 프론트를 함께 띄운다(`infra/dev.sh`). **Ctrl+C**로 모두 내려간다.

5~10초 뒤 브라우저로 **http://localhost:5173/** 를 연다.

### 실행 모드

| 명령 | 무엇이 뜨나 | 언제 |
| --- | --- | --- |
| `./init.sh` | 브로커 + **파이썬 서버**(Mock 장비, 사이트 `ship-block`) + 프론트 | 기본 |
| `./init.sh server factory` | 같은 구성, 사이트 `factory` | 공장 사이트를 볼 때 |
| `./init.sh sim` (`npm run demo`) | 브로커 + 파이썬 서버(사이트 `weld-lab`) + **가상 팔**(훑기 → 실시간 3D 지도 → 이음선 인식 → 승인 → 레이저 추종) + 프론트 | 시연, 실물 팔이 안 될 때의 대비(5-1절, ADR 0015) |
| `./init.sh mock` | 브로커 + **Node Mock 서버** + 프론트 | 파이썬 환경이 없을 때, 서버와 비교할 때 |
| `./init.sh play ship-block-weld` | 브로커 + **녹화본 반복 재생** + 프론트 | 서버 없이 트윈만 볼 때(버튼에는 응답이 없다) |
| `LAN=1 ./init.sh` | 프론트를 모든 네트워크 주소에 연다 | 태블릿에서 열 때(4절) |
| `LAB=fake ./init.sh` | 연구자 대시보드가 가짜 기록 200건을 읽는다(처음에 만드느라 20초쯤 걸린다). `LAB=0`이면 연구실 서버를 띄우지 않는다 | 대시보드를 볼 때(6-1절) |
| `MOCK=robot,camera ./init.sh` | 목록에서 뺀 장비(여기서는 vision)를 실제 어댑터로 | 팀원 코드를 붙일 때(8절) |
| `./init.sh edge 사용자@엣지주소` | MIC-711D에 코드를 보내 브로커 + 서버를 띄우고(팔은 젯슨 브리지가 MQTT로), 이 맥의 프론트를 거기에 붙인다 | 실제 로봇(4-1절) |
| `DEPLOY=0 ./init.sh edge …` | 엣지는 건드리지 않고 프론트만 붙인다 | 엣지가 이미 돌고 있을 때 |
| `./init.sh --setup` | 설치만 | 처음 한 번, 오프라인 전에 |
| `./init.sh --check` | 점검만(설치·실행 없음) | 무엇이 모자란지 볼 때 |

`npm run dev`도 같은 실행 부분(`infra/dev.sh`)을 부른다. 다만 설치·점검은 하지 않는다.

### 주소

| 화면 | 주소 |
| --- | --- |
| 현장 대시보드 · 작업 화면(태블릿) | http://localhost:5173/field (시연은 `?site=weld-lab`, 4-2절) |
| 현장 대시보드 · 로봇 트윈 | http://localhost:5173/ (사이트 고르기: `?site=factory`, 시연은 `?site=weld-lab`) |
| 연구자 대시보드(맥북) | http://localhost:5173/admin (작업 기록, 6-1절) · `?view=debug` 실시간 디버그 · `?view=devlog` 개발 기록 · `/live` 인식 실험 |
| 트윈 랩(실시간) | http://localhost:5173/lab?site=ship-block&source=mqtt |
| 로봇 랩 | http://localhost:5173/lab/robot |
| 서버 API 문서 | http://localhost:8090/api/docs (파이썬 서버만) |

## 2. 화면 구성

```
┌ 상태 줄: 로고 · 사이트 이름 ······················· 시계 · 연결 상태 · 운영자 ┐
│ 사이드 패널          │손│ 3D 트윈                          [전경|스파이더 1|2] │
│  로봇을 안 골랐으면   │잡│  ┌ 알람 카드 ┐                                    │
│   → 로봇 카드 목록    │이│  └──────────┘                                     │
│  골랐으면 → 로봇 패널 │  │            (브로커가 끊기면 아래에 안내 띠)          │
├ 하단 독: [스파이더 1][스파이더 2][알람 n] ··················· [전체 긴급정지] ┤
```

| 부분 | 하는 일 |
| --- | --- |
| 상태 줄 | 사이트 이름, 시계, 브로커 연결 상태, 이 브라우저의 운영자 id |
| 3D 트윈 | 현장 3D. 로봇을 누르면 고른다. 드래그로 돌리고 휠·핀치로 확대. 오른쪽 위 버튼으로 카메라 프리셋(고른 로봇을 따라간다) |
| 로봇 패널 | 큰 숫자(실행 중·완료·정지면 진행률, 그 밖에는 AI 신뢰도), 상태 배지, 카메라 영상 + 경로, 메트릭(신뢰도·추론 지연·외란 강도), 안내 띠, 큰 작업 버튼, 머리의 **이 로봇 정지** |
| 손잡이 | 끌어서 패널 폭을 바꾼다. 두 번 누르면 좁게/반반. 키보드 좌우 화살표도 된다 |
| 알람 카드 | 활성 알람(치명이 위, 최신이 위). 누르면 그 로봇 패널이 열린다 |
| 하단 독 | 로봇 버튼(상태 글자 + 색 점: 주황 승인 대기, 파랑 실행 중, 초록 확인 대기, 빨강 정지. 작업 중이면 빛난다), 알람 열기·닫기, **전체 긴급정지**(늘 보인다) |
| 상태 알림 | 트윈 오른쪽 아래. 승인 대기·용접 시작·용접 완료·정지와 새 알람을 소리와 함께 띄운다. 승인 대기·완료·정지는 처리할 때까지 남고, 누르면 그 로봇으로 간다 |

세로 화면에서는 트윈이 위, 패널이 아래로 간다.

색 규칙: **파랑은 주 동작**(승인하고 용접 시작, 합격), **빨강은 멈춤**(긴급정지, 정지 상태, 치명 알람)에만 쓴다. 영상 위 경로는 제안 빨강, 수정 중 노랑, 수렴 실패 주황, 완료 초록이다.

## 3. 운영자 작업 따라 하기

`./init.sh`로 띄운 Mock 환경에서 그대로 따라 할 수 있다. Mock 로봇은 용접에 8초쯤 걸린다.

### 상태별 버튼

버튼은 **서버가 보낸 상태로만** 켜진다. 누른 뒤 서버가 답할 때까지 버튼이 잠깐 잠긴다(화면을 미리 바꾸지 않는다).

| 상태(배지) | 안내 띠 | 작업 버튼 |
| --- | --- | --- |
| 대기 `idle` | AI 경로 제안을 기다리는 중 | — |
| 승인 대기 `proposed` | 제안 경로를 확인하고 승인·수정·거부한다 | 수정 · 거부 · **승인하고 용접 시작** |
| 수정 중 `editing` | 영상 위에 용접선을 따라 다시 그린다 | 수정 취소 · 거부 |
| 용접 중 `running` | 용접 중 | — |
| 확인 대기 `completed` | 용접이 끝났다. 결과를 확인한다 | 불합격 · **합격** |
| 일시정지 `paused` / 긴급정지 `estopped` | 확인 뒤 재개한다 | 재개 |
| 오프라인 | 서버와 연결이 끊겼다 | 모두 막힘 |

**이 로봇 정지**는 긴급정지·오프라인이 아니면 늘 누를 수 있다.

### 따라 하기

1. **로봇 고르기**: 3D 트윈에서 로봇을 누르거나, 패널의 로봇 카드, 하단 독의 로봇 버튼을 누른다. 1.5초쯤 뒤 **승인 대기**가 되고 영상 위에 붉은 제안 선이 뜬다.
2. **승인·거부**: **승인하고 용접 시작**, 또는 **거부**(작업을 닫고 대기로, 곧 새 제안). 트윈에서 로봇이 움직이고(토치에 아크), 큰 숫자가 진행률로 바뀌어 오른다.
3. **결과 확인**: **확인 대기**가 되면 **합격** 또는 **불합격**. 둘 다 기록하고 대기로 가며 곧 다음 제안이 온다. 불합격이면 "불합격 n건: 관리자 현장 확인 대기" 경고가 뜨고, 관리자가 확인을 적으면 풀린다(`POST /api/tasks/{task_id}/check`, 화면은 연구자 대시보드 `/admin`, 6-1절). 불합격이 3건 이어지면 그 로봇이 **일시정지**되고(`FAIL_STREAK`) **재개**로 푼다(ADR 0013).
4. **수정**:
   1. 승인 대기에서 **수정** → 영상이 멈추고 테두리가 노랗게 바뀐다("프레임 정지 · 여기에 그리기").
   2. 마우스나 손가락으로 **용접선을 따라** 긋고 손을 뗀다. 손을 뗄 때 한 번만 서버로 간다(짧게 톡 친 것은 보내지 않는다).
   3. 성공: 서버가 실제 용접선에 맞춘 경로로 다시 **승인 대기**. 신뢰도는 수렴 점수로 바뀐다.
   4. 실패(용접선에서 먼 선): **수정 중** 그대로, 주황 선과 "수렴 실패" 알람. 붉은 점선 가까이 다시 긋는다.
   5. 그만두려면 **수정 취소** → 수정 전 제안으로 돌아간다.
5. **정지와 재개**:
   - **이 로봇 정지**: 그 로봇만 긴급정지. **전체 긴급정지**: 사이트의 모든 로봇. 확인 창 없이 바로 간다.
   - **재개**: 하던 작업이 있으면 승인 대기로(용접 중에 멈췄다면 **남은 경로만** 제안, 진행률은 이어진다), 없으면 대기로.
6. **알람**: 하단 독의 **알람 n**으로 카드를 연다. 알람을 누르면 그 로봇 패널로 간다. 해결되면(재개 등) 알람이 사라진다.
   - `ESTOP` 긴급정지(치명) · `ROBOT_FAULT` 팔이 실패·무응답으로 일시정지 · `CAMERA_LOST` 팔 영상·상태 끊김(경고) · `HEARTBEAT_LOST` 운영자 화면 끊김으로 일시정지 · `SCENE_CHANGED` 카메라 장면이 크게 바뀌어 일시정지(실제 카메라) · `SNAP_FAILED` 수렴 실패 · `CMD_REJECTED` 서버가 명령을 거부(이미 지난 작업에 대한 명령 등)
7. **끊김 표시**:
   - 브로커가 끊기면: 트윈이 회색, 아래에 안내 띠. 다시 붙으면 사라지고 서버가 지금 상태를 다시 보낸다.
   - 서버가 죽으면: 로봇이 **오프라인**, 버튼이 막힌다. 서버가 돌아오면 복구.
   - 용접 중에 브라우저 탭을 닫으면(운영자 화면 끊김) 3초 뒤 서버가 그 로봇을 **일시정지**한다.

## 4. 태블릿에서 열기

```bash
LAN=1 ./init.sh
```

`init.sh`가 맥의 주소를 찍어 준다(예: `http://192.168.0.12:5173/`). 맥과 같은 와이파이의 태블릿 브라우저로 연다. 맥 방화벽이 Node 연결을 물으면 허용한다.

태블릿에서 볼 것: 손가락으로 수정 선 긋기(그리는 동안 페이지가 스크롤되지 않아야 한다), 버튼 크기(주 버튼 64px), 가로·세로 배치.

## 4-2. 시연: 현장 대시보드(태블릿)와 연구자 대시보드(맥북) (ADR 0026)

모든 화면 위에 탭 줄이 있다. 큰 탭 **현장 대시보드(태블릿)** · **연구자 대시보드(맥북)**, 그 안의 작은 탭으로 바꾼다. 탭은 주소의 `site`·`cell`·`broker`를 들고 간다.

| 큰 탭 | 작은 탭 | 주소 | 무엇 |
| --- | --- | --- | --- |
| 현장 | 작업 화면 | `/field` | 실제 주변 인식(둘러보기 지도·혼합 모습·뒤 위에서) 위에 다섯 단계(둘러보기 → 용접 자리 찾기 → 사람 승인 → 레이저 추종 → 결과 확인), 팔·용접할 자리·지도 카드, 승인·거부·합격·불합격·재개·주변 둘러보기, 긴급정지 |
| 현장 | 로봇 트윈 | `/` | 여러 로봇의 3D 트윈, 경로 수정(그리기) |
| 연구 | 실시간 디버그 | `/admin?view=debug` | 흐름도(토픽마다 마지막으로 받은 지 몇 초), 인식 요약(map·world·photo·splat·팔), 토픽 표와 고른 토픽의 마지막 내용. 받기만 한다 |
| 연구 | 작업 기록 · 분석 | `/admin`, `/admin?view=analysis` | 6-1절 |
| 연구 | 개발 기록 | `/admin?view=devlog` | 개발 기록·보고서·ADR을 그림과 함께(그림은 개발 서버에서만) |
| 연구 | 용접 외란 | `/admin?view=weldfx` | 가상 아크광·연기·불꽃을 입힌 영상과 되살리기 여섯 방법의 표·그림(ADR 0027) |
| 연구 | 인식 실험 | `/live` | 보이는 모습·출처·미리 보기·보기를 모두 바꿔 보는 화면(5-2절) |

- **실물 시연**: `./init.sh edge 사용자@MIC주소`(4-1절) 뒤 태블릿은 `http://<맥 IP>:5173/field`(`LAN=1`), 맥북은 `http://localhost:5173/admin?view=debug`. 오른쪽 위 띠가 **실물 · 우리 팔**이면 실물 자료다.
- **시연(가상 팔)**: `./init.sh sim` 뒤 `/field?site=weld-lab`. 띠가 **시연 · 가상 팔**(렌더러 깊이)로 바뀐다. 가상 팔은 둘러보기 지도가 없어 '주변 지도: 없음'이고, 단계는 작업 상태로 간다.
- 단계와 버튼은 서버가 보낸 상태로만 바뀐다(누른 뒤 응답을 받으면 바뀐다). 경로 수정은 로봇 트윈에서 한다.
- **실시간 화각**(ADR 0028): `/live`·`/field`에서 둘러보기 지도가 있으면 지도는 회색, 손목 카메라가 지금 보는 칸만 컬러다. 지도와 달라진 곳은 주황 덩어리(새로 생김)·빨간 점선(없어짐)과 높이 이름표로 남고, 카메라가 떠나도 회색으로 남는다. `/live` 오른쪽 아래 '실시간 화각'으로 끄고 켠다(`?fov=0`이면 꺼서 연다). 위 띠: '화각 다시 보는 중 · 자세 출처 · 바뀜 수'. '팔이 시작 자세가 아님'이면 실물 팔이 둘러보기 시작 자세에서 움직였고 관절 각이 없어 칸을 고치지 않는 중이다. '깊이 흔들림(판단 쉼)'은 그 장의 깊이를 못 믿어 색만 칠한 것이다. 시연에서 바뀜을 만들려면 `SIM_ARGS="--change-after-scan 25" ./init.sh sim` 뒤 둘러보기를 하고, `world.py --depth recon-sim`과 `live.py --depth sim`을 띄운다(`reality/docs/README.md`).
- **지도 색과 스플랫**(ADR 0033): 지도는 이제 회색이 아니라 제 색이다(예전처럼 보려면 `?grey=1`). 스플랫은 세 시점 넘게 본 곳에만 그린다: `?seen=1`(한 시점이라도), `?seen=0`(거르지 않음).
- **대상 바라보기 자세**(ADR 0029): 둘러보기가 끝나고 지도가 연결핀을 찾으면, 팔이 시작 자세에 머물지 않고 핀이 손목 카메라 가운데에 오는 자세로 간다(둘러보기 끝 → 약 40초 뒤 지도 → 약 10초 이동). 움직이는 동안 '대상 바라보는 자세로', 닿으면 `/live` 위 띠에 '연결핀 바라보기 자세 · 152mm'. 대상이 없거나 팔 범위 밖이면 그렇게 적고 시작 자세에 둔다. 끄려면 서버를 `WELD_SCAN_LOOK=0`으로 띄운다(`./init.sh edge …` 앞에 붙인다). 자세는 서버가 시킨 바로 그 둘러보기의 것만 보낸다(지난 지도를 다시 내도 팔은 움직이지 않는다).
- **연결핀 이음선 레이저 따라가기**(ADR 0030): 바라보기 자세에 닿으면 Spark가 그 한 장으로 칼라 끝 둘레의 경로를 풀어(약 20초) 제안으로 낸다(모델 `map-seam/1`, 카메라 영상에 분홍 경로). 승인하면 팔이 첫 점(핀에서 약 11cm)으로 내려가 레이저로 칼라 끝을 따라가고(23점이면 약 40초) 바라보기 자세로 돌아온다. 정지·긴급정지는 그 자리에 선다. 결과 판정(ok·fail)은 사람이 한다. 기록은 MIC `data/robot/weld-traces/<시각>-<plan_id>/`(점마다 영상·관절·레이저 점), 재기는 `reality/exp/eval_weld.py`. 끄려면 서버를 `WELD_MAP_SEAM=0`으로 띄운다. 지금은 열린 고리라 실물에서 칼라 끝 옆 4~10mm를 지난다.
- **대상이 사라지면 다시 세팅**(ADR 0031): 팔이 연결핀을 바라보는 동안 핀을 옮기면 약 1초 안에 '용접 대상이 사라졌다 · 주변을 다시 둘러보는 중'이 뜨고, 팔이 스스로 짧게 둘러본 뒤(가까운·가운데 줄 20곳) 옮긴 핀을 다시 바라보고 새 경로를 제안한다. 승인 대기 중이던 제안은 거둔다. 사람 없이 하는 둘러보기는 연달아 두 번까지이고, 넘으면 '주변 둘러보기'를 눌러 달라는 알람이 뜬다. 끄기 `WELD_AUTO_RESCAN=0`, 줄 고르기 `WELD_RESCAN_PRESET=around`(59곳), 횟수 `WELD_RESCAN_MAX`. 브리지를 다시 띄운 직후에는 관절 각을 몰라 판단하지 못한다: 둘러보기를 한 번 누른다. 시간 재기 `uv run --project sim python reality/exp/eval_retarget.py --broker <MIC>:1883 --until-ready 1`(듣기만 한다). 가상 팔: `SIM_ARGS="--scene pin --look-hold-s 300 --move-target-after-look 60" ./init.sh sim`.
- **지도 비교**(ADR 0031): `uv run --project sim python reality/snap_export.py --broker <MIC>:1883 --name <이름> --title <제목> --group <묶음>`으로 지금 화면을 떠 두면(`data/snaps/`), 연구자 대시보드 탭 '지도 비교'(`/admin?view=compare`)에서 둘을 골라 현장 대시보드 그대로 나란히 본다. 한 장만 보려면 `/field?snap=<이름>`. 개발 서버에서만 보인다.
- **지나며 찍는 둘러보기**(ADR 0032, 기본은 꺼짐): 서버를 `WELD_RESCAN_MOTION=sweep`(스스로 다시 둘러볼 때만) 또는 `WELD_SCAN_MOTION=sweep`(사람이 누른 둘러보기까지)로 띄우면 팔이 줄의 처음·끝만 서고 사이는 지나며 찍는다(`WELD_SCAN_SWEEP_DEG_S`, 기본 15). 가상 팔로 보기: `SIM_ARGS="--scene pin --real-pace --scan-lag-ms 60" WELD_SCAN_MOTION=sweep ./init.sh sim` + `world.py --depth recon-sim`(로그에 '영상 ↔ 관절 각 시각 차이 −60ms'). 재기: `uv run --project sim --with scipy python reality/exp/eval_sweep.py`, 실물 영상에 번짐 입히기 `reality/exp/sweep_blur.py <둘러보기> <새 폴더> --exposure-ms 20 [--rolling-ms 33]`. 실물 팔: MIC 브리지는 지나며 찍기를 안다(2026-12-10 한 번 돌림, 92초). 서버는 기본(서서 찍기)으로 떠 있다. 둘러보기를 눌러도 팔이 2분쯤 안 움직이면 통신이 아니라 서보 보드 USB 리셋이 오래 걸리는 것이다(브리지 기록에 '장치가 빠졌다 N초 만에 다시 잡혔다').
- **용접 외란 시연**(ADR 0027): 작업 화면 오른쪽 '용접 외란 시연' → 원본 · 용접 중 · 영상만 보정 · 지도로 복원을 눌러 바꾸고, 세기(약하게·보통·세게)와 숫자 둘(이음선 경계가 남은 몫 · 원본과 닮은 정도)을 본다. 미리 계산한 결과라 브로커 없이도 뜬다. 다시 만들기는 `reality/docs/devlog/2026-12-10-용접-외란과-지도-복원.md` 8절.

## 4-1. 실제 로봇 팔(MIC-711D)

팀원 팔([nth0709/Adventech-Aiot](https://github.com/nth0709/Adventech-Aiot), 5축 SO-101 + 레이저 선 추적)은 MIC-711D(젯슨)에 USB로 물려 있다. **팔 제어는 젯슨이 하고, 관제 서버는 MQTT로 경로 승인·진행 확인·완료 확인만** 한다(ADR 0011). 서버도 젯슨에서 돌고, 맥은 화면만 붙는다.

```
젯슨 팔 브리지(tools/arm-bridge)  ── arm/plan·frame·status ──→  관제 서버  ──→  화면(카메라·제안 경로)
   팀원 follow5.py              ←── arm/decision·stop·result ──             ←──  승인·거부·정지·합격·불합격
```

**엣지에서 처음 한 번**:

```bash
git clone https://github.com/nth0709/Adventech-Aiot ~/aiot && cp -r ~/aiot/so101_arm ~/so101_arm
cd ~/aiot/laser_tracker && python3 follow5.py --save-rest && python3 follow5.py --teach
curl -LsSf https://astral.sh/uv/install.sh | sh
```

브로커는 엣지 하나만 쓴다(맥 브로커는 edge 모드에서 띄우지 않는다). 엣지에 시스템 mosquitto가 이미 돌고 있으면 TCP 1883(서버·팔)과 **웹소켓 9001(웹 화면)**을 밖으로 열어 둔다. mosquitto 2.x는 listener가 없으면 127.0.0.1:1883만 받는다:

```bash
sudo tee /etc/mosquitto/conf.d/lan.conf <<'EOF'
listener 1883 0.0.0.0
listener 9001 0.0.0.0
protocol websockets
allow_anonymous true
EOF
sudo systemctl restart mosquitto
```

mosquitto가 없으면 `sudo apt install -y mosquitto && sudo systemctl disable --now mosquitto`(그러면 `edge.sh`가 저장소 설정으로 직접 띄운다). `allow_anonymous true`는 인증 없이 누구나 붙으므로 실험실 내부망에서만.

**맥에서 한 번**: `ssh-copy-id 사용자@엣지주소`(비밀번호 없이 접속).

**MIC에서 한 번**: 팔 브리지를 MIC의 상주 서비스로 등록한다. **팔은 MIC가 돌린다.** 맥은 신호(승인·거부·정지)만 보낸다.

```bash
bash ~/welding-hitl/tools/arm-bridge/install-service.sh
```

(코드는 아래 `./init.sh edge`가 `~/welding-hitl`로 보낸다. 처음이면 그것을 먼저 한 번 돌린다. 영상만 보려면 `--camera-only`를 붙인다. 상태·로그·지우기는 `tools/arm-bridge/README.md`.)

**실행(맥)**: 브로커 + 서버 + 웹을 띄운다. 팔 브리지는 띄우지 않는다(MIC 서비스가 이미 돌고 있다. 새 코드를 보낸 뒤 그 서비스를 다시 시작만 한다).

```bash
LAN=1 ./init.sh edge 사용자@엣지주소
```

MIC에서 팔을 직접 돌릴 때(`python3 follow5.py …`)는 브리지가 카메라를 내준다. `--snap /tmp/arm_snap.jpg`를 주면 그 화면도 관제에 뜬다.

같은 공유기가 아니면 Tailscale 주소(`100.x.x.x`)를 써도 된다. 이때 태블릿도 Tailscale에 붙어 있어야 맥 화면(5173)이 엣지 브로커에 닿는다. 태블릿은 엣지의 `http://<엣지 IP>:8090/`을 바로 여는 편이 쉽다. 맥 화면(5173)은 브로커에 직접 붙지 않고 개발 서버를 거친다(`/mqtt` → 엣지 9001, `frontend/vite.config.ts`). 브라우저는 맥하고만 통신하므로, macOS가 그 브라우저의 "로컬 네트워크" 접근을 막아 둔 경우에도 붙는다. 엣지 화면(8090)을 맥 브라우저로 직접 열 때 "다시 연결 중"이면 9절 문제 해결을 본다.

| 환경변수 | 기본 | 뜻 |
| --- | --- | --- |
| `MOCK` | `vision,camera` | Mock으로 쓸 것. `robot`을 넣으면 팔 없이 전부 Mock |
| `WELD_ROBOT_CELL` | 사이트의 첫 로봇(`spider-1`) | 팔이 맡는 로봇. 나머지는 Mock |
| `WELD_ARM_TRAVEL_S` | `10` | 팔이 진행률을 보내지 않을 때 시간으로 추정하는 용접 시간 |
| `EDGE_DIR` | `welding-hitl` | 엣지 홈 아래 보낼 폴더 |

승인 연동의 동작(`spider-1`, MIC 서비스가 한다):

1. 브리지가 팔 카메라로 선·시작점·끝점을 찾는다. 인식을 그린 영상이 카메라 칸에 뜬다(팔이 종이를 보는 자세여야 한다. 서비스를 `--observe`로 등록하면 브리지가 한 번 올린다).
2. 파란 시작점과 빨간 끝점이 둘 다 보이는 같은 선이 1초 이어지면 경로를 보낸다 → **승인 대기**. 팔은 움직이지 않는다.
3. **승인**: 경로(사람이 고쳤으면 고친 경로)가 팔로 가고 `follow5.py`가 돈다. 카메라 칸은 팀원 추적 화면, 영상 위 제안 선은 그리지 않는다(카메라가 팔과 함께 움직인다). **거부**: 팔은 10초 쉬고 다시 찾는다.
4. 끝나면 **확인 대기** → 합격·불합격이 팔에도 간다(기록용. 팔은 다시 하지 않는다).
5. 팔이 실패를 알리거나, 5초 넘게 조용하거나, 승인 뒤 8초 안에 시작하지 않으면 **일시정지 + `ROBOT_FAULT`**. 정지·긴급정지는 팔에 `arm/stop`.

맥에서 팔 없이 시험(브로커·서버를 띄운 뒤, 팀원 저장소를 받아 둔 폴더와 녹화 영상):

```bash
uv run --no-project --with paho-mqtt --with opencv-python-headless --with numpy python -u tools/arm-bridge/arm_bridge.py --code ~/aiot/laser_tracker --video ~/aiot/laser_tracker/runs/z_run11.avi --fake-follow5 --line-only
```

트윈에는 아직 SO-101 모델이 없어 `spider-1` 자리의 4족 로봇이 같은 진행률로 움직인다.

## 5. 개발용 화면

### 트윈 랩 `/lab`

사이드 패널 없이 3D 씬만 띄운다. 주소 인자로 장면을 고정한다.

```
/lab?site=ship-block&fixture=ship-block-basic&t=3200&preset=spider-1&quality=high&freeze=1   녹화본의 3.2초 시점에 멈춤
/lab?site=ship-block&source=mqtt                                                            브로커 실시간
```

| 인자 | 뜻 |
| --- | --- |
| `site` | `ship-block`, `factory` |
| `fixture` | 녹화본(`digital-twin/fixtures/*.jsonl`): `ship-block-idle`, `-basic`, `-weld`, `-edit`, `-alarm`, `-offline`, `-stale`, `factory-idle`, `factory-weld-basic` |
| `t` | 녹화본 시각(ms) |
| `preset` | 카메라: `overview`(전경) 또는 로봇 id |
| `quality` | `high`, `low`(태블릿용) |
| `freeze` | 1이면 시계를 멈춘다 |
| `source=mqtt` | 녹화본 대신 브로커에서 받는다 |

브라우저 콘솔에서 `window.__twin.state()`로 지금 상태를 볼 수 있다(검사가 쓰는 디버그 API, [digital-twin/docs/harness.md](../digital-twin/docs/harness.md)).

### 로봇 랩 `/lab/robot`

로봇 하나를 바닥이나 벽에 붙여 놓고 슬라이더로 관절을 움직인다.

```
/lab/robot?robot=spider-welder&mount=wall&j=arm_2:30,fl_knee:-20
```

## 5-1. 가상 학습 환경 (`sim/`)

관제와 따로 도는 가상 팔이다(ADR 0012). 우리 팔(SO-101 + 레이저·카메라 끝단)을 MuJoCo에 올려 두 과제(연결핀 원통 둘레, 사각 파이프 맞대기)의 이음선을 겨눠 본다. 자세한 내용은 `sim/docs/README.md`.

```
uv sync --project sim
uv run --project sim python sim/fetch_so101.py     # 공식 SO-101 모델 받기(18MB, 한 번)
uv run --project sim python sim/make_model.py      # 모델·장면 생성
uv run --project sim python sim/render.py scene_pin collar_left --at -45   # 그림 → sim/out/
uv run --project sim python sim/reach.py           # 닿는 범위 표
```

**시연(가상 팔을 관제에 붙이기, ADR 0015)**: `./init.sh sim`. 가상 팔이 실물 팔과 같은 MQTT `arm/*`로 서버에 붙어 작업을 되풀이한다. 작업물을 조금씩 다른 자리에 놓고 → 손목 카메라로 작업대를 훑어 실시간 3D 지도를 쌓고(트윈 셀 위 점과 빨간 이음선) → 이음선 위로 가서 가까이 보고 → 인식 모델이 경로를 제안한다. 관제에서 **승인**하면 레이저가 이음선을 따라가고(빛나는 비드, 트윈 팔이 같이 움직임), 끝나면 추종 오차가 상태 메시지로 오고 **합격/불합격**을 누르면 다음 작업물로 간다. 옵션은 `SIM_ARGS="--scene pin --smoke 0.4"`처럼 준다. 학습·MIC 측정·결과 표는 [sim/docs/demo.md](../sim/docs/demo.md), 발표 대본은 [demo.md](demo.md).

**작업 중 지도와 따라 보기(ADR 0017)**: 가상 팔은 가까이 보기·따라가기 동안에도 지도를 쌓는다(1초마다 갱신). 오래 못 본 점은 옅어지고, 손목 카메라 자리는 파란 사각뿔로 보인다. 화면 오른쪽 위 프리셋 줄의 **따라 보기**를 누르면 손목 카메라 뒤에서 그 카메라가 보는 곳을 따라간다(다른 프리셋을 누르면 돌아온다). 끄려면 `SIM_ARGS="--no-live-map"`. 팔 자세 오차를 흉내 내려면 `SIM_ARGS="--joint-noise-deg 0.25 --handeye-err 1 2"`. 실험 명령과 결과는 [sim/docs/map-experiments.md](../sim/docs/map-experiments.md).

## 5-2. 실물 인식 화면 (`/live`, ADR 0018)

실제 팔 카메라가 본 세계를 Tesla 자율주행 화면처럼 실시간으로 본다. 용접할 자리(이음선 둘레와 대상 덩어리)는 제 색 점과 주황 이음선으로 정확히, 주변 물체는 회색 덩어리로 대충 모양만 그린다. 우리 카메라와 보는 범위, 레이저 광선과 점, 오른쪽 위에 원본 영상, 위에 연결·장/초·지연이 보인다. 3초 넘게 새 장면이 없으면 '인식이 멈췄다'가 뜬다. 아래 오른쪽에서 **따라 보기**·**위에서**·**돌려 보기**(끌어서 돌린다)를 고른다. 이 화면은 보기만 하고 명령을 보내지 않는다.

실물: 인식은 Spark에서 돈다(모델이 Spark에만 있다). Spark의 저장소 폴더에서:

```bash
BROKER=<MIC 주소>:1883 bash reality/spark.sh start
```

맥에서 개발 서버를 MIC 브로커에 붙여 `http://localhost:5173/live`를 연다.

```bash
VITE_BROKER_URL=ws://<MIC 주소>:9001 npm run dev -w frontend
```

맥만으로(Mock, 모델·팔 없이): `npm run broker`, `uv run --project sim python reality/live.py --broker localhost --depth flat --feed tests/reality/data/arm-frame.jpg`, `npm run dev -w frontend` 셋을 띄우고 `/live`를 연다. 가짜 깊이에 상자 둘이 올라가 대상 1·주변 물체 1로 보인다. 다른 셀은 `/live?site=…&cell=…`. 시연(`./init.sh sim`)의 가상 팔 지도도 같은 화면에 그려진다. 자세한 흐름과 배우는 순서는 [reality/docs/README.md](../reality/docs/README.md).

**작업 전 둘러보기(ADR 0019, 지도 2판 ADR 0020, 다듬기 ADR 0021·0022)**: 아래 가운데의 **주변 둘러보기**를 누르면 서버를 거쳐 팔이 주위를 59자세로 돌며 찍고(가까운·가운데·먼 고리 19곳씩, 밑동 10°마다, 시작 자세 2), 시작 자세로 돌아온다. 둘러보는 동안 레이저를 끄고 끝나면 켠다(스위치가 없는 지금 실물은 상시 켜짐으로 표시). 끝나고 약 16초 뒤 물체 이름표(연결핀·의자·전선 …)가 붙은 지도가 뜬다(ADR 0021. 시점마다 자세를 다듬어 먼 책상까지 평평하게, ADR 0022). 그동안 위에 '주변 둘러보는 중'과 진행률이 뜨고, 끝나면 둘레 물체가 실제 모양의 흰 덩어리로(대상은 파란 껍질), 찍은 자리는 옅은 파란 사각뿔로 지도 바탕에 남는다. 밑동에서 0.38m보다 먼 곳은 안개로 흐려지고 0.54m에서 사라진다. 시점마다 이름이 갈린 물체는 이름표 없이 덩어리만 나온다. 작업 중(제안·승인·실행)에는 서버가 거절하고 그 까닭이 화면에 뜬다. 지도는 Spark의 `world` 서비스가 만든다.

```bash
BROKER=<MIC 주소>:1883 bash reality/spark.sh start world
```

**출처 표시와 작업 자세 미리 보기(ADR 0025)**: 사진·스플랫·혼합 모습에서 **출처 표시**(`&trust=1`)를 켜면 책상 위에 둘러보기가 덜 본 곳을 칠한다(여러 시점이 본 곳 = 비움, 한두 시점 = 옅은 노랑, 메움 = 주황, 생성 = 보라 빗금, 못 본 곳 = 회색 빗금). 왼쪽 아래 범례가 종류마다 몫을 쓴다. 혼합 모습에 대상이 있으면 **작업 자세**(`&preview=1`)가 대상 위로 갈 팔을 파랗게 비쳐 그리고(팔은 움직이지 않는다), 보기 **미리 보기**(`&view=preview`)는 그 손목 카메라가 볼 것을 지도로 그린다. 출처는 지도가 다시 만들어질 때부터 실린다(옛 사진 지도는 버튼이 안 보인다). 생성 월드 모델 평가(Spark): `python reality/exp/wm_bench.py reality/docs/img/v7 data/scans/<id> … [--export data/wm/<이름>] [--pred 이름=폴더]`, Cosmos3-Edge `~/env_cosmos/bin/python reality/exp/wm_cosmos.py data/wm/<이름> data/wm/cosmos`. 지도 그림을 고치는 모델: Sim-Transfer `~/src/wm/cosmos-framework/.venv/bin/python reality/exp/wm_transfer.py data/wm/<이름> data/wm/transfer --controls blur,edge`, ArtiFixer `wm_bench.py … --export data/wm/<이름> --artifixer` 뒤 `~/env_af/bin/python reality/exp/wm_artifixer.py data/wm/<이름> data/wm/artifixer`(셋 다 화면에는 넣지 않았다, ADR 0025).

**혼합 모습과 뒤 위에서 보기(ADR 0024)**: 보이는 모습의 넷째 **혼합**(`/live?look=hybrid`)은 깔개(책상 평균 색)·안개 위에 스플랫, 인식한 형태, 우리 팔 모델을 한 장면에 놓는다. 사진·스플랫이 아직 안 왔어도 고를 수 있다(온 것만으로 그린다). 보기 버튼은 **따라 보기**(손목 카메라 뒤, `&view=follow`) · **뒤 위에서**(팔 뒤 위에서 내려다봄, `&view=chase`. 혼합의 기본) · **위에서** · **돌려 보기**. 책상을 사진 판으로 바꿔 견주려면 `&desk=photo`. 화면의 팔 자세는 팔이 관절 각을 알려 주면 그 값, 아니면 인식한 카메라 자세에 맞춘 값이다. 둘러보기에 높은 줄 10곳(책상 위 296mm)을 더하려면 서버를 `WELD_SCAN_PRESET=chase`로 띄운다(`./init.sh edge …` 앞에 붙인다). 한쪽에 의자 같은 것이 가까워 먼 고리에서 둘러보기가 멈추면 `WELD_SCAN_OUTER_PAN=-90,30`처럼 먼 고리·높은 줄의 밑동 범위를 줄인다. 넘어가기 평가(Spark): `python reality/exp/devfig_chase.py reality/docs/img/v6 data/scans/<id> … [--screen]`.

**보이는 모습(ADR 0023)**: 지도가 뜬 뒤 오른쪽 아래 **보이는 모습**에서 셋을 바꿔 본다. **인식 그대로**(흰 덩어리), **사진 입히기**(인식한 형태 위에 실제 사진. 지도 뒤 약 4초), **스플랫**(가우시안 스플랫. 지도 뒤 약 45초). 아직 안 온 것은 못 누른다. 주소로도 고른다: `/live?look=photo`, `/live?look=splat`, 위에서 보기 `&view=top`. 대상 테두리·이음선·높이 숫자는 어느 모습에서나 인식 값이다. Spark에서 `WORLD_LOOKS=photo bash reality/spark.sh start world`면 사진만, 빈 값(`WORLD_LOOKS=`)이면 둘 다 안 만든다. 저장한 둘러보기로 다시 만들어 화면에 내기:

```bash
PATH=$HOME/env_depth/bin:/usr/local/cuda/bin:$PATH python reality/world.py --replay data/scans/<scan_id> --depth recon --cache --looks photo,splat --broker <MIC 주소>:1883 --publish
```

팔 카메라 영상이 멈추면(MIC 기록에 `select() timeout`) 브리지가 6초 뒤 스스로 끝나고 서비스가 다시 띄운다. 둘러보기는 새 영상이 없으면 팔을 움직이지 않는다(`tools/arm-bridge/README.md`).

지도 만드는 법은 `WORLD_DEPTH`로 고른다. 기본 `recon`(2판: RoMa v2 + 팔 보정 삼각측량 + MoGe-2 + Grounding DINO·SAM 2.1), `mapanything-mv`(1판). 저장한 둘러보기를 다시 계산해 화면에 내고 화면 모음을 남기려면 Spark에서:

```bash
~/env_depth/bin/python reality/world.py --replay data/scans/<scan_id> --depth recon --broker <MIC 주소>:1883 --publish --report data/reports/<이름>.html
```

맥만으로(Mock): `./init.sh sim`을 띄우고, 다른 창에서 지도 서비스를 띄운 뒤(2판을 모델 없이 보려면 `--depth recon-sim`) `http://localhost:5173/live?site=weld-lab`에서 누른다(가상 팔이 둘레에 원기둥·상자·기둥을 둔다).

```bash
uv run --project sim python reality/world.py --broker localhost --site weld-lab
```

실물 팔은 사람이 옆에 있을 때 돌린다. 팔은 10°씩 움직이고, 서보 부하가 60%를 넘거나 레이저 점이 시작 자세보다 30px 넘게 바깥으로(= 더 가까이) 두 장 연달아 가면 멈추고 지나온 길로 돌아간다. 실물 지도는 Spark가 모든 시점을 관절 자세와 함께 MapAnything에 한 번에 넣어 만든다(`mapanything-mv`).

받은 시점은 `data/scans/<scan_id>/`에 남는다. 다시 계산하고 **실패 화면 모음**(시점마다 원본·깊이·높이·지도 되투영 갤러리 + 색 꼬리표 문제 목록)을 만든다(Spark):

```bash
~/env_depth/bin/python reality/world.py --replay data/scans/<scan_id> --site ship-block --depth mapanything-mv --report data/reports/<scan_id>.html
~/env_depth/bin/python reality/world.py --replay data/scans/<scan_id> --site ship-block --depth mapanything-mv --broker <MIC>:1883 --publish   # 고친 계산으로 다시 만든 지도를 /live에 낸다
```

무엇을 왜 고쳤는지는 [reality/docs/devlog.md](../reality/docs/devlog.md)(개조식 개발 기록).

## 6. 서버 단독 실행과 API

브로커가 떠 있어야 한다(`npm run broker`).

```bash
npm run server -- --site ship-block --run-ms 4000
```

| 옵션 | 기본 | 뜻 |
| --- | --- | --- |
| `--site` | ship-block | 사이트 |
| `--broker` | mqtt://localhost:1883 | 브로커 |
| `--http` | 8090 | 영상·API 포트 |
| `--mock` | vision,robot,camera | Mock으로 쓸 장비. 빼면 실제 어댑터 |
| `--propose-ms` | 1500 | 대기 뒤 제안까지 |
| `--run-ms` | 8000 | Mock 로봇 용접 시간 |
| `--heartbeat-timeout-ms` | 3000 | 운영자 화면 끊김 판정 |
| `--data` | `data/` | 저장 위치(`none`이면 메모리만, 작업 기록 묶음도 남기지 않는다) |
| `--fail-stop` | 3 | 불합격이 이만큼 이어지면 그 로봇을 멈춘다(0이면 멈추지 않는다) |
| `--episode-frame-ms` | 500 | 실행 중 작업 기록(진행률·관절·프레임) 간격 |

| HTTP | 내용 |
| --- | --- |
| `GET /stream/{cell}` | 카메라 영상(실제 카메라 MJPEG, Mock은 PNG 한 장) |
| `GET /frames/{frame_id}` | 수정할 때 멈춘 프레임 |
| `GET /health` | 사이트, 브로커 연결, 로봇별 상태·작업 id·연속 불합격·확인 대기 수, 받고 있는 환경 값, 운영자 heartbeat가 끊긴 시간 |
| `GET /api/tasks?limit=50` | 작업 기록(신뢰도, 사람이 고쳤는지, 결과, 모델 버전). `result=fail`, `check=pending`, `cell=…`로 거른다 |
| `GET /api/checks` | 관리자의 현장 확인을 기다리는 불합격 작업 |
| `GET /api/causes` | 현장 확인에 쓸 수 있는 원인 분류(`vision`, `tracking`, `calibration`, `disturbance`, `workpiece`, `other`) |
| `POST /api/tasks/{task_id}/check` | 현장 확인을 적는다: `{"by": "확인한 사람", "cause": "원인", "note": "메모", "episode_id": "기록 id"}`(`by`만 필수). 원인이 목록에 없으면 422, `episode_id`가 이 서버의 기록과 다르면 409. 그 로봇의 확인 대기 경고가 줄고 0이면 풀린다 |
| `GET /api/tasks/{task_id}/events` | 그 작업의 사건(제안, 승인, 수렴, 정지, 완료, 확인) |
| `GET /api/docs` | API 문서(Swagger) |

작업 기록은 `data/`(git 제외)에 SQLite·PNG·NPY로 남는다([server/docs/storage.md](../server/docs/storage.md)).

작업마다의 자세한 기록 묶음은 `data/episodes/{날짜}/{task_id}_{만든 시각}/`에 자동으로 남는다(ADR 0013): AI의 원래 제안, 사람이 그린 선과 수렴 결과, 승인한 경로, 실행 중 진행률·관절·영상, 환경 값(날씨·현장 센서), 모델 버전, 판정. 연구실(DGX Spark)에서 이 폴더를 읽어 분류·분석·학습한다. `npm run dev`는 환경 값 Mock(`tools/mock-env.mjs`)을 함께 띄운다.

## 6-1. 연구자 대시보드 (`/admin`)

작업 기록(에피소드)을 나눠 보고, 한 건을 다시 보고, 불합격 건에 관리자의 현장 확인을 적는 화면이다. 연구실 서버(`lab/`, 8091)가 기록 폴더를 읽어서 낸다(ADR 0014, [lab/docs/README.md](../lab/docs/README.md)). 모니터 기준 화면이다.

| 하고 싶은 것 | 명령 | 주소 |
| --- | --- | --- |
| 방금 돌린 작업 보기 | `./init.sh` (관제에서 작업을 몇 건 돌린다) | http://localhost:5173/admin |
| 가짜 기록 200건으로 보기 | `LAB=fake ./init.sh` | 같은 주소 |
| 연구실 서버만 | `npm run lab -- --episodes ../data/episodes --site-api ship-block=http://localhost:8090` | 프론트는 `npm run dev -w frontend` |
| Spark에서 MIC 기록 가져오기 | `lab/pull-episodes.sh 사용자@MIC주소` | |

- **목록**: 위에 합격률(판정이 난 것만)과 탭별 건수가 있다. 탭은 전체 / 성공 / false / 확인 대기 / 그 밖의 신호(거부, 닫지 못함, 사람이 고침, 도중 정지). 기간·사이트·로봇·모델 버전·찾기로 거른다. 거르기 상태가 주소에 남으므로 주소를 그대로 주고받을 수 있다.
- **한 건**: 줄을 누르면 연다. 장면(AI 제안 / 수정 n / 실행 / 완료)을 고르면 프레임 위에 선이 겹친다. 흰 선은 AI 제안, 노랑은 사람이 그린 선(점선은 수렴 결과, 주황은 수렴 실패), 빨강·초록은 승인한 경로의 남은 구간·용접한 구간이다. 실행 장면은 막대를 움직여 그 시점의 프레임·진행률·관절을 본다. 아래 색 버튼으로 선을 끄고 켠다.
- **관리자 현장 확인**: 불합격 건의 오른쪽 카드에서 확인한 사람, 원인(인식 / 로봇 추종 / 보정 / 외란 / 작업물 / 기타), 메모를 적고 **확인 적기**. 현장 서버로 바로 보내므로 관제 화면의 "불합격 n건" 경고가 줄어든다. 현장 서버 주소를 모르거나(`--site-api`) 닿지 않으면 적을 수 없다고 알린다. 가짜 기록에는 적을 수 없다(현장 서버에 없는 작업이다).

- **분석**(머리의 **분석**, `/admin?view=analysis`, ADR 0016): 거른 기간의 합격률(95% 구간), 날짜별 합격률 선, 모델 버전별·원인별 막대, 설명 문장, 눈여겨볼 것(떨어진 날, 연속 불합격, 모델 교체, 확인 대기), 요인 표(바람·조도처럼 불합격과 함께 나타난 조건). 숫자는 연구실 서버가 세고 문장은 그 숫자만 옮긴다. 하루 보고서 파일은 `uv run --project lab python lab/analyze.py`(`data/reports/`).

브로커에 흐르는 메시지를 직접 보려면 아무 MQTT 클라이언트로 `innoworks/#`를 구독한다(예: `npx mqtt sub -t 'innoworks/#' -v`, 루트 의존성의 mqtt.js).

## 7. 검사

### 처음 한 번

```bash
npx playwright install chromium
```

### 명령

| 명령 | 무엇 | 시간 |
| --- | --- | --- |
| `digital-twin/harness/check.sh --level 2` | L0~L2: 타입·lint·스키마, 에셋, 단위 검사(Vitest, Node Mock 상태 머신, 서버·연구실 서버 pytest) | 30초 |
| `digital-twin/harness/check.sh` | L0~L4: 위 + 화면 시나리오(L3, Node Mock·파이썬 서버 둘 다, 연구자 대시보드) + 스크린샷 비교(L4) | 6~7분 |
| `digital-twin/harness/check.sh --perf` | L5 성능 포함 | +1분 |
| `npm run test:server` | 서버 단위 검사만 | 2초 |
| `npm run test:lab` | 연구실 서버 단위 검사만 | 3초 |
| `npm run test:reality` | 실물 인식·둘러보기 검사(레이저·작업판·물체 덩어리·map 계약, 둘러보기 계획·서보 패킷·관절 자세·지도 합치기, 모델 없이) | 25초 |
| `npm test -w frontend` | 프론트 단위 검사만 | 5초 |

끝에 단계별 통과·실패 표가 나온다. 실패한 단계의 로그와 스크린샷 경로가 표 아래에 찍힌다(`digital-twin/harness/out/`).

| 단계 | 무엇을 보나 |
| --- | --- |
| L0 정적 | 타입, lint, 스키마 → 생성 타입이 최신인지, 예시·site-config·녹화본이 계약을 지키는지 |
| L1 에셋 | USD 규칙, GLB 예산, 빌드 결과가 USD와 같은지 |
| L2 단위 | 좌표 변환, 버튼 표, 상태 머신 전이·거부, 수렴, 저장 |
| L3 시나리오 | 실제 브라우저로 운영자 흐름(UI-01~10)을 누르고 결과를 상태 값으로 확인 |
| L4 스크린샷 | 승인된 기준 이미지와 비교(같은 맥에서만 유효) |
| L5 성능 | fps, 드로우 콜, 삼각형, 로딩 시간 |
| H 사람 | 태블릿 터치, 3D 품질 |

### 화면을 바꿨을 때(기준 이미지)

기준 이미지는 **사람이 승인해야** 바뀐다. 통과시키려고 갱신하지 않는다.

```bash
digital-twin/harness/check.sh --candidates
```

1. 위 명령으로 후보를 `digital-twin/harness/out/review/`에 찍는다.
2. 사람이 후보를 열어 본다.
3. 승인하면 `digital-twin/harness/check.sh --update-golden`으로 갱신하고 L4를 다시 돌린다.

## 8. 자주 하는 개발 작업

| 작업 | 순서 | 자세히 |
| --- | --- | --- |
| 메시지 형식 바꾸기 | `contracts/examples`에 예시 → `contracts/schemas` 수정 → `npm run gen:types` → L0 | [contracts/docs/README.md](../contracts/docs/README.md) |
| 실제 비전·로봇·카메라 붙이기 | `server/adapters/vision_real.py`·`robot_real.py`·`server/camera/device.py` 머리말대로 채우기 → `MOCK=…`에서 빼고 실행 → L3 | [architecture.md 9절](architecture.md#9-확장-지점) |
| 사이트 추가 | 에셋 생성기 → `sites/{site}.usda` → `build.py` → 녹화본 → 검사 장면 → 기준 이미지 승인 | [digital-twin/docs/README.md](../digital-twin/docs/README.md) "사이트 추가하기" |
| 3D 에셋·로봇 다시 만들기 | `uv run --project digital-twin/pipeline python digital-twin/assets/gen/make_assets.py`(또는 `make_robot.py`) → `.../pipeline/build.py` | [digital-twin/docs/README.md](../digital-twin/docs/README.md) "파이프라인" |
| 녹화본 다시 만들기 | `python3 digital-twin/fixtures/make_fixtures.py`(JSONL은 손으로 고치지 않는다) | [digital-twin/docs/harness.md](../digital-twin/docs/harness.md) |
| 녹화본 한 번 재생 | `npm run play -- ship-block-weld --speed 2`(브로커가 떠 있어야 한다) | — |
| 설계 바꾸기 | `docs/adr/NNNN-제목.md` 한 장 | [docs/adr/](adr/) |

## 9. 문제 해결

| 증상 | 원인과 해결 |
| --- | --- |
| `init.sh`가 "1883/9001/8090 사용 중"으로 멈춘다 | 이미 `npm run dev`나 `./init.sh`가 돌고 있다. 그 창을 쓰거나 Ctrl+C로 끈다. 남은 프로세스면 찍힌 PID로 `kill <PID>` |
| 엣지 모드에서 크롬만 "다시 연결 중"(다른 브라우저·아이패드는 된다) | macOS가 그 브라우저의 **로컬 네트워크** 접근을 막아 두었다(시스템 설정 → 개인정보 보호 및 보안 → 로컬 네트워크). 맥 화면(5173)은 개발 서버를 거치므로 그대로 된다. 엣지 화면(8090)을 그 브라우저로 직접 열려면 그 설정에서 브라우저를 켠다 |
| `./init.sh edge`가 "8090에 이미 서버가 돈다"로 멈춘다 | 다른 `./init.sh edge` 창이 돌고 있다. 그 창을 Ctrl+C로 끄고 다시 |
| 승인하면 `ROBOT_FAULT`, 로그에 `servos … did not respond` | 서보 보드(CH343)는 USB를 다시 잡은 직후의 첫 연결만 확실히 된다(관제와 무관한 기존 문제). MIC 팔 서비스가 실행 직전에 USB를 리셋하는데, 권한 규칙이 없으면 못 한다: `tools/arm-bridge/README.md`의 udev 한 줄을 MIC에서 한 번 실행한다. 그 전에는 실행마다 서보 보드 USB를 다시 꽂는다. 까닭은 MIC `data/robot/follow5-*.log` |
| 승인하면 팔이 움직이다 `ROBOT_FAULT`(`STOP: line lost …` 등) | 팀원 `follow5.py`가 추적 중 멈춘 것이다(선을 놓침, 점을 못 찾음 등). 알람 문구와 MIC `data/robot/follow5-*.log`를 본다. 로그에 `laser pixel … from the calibration`이 크면 캘리브레이션을 다시 한다(`--follow5-args "--recalibrate"`로 서비스 등록) |
| 프론트가 5174에 떴다 | 5173을 다른 Vite가 쓰고 있다. 찍힌 주소로 열거나 그 Vite를 끈다 |
| `uv가 없다` | `brew install uv`. 급하면 `./init.sh mock` |
| `npm install` 실패 | 네트워크·사내 프록시를 확인한다. Node 20 이상인지 `node -v` |
| 트윈이 회색이고 "브로커와 끊겼다" 띠 | 브로커(1883/9001)가 꺼졌다. `init.sh` 창이 살아 있는지 본다 |
| 로봇이 모두 오프라인, 버튼이 막힘 | 서버가 꺼졌거나 브로커에 못 붙었다. `init.sh` 창의 서버 로그를 본다 |
| 영상이 안 나온다 | 서버 HTTP(8090)가 안 떴다. 프론트는 `/stream`을 8090으로 넘긴다(`frontend/vite.config.ts`) |
| 오래 기다려도 승인 대기가 안 된다 | 서버가 다른 사이트로 떠 있다. 주소의 `?site=`와 `./init.sh server <사이트>`를 맞춘다 |
| 승인했는데 바로 용접 중으로 안 바뀐다 | 정상이다. 서버 응답을 받은 뒤에 바뀐다(보통 0.1초 안). 계속 안 바뀌면 알람의 `CMD_REJECTED`를 본다 |
| L4만 실패한다 | 기준 이미지는 개발용 맥(M1 Max)에서 만들었다. 다른 기기에서는 다를 수 있다. 화면을 일부러 바꿨으면 7절 순서로 승인받는다 |
| L3가 가끔 실패한다 | 검사 중에 `frontend/` 파일을 고치면 Vite가 페이지를 다시 읽어 검사가 깨진다. 검사 중에는 파일을 건드리지 않는다 |
| `--mock`에서 vision을 빼면 서버가 안 뜬다 | 팀원 패키지(`weld_vision`)가 없다. 붙이기 전에는 Mock으로 띄운다 |
