# 문서 지도

읽는 법: **이 파일 → 필요한 가지 하나 → 그 문서의 필요한 절만.** 큰 문서는 통째로 읽지 않는다(`grep -n '^## ' <파일>`로 절을 찾아 그 줄부터 읽는다).

## 가지

| 알고 싶은 것 | 여는 곳 |
| --- | --- |
| 지금 하는 일, 주제마다 된 것·남은 것 | `docs/status/README.md` → 그 주제 파일 하나 |
| 실험·확인을 돌리는 명령 | `./x help`, `docs/commands.md` (긴 설명 `docs/usage.md`) |
| 왜 그렇게 설계했나 | `docs/adr/NNNN-제목.md` (파일 이름이 제목, `ls docs/adr`) |
| 실험 과정과 숫자 | `reality/docs/devlog/README.md` (목록) → 그 기록 하나 |
| 메시지·토픽·단위 | `contracts/docs/README.md`, `contracts/schemas/*.json` |
| 기계마다 무엇이 있나(맥·MIC·Spark) | `docs/team.md`, 주소는 `infra/machines.env` |
| 데모 현장에서 사전 스캔 세팅 | `docs/prescan-site.md`, `./x prescan` |
| 조사 보고서 | `reports/` |

## 구획

| 구획 | 폴더 | 무엇 | 들어가는 문서 |
| --- | --- | --- | --- |
| 공통 규약 | `contracts/` | 토픽, 메시지 스키마, 좌표·단위. 모든 구획의 기준 | `contracts/docs/README.md` |
| 디지털 트윈 | `digital-twin/` | USD 에셋, 사이트 조립, GLB 변환, 하네스(L0~L4) | `digital-twin/docs/README.md` |
| 서버 | `server/` | 작업 상태 머신, 안전, 저장, 어댑터, Mock (FastAPI) | `server/docs/README.md` |
| 프론트 | `frontend/` | 관제 `/`, 현장 `/field`, 연구자 `/admin`, 실물 인식 `/live` (R3F) | `frontend/docs/README.md` |
| 가상 팔 | `sim/` | SO-101 + 끝단 MuJoCo 모델, 장면, 가상 팔 브리지 | `sim/docs/README.md` |
| 실물 인식 | `reality/` | 팔 카메라 → 지도(`world`)·실시간(`map`). Spark에서 돈다 | `reality/docs/README.md` |
| 연구실 서버 | `lab/` | 작업 기록 색인·분석(읽기 전용) | `lab/docs/README.md` |
| 팔 브리지 | `tools/arm-bridge/` | MIC에서 팔을 돌리는 상주 서비스 | `tools/arm-bridge/README.md` |
| Spark 환경 | `tools/spark/` | Spark 가상환경·보조 스크립트 | `tools/spark/README.md` |

## 폴더

```
contracts/      schemas/*.json (여기서만 메시지 형식을 고친다) → frontend 타입·server 모델 생성
digital-twin/   assets/ sites/ pipeline/ site-config/ fixtures/ harness/
server/         app/ bus/ task/ camera/ snap/ safety/ storage/ metrics/ adapters/ mock/
frontend/       src/(app bus store scene lab panel alarms metrics admin live field weldfx)
sim/            arm/(끝단 치수·STL) model/(생성물) *.py(모델·장면·브리지·평가)
reality/        핵심: live.py world.py recon.py recon_map.py frame_fit.py live_world.py look_pose.py weld_path.py photo.py splat.py looks.py video_scan.py …
                exp/: 평가(eval_*)·개발 기록 그림(devfig_*)·월드 모델 실험(wm_*)·그 밖의 한 번짜리 실험
                docs/: README.md devlog/(큰 작업마다 한 파일) img/
lab/            app/ analyze.py
tools/          arm-bridge/(MIC) spark/ mock/ *.mjs(재생기·Mock)
infra/          dev.sh edge.sh broker.mjs machines.env(git 제외)
tests/          server/ lab/ reality/
data/           기록·둘러보기·다시 계산 결과(git 제외)
docs/           INDEX.md status/ adr/ commands.md usage.md architecture.md overview.md team.md
x               실험 실행기(./x help)
```

## 문서마다 절

`./x docs`가 다시 만든다. 손으로 고치지 않는다.

