# 가상 학습 환경 (sim)

용접선을 인지하고 따라가는 모델을 가상에서 먼저 만들고 실물로 확인하기 위한 구획이다(ADR 0012). 관제(웹·서버)와는 따로 돈다. 0단계: **우리 팔을 가상에 올리고, 두 과제의 이음선을 어디까지 겨눌 수 있는지 재는 것**까지 됐다.

1단계(2026-12-07, 시연): 가상 팔을 관제에 실물과 같은 MQTT `arm/*`로 붙여 훑기 → 실시간 3D 지도 → 이음선 인식 → 승인 → 레이저 추종을 되풀이한다(ADR 0015). 띄우기·학습·MIC 측정·결과는 [demo.md](demo.md).

2단계(2026-12-07, 카메라 하나로 지도): 카메라 하나로 지도 위 이음선을 판단선 안에 찾을 수 있는지 재고(실제 깊이 모델은 Spark에서, 결론은 깊이 없이 여러 시점 투표), 팔 자세 오차가 얼마나 버티는지 가상으로 재고, 작업 중에도 지도를 갱신해 화면에서 손목 카메라 뒤를 따라가며 본다(ADR 0017). 위에서 아래로 읽는 실험 기록은 [map-experiments.md](map-experiments.md).

**2026-12-12 바뀐 실물(ADR 0034)**: 레이저를 떼고 막대(104mm, 끝에 빨간 표시)를 달았고 카메라를 옮겼다. 과제는 연결핀 대신 알루미늄 프레임 연결부다.
실측·가상 결과는 [rod-frame.md](rod-frame.md). `weld_arm.xml`은 이제 막대 끝단이고, 아래 '우리 팔'·'과제'·'닿는 범위'의 레이저·연결핀 이야기는 옛 끝단(`weld_arm_laser.xml`, `arm/tool.laser.json`) 기준이다.

## 우리 팔

- 몸체는 공식 SO-101과 같다. 출력한 부품 9개 중 8개가 공식 부품과 크기가 같다(파일 크기·삼각형 수 대조). 그래서 관절 축·한계·무게는 공식 MuJoCo 모델(mujoco_menagerie `robotstudio_so101`, Apache-2.0)을 그대로 쓴다.
- 그리퍼 대신 직접 만든 끝단이 달린다(`arm/tool_head.stl`, 출력판 파일에서 떼어 낸 것). 서보는 5개, 관절도 5개다.
- 레이저는 손목 회전축과 평행하고 25.0mm 옆에 있다. 그래서 손목 회전은 레이저 방향을 못 바꾸고 옆으로 옮기기만 한다. 레이저 방향을 정하는 축은 4개다.
- 카메라는 레이저 기둥 왼쪽 옆면에 본드로 붙였다. 레이저와 같은 높이, 같은 쪽을 본다(사용자 확인, 2026-12-02). 왼쪽은 앞에서 팔을 볼 때 기준으로 풀었다. 평소 손목 회전 각(`work_roll_deg`)은 0°이고, 이때 아래를 겨누면 레이저 기둥이 손목 회전축보다 바깥쪽에 온다.
- **카메라의 숫자는 어림값이다**(`arm/tool.json`, `assumed: true`: 레이저에서 옆으로 28mm, 화각 60°, 640×480). 실물에서 카메라·레이저 위치와 화각을 잰 뒤 바꾼다.
- 밴드처럼 턱이 있는 이음은 카메라가 턱 반대편에 있으면 레이저 점이 턱에 가린다. 밴드 오른쪽 이음(카메라가 있는 쪽)은 평소 손목 각으로 보인다. 왼쪽 이음은 손목을 거의 끝(+150~160°)까지 돌려야 보이므로, 실물에서는 핀을 돌려 놓는 편이 낫다. 자세 풀이(`best_aim`)는 점이 보이는 쪽을 고른다.
- 작업물 치수(연결핀 관 42.7·밴드 48.6·밴드 폭 20, 사각 파이프 50mm)도 실측 전 가정값이다(`make_model.py`의 `scene_pin`, `scene_pipe`).

## 과제

