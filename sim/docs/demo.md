# 가상 팔 시연 (1단계)

가상 팔이 실물 팔과 같은 `arm/*` 토픽으로 관제에 붙어, 훑기 → 실시간 3D 지도 → 이음선 인식 → 사람 승인 → 레이저 추종 → 판정을 되풀이한다(ADR 0015). 실물이 준비되지 않았거나 시연 당일 흔들릴 때도 같은 화면을 보여 준다. 발표용 대본은 [`docs/demo.md`](../../docs/demo.md).

## 띄우기 (맥, 저장소 루트)

```
./init.sh sim                                   # 준비 점검 + 브로커·관제 서버·가상 팔·연구실 서버·프론트
npm run demo                                    # 같은 것(준비 점검 없이)
SIM_ARGS="--scene pin" npm run demo             # 핀만. pipe·pin·alternate(기본)
SIM_ARGS="--smoke 0.4 --glare 0.6" npm run demo # 연기·아크 빛 외란을 입힌다
SIM_ARGS="--change-after-scan 25" npm run demo # 둘러보기 25초 뒤 원기둥을 옮겨 현장 바뀜을 만든다(화각 칸 다시 보기, ADR 0028). arm/depth는 기본으로 낸다(--no-arm-depth로 끔)
SIM_ARGS="--look-hold-s 120" npm run demo      # 둘러보기 뒤 대상 바라보기 자세(arm/look, ADR 0029)에 120초 서 있는다(기본 60초, 기다리기 --look-wait-s 30)
SIM_ARGS="--scene pin --look-hold-s 300" npm run demo   # 연결핀 장면: 둘러보기 → 바라보기 → world/weld → 제안 → 승인 → 레이저 따라가기(ADR 0030). world.py --depth recon-sim을 함께 띄운다. 끝나면 로그에 레이저 점 ↔ 이음선 정답 거리
SIM_ARGS="--scene pin --look-hold-s 300 --move-target-after-look 60" npm run demo   # 바라본 지 60초 뒤 작업물을 옮긴다(--move-target-mm -55,-70, --move-target-times 1): 대상 사라짐 → 스스로 다시 둘러보기 → 다시 제안(ADR 0031). world.py --depth recon-sim, live.py --depth sim을 함께 띄운다
SIM_ARGS="--scene pin --look-hold-s 300 --move-target-after-look 40 --move-target-mm=-40,-70 --real-pace" WELD_RESCAN_MOTION=sweep npm run demo   # 스스로 다시 둘러볼 때 줄을 서지 않고 지나며 찍는다(ADR 0032). --real-pace = 실물에서 잰 빠르기 흉내(서는 곳 1.55초), --scan-lag-ms 60 = 관절 각을 영상보다 늦게 읽는다(지도가 푼다)
SIM_ARGS="--oracle" npm run demo                # 학습 모델 대신 정답 마스크(인식이 흔들릴 때의 대비)
```

화면: 관제 `http://localhost:5173/?site=weld-lab`, 트윈 랩 `http://localhost:5173/lab?site=weld-lab&source=mqtt`, 작업 기록 `http://localhost:5173/admin`.

처음 한 번: `uv sync --project sim`, `uv run --project sim python sim/fetch_so101.py`(공식 팔 모델 18MB), `uv run --project sim python sim/make_model.py`. 학습 모델(`sim/model/seam_unet.onnx`)이 없으면 정답 마스크로 돈다. 인식은 onnxruntime이 있으면 ONNX로, 없으면 같은 이름의 `.npz` 가중치를 numpy로 돌린다(새 의존성 없음).

## 한 작업의 흐름 (`sim/bridge.py`)

| 단계 | 팔 `arm/status` | 화면 |
| --- | --- | --- |
| 작업물 놓기 | `searching` | 작업물이 ±15mm·±8° 안에서 다른 자리에 놓인다 |
| 훑기 | `searching`, step `scan k/n` | 손목 영상에 이음선 확률(초록)이 겹치고, 트윈 셀 위에 점 지도가 쌓인다 |
| 지도 이음선 | `searching` | 지도 위에 빨간 3D 선. `map.phase = ready` |
| 가까이 보기 | step `observe` | 지도 이음선 위 140mm에서 내려다본다 |
| 제안 | `waiting` | 관제에 AI 경로와 신뢰도. 사람이 승인·수정·거부 |
| 추종 | `running`, progress | 레이저 빛과 빛나는 비드가 이음선을 따라간다. 트윈 팔이 같이 움직인다 |
| 끝 | `done`, message에 추종 오차 | 관제에서 판정(ok·fail). 판정하면 다음 작업물 |

