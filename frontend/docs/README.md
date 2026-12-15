# 프론트 개요 (아키텍처)

노트북과 태블릿에서 같이 쓰는 관제 웹앱이다. 배치와 겉모습은 디자인 시안 Welding Control v3와 `frontend/DESIGN.md`를 따른다(ADR 0006: 파랑은 주 동작, 빨강은 멈춤에만). 3D 트윈에서 로봇과 알람을 고르고, 사이드 패널에서 경로를 승인·수정한다. React + Vite + TypeScript, R3F + drei, Zustand, mqtt.js.

화면은 넷이다: 관제 `/`(아래), 트윈 랩 `/lab`, 로봇 랩 `/lab/robot`, 연구자 대시보드 `/admin`(`src/admin/`, 모니터 기준, MQTT 없이 연구실 서버 HTTP만 읽는다. 분석은 `/admin?view=analysis`. 설명은 `lab/docs/README.md`, ADR 0014·0016). 넷 다 같은 디자인 토큰을 쓴다(`app/app.css`의 `.app, .admin`).

화각 칸 다시 보기(ADR 0028): `use-live-feed.ts`가 `world/live`도 받아 `map_id`가 지금 `world`와 같을 때만 `live-rewatch.buildRewatch`로 장면 값을 만든다(`rewatch`, 3초 넘게 새 것이 없으면 `rewatchLive` 거짓). `LiveWorld3D`의 `rewatch` 속성이 있으면 지도 점·사진(`usePhotoTexture(…, grey)`)·스플랫(`greySplat`)을 회색으로, 없어진 world 물체(`removedObjects`)를 감추고, `RewatchLayer`가 화각 칸(`viewMesh`: 높이 PNG → 격자, 지금 JPEG를 입힘)·화각 테두리·바뀜(새로 생김 주황 덩어리, 없어짐 빨간 점선, 이름표)을 그린다. `/live`는 '실시간 화각' 단추(`?fov=0` 끔)·띠의 상태 한 줄·범례, `/field`는 범례 한 줄. 검사 `live-rewatch.test.ts`.

지도 제 색 · 본 곳만 스플랫(ADR 0033): `LiveWorld3D`는 화각 칸 다시 보기에서도 지도를 회색으로 칠하지 않는다(`?grey=1`이면 예전처럼). 스플랫은 `useSupportGray`(world/photo.support_png) → `live-look.seenMask`(기준 이상 칸을 3칸 넓힘) → `cutSplat({ seen })`로 본 칸 밖을 버린다. 기준 `?seen=3`(기본)·`1`·`0`, 검사 `src/live/live-seen.test.ts`.

대상 바라보기 자세(ADR 0029): `use-live-feed.ts`가 `world/look`도 받아 지금 `world`와 `map_id`가 같으면 `look`으로, 팔이 `scanning`·`step: look`이면 `looking`으로 낸다. `/live`는 띠에 '연결핀 바라보기 자세 · 152mm'(못 풀면 '바라볼 대상 없음'·'대상이 팔 범위 밖'), 움직이는 동안 제목·버튼이 '대상 바라보는 자세로'. `/field`는 그동안 단계를 '용접 자리 찾기'로 둔다(`field-steps.ts`의 `armStep`). 화면은 명령을 보내지 않는다(팔에 보내는 것은 서버).

용접 외란 시연(ADR 0027): `src/weldfx/`(`weldfx-logic.ts` 자료·글, `WeldFx.tsx`의 `WeldFxField` = `/field` 단추로 여는 창, `WeldFxResearch` = `/admin?view=weldfx`). 자료는 `public/weld-fx/manifest.json` + 그림(`reality/exp/weld_fx.py --export`가 만든다, MQTT 아님).

