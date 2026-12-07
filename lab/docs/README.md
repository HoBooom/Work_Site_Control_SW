# 연구실 서버 (lab/)

연구실(DGX Spark)에서 도는 읽기 전용 서버다. 현장(MIC)에서 가져온 작업 기록(에피소드)을 읽어 연구자 대시보드 `/admin`에 낸다. MQTT도 로봇도 모른다. 설계 이유는 [ADR 0014](../../docs/adr/0014-연구실-서버와-연구자-대시보드.md), 기록 형식은 [ADR 0013](../../docs/adr/0013-판정-ok-fail과-작업-기록-묶음.md)과 `server/docs/storage.md`.

```
MIC(현장)  data/episodes/  ──(lab/pull-episodes.sh, Spark가 가져감)──→  Spark  episodes/
   ▲                                                                       │
   │ POST /api/tasks/{task_id}/check                             연구실 서버(lab/, 8091, 읽기 전용)
   │ (관리자 확인은 현장 서버에 적는다)                                         │
   └──────────────────────────── 대시보드 화면 /admin ◀─────────────────────┘
```

## 지금 있는 것 (2단계)

| 파일 | 무엇 |
| --- | --- |
| `app/index.py` | 에피소드 폴더 색인. `episode.json`이 바뀐 것만 다시 읽는다. 계약(`episode`)에 맞지 않는 것은 빼고 까닭을 남긴다 |
| `app/http.py` | HTTP(아래 표). 모두 읽기다 |
| `app/__main__.py` | 실행 |
| `make_fake.py` | 가짜 에피소드 생성기(개발·검사용) |
| `pull-episodes.sh` | Spark가 MIC에서 기록을 가져온다(rsync, 지우지 않는다) |

화면은 `frontend/src/admin/`에 있다(`/admin`). 3단계(일일 분석), 4단계(모델 버전·롤백), 5단계(학습 버튼)가 이 구획에 붙는다.

## 지켜야 할 규칙

- **에피소드 폴더를 고치지 않는다.** 읽기만 한다. 원본은 MIC다.
- **관리자 확인은 현장 서버에 적는다.** 확인 대기 알람을 푸는 것이 현장 서버다. 연구실 서버에는 쓰는 길을 만들지 않는다.
- **형식은 계약에서만 고친다.** 기록 `contracts/schemas/episode.schema.json`, 목록 한 줄 `episode-row.schema.json`, 원인 분류는 `episode.check.cause`의 열거값.
- 관제 서버(`server/`)의 코드를 import하지 않는다. 둘 사이의 약속은 에피소드 폴더와 계약뿐이다.

## 실행

```bash
uv sync --project lab                                   # 한 번(lab/.venv). ./init.sh가 함께 한다
npm run dev                                             # 관제와 함께: 이 맥의 data/episodes를 읽고, 확인은 이 맥의 관제 서버(8090)로
LAB=fake npm run dev                                    # 가짜 기록(data/fake/episodes, 없으면 만든다)으로
npm run lab -- --episodes ../data/episodes --site-api ship-block=http://MIC주소:8090   # 연구실 서버만
npm run lab:fake                                        # 연구실 서버만, 가짜 기록
npm run test:lab                                        # 단위 검사(pytest)
```

화면: 개발은 `http://localhost:5173/admin`(Vite가 `/lab-api`를 8091로 넘긴다). Spark에서는 웹 빌드(`npm run build -w frontend`)가 있으면 연구실 서버가 화면도 함께 낸다: `http://<Spark>:8091/admin`.

| 옵션 | 기본 | 뜻 |
| --- | --- | --- |
| `--episodes` | `data/episodes` | 에피소드 폴더 |
| `--http` | 8091 | 포트(0이면 빈 포트) |
| `--host` | 127.0.0.1 | 연구실 네트워크에 열려면 `0.0.0.0` |
| `--site-api 사이트=주소` | 없음 | 그 사이트의 현장 서버 주소. 대시보드의 확인 폼이 여기로 보낸다. 여러 번 줄 수 있다. 없으면 그 사이트는 확인을 적을 수 없다고 화면이 알린다 |

## HTTP

| | 내용 |
| --- | --- |
| `GET /lab-api/health` | 기록 수, 형식에 맞지 않는 수, 마지막으로 훑은 시각 |
| `GET /lab-api/meta` | 사이트(와 현장 서버 주소), 로봇, 모델 버전, 날짜 범위, 원인 분류, 뺀 기록과 까닭 |
| `GET /lab-api/episodes` | 목록. `tab`(all·ok·fail·check·other), `site`, `cell`, `model`, `day_from`, `day_to`, `q`(작업 번호·작업자), `limit`(최대 500), `offset`. 답: `total`, `counts`(탭별 건수, 탭을 뺀 조건 기준), `rows`(`episode-row`) |
| `GET /lab-api/episodes/{날짜}/{폴더}` | 한 건: `row`, `episode`, `events`, `trace`, `env`, `frames`(파일 이름), `site_api` |
| `GET /lab-api/episodes/{날짜}/{폴더}/frames/{파일}` | 프레임(png·jpg). 프레임 말고는 내주지 않는다 |
| `GET /lab-api/docs` | API 문서(Swagger) |

