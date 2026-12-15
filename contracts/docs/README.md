# 공통 규약 개요

웹, 서버, 팀원 모듈이 주고받는 모든 것의 기준이다. 팀에 인터페이스 합의 경험이 없으므로, 따로 협상하지 않고 아래의 흔한 기본값을 그대로 쓴다. 바꿀 이유가 생기면 이 폴더를 먼저 고치고 ADR을 남긴다.

## 기본값

| 항목 | 기본값 |
| --- | --- |
| 메시지 형식 | JSON, UTF-8, 키는 snake_case |
| 공통 필드 | `v`(스키마 버전), `ts`(epoch ms). 나머지는 메시지별 |
| 길이 | 경로는 mm(작업판·면 좌표계), 3D 위치는 m(사이트 좌표계) |
| 각도 | deg |
| 영상 좌표 | 원본 프레임 픽셀 `[x, y]`, 좌상단 원점 |
| 경로 | 점 배열, 시작 → 끝 순서 |
| ID | `site`, `cell`, surface id는 소문자 kebab-case. `task_id`는 서버가 발급 |
| 자세(회전) | 평면 회전은 `yaw_deg`. 3D 회전은 단위 쿼터니언 `orientation_xyzw` = `[x, y, z, w]` |

## 작업 단위(`{cell}`)

토픽의 `{cell}`은 작업 단위 = 로봇 1대다(ADR 0003). 카메라, 작업 상태 머신, 알람, 연결 상태가 모두 로봇에 붙는다. 이름은 호환을 위해 `cell`로 둔다.

| 로봇 | site-config `cells[]` | `robot/state` | `task/proposal`·`task/snap`의 경로 |
| --- | --- | --- | --- |
| 고정형(셀 바닥에 고정) | `plate`(작업판) 있음. `pose`는 셀 위치 | `joints`만 | `surface` 없이 셀 작업판 좌표 |
| 이동형(4족 자석발 등) | `plate` 없음. `pose`는 대기 위치 | `joints` + `base`(몸통 자세) + `contacts`(발 자석) | `surface`로 사이트의 강판 면을 가리키고 그 면 좌표 |

용접선이 놓이는 강판 면(내저판, 격벽, 외판 등)은 사이트에 고정된 것이므로 site-config `surfaces`에 둔다. 로봇은 여러 면을 오가며 일한다.

## 좌표계

- 사이트 좌표계: USD와 같다. Z-up, m. site-config의 모든 3D 좌표와 `robot/state.base`가 이 좌표계다.
- 작업판 좌표계(고정 로봇): 판의 한 모서리를 원점, 판 위 평면이 XY, 위쪽이 +Z. 단위 mm.
- 면 좌표계(이동 로봇, `surfaces[].pose`): 면의 한 모서리를 원점, 면 위가 XY, +Z는 로봇이 붙는(용접하는) 쪽 법선. 단위 mm. 바닥판이면 회전 없음, 수직 외판이면 X축으로 90° 같은 회전이다.
- `robot/state.base`: URDF `base_link`의 사이트 기준 자세. `surface`는 발이 붙어 있는 면의 id(바닥을 걷거나 면에 붙지 않았으면 null).
- 픽셀 → 판 좌표 변환(호모그래피)은 서버가 맡는 것을 기본으로 한다. 로봇 어댑터는 판 좌표(mm) 경로를 받는다. (팀원 확인 필요)
- 판 좌표 → 3D 씬 좌표는 사이트 설정의 셀 변환으로 처리한다(디지털 트윈 문서).

## 토픽 구조

