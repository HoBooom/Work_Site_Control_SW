# 연구실 서버 (lab/)

연구실(DGX Spark)에서 도는 읽기 전용 서버다. 현장(MIC)에서 가져온 작업 기록(에피소드)을 읽어 연구자 대시보드 `/admin`에 내고, 일일 분석을 한다. MQTT도 로봇도 모른다. 설계 이유는 [ADR 0014](../../docs/adr/0014-연구실-서버와-연구자-대시보드.md)·[ADR 0016](../../docs/adr/0016-일일-분석.md), 기록 형식은 [ADR 0013](../../docs/adr/0013-판정-ok-fail과-작업-기록-묶음.md)과 `server/docs/storage.md`.

```
MIC(현장)  data/episodes/  ──(lab/pull-episodes.sh, Spark가 가져감)──→  Spark  episodes/
   ▲                                                                       │
   │ POST /api/tasks/{task_id}/check                             연구실 서버(lab/, 8091, 읽기 전용)
   │ (관리자 확인은 현장 서버에 적는다)                                         │
   └──────────────────────────── 대시보드 화면 /admin ◀─────────────────────┘
```

## 지금 있는 것 (3단계까지)

| 파일 | 무엇 |
| --- | --- |
| `app/index.py` | 에피소드 폴더 색인. `episode.json`이 바뀐 것만 다시 읽는다. 계약(`episode`)에 맞지 않는 것은 빼고 까닭을 남긴다 |
| `app/analysis.py` | 일일 분석(3단계): 숫자 세기, 판단 규칙, 템플릿 문장, 로컬 모델 훅, 보고서(markdown) |
| `app/http.py` | HTTP(아래 표). 모두 읽기다 |
| `app/__main__.py` | 실행 |
| `analyze.py` | 일일 분석 보고서 CLI(`data/reports/`에 markdown·JSON) |
| `make_fake.py` | 가짜 에피소드 생성기(개발·검사용) |
| `pull-episodes.sh` | Spark가 MIC에서 기록을 가져온다(rsync, 지우지 않는다) |

화면은 `frontend/src/admin/`에 있다(`/admin`, 분석은 `/admin?view=analysis`). 4단계(모델 버전·롤백), 5단계(학습 버튼)가 이 구획에 붙는다.

## 지켜야 할 규칙

- **에피소드 폴더를 고치지 않는다.** 읽기만 한다. 원본은 MIC다.
- **관리자 확인은 현장 서버에 적는다.** 확인 대기 알람을 푸는 것이 현장 서버다. 연구실 서버에는 쓰는 길을 만들지 않는다.
- **형식은 계약에서만 고친다.** 기록 `contracts/schemas/episode.schema.json`, 목록 한 줄 `episode-row.schema.json`, 분석 `analysis.schema.json`, 원인 분류는 `episode.check.cause`의 열거값(분석의 원인 값은 그것 + `unchecked`, 검사가 둘이 같은지 본다).
- **숫자는 코드가 센다.** 설명 문장은 그 숫자를 옮기기만 한다. 로컬 모델이 쓴 글에 사실에 없는 숫자가 있으면 버린다.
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
| `GET /lab-api/analysis` | 일일 분석(아래 "3단계"). `day_from`, `day_to`, `site`, `cell`, `model`. 날짜가 없으면 거른 기록의 처음~마지막 날. 답 형식은 `contracts/schemas/analysis.schema.json`(`DailyAnalysis`). 날짜가 틀리면 422 |
| `GET /lab-api/docs` | API 문서(Swagger) |

탭의 뜻: `ok` 합격, `fail` 불합격, `check` 불합격 가운데 관리자 확인 대기, `other` 그 밖의 신호(거부, 닫지 못함, 사람이 고침, 도중 정지). `other`는 `ok`·`fail`과 겹친다(합격했지만 사람이 고친 작업은 양쪽에 다 있다).

## 화면 (/admin)

모니터 기준이다. 디자인 토큰과 규칙은 관제 화면과 같다(ADR 0006): 파랑은 주 동작(확인 적기)에만 쓰고 빨강은 쓰지 않는다. 불합격은 검정 면, 사람 손이 필요한 것(확인 대기)은 노랑이다.