| 장면 | 이음선 | 놓는 방법 |
| --- | --- | --- |
| `scene_pin` | 연결핀 밴드 양쪽의 원(`collar_left`, `collar_right`) | 팔 앞에 가로로 눕힌다. 이음 원이 팔이 움직이는 평면 안에 들어온다 |
| `scene_pipe` | 사각 파이프 맞대기 윗면 직선(`butt_top`) | 파이프 두 개를 가로로 맞댄다 |

이음선 정답은 `model/scene_*.seam.json`에 점과 바깥쪽 법선(m, 세계 좌표)으로 나온다. `model/weld_arm.frames.json`은 관절 0에서 끝단·레이저·카메라의 자세로, 다른 도구로 옮긴 모델(USD)과 대조하는 기준이다. 원의 각도는 위쪽이 0°, 팔 쪽이 음수다.

## 명령 (저장소 루트에서)

```
uv sync --project sim                                               # 한 번
uv run --project sim python sim/fetch_so101.py                      # 공식 모델 받기(18MB, 커밋 고정·해시 대조, git 제외)
uv run --project sim python sim/make_model.py                       # 모델·장면 생성 → sim/model/
uv run --project sim python sim/render.py scene_pin collar_left --at -45   # 그림 3장 → sim/out/
uv run --project sim python sim/reach.py                            # 닿는 범위 표
uv run --project sim --with pytest pytest sim -q                    # 검사
```

`sim/model/`은 생성물이다. 손으로 고치지 않고 `make_model.py`나 `arm/tool.json`을 고친 뒤 다시 만든다.

### 가상 코너 팔 (ADR 0053)

프레임 구역 A·B·C 시연에서 실물 팔(MIC 브리지)과 Spark(지도 · 코너 찾기) 자리를 대신한다. MuJoCo를 쓰지 않는다: 가르친 관절 각으로 움직이고, 영상 · 지도는 실물 기록(`sim/corner_assets/`)을 재생한다.

```
./x demo                                                            # 브로커 + 관제 서버(구역 순찰) + 가상 코너 팔 + 연구실 서버 + 프론트
sim/.venv/bin/python -u sim/corner_arm.py --help                    # 빠르기(--speed · --scan-speed · --weld-slow), 미리 만든 지도 없이(--no-premap)
sim/.venv/bin/python sim/make_corner_assets.py                      # 실물 기록 묶음 다시 만들기(원본 data/ · frontend/public/demo/가 있는 컴퓨터에서만)
node tools/mock/check_corner_demo.mjs [--shots <폴더>]              # ./x demo 위에서 브라우저로 끝까지 돌려 보기
```

## 닿는 범위 (2026-12-02, 레이저 끝과 표면 거리 60mm, 관절은 한계 3° 안쪽까지)

연결핀을 가로로 눕혔을 때, 입사각 30° 이내로 겨누면서 손목 카메라가 레이저 점을 보는 호.

| 팔에서 거리 | 밴드 오른쪽 이음(평소 손목 각) | 밴드 왼쪽 이음(손목 +150~160°) |
| --- | --- | --- |
| 160mm | -24° ~ +18° (42°) | -42° ~ +30° (72°) |
| 200mm | -54° ~ +24° (78°) | -42° ~ +24° (66°) |
| 240mm | -66° ~ +24° (90°) | -78° ~ +24° (102°) |
| 280mm | -78° ~ +24° (102°) | -90° ~ +18° (108°) |
| 320mm | -66° ~ +18° (84°) | -108° ~ +12° (120°) |

사각 파이프 윗면 직선(50mm)은 200~320mm 거리에서 전부 닿고 카메라가 점을 본다(입사각 평균 3~10°). 160mm에서는 11점 중 8점.

- 원 한 바퀴는 한 번에 못 돈다. 핀을 돌려 놓고 4번쯤에 나눠야 한다. 240~280mm에 놓는 것이 가장 고르다.
- 팔 반대쪽(+)은 위에서 20~30°까지만 간다. 손목 굽힘 한계(95°) 때문에 레이저가 팔 쪽을 향해 되돌아볼 수 없다.
- 이 표는 충돌을 거친 상자로만 본 값이고, 실제 팔의 서보 처짐·유격은 들어 있지 않다. 카메라 숫자가 어림값이라 "점을 본다"도 실물 보정 뒤 다시 재야 한다.

## 파일