```
innoworks/{site}/{cell}/robot/state      서버→웹  관절각(+이동 로봇은 몸통 자세·발 접촉), 10~20Hz, QoS 0
innoworks/{site}/{cell}/task/state       서버→웹  작업 상태, QoS 1, retained
innoworks/{site}/{cell}/task/proposal    서버→웹  AI 제안 경로, QoS 1, retained
innoworks/{site}/{cell}/task/snap        서버→웹  수렴 결과, QoS 1
innoworks/{site}/{cell}/task/progress    서버→웹  진행률, QoS 0
innoworks/{site}/{cell}/vision/metrics   서버→웹  지연·신뢰도·외란 강도, QoS 0
innoworks/{site}/{cell}/alarm            서버→웹  QoS 1
innoworks/{site}/{cell}/status           서버→웹  online/offline, retained, LWT
innoworks/{site}/{cell}/cmd/{이름}        웹→서버  edit_start, edit_cancel, drag, approve, reject, confirm, scan, estop, resume. QoS 1
                                         scan.preset: around 하단부 · frame_top 상단부까지(ADR 0050) · zones 용접 구역 확인: 지도는 그대로, 팔이 구역만 본다(ADR 0051). 서버가 순찰 모드면 스스로도 시작한다(ADR 0053)
innoworks/operator/{client_id}/heartbeat 웹→서버  1초마다, QoS 0
innoworks/{site}/{cell}/arm/plan         젯슨 팔→서버  찾은 경로(픽셀), 결정 전까지 2초마다 같은 plan_id
innoworks/{site}/{cell}/arm/frame        젯슨 팔→서버  카메라 JPEG 바이트(JSON 아님)
innoworks/{site}/{cell}/arm/status       젯슨 팔→서버  단계·진행률·관절, 0.5초마다
innoworks/{site}/{cell}/arm/joints       팔→웹  지금 관절 각(모델 각, 도), 서보를 읽을 때마다 초당 10번까지, QoS 0(ADR 0041). 화면의 팔 모델이 이 값으로 움직인다. source servo·replay·sim
innoworks/{site}/{cell}/arm/decision     서버→젯슨 팔  승인(경로)·거부. 지도로 낸 경로면 trace(joints_path·return_deg·step_ms·dwell_ms, ADR 0030): 팔은 관절 경로를 그대로 따라간다
innoworks/{site}/{cell}/arm/stop         서버→젯슨 팔  긴급정지·일시정지
innoworks/{site}/{cell}/arm/result       서버→젯슨 팔  완료 확인(ok·fail)
innoworks/{site}/{cell}/arm/scan         서버→팔  작업 전 둘러보기 시작(ADR 0019). preset around·chase(높은 줄 10곳 추가, ADR 0024)·refind(가까운·가운데 줄 20곳, ADR 0031)·quick, outer_pan_deg(먼 고리·높은 줄의 밑동 범위), reason(operator·target_lost: 대상이 사라져 서버가 스스로 시킴, ADR 0031), motion(stop 기본·sweep: 줄을 서지 않고 지나며 찍는다, sweep_deg_s 밑동 빠르기, ADR 0032)
innoworks/{site}/{cell}/arm/look         서버→팔  둘러보기 뒤 대상(연결핀)을 바라보는 자세(ADR 0029): scan_id, joints_deg(모델 관절 이름), label. 팔은 둘러보기와 같은 길로 가며 status scanning·step look
innoworks/{site}/{cell}/arm/depth        팔→지도  가상 팔만: arm/frame 짝의 렌더러 깊이(16비트 PNG, mm)와 진짜 카메라 자세(ADR 0028)
innoworks/{site}/{cell}/arm/view         팔→지도  둘러보기 한 시점: 원본 영상 base64 + 관절(ADR 0019), ring near·mid·far·high·look(바라보기 자세에 닿은 한 장, ADR 0030) + 레이저 상태 laser(on·off·always_on, ADR 0020. arm/status에도). 움직이는 중에 찍은 시점은 motion sweep + joint_rate_deg_s(찍는 순간 관절 빠르기: 지도가 영상 ↔ 관절 각 시각 차이를 푼다, ADR 0032)
innoworks/{site}/{cell}/map              팔→웹  실시간 3D 지도와 그 위의 이음선, QoS 0, retained
innoworks/{site}/{cell}/world            지도→웹  둘러보기로 쌓은 주변 지도(map 형식, view_poses·base_mm), QoS 1, retained(ADR 0019). 2판은 objects[].label·seen_views, scale_source arm(ADR 0020). 물체의 실제 모양 objects[].shape(높이 격자: origin_mm·u_mm·v_mm·cols·rows·step_mm·heights, ADR 0021). 이름이 갈리면 label이 없다. 각재 구조물은 frame(profile_mm, bars[]: top·bottom·post·leg의 가운데 선 a_mm·b_mm, joints[]: 마디 at_mm, ADR 0037)
innoworks/{site}/{cell}/world/photo      지도→웹  둘러보기 사진 지도: 실제 사진을 지도 윗면에 입힌 한 장(JPEG + 불투명도 PNG, origin_mm·u_mm·v_mm), QoS 1, retained(ADR 0023 A안). world와 map_id가 같을 때만 쓴다. 선택 support_png(칸마다 출처: 255 셋 넘게 봄 · 192 한두 시점 · 128 메움 · 64 생성 · 0 못 봄)·seen3_pct·generated_pct(ADR 0025)
innoworks/{site}/{cell}/world/splat      지도→웹  둘러보기 가우시안 스플랫(splat32: 가우시안 하나 32바이트, 사이트 mm), QoS 1, retained(ADR 0023 B안). 화면용: 형태가 world와 다를 수 있다
innoworks/{site}/{cell}/world/live       지도→웹  화각 칸 다시 보기(ADR 0028): 상태(ok·no_world·no_pose·pose_mismatch·no_depth)·자세 출처·카메라·화각 테두리, 지금 본 칸 view(jpeg + height_png, origin_mm·u_mm·v_mm), 지도와 달라진 곳 changes[](added·removed, polygon_mm·height_mm·in_view·object_id), stats(judged·rise_mm 등). QoS 0, retained. world와 map_id가 같을 때만 쓴다
innoworks/{site}/{cell}/world/look       지도→서버  대상 바라보기 자세(ADR 0029): status(ok·no_target·unreachable), joints_deg, target_mm·camera_mm, distance_mm·down_deg·center_err_px, label. QoS 1, retained. 서버는 자기가 시킨 둘러보기(map_id = scan_id)이고 팔이 쉴 때만 arm/look으로 보낸다. 웹은 알리기만
innoworks/{site}/{cell}/world/target     지도→서버  대상이 제자리에 있나(ADR 0031): status(present·lost·unknown·no_target), lost면 object_id·lost_ts, gone_pct(몸통이 꺼져 보인 몫). QoS 1, retained. lost면 서버가 다시 둘러보기(arm/scan reason target_lost, preset refind)
innoworks/{site}/{cell}/world/weld       지도→서버  지도로 낸 이음선 경로(ADR 0030): status(ok·no_pin·no_seam·unreachable), plan_id, seam(minus·plus), path_px·frame_size(바라보기 영상), joints_path(점마다 5관절, 모델 각), return_deg, length_mm·standoff_mm·incidence_deg·clear_mm, pin, step_ms·dwell_ms. QoS 1, retained. 서버는 자기가 시킨 둘러보기의 바라보기 뒤에만 제안으로 들고, 승인하면 arm/decision.trace로 보낸다
innoworks/{site}/{cell}/world/corners    지도→서버  프레임 코너(ADR 0044): status(ok·none·error), corners[](id A·B·C…, found, node_mm·moved_mm·score·views, arms[], path_px = 쉬는 자세 영상에 투영), frame_size. QoS 1, retained. 서버는 자기가 시킨 둘러보기이고 팔이 쉴 때만, 가르친 경로가 있는 코너를 task/proposal.corners로 내고 cmd/approve.corner로 고른 코너를 arm/decision.trace(look_deg·rest_deg)로 보낸다
innoworks/{site}/env/{source}            센서→서버  날씨·현장 센서 값, retained, QoS 0
```

