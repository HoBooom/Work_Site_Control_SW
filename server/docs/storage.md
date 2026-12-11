# 저장 구조

코드: `server/storage/db.py`(작업 표·사건), `server/storage/episodes.py`(작업 기록 묶음). 위치: `--data`(기본 저장소 `data/`, git 제외). `--data none`이면 메모리만(검사), 기록 묶음도 남기지 않는다.

```
data/
├─ server.sqlite        tasks, events
├─ frames/{frame_id}.png|jpg   제안·수정에 쓴 프레임(/frames/{frame_id}가 메모리에 없으면 여기서 낸다)
├─ tasks/{task_id}/path_mm.npy, path_px.npy   마지막 경로
└─ episodes/{날짜}/{task_id}_{만든 시각}/      작업 기록 묶음(아래)
```

| 표 | 열 |
| --- | --- |
| `tasks` | task_id, site, cell, surface, created_ts, updated_ts, state, confidence, edited(사람이 고쳤나), result(ok·fail), path_mm, path_px(JSON), model(모델 버전), check_state(fail이면 pending → done), check_detail(JSON: by, cause, note, ts), episode(기록 묶음 폴더, 저장소 기준) |
| `events` | ts, site, cell, task_id, kind(proposed, approved, snapped, snap_failed, rejected, rejected_plan, estop, paused, resume, completed, confirmed, checked), detail(JSON) |

뒤 네 열(model ~ episode)은 ADR 0013에서 더했다. 예전 저장소를 열면 서버가 열을 더한다.

작업·프레임 번호(`t-{로봇}-0001`, `f-{로봇}-00001`)는 저장소의 마지막 번호 다음부터 이어 간다. 서버를 다시 띄워도 앞 기록을 덮지 않는다.

## HTTP

| 길 | 하는 일 |
| --- | --- |
| `GET /api/tasks?limit=50&result=fail&check=pending&cell=…` | 작업 목록(거르는 값은 골라 쓴다) |
| `GET /api/tasks/{task_id}/events` | 그 작업의 사건 |
| `GET /api/checks` | 관리자의 현장 확인을 기다리는 불합격 작업 |
| `GET /api/causes` | 현장 확인에 쓸 수 있는 원인 분류. 값은 `contracts/schemas/episode.schema.json`의 `check.cause`에만 있다(ADR 0014) |
| `POST /api/tasks/{task_id}/check` | 현장 확인을 적는다. 몸체 `{"by": "확인한 사람", "cause": "원인(선택)", "note": "메모(선택)", "episode_id": "기록 id(선택)"}`. 그 로봇의 `WELD_FAILED` 건수가 줄고 0이면 풀린다. 없는 작업 404, 불합격이 아닌 작업 409, 목록에 없는 원인 422. `episode_id`를 주면 이 서버의 기록과 같을 때만 받는다(다르면 409: 다른 곳의 같은 번호 작업에 적히지 않게). 두 번 적어도 처음 것만 남는다 |

이 길은 연구자 대시보드(`/admin`, `lab/docs/README.md`)의 관리자 확인 폼이 쓴다. 권한 확인은 아직 없다(MQTT 명령과 같다). 관리자 구분은 모델 배포·학습 버튼이 생기는 4단계에서 넣는다(ADR 0014).

## 작업 기록 묶음(에피소드, ADR 0013)

작업 하나 = 폴더 하나. 제안할 때 열고, 확인(`ok`·`fail`)이나 거부(`rejected`)로 닫는다. 화면에서 할 일은 없다.

```
episodes/2026-12-07/t-spider-1-0007_1796040000000/
├─ episode.json    요약. 형식은 contracts/schemas/episode.schema.json
├─ events.jsonl    이 작업의 사건(ts, kind, detail)
├─ trace.jsonl     실행 중 0.5초마다: ts, progress, robot(관절·몸통), arm(팔이 알린 단계), frame
├─ env.jsonl       작업 중 받은 환경 값: ts, source, values
└─ frames/         proposal.*(제안 프레임), edit-N.*(그릴 때 멈춘 프레임), run-00001.jpg …(실행 중), done.*(끝난 직후)
```

`episode.json`에 남는 것:

| 항목 | 내용 |
| --- | --- |
| `proposal` | AI의 원래 제안(사람이 고치기 전): 픽셀·mm 경로, 신뢰도, 프레임 |
| `edits[]` | 사람이 그린 선(`drawn_px`)과 수렴 결과·점수. 실패한 것도 남는다 |
| `final` | 승인해서 로봇에 넘긴 경로, 고쳤는지, 누가 |
| `run` | 시작·끝 시각, 실행 프레임 수, 도중에 멈춘 까닭 |
| `confirm` / `reject` | 작업자의 확인(ok·fail) 또는 거부 |
| `check` | fail일 때 관리자의 현장 확인(pending → done, by·cause·note) |
| `model_version` | 제안을 낸 모델(정책) 버전 |
| `env.start` / `env.end` | 그때 마지막으로 받은 환경 값(source마다) |
| `outcome` | open(닫지 못함: 진행 중이거나 서버가 도중에 꺼짐), ok, fail, rejected |

- 실행 프레임은 영상이 바뀌는 카메라(팔 카메라, 실제 카메라)만 남긴다. Mock 카메라는 그림 한 장이라 제안 프레임과 같다.
- 팔 카메라의 실행 프레임은 팔이 보내는 영상 그대로다(인식 표시가 그려져 있을 수 있다).
- 멈춘 뒤 남은 경로를 다시 승인해도 `final`은 처음 승인한 경로다. 새로 그려 승인하면 바뀐다.
- 쓰기가 실패해도 작업은 멈추지 않는다(로그만).

## 연구실(Spark)로 옮기기

분석·대시보드·학습은 Spark에서 한다(ADR 0013). MIC는 기록만 하고, 하루 한 번 `data/episodes/`를 Spark로 복사한다. 날짜 폴더 단위라 그날 것만 옮기면 된다. 관리자 확인이 나중에 적히면 그 `episode.json`만 바뀌므로 다시 복사하면 맞춰진다.

옮기는 것은 Spark가 한다: `lab/pull-episodes.sh 사용자@MIC주소`(rsync, 지우는 옵션 없음. MIC의 `~/welding-hitl/data/episodes/` → Spark의 `data/episodes/`). MIC에는 Spark 접속 정보를 두지 않는다(ADR 0014). 자동 실행(하루 한 번)과 MIC의 오래된 기록 지우기는 아직 없다. MIC 디스크가 작으므로, 가져오기가 며칠 안정적으로 돈 뒤 "Spark에 있는 것이 확인된 오래된 날짜 폴더만" 지우는 것을 따로 정한다.
