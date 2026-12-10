# 젯슨 팔 브리지

팀원 팔 코드(`~/aiot/laser_tracker/follow5.py`)를 관제 서버와 MQTT로 잇는다(ADR 0011). **팔 제어는 젯슨이 하고, 관제 서버는 경로 승인·진행 확인·완료 확인만** 한다. 팀원 코드는 고치지 않는다.

## 실행: MIC(젯슨)의 상주 서비스

**팔은 MIC가 돌린다.** 맥(관제 화면)은 승인·거부·정지 신호만 MQTT로 보내고, MIC에 상주하는 이 브리지가 그 신호를 받아 MIC에서 `follow5.py`를 실행한다. 맥이 ssh로 팔 프로그램을 띄우지 않는다(`./init.sh edge`는 브로커·서버·웹만 띄운다). 맥의 창을 꺼도 브리지는 계속 돈다.

MIC에서 한 번(코드는 맥의 `./init.sh edge`가 `~/welding-hitl`로 보낸다):

```bash
bash ~/welding-hitl/tools/arm-bridge/install-service.sh
```

- 사용자 서비스 `weld-arm-bridge`로 등록하고 시작한다(sudo 불필요). 인자를 주면 브리지에 그대로 간다: `--camera-only`(영상만), `--follow5-args "--arc weak"` 등. 지우기: `--remove`.
- 상태 `systemctl --user status weld-arm-bridge`, 다시 시작 `systemctl --user restart weld-arm-bridge`, 로그 `tail -f ~/welding-hitl/data/robot/arm-bridge.log`.
- 맥에서 `./init.sh edge`를 다시 돌리면 새 코드를 보낸 뒤 이 서비스를 다시 시작한다(팔이 실행 중이면 그대로 둔다).
- 로그인해 있는 동안 돈다. 부팅 때부터 돌리려면 `sudo loginctl enable-linger $USER`.
- 손으로 잠깐 돌릴 때: `cd ~/welding-hitl && python3 -u tools/arm-bridge/arm_bridge.py --camera-only`.

| 옵션 | 기본 | 뜻 |
| --- | --- | --- |
| `--camera-only` | 꺼짐 | **영상만**. 서보 포트를 열지 않고 경로 제안·follow5 실행도 하지 않는다. 팔은 젯슨에서 평소처럼 제어한다 |
| `--broker`, `--port` | `localhost`, `1883` | 브로커(젯슨 mosquitto) |
| `--site`, `--cell` | `ship-block`, `spider-1` | 관제 화면의 어느 로봇인지 |
| `--code` | `~/aiot/laser_tracker` | 팀원 코드 |
| `--watch` | `/tmp/arm_snap.jpg` | 다른 프로그램이 카메라를 쓰는 동안 이 JPEG가 새로 쓰이면 그것을 보낸다 |
| `--observe` | 꺼짐 | 대기 때 이 브리지가 팔을 관측 자세로 올린다(한 번만 시도) |
| `--follow5-args` | 없음 | 예: `"--arc weak"` |
| `--line-only` | 꺼짐 | 시작점·끝점이 안 보여도 선만으로 제안한다(기본은 파란 시작점과 빨간 끝점이 둘 다 보여야 제안: 책상의 전선도 선으로 잡히기 때문) |
| `--video FILE` `--fake-follow5` | | 팔·카메라 없이 시험(녹화 영상, 가짜 follow5. 녹화 영상에는 점이 안 보이니 `--line-only`와 함께) |

필요한 것: 시스템 `python3`에 opencv·numpy(팀원 코드가 쓰는 것), `paho-mqtt`(젯슨에는 1.4가 있다).

## 카메라와 서보 포트를 나눠 쓰는 규칙

- **카메라는 한 번에 한 프로그램만 찍을 수 있다.** 브리지는 팀원 코드(`~/aiot/laser_tracker`, `~/so101_arm`에서 도는 파이썬)가 시작되면 0.2초 안에 카메라를 내주고, 끝나면 1.5초 뒤 다시 잡는다. 팔 제어가 늘 먼저다.
  - 내준 동안 관제 화면에는 마지막 화면이 어둡게 나온다. 그 프로그램이 화면을 파일로 쓰면 그것을 보낸다: `python3 follow5.py --snap /tmp/arm_snap.jpg`, `LINE_LIVE_SNAP=/tmp/arm_snap.jpg HEADLESS=1 python3 line_live.py`.
