# 인수인계: 젯슨 팔 연동

기준: 2026-12-01 00:10(KST). 2026-11-30 하루 동안 실제 MIC-711D·팔을 붙이며 알게 된 것과 남은 일. 다음에 이어서 할 사람(또는 세션)이 이것부터 읽는다. 일이 끝나면 지운다.

## 1. 한 줄 요약

**승인 → MIC가 `follow5.py` 실행 → 팔이 움직이는 것까지 실제 장비에서 이어졌다(23:00).** 그 뒤 팀원 추적 코드가 선을 놓쳐 멈췄다. 남은 것은 (1) 서보 보드 리셋 권한 한 줄, (2) 팀원 캘리브레이션, (3) 실행 뒤 팔을 관측 자세로 되돌리는 방식 결정. 오늘 바꾼 것은 **전부 커밋하지 않았다**.

## 2. 지금 구조(ADR 0011)

```
맥(화면)  ──승인·거부·정지──→  관제 서버(MIC 8090)  ──MQTT arm/decision·stop·result──→  MIC 상주 서비스 weld-arm-bridge  ──→  follow5.py(팔)
          ←──카메라·제안 경로·진행──                 ←──arm/frame·plan·status──────────
```

- **팔은 MIC가 돌린다.** 맥은 신호만 보낸다. 맥이 ssh로 팔 프로그램을 띄우지 않는다(사용자가 정한 원칙).
- 서버(`server/adapters/arm_mqtt.py`)는 장치를 열지 않는다. 팔 로봇 한 대(`spider-1`)만 MQTT `arm/*`, 나머지(`spider-2`)는 Mock.
- MIC 쪽 코드는 `tools/arm-bridge/`(브리지 `arm_bridge.py`, 선 인식·자세·USB 리셋 `arm_preview.py`, 카메라 번호를 맞춰 follow5를 띄우는 `follow5_launch.py`, 서비스 등록 `install-service.sh`). 팀원 코드(`~/aiot/laser_tracker`)는 고치지 않는다.
- 화면에 **거부** 버튼과 `cmd/reject`를 더했다. `task/proposal.live_overlay=false`면 실행 중 영상 위에 경로를 그리지 않는다.

## 3. 실제 장비에서 확인된 것

| 항목 | 상태 |
| --- | --- |
| 화면 ↔ 브로커 ↔ 서버(MIC) | 됨. 맥 크롬은 개발 서버의 `/mqtt`를 거쳐 붙는다 |
| 팔 카메라 → 관제 화면(초당 5장, 선 인식 표시) | 됨 |
| 종이 위 선 + 파란 시작점 → 승인 대기 | 됨. 재시작 뒤 경로가 흔들리지 않는 것 확인 |
| 승인 → MIC 서비스가 `follow5.py` 실행 → 서보 연결 → 팔 이동 | 됨(23:00:37, 한 번) |
| 팔 실패 → `ROBOT_FAULT` 일시정지 | 됨 |
| 정지(긴급정지) → 팔 쪽 전달 | 됨(22:26:54) |
| 끝까지 용접(선 따라가기) 완료 → 합격·재작업 | **안 됨**. 팀원 코드가 `STOP: line lost for 1 s while approaching`로 멈췄다 |
| 거부 → 팔 쪽 전달 | 맥(가짜 팔)에서만 확인. 실기에서는 따로 눌러 보지 않았다 |
| 수정(선 다시 그리기) | **안 됨**. 팔 카메라 프레임에서 수렴 점수 0으로 실패(4번). 원인 미확인 |

## 4. 다음에 할 일(순서대로)

1. **MIC에서 한 번**: 서보 보드 USB 리셋 권한(sudo). 이게 없으면 실행마다 서보 보드 USB를 손으로 다시 꽂아야 한다.
   ```bash
   echo 'SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{idVendor}=="1a86", ATTR{idProduct}=="55d3", MODE="0664", GROUP="dialout"' | sudo tee -a /etc/udev/rules.d/99-ch343.rules && sudo udevadm control --reload && sudo udevadm trigger
   ```
   그 뒤 승인을 **연달아 두 번** 해서, 두 번째에도 서보가 붙는지 본다(로그 `서보 보드 리셋(/dev/ttyACM…)`). 이것으로 "리셋하면 된다"가 확정된다.
2. **팀원에게**: 추적 실패. follow5 로그에 `laser pixel [571, 347] is 128px from the calibration ([525, 466])`. 레이저·카메라·종이 위치가 캘리브레이션 때와 다르다. `follow5.py --recalibrate`(팔이 몇 분 움직인다)가 필요해 보인다.
3. **결정 필요**: 실행이 끝나면 팔이 쉬는 자세(힘 꺼짐)로 내려가 카메라가 종이를 못 보고, 새 제안이 안 뜬다. MIC 서비스를 `--observe`로 등록하면 대기 때 스스로 관측 자세로 올린다(승인 없이 팔이 움직인다). 사용자에게 물었고 아직 답이 없다.
4. 수정(드래그) 실패 원인: 팔 로봇은 확률 맵이 없어 `snap_to_polyline`으로 물러서는데 점수가 0이 나왔다(`server/task/service.py` `_snap`).
5. 커밋. 그 전에 L4 기준 이미지 9장을 사람이 확인한다(아래 6절).

## 5. 실행 요약

```bash
# MIC에서 한 번(이미 등록해 두었다. --remove를 실행하면 지워진다)
bash ~/welding-hitl/tools/arm-bridge/install-service.sh

# 맥에서: 브로커·서버·웹(MIC) + 맥 화면. 팔 프로그램은 띄우지 않는다
LAN=1 ./init.sh edge 사용자@엣지주소
```