<!-- toc:start -->
- `docs/overview.md` (20KB): 한 줄 요약 · 왜 만드는가 · 누가 쓰나 · 작업 한 번의 흐름 · 시스템 한눈에 · 지금 어디까지 됐나 (2026-12-08) · 검수할 때 볼 것 · 용어 · 다음에 읽을 것
- `docs/usage.md` (48KB): 1. 실행 · 2. 화면 구성 · 3. 운영자 작업 따라 하기 · 4. 태블릿에서 열기 · 4-2. 시연: 현장 대시보드(태블릿)와 연구자 대시보드(맥북) (ADR 0026) · 4-1. 실제 로봇 팔(MIC-711D) · 5. 개발용 화면 · 5-1. 가상 학습 환경 (`sim/`) · 5-2. 실물 인식 화면 (`/live`, ADR 0018) · 6. 서버 단독 실행과 API · 6-1. 연구자 대시보드 (`/admin`) · 7. 검사 · 8. 자주 하는 개발 작업 · 9. 문제 해결
- `docs/architecture.md` (69KB): 1. 전체 그림 · 2. 설계 원칙 · 3. 저장소 구조 · 4. 공통 규약(contracts) · 5. 작업 상태 머신 · 6. 주요 흐름 · 7. 구획별 내부 구조 · 8. 검증 하네스 · 9. 확장 지점 · 10. 배포와 포트 · 11. 설계 결정 기록(ADR) · 12. 알려진 한계와 열린 문제
- `docs/team.md` (9KB): 1. 기계 세 대와 코드가 있는 곳 · 2. 브랜치 · 3. 장비 없이 맥에서 바로 (10분) · 4. 검사 (고친 뒤에 돌린다) · 5. 실물로 실험하기 · 6. 실험 주제별 시작점 · 7. 고칠 때 지킬 것
- `docs/handoff.md` (10KB): 1. 한 줄 요약 · 2. 지금 구조(ADR 0011) · 3. 실제 장비에서 확인된 것 · 4. 다음에 할 일(순서대로) · 5. 실행 요약 · 6. 꼭 기억할 함정 · 7. 오늘 틀렸던 진단(되풀이하지 않기) · 8. 바뀐 것(미커밋, 파일 56개)
- `docs/demo.md` (5KB): 준비 (시작 10분 전) · 이야기 순서 (5~7분) · 보여 줄 만한 변주 · 잘 안 될 때 · 정직하게 말할 것
- `contracts/docs/README.md` (15KB): 기본값 · 작업 단위(`{cell}`) · 좌표계 · 토픽 구조 · 파일 형식: 작업 기록 묶음(에피소드) · 스키마를 바꿀 때 · 팀원 모듈과의 경계 · 다음에 쪼갤 문서
- `digital-twin/docs/README.md` (9KB): 범위 · 두 개의 층 · 에셋 구조 (USD가 원본) · 이름 규칙: prim 경로 = 토픽 = 설정 키 · site-config가 담는 것 · 파이프라인 · 사이트 · 사이트 추가하기 (M4에서 공장으로 확인) · 작업 순서 · 다음에 쪼갤 문서
- `server/docs/README.md` (8KB): 실행 · 책임 · 외부와의 연결 · 모듈 · 데이터 흐름 · 핵심 규칙 · 작업 순서 · 세부 문서
- `frontend/docs/README.md` (13KB): 화면 구성 · 계층 · 데이터 흐름 · 핵심 규칙 · 작업 순서 · 다음에 쪼갤 문서
- `sim/docs/README.md` (10KB): 우리 팔 · 과제 · 명령 (저장소 루트에서) · 닿는 범위 (2026-12-02, 레이저 끝과 표면 거리 60mm, 관절은 한계 3° 안쪽까지) · 파일 · 다음
- `reality/docs/README.md` (33KB): 한눈에 · 띄우기 · 위에서 아래로 따라가기(배우는 순서) · 숫자(2026-12-08, 실물) · 작업 전 둘러보기 지도(ADR 0019, `world.py`) · 둘러보기 지도 2판(ADR 0020, `recon.py`·`recon_map.py`) · 지켜야 할 것
- `lab/docs/README.md` (15KB): 지금 있는 것 (3단계까지) · 지켜야 할 규칙 · 실행 · HTTP · 화면 (/admin) · 3단계: 일일 분석 · 가짜 에피소드 · 가져오기 · 검사 · 알려진 한계
- `tools/arm-bridge/README.md` (20KB): 실행: MIC(젯슨)의 상주 서비스 · 카메라와 서보 포트를 나눠 쓰는 규칙 · 승인 연동 모드가 하는 일 · 작업 전 둘러보기(ADR 0019) · 대상 바라보기 자세(ADR 0029) · 지도로 낸 이음선 경로 따라가기(ADR 0030) · 직접 붙일 때(follow5.py에 MQTT를 넣는 등) · 파일 · 서보 연결은 한 번 열고 쥐고 있는다 (2026-12-10)
- `tools/spark/README.md` (4KB): 가상환경 · 데이터(git 밖)

그 밖의 문서(파일 이름이 주제):

- `docs/`: commands.md, prescan-site.md
- `digital-twin/docs/`: harness.md, spec.md
- `server/docs/`: mock.md, safety.md, snap.md, state-machine.md, storage.md
- `frontend/docs/`: spec.md
- `sim/docs/`: demo.md, map-experiments.md, rod-frame.md, scan-map.md, spark.md
- `reality/docs/`: devlog.md
<!-- toc:end -->