- **카메라 영상이 멈추면 브리지가 알아챈다**(2026-12-09). 팀원 `vision.Camera.read()`는 읽기 스레드가 멈춰도(기록에 `VIDEOIO(V4L2:/dev/video0): select() timeout`) **마지막 영상을 그대로 돌려준다.** 그대로 믿으면 멈춘 영상이 새 영상인 척 나간다: 둘러보기 7번은 팔은 59자세를 돌았는데 59시점이 모두 같은 한 장이었고, 레이저 근접 감시도 멈춘 영상으로 했다.
  - 브리지는 **번호(seq)가 오른 영상만** 받는다(`open_camera`). 2초 안에 새 영상이 없으면 영상 없음으로 친다.
  - 둘러보기는 새 영상이 없으면 **팔을 움직이지 않는다**: 시작 자세에서 못 찍으면 바로 그만두고, 도는 중에 멈추면 그 자리에서 그만두고 되짚어 돌아온다(`카메라 영상이 멈췄다`).
  - 잘 오던 영상이 6초(`CAMERA_STALL_S`) 넘게 안 오면 브리지가 **스스로 끝낸다**(종료 코드 3). 서비스(`Restart=on-failure`)가 3초 뒤 다시 띄우며 카메라를 새로 연다. 처음부터 안 오는 카메라에서는 되풀이하지 않고 상태 메시지만 낸다(`카메라 영상이 N초째 멈췄다(USB·전원을 본다)`).
  - 손으로 고치려면: `systemctl --user restart weld-arm-bridge`.
- **서보 보드(CH343)는 USB를 다시 잡은 직후의 첫 연결만 확실히 된다.** 한 번 쓰고 나면 다음 연결부터 `servos … did not respond`가 이어진다(다시 꽂거나 USB 리셋할 때까지). 관제와 무관한 이 보드·드라이버(cdc_acm)의 문제다: 2026-11-30 커널 로그에 팀원이 15:05~15:38 사이 열 번 넘게 다시 꽂은 기록이 있고, 성공한 실행은 다시 꽂은 직후의 것들이다.
  - 그래서 브리지는 **팔을 쓰기 직전에 소프트웨어로 USB를 리셋한다**(`USBDEVFS_RESET`, 팀원 `usbreset.py`와 같다. 로그 `서보 보드 리셋(/dev/ttyACM…)`).
  - 리셋에는 권한이 필요하다. 젯슨에서 **한 번**(팀원이 아두이노에 넣어 둔 것과 같은 규칙):
    ```bash
    echo 'SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{idVendor}=="1a86", ATTR{idProduct}=="55d3", MODE="0664", GROUP="dialout"' | sudo tee -a /etc/udev/rules.d/99-ch343.rules && sudo udevadm control --reload && sudo udevadm trigger
    ```
  - 권한이 없으면 브리지는 리셋을 건너뛰고 까닭을 로그와 `ROBOT_FAULT` 알람에 적는다. 그때는 실행마다 서보 보드 USB를 손으로 다시 꽂아야 한다.
  - 닫을 때 DTR을 떨어뜨리지 않는 설정(HUPCL 끄기)은 해 봤지만 소용없었다(끈 상태에서도 두 번째 연결이 실패했다).
  - 브리지는 그 밖에는 서보 포트를 열지 않는다(응답이 없다고 주기적으로 다시 열지 않는다).
  - 보드를 잡는 드라이버에 따라 이름이 다르다. `cdc_acm`이면 `/dev/ttyACM*`(`/dev/serial/by-id` 링크 있음), 제조사 드라이버 `usb_ch343`이면 `/dev/ttyCH343USB*`(링크 없음, 2026-12-08 MIC 재부팅 뒤). 브리지는 USB 번호(1a86:55d3)로 찾는다(`sts.find_port`).
- **승인 뒤 `follow5.py` 출력은 `data/robot/follow5-*.log`에 남는다**(`--log-dir`). 실패하면 여기서 까닭을 본다.
- **기다리는 경로가 3초 넘게 화면에서 사라지면 브리지가 거둔다**(팔·종이가 움직였다). 서버도 4초 뒤 그 제안을 닫고, 새 경로가 오면 다시 제안한다.

## 승인 연동 모드가 하는 일

```
searching  카메라로 선을 찾는다 → arm/frame(인식을 그린 영상, 초당 5장)
waiting    시작점·끝점이 보이는 같은 선이 1초 이어지면 경로를 고정하고 arm/plan(2초마다 같은 plan_id). 팔은 움직이지 않는다
   ├ arm/decision approve=false → 10초 쉬고 다시 searching
   └ arm/decision approve=true  → 카메라를 놓고 follow5.py --snap 실행 → running
running    follow5 출력 → arm/status(step: observe·calibrating·travel·arrived, 관절 so101_1~5)
           --snap 영상 → arm/frame(0.5초마다)
           arm/stop → follow5에 SIGTERM(그 자리에 멈춘 뒤 쉬는 자세) → stopped(경로는 그대로, 다시 승인 가능)
done / failed → searching
```

- 카메라는 이름(Arducam)으로 찾는다(`follow5_launch.py`가 `config.CAMERA_INDEX`를 맞춘다). 다시 꽂아 `/dev/video1`이 돼도 된다.

## 작업 전 둘러보기(ADR 0019)

`searching`·`waiting`에서 `arm/scan`을 받으면 둘러본다. 팀원 코드는 쓰지 않는다. 우리 서보 드라이버(`sts.py`)로 팔을 직접 움직인다.