```
sim/
├─ fetch_so101.py    공식 모델 받기
├─ make_model.py     팔(공식 − 그리퍼 + 끝단)과 장면·이음선 정답 생성
├─ weldsim.py        장면 읽기, 레이저가 닿는 점, 자세 풀기
├─ render.py         전경·옆모습·손목 카메라 그림, 자세(*-pose.json)
├─ reach.py          닿는 범위 측정
├─ test_model.py     검사(팔 모델)
├─ demo_scene.py     시연 장면: 작업물 배치·무작위화, 손목 카메라 투영·깊이, 정답 마스크, 외란
├─ live_map.py       실시간 3D 지도(복셀, 화면용)와 지도 위 이음선(깊이 없이 투표, SeamVote)
├─ perception.py     이음선 인식(ONNX·numpy·정답 마스크)과 경로 뽑기
├─ bridge.py         가상 팔 ↔ 관제(MQTT arm/*, map)
├─ export_urdf.py    가상 팔 → 트윈 URDF(digital-twin/assets/robot/so101-weld)
├─ make_seam_data.py 학습 자료(Spark)
├─ train_seam.py     인식 모델 학습(Spark)
├─ test_demo.py      검사(시연: 기하·경로·지도·map 계약, 작업 중 지도)
├─ exp_pose_noise.py 실험 1: 팔 자세 오차 → 지도·추종(ADR 0017)
├─ scan.py           둘러보기 기록 weld-scan/1(영상·자세·레이저 점, 가상은 깊이 정답)
├─ eval_map.py       기록으로 지도 다시 쌓기·이음선 오차, 깊이 흉내, 레이저 배율·작업판 밀림, 깊이 없이 투표
├─ exp_map_depth.py  실험 2: 깊이 출처 → 지도 이음선
├─ depth_models.py   실험 3: 공개 깊이 모델(DA3, MapAnything)로 기록의 깊이 만들기(Spark)
├─ exp_depth_models.py 실험 3 평가(MuJoCo 없이, Spark)
├─ spark/            depth.sh(Spark: 설치·기록·모델·평가), pull-results.sh(맥: 결과 JSON만 가져오기)
├─ real_calib.py     실물 보정 계산(핸드-아이, 레이저 광선, 되돌아오기), test_real_calib.py
├─ plot_results.py   실험 그림 → docs/img/(시스템 파이썬 matplotlib)
├─ results/          실험 결과 JSON
├─ edge/             MIC에서: bench_trt.py(TensorRT 측정), export_val.py(측정 자료 떼기, Spark)
├─ isaac/            Spark(Isaac Lab 가상환경)에서 도는 것: add_camera.py(변환한 USD에 카메라 달기, MuJoCo와 자세 대조),
│                    wrist_shot.py(겨눈 자세로 놓고 손목 카메라 영상 한 장), newton_hold.py(Newton에서 팔 세우기),
│                    weld_tasks/(Isaac Lab 과제), train.py(학습·재생), check_task.py, camera_check.py, record_policy.py(영상)
├─ arm/              tool_head.stl(끝단), tool.json(카메라 가정값)
├─ model/            생성물
├─ vendor/           공식 모델(git 제외)
└─ out/              그림(git 제외)
```

## 다음

1. 실물 보정: 카메라 위치·화각, 레이저 축, 작업물 치수를 재서 가정값을 바꾼다.
2. Spark의 Isaac Sim으로 옮긴다. 팔 변환, 카메라 달기·자세 대조, 손목 카메라 영상 한 장까지 됐다. 진행 상태와 명령은 [spark.md](spark.md).
3. Isaac Lab 과제: 사각 파이프 선생 학습까지 됐다(평균 3.6mm, 더 줄여야 한다). 연결핀, 무작위 영상은 아직. [spark.md](spark.md)
4. 선생(이음선 위치를 아는 정책) → 학생(손목 카메라만) 학습, MIC용으로 줄이기.

둘러보며 맵을 만들고 근접 작업 때 그 맵을 길잡이·기억으로 쓰는 인지: 계획은 [scan-map.md](scan-map.md), 가상 실험과 결과(팔 자세 오차, 실제 깊이 모델, 깊이 없이 여러 시점 투표, 작업 중 지도)는 [map-experiments.md](map-experiments.md)(ADR 0017). 실물 팔 보정이 남았다.
