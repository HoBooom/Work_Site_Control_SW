# welding-hitl

용접 현장 관제 SW. AI가 제안한 용접 경로를 사람이 3D 트윈 웹앱에서 승인하고, 로봇 팔이 실행한 뒤 결과를 확인한다.
스택: R3F(웹) + MQTT + FastAPI(엣지 MIC-711D) + 인식(DGX Spark). 맥은 Mock 개발과 신호 보내기만 한다.

## 문서는 필요한 가지만 읽는다

이 파일과 `docs/INDEX.md`(문서 지도)만 먼저 본다. 나머지는 **일에 필요한 파일의 필요한 절만** 연다. 큰 문서를 통째로 읽지 않는다.

- 지금 하는 일·주제마다 남은 것: `docs/status/README.md` → 그 주제 파일 하나
- 명령: `./x help` (원래 명령 `docs/commands.md`)
- 구획 문서: `<구획>/docs/README.md`의 필요한 절 (절 목록은 `docs/INDEX.md`)
- 설계 이유: `docs/adr/NNNN-*.md` · 실험 과정: `reality/docs/devlog/README.md`

## 규칙

- 작업 상태의 기준은 서버다. 웹은 명령만 보내고, 서버가 보낸 상태를 받은 뒤 화면을 바꾼다.
- 메시지 형식은 `contracts/schemas`에서만 고친다(구획을 넘는 변경은 contracts부터). 타입은 `npm run gen:types`.
- 팀원 코드(비전 모델, 로봇 제어)는 `server/adapters/` 안에서만 import한다.
- 새 기능은 Mock(가상 팔)으로 끝까지 돌린 뒤 실물에 붙인다.
- 단위: 길이 mm(작업판 좌표), 각도 deg, 시간 epoch ms, 영상 좌표는 원본 프레임 픽셀.
- 팔은 MIC가 돌린다(상주 서비스). 맥·Spark는 MQTT 신호만 보낸다. 팔이 움직이는 일은 먼저 알린다.
- 모델·지도 계산은 Spark에서 한다(`./x map`). 맥에 모델을 올리지 않는다.

## 기록하는 곳

- 설계를 바꾸면 `docs/adr/`에 한 장.
- 큰 작업마다 개발 기록을 새 파일로(`reality/docs/devlog/날짜-제목.md` + 목록 한 줄). 순서: 처리된 영상 → 구조 → 그림·데이터 시트 → 해석. 있던 파일에 이어 쓰지 않는다.
- 된 것·남은 것은 `docs/status/`의 그 주제 파일과 색인 한 줄. **이 파일에는 상태를 쓰지 않는다**(50줄 안으로 둔다).
- 실행·구조가 바뀌면 `docs/commands.md`·`./x`·`docs/INDEX.md`(절 목록은 `./x docs`)를 맞춘다.
- Spark·MIC에서만 생긴 코드는 저장소로 옮긴다(`tools/spark/`, `tools/arm-bridge/`).

## 자주 쓰는 명령

```
./init.sh            # 맥 Mock 전체(브로커 + 서버 + 프론트).  ./init.sh sim = 가상 팔 시연
./x status           # MIC 팔 브리지 · Spark 서비스 · 최근 둘러보기
./x map latest       # Spark에서 지도 다시 계산(--publish로 화면에)
./x frame            # 지도를 프레임 실측과 견준 표
./x live             # 실물 화면 http://localhost:5174/ (작업 화면 · 로봇 트윈) · /admin · /live
./x test reality     # 단위 검사(sim · server · lab · all)
digital-twin/harness/check.sh   # 트윈·관제 검사 L0~L4
```