```
scanning   레이저 끄기 → 서보 보드 리셋 → 연결(한 번 열어 끝까지) → 토크 켜기(목표 = 지금 자리)
           시작 자세 1장 → 둘러보기 자세 → 가까운 고리 19장(손목 92°, 밑동 −90°~+90°를 10°마다)
           → 가운데 고리 19장(손목 76°) → 먼 고리 19장(손목 60°) → 같은 길로 시작 자세 → 1장(모두 59장, ADR 0020)
           시점마다 arm/view(원본 JPEG, 관절 각·눈금, 레이저 점·레이저 상태). arm/frame에는 'SCAN 고리 n/59'를 적은 영상
           끝나면(멈춰도) 레이저 켜기. preset: around(59장, 기본)·sparse(예전 19장)·quick(3장)
           preset chase(ADR 0024): around 뒤에 높은 줄 10장을 더 찍는다(어깨 −50°·팔꿈치 −15°·손목 92° → 카메라가 책상 위 296mm,
           27° 내려다봄. 밑동 +90° → −90°를 20°마다. 모두 69장). 화면의 '뒤 위에서' 시점에 가장 가까운 실제 사진이다
           outer_pan_deg [작은 각, 큰 각]: 먼 고리와 높은 줄은 밑동이 이 범위 안인 곳만 돈다(가까운·가운데 고리는 그대로).
           한쪽에 의자 같은 것이 가까이 있으면 먼 고리에서 레이저 근접 감시가 둘러보기를 멈춘다. 그쪽을 빼는 값이다
→ searching(토크는 켠 채 시작 자세)
```

- 관절 각은 `joint_calib.json`(2026-12-03 ㄱ자로 맞춘 0점·방향)으로 바꾼 시뮬 모델 각도다. `deg = (눈금 − 0점) × 360/4096`.
- 10°씩 나눠 움직이고 사이마다 본다. 서보 부하가 60%를 넘거나, 레이저 점이 영상 가운데서 290px 넘게 벗어나면(약 48mm 안에 무언가) 멈춘다. `arm/stop`도 같다. 멈추면 지나온 길을 되짚어 시작 자세로 돌아가고 까닭을 `arm/status` message에 적는다.
- 레이저 스위치(`laser.py`, `--laser auto|mega[:포트]|none|fake`): 팀원 펌웨어가 올라간 Mega에 `L 0`·`L 1`을 보낸다. Mega가 답하지 않으면 스위치가 없는 것으로 보고 상태를 `always_on`으로 낸다(2026-12-08 실물: 레이저가 상시 전원에 물려 있다). 상태는 `arm/status`·`arm/view`의 `laser`에 싣는다.
- `--camera-only`면 거절한다. `--video`·`--fake-follow5`면 서보 대신 가짜 버스(`arm_scan.FakeBus`)로 돈다.
- 실물에서 처음 돌릴 때는 사람이 팔 옆에 있는다.

## 직접 붙일 때(follow5.py에 MQTT를 넣는 등)

이 브리지를 쓰지 않아도 된다. 아래만 지키면 서버는 차이를 모른다. 형식은 `contracts/schemas/arm-*.schema.json`, 예시는 `contracts/examples/valid/arm-*.json`.

| 토픽(`innoworks/{site}/{cell}/…`) | 방향 | 꼭 지킬 것 |
| --- | --- | --- |
| `arm/plan` | 팔→서버 | 결정 전까지 **같은 plan_id**로 2초마다. 경로는 원본 프레임 픽셀, 시작 → 끝. `model_version`(선택)에 경로를 낸 모델 버전을 적으면 서버가 작업 기록에 남긴다(브리지는 `--model-version`, 기본 `rule-line-1`) |
| `arm/frame` | 팔→서버 | JPEG 바이트. 5초 넘게 없으면 화면에 경고 |
| `arm/status` | 팔→서버 | 0.5초마다. 승인받으면 8초 안에 `running` + 받은 `task_id`. 끝나면 `done`·`failed`(message에 까닭) |
| `arm/decision` | 서버→팔 | `approve`가 true면 받은 `path_px`로 용접(사람이 고쳤을 수 있다), false면 움직이지 않는다 |
| `arm/stop` | 서버→팔 | 바로 멈추고 `stopped` |
| `arm/result` | 서버→팔 | 사람의 확인(`ok`·`fail`). 기록용. `fail`이어도 다시 하지 않는다(관리자가 현장에서 확인한다, ADR 0013) |

## 파일

- `arm_bridge.py` 브리지(MQTT, 대기·실행 상태)
- `arm_preview.py` 선 인식(팀원 line_detect·marks·laser_spot)과 그리기, 관측·쉬는 자세 이동. 혼자 돌리면 미리보기만(`--out DIR`에 JPEG)
- `follow5_launch.py` 카메라 번호를 맞춰 `follow5.py`를 그대로 실행
- `sts.py` 우리 서보 드라이버(Feetech STS3215 프로토콜, pyserial만)
- `arm_scan.py` 둘러보기 계획·실행·감시(Python 3.8, numpy만. JPEG은 cv2, 없으면 PIL)
- `joint_calib.json` 서보 눈금 ↔ 시뮬 모델 관절 각(0점·방향·범위)