탭 줄과 현장 대시보드(ADR 0026): 모든 화면 위에 `app/ModeNav.tsx`(큰 탭 현장 대시보드 · 연구자 대시보드, 작은 탭 작업 화면 `/field` · 로봇 트윈 `/` · 실시간 디버그 `/admin?view=debug` · 작업 기록 `/admin` · 분석 · 개발 기록 `/admin?view=devlog` · 인식 실험 `/live`). 탭은 `site`·`cell`·`broker`·`lab`·`media`를 들고 가고, 연구자 대시보드 안의 탭은 다시 불러오지 않는다(`onPick`). **현장 대시보드 `/field`**(`src/field/`, 태블릿 가로 기준)는 `/live`와 같은 피드 훅 `live/use-live-feed.ts`(구독·형식 검사·지도 세우기·지연·장/초)로 3D를 그리고(혼합 모습·뒤 위에서), 작업 상태·명령은 관제와 같은 `connectBus` + `twin-store`로 받는다. 다섯 단계는 `field-steps.ts`(작업 상태 > 팔 단계 > 지도, 둘러보는 중이면 둘러보기가 앞선다), 버튼은 `panel/controls.ts`의 `controlsFor`(수정은 빼고, 긴급정지는 따로 늘 보임). 실물·시연 띠는 `map.scale_source === 'sim'` 또는 `depth_source`가 `sim`으로 시작하면 시연. **실시간 디버그**(`admin/Debug.tsx`, 계산 `debug-logic.ts`)는 `innoworks/{site}/#`를 받아 흐름도(`FLOWS`)·인식 요약·토픽 표를 낸다. **개발 기록**(`admin/DevLog.tsx`, `markdown.tsx`)은 `import.meta.glob`으로 기록 글을 묶고 그림은 `/@fs` + `__REPO_ROOT__`(vite define)로 읽는다. 검사 `field-steps.test.ts`·`debug-logic.test.ts`·`devlog.test.ts`.

실물 인식 화면 `/live`(`src/live/`, ADR 0018·0019·0021)는 브로커의 `map`(phase live)과 `world`만 읽는다. `live-world.ts`가 메시지를 장면 값으로 바꾸고(점 거르기·안개·대상 가르기), `live-shape.ts`가 물체 모양(`objects[].shape`, 높이 격자)을 메시로 세우며, `LiveWorld3D.tsx`가 그린다: 주변 물체는 광택 없는 흰 덩어리, 대상은 파란 껍질, 작업대 점은 옅은 무늬, 밑동에서 0.38m 너머는 안개, 이름표는 장면 안의 스프라이트. 계산은 `live-world.test.ts`·`live-shape.test.ts`가 지킨다.

보이는 모습(ADR 0023): `world/photo`·`world/splat`도 읽어 오른쪽 아래 버튼으로 **인식 그대로 · 사진 입히기 · 스플랫**을 바꾼다(`?look=photo|splat`, `?view=top|free`). `live-look.ts`가 메시지를 풀고(사진 놓는 자리·UV, `splat32` 풀기, `map_id`가 지금 `world`와 같은 것만 `forMap`, 고를 수 있는 모습 `pickLook`), `LiveLook3D.tsx`가 그린다: 사진은 책상 네모와 물체 윗면의 텍스처(옆벽은 윗면 평균 색 × 0.62), 스플랫은 drei `<Splat>`(대상은 파란 발자국 테두리). 대상·이음선·높이 숫자는 어느 모습에서나 인식 값이다. 계산은 `live-look.test.ts`가 지킨다.

출처 표시와 작업 자세 미리 보기(ADR 0025): **출처 표시**(`?trust=1`)는 `world/photo.support_png`를 `live-look.supportPaint`로 칠한 겹(`LiveLook3D.SupportDesk`, 책상 2mm 위, 차례 4 = 스플랫 뒤·표시 앞)과 왼쪽 아래 범례(`LivePage.SupportLegend`, 몫은 메시지의 `seen_pct`·`seen3_pct`·`filled_pct`·`generated_pct`). 생성·못 본 곳은 색만이 아니라 빗금으로도 가른다. **작업 자세**(`?preview=1`)는 `live-arm.approachPose`(대상 윗면 위 8cm·밑동 쪽 4cm부터, 2cm 안에 닿는 자세)를 `LiveArm ghost`(파랑, 비침, 그림자 없음)로 그리고, 보기 **미리 보기**(`?view=preview`)는 화면 카메라를 그 손목 카메라 자리(세로 화각 50.8° = 실물 K)에 둔다. 명령은 보내지 않는다. 풀이는 `window.__liveApproach`에 남는다. 계산은 `live-look.test.ts`·`live-arm.test.ts`가 지킨다.