## 인식 모델 만들기 (Spark)

```
~/env_isaaclab/bin/python sim/make_seam_data.py --out data/seam --count 8000          # 가상 영상 + 정답 마스크
~/env_isaaclab/bin/python sim/train_seam.py --data data/seam --out sim/model/seam_unet --epochs 30
~/env_isaaclab/bin/python sim/edge/export_val.py --data data/seam --out data/seam_bench.npz
```

`MUJOCO_GL=egl`이 필요하다. 결과 `sim/model/seam_unet.{onnx,json,npz}`를 맥의 `sim/model/`로 가져온다(git에 넣지 않는다). `.json`에 검증 값과 학습 곡선이 있다.

## MIC 측정 (TensorRT)

```
python3 edge/bench_trt.py --onnx seam_unet.onnx --data seam_bench.npz --out bench.json
```

MIC에서 `sim/perception.py`, `sim/edge/bench_trt.py`, ONNX, 측정 자료만 따로 폴더에 두고 돌린다. 팔 서비스는 건드리지 않는다. FP32·FP16·INT8 엔진을 만들고, 학습에 쓰지 않은 영상으로 IoU·경로 오차와 `trtexec` GPU 시간을 잰다.

## 결과 (2026-12-07)

원본: `docs/poster/data/seam-unet-train.json`(학습), `docs/poster/data/bench-mic.json`(MIC).

### 인식 모델 (Spark GB10, 30에포크 21분)

| 항목 | 값 |
| --- | --- |
| 자료 | 가상 영상 8,000장(학습 7,200, 검증 800). 외란(연기·빛 번짐·흐림·잡음) 45%, 이음선 없는 영상 15% |
| 모델 | U-Net 16-32-64-128, 매개변수 1,286,705, 입력 320×240, 출력 이음선 logit |
| 검증 IoU | 0.754 (외란 없음 0.756, 외란 0.752) |
| 경로 오차 | 평균 3.9px, 90% 8.5px (320×240 기준) |
| 놓침 / 헛짚음 | 2.6% / 0% (이음선 없는 영상 40장) |

### MIC-711D (Jetson Orin Nano, 10W, TensorRT 8.5): 학습에 쓰지 않은 380장

| 정밀도 | IoU | 경로 오차(px) | 놓침 | GPU 시간 평균(ms) | p99(ms) | 초당 | 엔진 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| FP32 | 0.756 | 4.21 | 2.9% | 11.8 | 11.9 | 84 | 5.4MB |
| FP16 | 0.756 | 4.25 | 2.9% | 5.8 | 7.3 | 173 | 2.9MB |
| INT8(엔트로피 보정 200장) | 0.750 | 3.84 | 3.2% | 5.2 | 5.3 | 192 | 1.7MB |

FP16은 FP32와 정확도가 같고 두 배 빠르다. INT8은 IoU가 0.006 내려가고 조금 더 빠르다. 손목 카메라 30fps(33ms)보다 어느 정밀도든 빠르다. GPU 계산 시간만이고 영상 복사·전처리는 들어 있지 않다. 맥(M1 Max, numpy)은 약 300ms다.

### 시연 한 작업 (맥, 학습 모델, 작업물 ±15mm·±8° 무작위)

| 작업물 | 추종 오차 평균 / 최대 (mm) |
| --- | --- |
| 파이프 | 0.53 / 2.13, 0.12 / 0.53, 0.21 / 0.55 |
| 핀 | 0.12 / 0.21, 0.18 / 0.38, 0.09 / 0.17 |

6번 모두 사람 승인 한 번으로 끝까지 갔다. 정답 마스크(oracle)로는 파이프 0.17 / 1.29, 핀 0.10 / 0.18이다. 지도에서 찾은 이음선은 정답에서 중앙값 0.2~1.2mm(무작위 배치 8번).

처음에는 학습 모델로 파이프 오차가 평균 7.4 / 최대 35mm였다. 모델이 파이프 틈이 옆면으로 내려가는 부분도 이음선으로 찾고(학습 정답에 그렇게 그렸다, 겉보기가 같다), 경로가 그 옆면을 따라 내려갔다. 용접할 구간을 "면이 위를 보는(63° 안) 가장 긴 연속 구간"으로 고르고, 지도 사전 경로 폭을 좁혀(핀 밴드 양쪽 이음이 화면에서 60px 떨어져 있다) 위 값이 됐다.