- **목록**: 합격률(판정이 난 것만 분모), 탭별 건수, 거르기(기간·사이트·로봇·모델 버전·찾기), 날짜별로 묶은 표, 50건씩. 거르기 상태는 주소에 남는다(`/admin?tab=fail&site=ship-block`).
- **한 건**(`/admin?ep={날짜}/{폴더}`): 장면(AI 제안, 수정마다, 실행, 완료)을 고르고 프레임 위에 선을 겹친다. 제안 장면은 AI 제안과 승인한 경로, 수정 장면은 AI 제안과 그때 그린 선(실선)·수렴 결과(점선, 실패는 주황), 실행·완료는 승인한 경로(빨강 남은 구간, 초록 용접한 구간). 실행은 시점을 옮겨 프레임·진행률·관절을 본다. 오른쪽에 요약, 관리자 확인, 환경 값(처음·끝·변화), 사건.
- **관리자 확인**: 불합격 건에 확인한 사람, 원인, 메모를 적는다. 현장 서버로 바로 보낸다. 현장 서버는 정해진 원인만 받고(422), 대시보드가 보던 기록과 자기 기록이 다르면 받지 않는다(409: 다른 곳의 같은 번호 작업에 적히지 않게).

- **분석**(`/admin?view=analysis`, 머리의 **분석**): 합격률(95% 구간), 판정·불합격·확인 대기·거부 건수, 날짜별 합격률 선(판정이 없는 날은 끊기고, 가장 크게 떨어진 날은 큰 점), 모델 버전별·원인별 막대(원인 미기록은 노랑), 설명 문장과 그 출처(문장 틀 / 로컬 모델), 눈여겨볼 것, 요인 표(합격·불합격 평균, 구간별 불합격률, 나눈 자리, p, "차이 있음"). 거르기(기간·사이트·로봇·모델)는 목록과 같은 주소 값이라 오가도 그대로다. 화면은 숫자를 새로 세지 않는다.

화면의 계산 규칙은 `frontend/src/admin/logic.ts`(검사 `admin.test.ts`), 서버 호출은 `api.ts`, 분석 화면은 `Analysis.tsx`에 있다.

## 3단계: 일일 분석

숫자는 `app/analysis.py`가 세고, 설명 문장은 그 숫자만 옮긴다(사용자 결정, ADR 0016). 같은 함수를 HTTP(`GET /lab-api/analysis`, 대시보드)와 CLI(`analyze.py`, 하루 보고서)가 쓴다.

| 항목 | 규칙 |
| --- | --- |
| 합격률 | 합격 / (합격 + 불합격). 거부·닫지 못함은 분모에 넣지 않는다. 95% Wilson 구간을 함께 낸다 |
| 날짜별 | 기간의 모든 날. 기록이 없는 날은 `n=0`, `rate=null` |
| 모델 버전별 | 버전마다 합격률·구간·쓴 사이트·처음·마지막 날 |
| 원인 | 불합격을 `check.cause`로 나눈다. 원인이 아직 없으면 `unchecked`(원인 미기록) |
| 요인 | AI 신뢰도, 도중 정지, 사람이 고침, 처음 환경 값(`env.start`)의 숫자·참거짓. 값이 한 가지뿐인 것은 뺀다. 숫자는 사분위(25·50·75%) 자리에서 둘로 나눠 불합격률을 두 비율 z 검정으로 견준다. 양쪽 다 10건 이상인 자리만 보고 p가 가장 작은 자리를 고른다. **표시(flag)**: p < 0.05 / (견준 자리 수, Bonferroni)이고 불합격률 차이가 10%p 이상. 참거짓은 한 번만 견준다. 합격·불합격 평균(참거짓은 참인 비율)과 구간별 건수도 낸다 |
| 떨어진 날 | 판정 5건 이상인 날의 합격률을 앞 7일(기간 안, 판정 10건 이상) 합친 합격률과 견줘, 10%p 이상 떨어진 날 가운데 가장 큰 것. 같은 z 검정의 p < 0.05면 `significant` |
| 연속 불합격 | 로봇마다 판정 순서로 3건 이상 이어진 가장 긴 불합격(현장 일시정지 기준과 같다). 마지막 판정까지 이어지면 `ongoing` |
| 모델 교체 | 사이트마다 마지막 두 버전(처음 쓴 시각 순)의 합격률. 둘 다 판정 10건 이상일 때만 |
| 확인 대기 | 관리자 확인을 기다리는 불합격 수와 가장 오래된 날 |

기준 값(10건, 10%p, 0.05, 5건, 3건)은 `app/analysis.py` 맨 위 상수다. 표시는 "함께 나타났다"는 뜻이지 원인이라는 뜻이 아니다(문장에도 그렇게 적는다).

