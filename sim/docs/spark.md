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
| 저장소를 Spark에 받아 `sim/` 검사 | 됨(2026-12-02, 6개 통과. 사용자 보고) |
| 팔 모델을 USD로 변환 | 됨(2026-12-02). 관절 5개, 구동기 5개, 끝단 형상, 레이저 자리가 넘어왔다 |
| 카메라 달기, MuJoCo와 자세 대조 | 스크립트는 맥의 시험용 USD로만 확인했다. Spark의 실제 변환 결과로는 아직 |
| Isaac Sim 창에서 보기, 손목 카메라 영상 뽑기 | 아직 |
| 두 장면을 Isaac Lab 과제로 | 아직 |

변환과 카메라 달기(Isaac Lab 가상환경, 저장소 루트에서):

```
source ~/env_isaaclab/bin/activate
mujoco_usd_converter sim/model/weld_arm.xml sim/out/usd_weld_arm
python sim/isaac/add_camera.py
```

- 변환 도구(`mujoco-usd-converter` 0.6.1, 알파)는 **카메라와 조명을 옮기지 않는다.** `add_camera.py`가 변환 결과를 참조하는 새 파일 `sim/out/usd_weld_arm/weld_arm_cam.usda`를 만들고 끝단 밑에 손목 카메라를 단다. 변환 결과 자체는 고치지 않는다.
- 같은 스크립트가 관절 0에서 끝단·레이저·카메라의 자세를 MuJoCo 기준(`sim/model/weld_arm.frames.json`)과 대조한다. 위치 0.2mm, 방향 0.2° 안이면 "같다".
- 변환 도구 문서는 Isaac Sim의 기본 물리(PhysX)에서는 결과가 섞여 나올 수 있다고 적는다. 물리는 Newton 쪽(Isaac Lab의 Newton 설정)을 먼저 쓴다.
- 이 도구는 맥에 설치되지 않는다(리눅스·윈도우용만 있다). 변환은 Spark에서만 한다.
- `contype`·`conaffinity`로 한 충돌 거르기는 옮겨지지 않는다. 충돌 설정은 Isaac 쪽에서 다시 확인해야 한다.

## 그다음 (아직 하지 않았다)

1. 원격 데스크톱에서 Isaac Sim으로 `weld_arm_cam.usda`를 열어 팔과 카메라 시점을 눈으로 본다.
2. 두 장면(연결핀, 사각 파이프)을 Isaac Lab 과제로 만든다. 참고: Isaac Lab 공식 SO-101 튜토리얼(상태를 아는 정책을 PPO로 학습 → 손목 카메라 정책으로 옮기기, `sim2real` 설정). 이 튜토리얼이 Spark에서 그대로 도는지는 확인하지 않았다.
3. 조명·재질·카메라 장착 오차를 무작위로 바꿔 이음선 정답이 붙은 영상을 만든다. 아크·연기는 기존 필터로 영상에 입힌다.

그 전에 맥에서 끝낼 것: 카메라 간격·화각, 작업물 치수 실측(`sim/docs/README.md`의 가정값).