- 화면: 맥 `http://<맥 IP>:5173/`, MIC가 직접 주는 것 `http://<MIC IP>:8090/`(아이패드). 실제 계정·주소는 저장소에 적지 않는다(공개 저장소).
- MIC 로그: `~/welding-hitl/data/robot/arm-bridge.log`(브리지), `follow5-*.log`(승인 뒤 팀원 코드 출력). 실패하면 여기부터 본다.
- 서비스: `systemctl --user status|restart weld-arm-bridge`. MIC에 로그인해 있는 동안만 돈다(부팅 때부터는 `sudo loginctl enable-linger $USER`).
- MIC 시계는 맥보다 1시간 느리다(CST). 로그 시각을 맞춰 볼 때 주의.

## 6. 꼭 기억할 함정

- **서보 보드(CH343, `1a86:55d3`)는 USB를 다시 잡은 직후의 첫 실행만 확실히 된다.** 한 번 쓰고 나면 `servos [1..5] did not respond`. 관제와 무관한 기존 문제다(커널 로그: 팀원도 같은 날 15:05~15:38에 열 번 넘게 다시 꽂았다). 다시 꽂거나 `usbreset` 뒤 첫 실행은 오늘 4번 중 4번 됐다. 브리지가 실행 직전에 리셋하도록 해 두었고, 권한 규칙만 남았다.
  - HUPCL 끄기(닫을 때 DTR 유지)는 **소용없었다**. 다시 시도하지 않는다.
  - 응답이 없다고 포트를 되풀이해 열지 않는다. 점검용 연결도 "좋은 한 번"을 써 버린다.
- **카메라는 한 번에 한 프로그램만.** 브리지는 팀원 폴더에서 파이썬이 뜨면 0.2초 안에 카메라를 내주고 끝나면 다시 잡는다. 카메라를 다시 꽂으면 번호가 바뀐다(`video0` → `video1`). 이름(Arducam)으로 찾는다.
- **화면이 검으면 중계 문제가 아닐 수 있다.** 오늘은 렌즈로 빛이 안 들어온 것이었다(노출·감도를 최대로 해도 잡음뿐). 지금은 화면에 `CAMERA OK, IMAGE IS DARK`가 뜬다.
- **맥 크롬만 "다시 연결 중"**: macOS가 그 크롬의 "로컬 네트워크" 접근을 막아 두었다. 맥 화면(5173)은 개발 서버 `/mqtt`를 거치게 해서 해결했다. MIC 화면(8090)을 그 크롬으로 직접 열려면 시스템 설정에서 허용해야 한다.
- **`./init.sh edge`를 겹쳐 띄우지 않는다.** 새 서버가 8090을 못 잡고 죽는데 옛 서버가 대답해 정상처럼 보였다. 지금은 `edge.sh`가 바로 멈춘다.
- **경로 제안 조건**: 흰 종이 영역 안의 선 + 파란 시작점. 빨간 끝점은 인식이 흔들려서 조건에서 뺐다(넣으면 경로 번호가 계속 바뀌어 승인이 "모르는 경로"로 거부된다). 종이 밖 전선은 무시한다.
- **작업 번호가 서버를 다시 띄울 때마다 `t-spider-1-0001`부터 다시 시작한다.** 저장된 기록(`/api/tasks/.../events`)에 여러 실행이 한 번호로 섞인다.
- 서비스로 띄우면 `DISPLAY`가 있어 follow5가 MIC 화면에 창을 띄운다. 추적에 영향이 있는지는 확인하지 않았다.
- MIC의 다른 Claude 세션이 팀원 `vision.py`를 고쳤다(카메라를 이름으로 찾기, 백업 `vision_backup_before_byid_20261130.py`).
- **L4(스크린샷 비교) 9장 불일치**: 승인 대기 화면 3장(거부 버튼 추가)과 로봇 클로즈업 6장(이 작업 전부터 있던 `ship-block.json` 카메라 위치 변경). 기준 이미지는 사람이 확인한 뒤 갱신한다.

## 7. 오늘 틀렸던 진단(되풀이하지 않기)

- "서보 전원·케이블 문제" → 아니었다. 보드가 리셋 직후 첫 연결만 되는 것이었다.
- "Claude 내장 브라우저라서 연결이 안 된다" → 아니었다. 사용자의 크롬이었고 macOS 로컬 네트워크 권한이었다.
- "검은 화면은 팔 자세 탓" → 재 보기 전에 한 말이었다. 실제로는 센서에 빛이 안 들어왔다.
- "HUPCL을 끄면 서보 보드가 안 깨진다" → 틀렸다.
- 공통 교훈: 장비 탓으로 돌리기 전에 로그와 측정으로 확인한다. 브리지가 follow5 출력을 남기지 않아 한 번 헛돌았다(지금은 남긴다).

## 8. 바뀐 것(미커밋, 파일 56개)

- 계약: `contracts/schemas/arm-*.schema.json`, `cmd-reject`, `task-proposal.live_overlay`, `topics.json`(`arm_topics`)
- 서버: `adapters/arm_mqtt.py`(새로), `task/machine.py`(reject, live_overlay), `task/service.py`, `bus/`, `app/`, `camera/mjpeg.py`. `adapters/robot_real.py`는 지웠다
- MIC 쪽: `tools/arm-bridge/`(새로)
- 화면: `panel/controls.ts`·`Panel.tsx`(거부), `CameraView.tsx`, `bus/mqtt-bus.ts`, `vite.config.ts`(`/mqtt` 프록시)
- 실행: `init.sh`(edge 모드), `infra/edge.sh`(새로)
- 검사: `tests/server/test_arm_mqtt.py`(서버 55개 통과), `tools/mock/machine.mjs`(reject)
- 문서: ADR 0008~0011, `docs/usage.md` 4-1절·9절, `tools/arm-bridge/README.md`