탭의 뜻: `ok` 합격, `fail` 불합격, `check` 불합격 가운데 관리자 확인 대기, `other` 그 밖의 신호(거부, 닫지 못함, 사람이 고침, 도중 정지). `other`는 `ok`·`fail`과 겹친다(합격했지만 사람이 고친 작업은 양쪽에 다 있다).

## 화면 (/admin)

모니터 기준이다. 디자인 토큰과 규칙은 관제 화면과 같다(ADR 0006): 파랑은 주 동작(확인 적기)에만 쓰고 빨강은 쓰지 않는다. 불합격은 검정 면, 사람 손이 필요한 것(확인 대기)은 노랑이다.

- **목록**: 합격률(판정이 난 것만 분모), 탭별 건수, 거르기(기간·사이트·로봇·모델 버전·찾기), 날짜별로 묶은 표, 50건씩. 거르기 상태는 주소에 남는다(`/admin?tab=fail&site=ship-block`).
- **한 건**(`/admin?ep={날짜}/{폴더}`): 장면(AI 제안, 수정마다, 실행, 완료)을 고르고 프레임 위에 선을 겹친다. 제안 장면은 AI 제안과 승인한 경로, 수정 장면은 AI 제안과 그때 그린 선(실선)·수렴 결과(점선, 실패는 주황), 실행·완료는 승인한 경로(빨강 남은 구간, 초록 용접한 구간). 실행은 시점을 옮겨 프레임·진행률·관절을 본다. 오른쪽에 요약, 관리자 확인, 환경 값(처음·끝·변화), 사건.
- **관리자 확인**: 불합격 건에 확인한 사람, 원인, 메모를 적는다. 현장 서버로 바로 보낸다. 현장 서버는 정해진 원인만 받고(422), 대시보드가 보던 기록과 자기 기록이 다르면 받지 않는다(409: 다른 곳의 같은 번호 작업에 적히지 않게).

화면의 계산 규칙은 `frontend/src/admin/logic.ts`(검사 `admin.test.ts`), 서버 호출은 `api.ts`에 있다.

## 가짜 에피소드

```bash
uv run --project lab python lab/make_fake.py            # data/fake/episodes에 2주치 200건(약 20초, 50MB)
uv run --project lab python lab/make_fake.py --clean    # 앞서 만든 것을 지우고 다시(.fake 표시가 있는 날짜 폴더만 지운다)
uv run --project lab python lab/make_fake.py --out /tmp/x --count 30 --days 3 --seed 1 --end 2026-12-07 --no-frames
```

현장 서버가 남기는 것과 같은 모양이다. 사이트 2개, 모델 버전 3개(`policy-0.3.0` → `policy-0.3.1`, 공장은 `rule-line-1`)를 섞고, 불합격은 바람·조도·신뢰도·도중 정지에 따라 조금 더 잘 나오게 했다(3단계 분석이 찾을 것이 있게). 같은 `--seed`·`--end`면 같은 기록이 나온다. 진짜 기록 폴더(`data/episodes/`)에는 만들지 않는다.

## 가져오기

```bash
lab/pull-episodes.sh 사용자@MIC주소                 # MIC의 ~/welding-hitl/data/episodes → 이 저장소의 data/episodes
DRY=1 lab/pull-episodes.sh 사용자@MIC주소           # 무엇을 가져올지만 본다
```

Spark에서 돌린다. 이미 받은 것은 건너뛰고, 관리자 확인이 나중에 적혀 `episode.json`이 바뀐 것은 다시 받는다. 어느 쪽도 지우지 않는다. 자동 실행(하루 한 번)과 MIC의 오래된 기록 지우기는 아직 없다.

## 검사

- `tests/lab/test_lab.py`: 가짜 기록이 계약을 지키는지, 탭·거르기·건수, 바뀐 기록 다시 읽기, 폴더를 고치지 않는지, HTTP(쪽, 한 건, 프레임, 다른 파일을 내주지 않는지).
- `digital-twin/harness/e2e/admin.spec.ts`(check.sh L3 "연구자 대시보드"): 목록·한 건을 실제 브라우저로, 그리고 관제 화면에서 불합격 → 대시보드에서 확인 적기 → 현장 알람이 풀리고 기록에 남는 것까지.

## 알려진 한계

- 색인이 메모리에 있다. 띄울 때 폴더를 한 번 다 읽고, 요청 때마다(2초에 한 번까지) `episode.json`의 수정 시각을 본다. 수만 건이 넘으면 디스크 색인으로 바꾼다.
- 권한 구분이 없다. 쓰는 동작은 확인 적기 하나이고 현장 서버가 받는다. 관리자 구분은 4단계에서 넣는다.
- Spark와 MIC가 서로 닿는 네트워크인지 확인하지 못했다. 닿지 않으면 확인은 현장 네트워크에서만 적을 수 있다.
- `pull-episodes.sh`는 실제 MIC를 상대로 돌려 보지 못했다(같은 rsync 인자를 로컬 폴더로 확인했다).
- `/admin`도 관제 화면 묶음(3D 포함)을 함께 받는다. 화면 진입점(`main.tsx`)이 관제 화면을 바로 불러오기 때문이다.