`arm/*`는 젯슨 팔과 서버 사이 것이다(ADR 0011, `topics.json` `arm_topics`). 웹은 구독하지 않는다. 젯슨 쪽 규칙은 `tools/arm-bridge/README.md`.

`arm/plan`의 `h_px_to_mm`(선택, 9개 수)은 영상 픽셀 → 작업판 mm 호모그래피(행 우선 3×3)다. 팔 쪽이 카메라 자세를 알 때(가상 팔, 보정한 실물) 보낸다. 서버는 이것을 카메라 보정으로 써서 제안 경로를 작업판 위에 그린다. 없으면 예전처럼 서버의 기본 보정을 쓴다. `latency_ms`(선택)는 그 경로를 낸 인식 한 번의 시간이고, 서버가 `vision/metrics`의 추론 지연으로 낸다.

`map`은 팔(지도 만드는 쪽)이 웹으로 바로 보내는 센서 자료다(ADR 0015, `topics.json` `cell_topics`). 카메라 영상처럼 작업 상태를 바꾸지 않아서 서버를 거치지 않는다. 점은 사이트 좌표 mm를 Int16 LE로 묶어 base64(`points`, x·y·z 순), 색은 Uint8 RGB(`colors`), 이음선 점수는 0~255(`seam_score`)다. 지도에서 찾은 이음선은 `seams[]`(사이트 mm 3D 꺾은선과 신뢰도). `seams[]`는 점마다의 `seam_score`에서 나오지 않아도 된다: 가상 팔은 깊이 없이 여러 시점 투표로 찾는다(ADR 0017). 점 구름은 화면용이다. `phase`는 `scanning`(훑는 중, `views`/`views_total`)·`ready`. `depth_source`는 깊이를 어디서 얻었나(가상은 `sim-render`). 새 지도를 시작하면 `map_id`가 바뀐다. 작업 중에도 쌓으면(ADR 0017) `phase`가 `tracking`이고, 선택 필드 `age_s`(점마다 마지막으로 본 뒤 지난 초, Uint8, 255에서 멈춤)와 `camera`(마지막으로 합친 시점의 손목 카메라: `position_mm` 사이트 mm, `orientation_xyzw`, `fov_deg`. 카메라는 자기 -z를 보고 +y가 화면 위)가 붙는다. 실물 인식(ADR 0018)은 `phase`가 `live`(한 장면에서 세운 세계, `views` 1)이고 선택 필드가 더 붙는다: `objects[]`(`kind` `target` 용접할 대상·`object` 그 밖, `footprint_mm` 작업판 위 바닥 윤곽 사이트 mm 3~64점, `height_mm`), `laser_spot_mm`(레이저 점 3D), `scale_source`(`laser`·`plane`·`model`·`sim`: mm 배율을 무엇으로 맞췄나). 대상의 점은 `points`에 제 색으로 전부 들어가고, 그 밖의 물체는 점 없이 윤곽과 높이만 온다. `ts`는 영상을 받은 시각이라 웹이 지연을 잰다.

