# DGX Spark에 Isaac Sim·Isaac Lab 올리기

가상 학습의 1단계(영상 생성·학습)를 Spark에서 하기 위한 문서다. **우리 Spark에는 이미 설치돼 있다**(아래 표). 소스에서 빌드하는 공식 절차는 다시 깔아야 할 때를 위해 뒤에 남겨 둔다.

- 출처(2026-12-02 확인): [Spark 안내](https://build.nvidia.com/spark/isaac/instructions)(마지막 갱신 2026-10-14), [문제 해결](https://build.nvidia.com/spark/isaac/troubleshooting), [Isaac Lab 설치 문서](https://isaac-sim.github.io/IsaacLab/main/source/setup/installation/index.html)

## 우리 Spark의 상태 (2026-12-02, 사용자가 돌린 명령의 출력)

| 항목 | 값 | 판단 |
| --- | --- | --- |
| 설치 방식 | 파이썬 가상환경 `~/env_isaaclab`(Python 3.12.3)에 Isaac Sim을 패키지로, Isaac Lab은 `~/IsaacLab`을 편집 가능 설치 | 공식 방법 중 하나. 소스 빌드 불필요 |
| Isaac Sim | `isaacsim` 6.2.0.0 | 공식 안내의 판과 같다 |
| Isaac Lab | `~/IsaacLab`, 가지 `release/3.0.0`, 커밋 `39394453c` | 공식 안내가 고정한 커밋(`4b081ff`)과 같은 가지의 다른 커밋. 예제가 돌면 그대로 쓴다 |
| 물리·학습 | `newton` 1.6.1, `mujoco` 3.12.0, `mujoco-warp` 3.12.0, `mujoco-usd-converter` 0.6.1, `torch` 2.11.0+cu130 | CUDA 13 맞음 |
| 드라이버 | 580.178.04, CUDA 13.0 | Isaac Lab 문서 기준(aarch64 580.159) 이상 |
| 디스크·메모리 | 1.7TB 여유, 메모리 121GB | 충분 |
| 화면 | 원격 데스크톱(RustDesk)이 돌고 있다 | Isaac Sim 창은 이것으로 본다(Isaac Sim 자체의 화면 전송은 Spark에서 안 된다) |

`~/IsaacSim` 폴더와 `~/IsaacLab/_isaac_sim` 링크는 없다. 패키지 설치 방식에서는 필요 없다.

예제 학습(아래 명령)은 2026-12-02에 돌려 학습 로그가 올라오는 것을 확인했다(사용자 보고). 아직 확인하지 않은 것: Isaac Sim 창이 원격 데스크톱에서 뜨는가.

## 설치 확인: 예제 학습 한 번

```
source ~/env_isaaclab/bin/activate
cd ~/IsaacLab
export LD_PRELOAD=/lib/aarch64-linux-gnu/libgomp.so.1
./isaaclab.sh train --rl_library rsl_rl --task Isaac-Velocity-Rough-H1 physics=isaacsim_physx --viz none
```

- 끝났다는 기준: 학습 진행 로그가 올라온다. 확인만 하면 되므로 몇 번 찍히면 Ctrl+C로 끊는다.
- 처음 실행하면 Isaac Sim이 라이선스 동의를 묻는다. 직접 읽고 답한다. 소문자 `yes`는 거부되고 `Yes`는 받아들여졌다.
- `isaaclab.sh`는 Isaac Lab 3.1에서 없어진다는 경고가 뜬다. 그때는 `uv run isaaclab`으로 바꾼다.
- 창으로 보려면 원격 데스크톱 안의 터미널에서 마지막을 `--viz kit`으로 바꾼다.

## 알아 둘 것

- **Isaac Sim 자체의 화면 원격 전송(livestream)이 안 된다.** 창을 보려면 원격 데스크톱이나 직접 연결한 모니터를 쓴다. 맥에서 ssh로 할 때는 화면 없이(`--viz none`) 돌리고 결과를 파일로 받는다.
- **Spark에서 지원·검증되지 않은 것**: SkillGen, XR 원격 조종, livestream, Hub Workstation Cache, Cosmos Transfer1, RLinf, `optix` 추가 기능. 우리 계획(장면 생성 → 선생 학습 → 학생 학습)에는 이 중 필요한 것이 없다.
- 홈의 `fix-headless-mode.sh`는 모니터 없이 부팅할 때 화면 모드를 1920×1080으로 고정하는 스크립트다(`/etc/X11/xorg.conf`를 고친다). 이 문서의 절차에서는 실행하지 않는다.

## (참고) 소스에서 빌드하는 공식 절차

지금 Spark에는 필요 없다. 다시 깔아야 할 때만 본다. 고정하는 판: Isaac Sim `v6.2.0`, Isaac Lab `release/3.0.0`의 커밋 `4b081ff69eee56bb65137b762f2d265eb92ec36e`, Python 3.12. 공식 안내의 예상 시간은 30분(빌드 10~15분), 디스크 50GB 이상. 1단계가 시스템 기본 컴파일러를 gcc 11로 바꾸므로 Spark를 같이 쓰는 사람에게 먼저 알린다. sudo가 필요한 줄(1·8단계)은 Spark에서 직접 실행한다.

### 0. 먼저 확인 (바꾸는 것 없음)

```
nvidia-smi                      # 드라이버 판. Isaac Lab 문서 기준 aarch64는 580.159
df -h ~                         # 남은 디스크(50GB 이상)
free -g                         # 메모리(64GB 또는 128GB)
gcc --version                   # 11.x 가 아니면 1단계가 필요하다
ls ~/IsaacSim/_build/linux-aarch64/release/isaac-sim.sh   # 있으면 이미 빌드된 것이다. 5단계부터
```

### 1. 컴파일러와 git-lfs

```
sudo apt update && sudo apt install -y gcc-11 g++-11
sudo update-alternatives --install /usr/bin/gcc gcc /usr/bin/gcc-11 200
sudo update-alternatives --install /usr/bin/g++ g++ /usr/bin/g++-11 200
sudo apt install git-lfs
gcc --version
g++ --version
```

끝났다는 기준: 둘 다 11.x.

### 2. Isaac Sim 받기

```
git clone --depth=1 --recursive --branch=v6.2.0 https://github.com/isaac-sim/IsaacSim
cd IsaacSim
git lfs install
git lfs pull
```

### 3. 빌드

```
./build.sh
```

라이선스 동의를 묻는다. 끝났다는 기준: `BUILD (RELEASE) SUCCEEDED`.

### 4. 경로 잡기 (IsaacSim 폴더 안에서)

```
export ISAACSIM_PATH="${PWD}/_build/linux-aarch64/release"
export ISAACSIM_PYTHON_EXE="${ISAACSIM_PATH}/python.sh"
```

새 터미널을 열 때마다 다시 잡아야 한다. 자주 쓰면 `~/.bashrc`에 절대 경로로 넣는다.

### 5. Isaac Sim 띄워 보기 (모니터가 연결돼 있을 때)

```
export LD_PRELOAD="$LD_PRELOAD:/lib/aarch64-linux-gnu/libgomp.so.1"
${ISAACSIM_PATH}/isaac-sim.sh
```

끝났다는 기준: 창이 뜬다. 닫고 다음으로 간다. 모니터가 없으면 이 단계는 건너뛰고 9단계의 화면 없는 실행으로 확인한다.

### 6. Isaac Lab 받기 (IsaacSim의 위 폴더에서)

```
cd ..
git clone --branch=release/3.0.0 https://github.com/isaac-sim/IsaacLab
cd IsaacLab
git checkout --detach 4b081ff69eee56bb65137b762f2d265eb92ec36e
git submodule update --init --recursive
```

### 7. Isaac Sim과 잇기

```
echo "ISAACSIM_PATH=$ISAACSIM_PATH"
ln -sfn "${ISAACSIM_PATH}" "${PWD}/_isaac_sim"
ls -l "${PWD}/_isaac_sim/python.sh"
```

끝났다는 기준: 마지막 줄이 `python.sh`를 가리키는 링크를 보여 준다.

### 8. Isaac Lab 설치

```
sudo apt update
sudo apt install -y cmake build-essential python3.12-dev libx11-dev libxrandr-dev libxinerama-dev libxcursor-dev libxi-dev libgl1-mesa-dev
./isaaclab.sh --install
```

### 9. 확인: 예제 학습 한 번

화면 없이(ssh로도 된다):

```
export LD_PRELOAD="$LD_PRELOAD:/lib/aarch64-linux-gnu/libgomp.so.1"
./isaaclab.sh train --rl_library rsl_rl --task Isaac-Velocity-Rough-H1 physics=isaacsim_physx --viz none
```

화면을 보려면 마지막을 `--viz kit`으로 바꾼다(모니터 필요). 끝났다는 기준: 학습 진행 로그가 올라온다. 확인만 하면 되므로 로그가 몇 번 찍히면 Ctrl+C로 끊는다.

## 안 될 때

| 증상 | 까닭 | 고치는 법 |
| --- | --- | --- |
| 빌드가 실패한다 | 기본 컴파일러가 gcc 11이 아니다 | 1단계를 다시 하고 `gcc --version` 확인 |
| 다시 빌드해도 실패한다 | 예전 빌드 캐시 | IsaacSim 폴더 안의 `.cache`를 지우고 다시 빌드 |
| Isaac Sim·Isaac Lab이 안 뜬다 | `libgomp.so.1`을 못 찾는다 | 5·9단계의 `LD_PRELOAD` 줄을 먼저 실행 |
| OpenMP 미리 읽기 경고 | `LD_PRELOAD`가 겹쳤다 | `unset LD_PRELOAD` 뒤 `export LD_PRELOAD=/lib/aarch64-linux-gnu/libgomp.so.1` |
| `./isaaclab.sh`가 없다 | 다른 가지를 받았다 | 6단계의 커밋으로 맞추고 서브모듈을 받는다 |
| `omni.physics.tensors.impl`이 없다 | Isaac Sim과 Isaac Lab 판이 안 맞거나 링크가 없다 | 2·6·7단계를 확인하고 `./isaaclab.sh`로 실행 |
| `_isaac_sim` 링크가 깨졌다 | `ISAACSIM_PATH`가 비었거나 틀렸다 | 4단계 뒤 7단계를 다시 |

파이썬으로 Isaac Sim을 직접 부를 때는 명령 앞에 `LD_PRELOAD=/lib/aarch64-linux-gnu/libgomp.so.1`을 붙인다.

지우려면 `IsaacSim`, `IsaacLab` 두 폴더를 지운다(빌드 결과까지 사라진다). 만든 것이 그 안에 있으면 먼저 옮긴다.

## 우리 팔을 Isaac Sim으로 옮기기

| 단계 | 상태 |
| --- | --- |
| 저장소를 Spark에 받아 `sim/` 검사 | 됨(2026-12-02, 6개 통과) |
| 팔 모델을 USD로 변환 | 됨(2026-12-02). 관절 5개, 구동기 5개, 끝단 형상, 레이저 자리가 넘어왔다 |
| 카메라 달기, MuJoCo와 자세 대조(관절 0) | 됨(2026-12-02, Spark의 실제 변환 결과). 고칠 것 없이 "결과: 전부 같다". 위치 차이 0.001mm, 방향 차이 0.051°(아래 참고) |
| 겨눈 자세에서 대조 | 됨(2026-12-02). 사각 파이프 이음 가운데를 겨눈 자세(손목 굽힘 92°)에서 레이저·카메라가 MuJoCo와 0.000mm, 0.000° |
| 손목 카메라 영상 뽑기 | 됨(2026-12-02, 화면 없이 RTX). `sim/out/scene_pipe-butt_top-0.5-isaac_wrist_cam.png`. MuJoCo 그림과 같은 자리에 파이프·이음선·레이저 점이 보인다. 밝기·재질은 아직 맞추지 않았다 |
| Isaac Sim 창(원격 데스크톱)에서 보기 | 아직 |
| Newton에서 팔 세우기 | 됨(2026-12-02). 관절 0 끝단이 MuJoCo와 0.001mm. 겨눈 자세로 2초 버틴 뒤 관절 차이 0.02° 이내, 레이저 점은 목표에서 0.08mm(가상 서보는 아주 단단하다. 실물 처짐·유격은 이 숫자에 없다) |
| 사각 파이프 과제 `Weld-Pipe-Teacher-v0` | 됨(2026-12-02). 선생 PPO 1500번 학습(2048개 환경, 약 13분). 이음선을 따라가는 동안 레이저 점 오차 평균 3.6~3.8mm, 최대 17mm(256개 환경). 아무것도 안 하면 끝에서 51mm |
| 손목 카메라를 Isaac Lab 센서로 | Newton Warp 렌더러로 됨(2026-12-02). 카메라 위치가 MuJoCo와 0.15mm, 영상의 이음선 자리도 같다. 환경 4개에서 초당 약 420장. Isaac Lab 쪽 RTX는 라이브러리를 못 찾아 실패(설치를 건드리지 않아 더 보지 않았다) |
| 연결핀 과제 | 아직 |

변환과 카메라 달기(Isaac Lab 가상환경, 저장소 루트에서):

```
source ~/env_isaaclab/bin/activate
mujoco_usd_converter sim/model/weld_arm.xml sim/out/usd_weld_arm
python sim/isaac/add_camera.py
```

- 변환 도구(`mujoco-usd-converter` 0.6.1, 알파)는 **카메라와 조명을 옮기지 않는다.** `add_camera.py`가 변환 결과를 참조하는 새 파일 `sim/out/usd_weld_arm/weld_arm_cam.usda`를 만들고 끝단 밑에 손목 카메라를 단다. 변환 결과 자체는 고치지 않는다.
- 같은 스크립트가 관절 0에서 끝단·레이저·카메라의 자세를 MuJoCo 기준(`sim/model/weld_arm.frames.json`)과 대조한다. 위치 0.2mm, 방향 0.2° 안이면 "같다".
- 방향 차이 0.051°는 실제 차이가 아니다. `frames.json`이 숫자를 소수 6자리로 적어서 생기는 반올림이 acos에서 커져 보이는 것이다(Spark의 MuJoCo 자체와 `frames.json`을 비교해도 똑같이 0.051°).
- 변환 도구 문서는 Isaac Sim의 기본 물리(PhysX)에서는 결과가 섞여 나올 수 있다고 적는다. 물리는 Newton 쪽(Isaac Lab의 Newton 설정)을 먼저 쓴다.
- 이 도구는 맥에 설치되지 않는다(리눅스·윈도우용만 있다). 변환은 Spark에서만 한다.
- `contype`·`conaffinity`로 한 충돌 거르기는 옮겨지지 않는다. 충돌 설정은 Isaac 쪽에서 다시 확인해야 한다.

### 손목 카메라 영상 한 장 (화면 없이)

```
MUJOCO_GL=egl uv run --project sim python sim/render.py scene_pipe butt_top --at 0.5   # 자세 풀기, MuJoCo 그림, *-pose.json
source ~/env_isaaclab/bin/activate
mujoco_usd_converter sim/model/scene_pipe.xml sim/out/usd_scene_pipe                 # 장면 전체(팔+작업물+바닥)
LD_PRELOAD=/lib/aarch64-linux-gnu/libgomp.so.1 python sim/isaac/wrist_shot.py sim/out/scene_pipe-butt_top-0.5-pose.json
```

- `render.py`는 화면 없는 Spark에서 `MUJOCO_GL=egl`을 붙여야 그림이 나온다.
- `wrist_shot.py`는 물리를 돌리지 않고 관절 각을 바로 넣는다(변환 결과의 관절은 모두 "자식 몸체의 z축, 자식 원점"이다. 아니면 멈추고 알린다). 넣은 뒤 레이저·카메라를 MuJoCo 값과 대조하고, 찍은 순간의 카메라 위치도 한 번 더 찍는다. `--no-render`는 대조만 한다(몇 초).
- 찍을 때 시간을 흘리면(`rep.orchestrator.step`의 기본값) 물리가 돌아 팔이 처진다. 첫 시도에서 카메라가 지평선을 봤다. 시간을 멈추고(`delta_time=0`) 찍는다.
- 변환 도구는 작업대의 체크무늬 무늬를 옮기지 못한다(하얗게 나온다). 조명은 스크립트가 하늘빛·비스듬한 빛 하나를 임의로 단다. 영상이 MuJoCo보다 밝다.
- 레이저 점의 고정 관절 때문에 "cannot create a joint between static bodies" 오류 한 줄이 나온다. 영상에는 영향이 없다.
- 연결핀 장면은 아직 찍어 보지 않았다.

## Isaac Lab 과제 (사각 파이프부터)

### 명령 (저장소 루트, Isaac Lab 가상환경)

```
source ~/env_isaaclab/bin/activate
export LD_PRELOAD=/lib/aarch64-linux-gnu/libgomp.so.1
python sim/isaac/newton_hold.py sim/out/scene_pipe-butt_top-0.5-pose.json        # Newton에서 팔 세우기·처짐 재기
python sim/isaac/check_task.py --num_envs 64                                     # 과제 확인(행동 0, 무작위)
python sim/isaac/train.py train --rl_library rsl_rl --task Weld-Pipe-Teacher-v0 --viz none --num_envs 2048
python sim/isaac/check_task.py --num_envs 256 --policy logs/rsl_rl/weld_pipe_teacher/<날짜>/model_1499.pt
python sim/isaac/camera_check.py --renderer newton                                # 손목 카메라 센서 한 장 + 속도
```

### 눈으로 보기

```
python sim/isaac/record_policy.py --policy logs/rsl_rl/weld_pipe_teacher/<날짜>/model_1499.pt --episodes 3   # 영상
python sim/isaac/train.py play --rl_library rsl_rl --task Weld-Pipe-Teacher-v0 --viz viser --num_envs 16      # 웹
```

- `record_policy.py`: `sim/out/weld_pipe-<정책>.mp4`(+3초 장면 `.png`). 왼쪽 손목 카메라, 오른쪽 옆 카메라, 레이저 점(빨강)과 목표점(초록 십자)을 계산해서 겹쳐 그린다. `--policy` 없이 돌리면 행동 0(비교용). 2026-12-02: 정책 평균 3.4mm, 행동 0은 34.9mm.
- `play --viz viser`: "viser (listening *:8080)"이 뜨면 맥 브라우저에서 `http://<Spark 주소>:8080`. 서버가 뜨는 것까지 확인했고 브라우저 화면은 확인하지 않았다. 재생할 때 `logs/.../exported/policy.onnx`도 만들어진다.
- `--viz newton`: 원격 데스크톱 안의 터미널에서(ssh에서는 `DISPLAY=:0`을 앞에). 오류 없이 2분 도는 것까지 확인했고 창은 확인하지 않았다.

- `train.py`는 우리 과제를 gym에 등록한 뒤 Isaac Lab의 학습·재생 명령을 그대로 부른다. `~/IsaacLab`, `~/env_isaaclab`은 고치지 않는다. 학습 기록은 `logs/`(git 제외).
- 과제 코드: `sim/isaac/weld_tasks/`(`pipe_env_cfg.py` 설정, `mdp.py` 관찰·보상, `workpiece.py` 작업물 USD, `cameras.py` 손목 카메라 센서, `agents.py` PPO).

### 과제의 내용 (`Weld-Pipe-Teacher-v0`)

- 물리 Newton MJWarp, 100Hz 물리 / 25Hz 제어, 에피소드 6.5초: 1초 시작점에서 기다리고 5초 동안 이음선 50mm를 간다(10mm/s).
- 팔: 변환한 USD + 공식 SO-101과 같은 구동기(비례 이득 998.22, 힘 한계 2.94N·m, 감쇠 0.6). 시작 자세는 MuJoCo로 푼 "이음선 시작점을 겨눈 자세".
- 작업물: 파이프 두 개와 이음 뿌리를 kinematic 몸체 하나로 묶은 USD(`sim/out/usd_pipe_work/`, MuJoCo 장면과 같은 치수). 환경마다 x ±15mm, y ±20mm, 방향 ±10°로 놓는다(흔들림 폭은 가정).
- 행동: 관절 5개의 절대 각(시작 자세 + 행동 × 0.5rad). 처음에 쓴 상대 각(현재 실제 각 + 행동)은 행동 0일 때 팔이 중력에 조금씩 처져 작업물로 내려갔다.
- 관찰(32개): 관절 각·속도, 직전 행동, 레이저 점→목표 차이, 표면 거리 오차, 레이저 위치·방향, 이음선 목표점·방향·진행률. 레이저 점은 작업물 윗면과 빛줄기의 교점으로 직접 계산한다.
- 보상: 레이저 점이 목표에 붙기(20mm·2mm 두 크기), 표면 거리 60mm, 수직에 가깝게, 카메라 화면 안에 점이 있기, 움직임 부드럽게. 레이저 끝이나 끝단이 윗면 15mm 안으로 오면 끝낸다(충돌 감지 대신).

### 결과와 한계 (2026-12-02)

| 정책 | 시작 | 1초 | 3.5초 | 끝(6.4초) | 일찍 끝남 |
| --- | --- | --- | --- | --- | --- |
| 행동 0(시작 자세 유지) | 15.7mm | 13.7 | 28.2 | 51.9 | 0/64 |
| 선생 1500번 | 15.6mm | 3.6 | 3.8 | 3.6 (최대 16.9) | 0/256 |

- 보상은 300번째쯤부터 오르지 않았다. 평균 3.6mm는 용접에 쓰기에 거칠다. 아직 원인을 가리지 않았다. 볼 것: 2mm 보상의 크기·가중치, 관찰 값의 크기, 손목 굽힘이 시작점에서 한계(92°) 근처라 움직일 여유가 없는 것, 최대 오차가 큰 환경이 작업물을 어디에 놓은 경우인지.
- 레이저 점을 영상에 그리지 않았다(학생 학습 전에 필요).
- 충돌은 "윗면에 가까워지면 끝"으로만 막는다. 팔과 작업물의 실제 충돌은 보지 않는다.
- 작업물 치수 무작위, 조명·재질 무작위, 카메라 장착 오차 무작위는 아직 없다.

### 다음

1. 선생 정확도 올리기(위 "볼 것"), 목표: 평균 1mm 안.
2. 레이저 점 그리기 + 조명·재질·카메라 장착 무작위 → 손목 카메라 영상.
3. 연결핀 과제(`Weld-Pin`): 원통 2개, 밴드 오른쪽 이음부터, 거리 240~280mm, 한 번에 90° 정도.
4. 학생(손목 카메라 + 관절 각, DAgger). 아크광·연기 필터는 저장소에 없다(`server/mock/frames.py`는 관제 화면용 가짜 프레임). 새로 만든다.
5. MIC용으로 줄이기(ONNX → TensorRT). MIC의 메모리·JetPack 판은 아직 확인하지 않았다.

참고로 본 Isaac Lab 코드: 공식 SO-101 키보드 예제 `contrib/keyboard/`(Newton MJWarp, PPO), reach 과제 `core/reach/`, 손목 카메라 예 `core/lift/config/kuka_allegro/camera_cfg.py`. 공식 SO-101 에셋(SysID 구동기 값, Nucleus에서 받음)은 받아지는지 확인하지 않았다.

과제 코드는 `sim/isaac/` 아래 별도 패키지로 두고 `~/IsaacLab`은 고치지 않는다(gym 등록은 우리 패키지에서 한다).

그 전에 맥에서 끝낼 것: 카메라 간격·화각, 작업물 치수 실측(`sim/docs/README.md`의 가정값).

## 깊이 모델 실험(ADR 0017 실험 3)

모델은 Spark에만 둔다. 맥은 관제 서버로만 쓰고 결과 JSON만 가져간다. Isaac Lab 가상환경은 건드리지 않고 `~/env_depth`를 따로 만든다.

```
cd ~/welding-hitl            # 저장소(맥의 새 코드를 받은 뒤)
bash sim/spark/depth.sh setup    # 한 번: PyTorch(CUDA 13), Depth-Anything-3·map-anything 코드
bash sim/spark/depth.sh scans    # 둘러보기 기록 data/scans/(MUJOCO_GL=egl, ~/env_isaaclab 파이썬)
bash sim/spark/depth.sh models   # 처음에 가중치를 받는다: DA3METRIC-LARGE 1.34GB, DA3MONO-LARGE 1.34GB, map-anything-apache 약 4.9GB
bash sim/spark/depth.sh eval     # → sim/results/depth_models.json
```

맥에서: `bash sim/spark/pull-results.sh 사용자@스파크주소`. DA3는 의존 목록의 xformers·open3d·pycolmap을 빼고 깐다(aarch64에서 빌드가 길거나 휠이 없다). pycolmap은 DA3가 내보내기용으로 import만 하므로 `sim/depth_models.py`가 빈 모듈로 막는다. MapAnything은 처음 돌 때 DINOv2 코드를 torch hub(GitHub)에서 받는다.

2026-12-07에 처음 돌린 기록: 설치 6분(PyTorch 2.14 + CUDA 13, GB10에서 `cuda True`), 기록 16개 1.5분, 모델 4개 × 16기록 70분(가중치 받기 포함), 보정한 팔 기록 8개는 기록·모델·평가까지 11분, 전체 평가 2.5분. 장당 DA3 59ms·1.6GB, MapAnything 184ms·8.4GB. Hugging Face 캐시 5.9GB. 결과와 해석은 `map-experiments.md` 실험 3.