**설명 문장**: 기본은 템플릿(`text_source: "template"`). 로컬 모델이 생기면 환경 변수로 붙인다. 모델을 받아 오는 일은 이 구획이 하지 않는다.

| 환경 변수 | 뜻 |
| --- | --- |
| `LAB_LLM_URL` | OpenAI 호환 chat completions 주소(예: Spark의 `http://127.0.0.1:8000/v1/chat/completions`). 있으면 템플릿 문장과 사실(JSON)을 주고 다시 써 달라고 한다 |
| `LAB_LLM_MODEL` | 요청의 `model` 값(기본 `local`) |
| `LAB_LLM_TIMEOUT` | 초(기본 20) |

모델의 답에 사실에 없는 숫자가 하나라도 있거나, 오류·시간 초과·빈 답이면 템플릿을 쓴다(`text_source`가 `template`으로 남는다). 받은 글은 같은 숫자에 한해 메모리에 32개까지 둔다(대시보드가 다시 열어도 다시 묻지 않는다).

```bash
uv run --project lab python lab/analyze.py                         # data/episodes의 마지막 날까지 14일 → data/reports/{날}.md
uv run --project lab python lab/analyze.py --day 2026-12-07 --days 7 --site ship-block --json   # data/reports/2026-12-07_ship-block.md·.json
uv run --project lab python lab/analyze.py --episodes data/fake/episodes --print                # 파일 없이 화면에
```

하루 한 번 돌리는 것은 Spark에서 가져오기(`pull-episodes.sh`) 다음에 붙인다. 자동 실행(cron·systemd timer)은 아직 없다. `data/`는 git에 넣지 않는다.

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
- `tests/lab/test_analysis.py`: 분석이 계약(`analysis`)을 지키는지, 건수가 서로 맞는지(날짜별·모델별·원인·요인 합 = 합계), 가짜 기록에 심은 요인(바람·조도, seed 3)을 찾고 심지 않은 요인(기온·습도·먼지·소음)은 표시하지 않는지(seed 1·3·5·7), 떨어진 날·연속 불합격·모델 교체·확인 대기, 로컬 모델 훅(숫자를 지어내면 버림, 오류면 템플릿), 보고서, HTTP, CLI가 폴더를 고치지 않는지.
- `digital-twin/harness/e2e/admin.spec.ts`(check.sh L3 "연구자 대시보드"): 목록·한 건·분석을 실제 브라우저로(분석은 화면의 data 속성이 `/lab-api/analysis`와 같은지), 그리고 관제 화면에서 불합격 → 대시보드에서 확인 적기 → 현장 알람이 풀리고 기록에 남는 것까지.

## 알려진 한계

- 색인이 메모리에 있다. 띄울 때 폴더를 한 번 다 읽고, 요청 때마다(2초에 한 번까지) `episode.json`의 수정 시각을 본다. 수만 건이 넘으면 디스크 색인으로 바꾼다.
- 권한 구분이 없다. 쓰는 동작은 확인 적기 하나이고 현장 서버가 받는다. 관리자 구분은 4단계에서 넣는다.
- Spark와 MIC가 서로 닿는 네트워크인지 확인하지 못했다. 닿지 않으면 확인은 현장 네트워크에서만 적을 수 있다.
- `pull-episodes.sh`는 실제 MIC를 상대로 돌려 봤다(2026-12-07, Tailscale). MIC에 아직 기록이 없어 "가져올 것 없음"으로 끝나는 것까지 확인했고, 기록이 있는 폴더의 복사는 같은 rsync 인자를 로컬 폴더로 확인했다.
- `/admin`도 관제 화면 묶음(3D 포함)을 함께 받는다. 화면 진입점(`main.tsx`)이 관제 화면을 바로 불러오기 때문이다.
- 분석의 요인은 하나씩 따로 본다. 겹친 요인(예: 모델 교체와 바람 센 날이 같은 주)을 가르지 못한다. 요인 사이의 다중 비교는 보정하지 않는다(한 요인 안의 나눈 자리만 Bonferroni). 차이 10%p·한쪽 10건 기준이 거짓 표시를 줄이는 장치다.
- 환경 값은 작업을 시작할 때(`env.start`)만 본다. 작업 중 값(`env.jsonl`)과 끝 값은 아직 쓰지 않는다.
- 로컬 모델 훅은 가짜 응답으로만 검사했다. Spark에 모델이 아직 없다.
- 일일 보고서의 자동 실행이 없다. 대시보드의 분석 화면에는 L4 기준 이미지가 없다(사람 승인 뒤).