혼합 모습과 뒤 위 카메라(ADR 0024): 넷째 모습 **혼합**(`?look=hybrid`)과 보기 **뒤 위에서**(`?view=chase`, 손목 따라 보기는 `?view=follow`). `live-hybrid.ts`가 계산한다(깔개 `buildPad`, 안개 `hazePixels`·`cutSplat`, 사진 가장자리 풀기 `featherEdge`, 책상 평균 색 `photoMean`, 덩어리 안쪽으로 줄이기 `insetShape`, 책상을 무엇으로 그리나 `parseDesk`·`splatFloor`(기본 스플랫, `?desk=photo`), 뒤 위 카메라 자리). `live-arm.ts`는 팔 자세를 정한다(`arm/status.joints_deg` → 인식한 카메라 자세에서 거꾸로 풀기 → 쉬는 자세. 사슬은 `reality/arm_chain.json`). `LiveHybrid3D.tsx`가 깔개·안개 구운 사진 판·우리 팔(URDF `/robots/so101-weld/robot.urdf`, 접지 그림자)을 그린다. 스플랫은 `LiveLook3D.SplatCloud`가 Spark(`@sparkjsdev/spark` 2.4.0)로 그린다: 받은 `splat32`를 브라우저에서 16바이트 묶음으로 바꾸고, 한 번에 정렬하고, 불투명한 것과 깊이 검사를 하고, 첫 정렬 전에는 안 그린다(`window.__liveLook`에 상태). 계산은 `live-hybrid.test.ts`·`live-arm.test.ts`가 지킨다.

## 화면 구성

```
┌ 상태 줄: 로고 · 사이트 이름 ······· 시계 · 연결 상태 · 운영자 ┐
│ 사이드 패널 │손│ 3D 트윈                     [전경|스파이더 1|2] │
│  로봇 목록  │잡│  ┌ 알람 카드 ┐                              │
│  또는 로봇  │이│  └──────────┘                               │
│  (영상·경로·│  │                                             │
│   버튼)     │  │                                             │
├ 하단 독: [스파이더 1][스파이더 2][알람 n] ········ [전체 긴급정지] ┤
```

실물(또는 가상 코너) 팔이 붙은 로봇을 고르면 사이드 패널이 구역 용접 흐름이 된다(`field/CornerFlow.tsx`, ADR 0044~0050):
다섯 단계 줄 · 지금 할 일 + **주변 둘러보기**(순찰) · ① 인지 맵 | ② 손목 카메라 + 고른 구역의 용접선 사진 · 구역 카드 A·B·C · 승인 / 거부 · 다시 둘러보기.
서버가 제안한 구역(`proposal.joint`)이 미리 골라져 있고, 다른 카드를 누르면 바뀐다. 현장 대시보드 탭은 작업 화면 `/` · 주위 인지(사전 준비) `/scan` · 설정 `/settings`(사진 같은 3D 지도).

## 계층

```
frontend/src/
├─ app/       관제 웹앱(/): 화면 틀(상태 줄·패널·손잡이·트윈·하단 독), bus 연결, heartbeat, window.__app
├─ bus/       MQTT 연결·재연결, 구독, 계약 스키마 검증, 명령 발행(cmd/*, 보내기 전에 계약 검사), heartbeat
├─ store/     Zustand. 셀별 상태(task, 제안·수렴, 진행률, joints, alarms, metrics, 연결 상태)
├─ scene/     R3F 씬: 배경 GLB, 로봇(URDF), 작업판, 용접선, 마커, 카메라 프리셋, 선택
├─ lab/       트윈 랩: 씬만 띄우는 개발용 화면, 픽스처 재생기, window.__twin. 로봇 랩(/lab/robot): 로봇 하나와 관절 슬라이더
├─ panel/     로봇 목록·로봇 패널, 카메라 뷰, canvas 오버레이, 수정 모드(그리기), 작업 제어 버튼, 2D 상태 색(ui-state.ts)
├─ alarms/    알람 카드(활성 알람, 심각도순·최신순, 누르면 그 로봇), 상태 알림(Toasts.tsx, ADR 0008)
└─ metrics/   신뢰도·추론 지연·외란 강도 칸
```