`env/{source}`는 사이트 토픽이다(ADR 0013, `topics.json` `site_topics`). `{source}`는 보내는 곳 이름(소문자 kebab-case, 예: `weather`, `site-sensor`). `values`에 이름 → 숫자·문자·참거짓을 싣고, 이름에 단위를 적는다(`temp_c`, `wind_mps`). 종류를 정해 두지 않는다. 서버가 작업 기록에 남기기만 하고 웹은 구독하지 않는다. 개발 때는 `tools/mock-env.mjs`가 보낸다.

- 브로커: 엣지는 mosquitto(`infra/mosquitto.conf`), 맥 개발·검사는 aedes(`infra/broker.mjs`). 서버·도구는 TCP 1883, 브라우저는 WebSocket 9001(ADR 0004).
- 웹(bus)은 받은 payload를 이 폴더의 스키마로 검사하고, 틀린 메시지는 경고하고 버린다.
- 상태처럼 "지금 값"이 중요한 것은 retained, 명령과 이벤트는 retained 금지.
- 명령은 요청일 뿐이다. 결과는 항상 `task/state`나 `alarm`으로 돌아온다.

## 파일 형식: 작업 기록 묶음(에피소드)

`schemas/episode.schema.json`은 MQTT 메시지가 아니라 파일(`episode.json`)의 형식이다. 서버(MIC)가 작업마다 `data/episodes/{날짜}/{task_id}_{만든 시각}/`에 쓰고, 연구실(Spark)의 대시보드·분석·학습이 읽는다(ADR 0013). 둘 사이의 약속이므로 여기서만 고친다. 폴더 구성은 `server/docs/storage.md`.

불합격의 원인 분류는 `episode.check.cause`의 열거값이다(ADR 0014): `vision` 인식, `tracking` 로봇 추종, `calibration` 보정, `disturbance` 외란, `workpiece` 작업물, `other` 기타. 현장 서버(확인 받기)와 연구실 서버·대시보드(고르기·묶기)가 이 값을 읽는다. 값을 더하려면 여기에 더하고 대시보드의 이름표(`frontend/src/admin/logic.ts`)를 맞춘다.

`schemas/episode-row.schema.json`은 연구실 서버(`lab/`)가 내는 목록 한 줄이다(`GET /lab-api/episodes`의 `rows`). `episode.json`에서 목록·거르기에 쓰는 값만 뽑은 것이고, 프론트의 타입(`EpisodeRow`)이 여기서 나온다.

## 스키마를 바꿀 때

1. `contracts/examples/`에 통과해야 할 예시(valid)와 걸러야 할 예시(invalid)를 먼저 더한다.
2. `contracts/schemas/*.schema.json`을 고친다. 필드를 더할 때는 선택 필드로 더해 기존 메시지가 그대로 통과하게 한다(이때 `v`는 올리지 않는다).
3. `npm run gen:types` → `frontend/src/contracts/messages.gen.ts`.
4. `node digital-twin/harness/validate-data.mjs`(L0): 예시, site-config, 픽스처를 스키마와 의미 규칙(단위 쿼터니언, 경로가 면 안, 가리키는 surface가 있는지)으로 검사한다.

## 팀원 모듈과의 경계

팀원 코드는 어댑터 두 개(`VisionAdapter`, `RobotAdapter`)로만 만난다. 시그니처는 기획서 초안을 기본값으로 쓰고, 팀원 쪽 사정으로 바뀌는 부분은 어댑터 안에서 흡수한다.

## 다음에 쪼갤 문서

- `contracts/topics.md` 토픽별 상세
- `contracts/schemas/*.json` 메시지별 JSON Schema
- `contracts/docs/coordinates.md` 캘리브레이션 절차
- `contracts/docs/adapters.md` 어댑터 시그니처