의존 방향: `scene / panel / alarms / metrics → store → bus`. 화면 컴포넌트는 MQTT를 직접 만지지 않는다(명령은 app이 넘겨준 bus로만).

## 데이터 흐름

```
수신: 브로커 → bus(토픽 파싱, 타입 검증) → store → 화면
송신: 버튼·드래그 → bus.publish(cmd/…) → (서버 처리) → task/state 수신 → 화면 변경
영상: <img src="/stream/{cell}"> 위에 canvas를 겹쳐 경로를 그림
```

## 핵심 규칙

- 명령을 보낸 직후 화면을 미리 바꾸지 않는다. 서버의 `task/state`를 받은 뒤에 바꾼다.
- 버튼 활성화는 서버 상태에서만 계산한다.
- 관절각처럼 자주 오는 데이터는 React 리렌더 없이 `useFrame`에서 store를 직접 읽고 보간한다.
- 토픽의 `{site}/{cell}`로 store의 셀과 씬의 객체를 찾는다. 사이트별 분기 코드를 쓰지 않는다.
- 붉은 경로선은 브라우저가 canvas에 그린다. 좌표는 원본 프레임 픽셀로 보관하고, 그릴 때만 화면 크기로 변환한다.
- 입력은 Pointer Events 하나로 마우스·터치·펜슬을 처리한다. 수정 모드에서는 페이지 스크롤을 막는다.
- 드래그 중의 선은 프론트 혼자 그리고, 손을 뗄 때 한 번만 `cmd/drag`를 보낸다.
- 긴급정지 버튼은 모든 화면에 고정한다.
- 서버나 브로커와 끊기면 화면에 표시하고, 다시 붙으면 retained 상태로 복구한다.
- 대상이 사라졌다는 표시(ADR 0031)는 `world/target`을 받은 뒤에만 낸다: `/field` 머리말 '용접 대상이 사라졌다 · 주변을 다시 둘러보는 중', 팔 카드 '대상을 다시 찾는 중', `/live` 띠. 다시 둘러보는 동안 지도 id가 바뀌어도 새 지도의 대상이 present가 될 때까지 남긴다(`use-live-feed.ts`의 `lostMap`).
- 떠 둔 화면(`?snap=<이름>`, ADR 0031): 실물 인식 피드가 브로커 대신 `data/snaps/<이름>/`의 토픽 값을 같은 길(`handle`)로 넣고 시각을 그때로 멈춘다(`src/live/snap.ts`). 연구자 대시보드 탭 '지도 비교'(`/admin?view=compare`, `src/admin/Compare.tsx`)가 둘을 나란히 놓고 숫자 표를 붙인다. 개발 서버에서만 된다.

## 작업 순서

서버 전 프론트 단계의 기능명세·검증·마일스톤(F0~F5)은 [spec.md](spec.md). 서버 자리는 MQTT Mock 서버, 카메라 자리는 임의의 사진이다.

1~8번(bus·store, 패널, 씬, 선택·알람, 수정 모드, 긴급정지·연결 상태, 메트릭, 카메라 프리셋·태블릿)은 F0~F4로 끝났다(2026-11-19). 사이트는 주소의 `?site=` 또는 `VITE_DEFAULT_SITE`로 고른다(Mock 서버가 한 번에 한 사이트를 돌린다). 남은 것은 태블릿 사람 확인과 F5(실제 서버·카메라)다.

## 다음에 쪼갤 문서

- `scene.md` 씬 구성과 URDF 로딩
- `panel.md` 오버레이와 수정 모드
- `state.md` store 구조
- `input.md` 포인터 입력 처리
