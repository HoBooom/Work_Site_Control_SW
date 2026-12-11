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
| 선생 PPO 오차 나눠 보기 | 됨(2026-12-02). 이동 중 가로(용접에 중요) 평균 1.4mm, 최대 6.7mm, 거리 오차 평균 6mm. 손목 굽힘이 한계(92°)에 붙어 있었다. 용접에는 부족해서 선생을 역기구학으로 바꾼다 |
| 데모 토막 놓을 범위 | 됨(2026-12-02, `sim/place_pipe.py`, MuJoCo 역기구학). 관절 한계에서 15° 안쪽, 입사각 30° 이하, 카메라가 점을 봄, 이음선 전체를 한 자세 계열로(이웃 점 관절 변화 10° 이하). 바닥에 놓으면 x 220~300mm, y ±60mm, 돌린 각 ±30°는 모두 합격(x 200은 일부). 받침대 40mm 위면 x 260mm부터 |
| 역기구학 선생 (Newton 물리) | 됨(2026-12-02, `sim/isaac/ik_follow.py`, 환경 32개, 데모 범위 무작위 자리). 시작점 자세에서 출발해 이음선 이동 중 가로 평균 0.08mm, 95% 0.24mm, 최대 0.41mm. 따라(늦음) 평균 0.32mm, 거리 평균 0.13mm. 가상 서보는 아주 단단하고 유격이 없다. 실물 정밀도(서보 한 칸 약 0.4mm 추정, 유격)는 재지 않았다. 시작점까지 다가가는 길은 아직 재지 않았다 |
| 학생 1차(관절 변화를 바로 냄) | 접음(2026-12-03, `sim/isaac/student.py`). 관절 5개라 같은 레이저 점을 내는 관절 조합이 여럿이어서, 영상으로 알 수 없는 정답이 섞여 이음선 도중에 멈추거나 벗어났다(새 자리 이동 중 가로 평균 0.6mm, 최대 96mm, 진행 11/50mm). 레이저 점을 장면에 넣자 거리 오차는 크게 줄었다 |
| 눈(학습) + 손(역기구학) | 됨(2026-12-03, `sim/isaac/seam_follow.py`). 눈 `PerceptNet`(0.8M 변수)이 손목 영상(레이저 점 둘레 192x192, 빨강 채널) + 관절 각에서 이음선까지 옆 거리·거리 오차·방향·가장자리 거리를 내고, 역기구학이 다음 관절 목표를 계산한다. 데이터 17만 장 + 눈 DAgger 3회차(26만 장). 학습에 안 쓴 토막 자리 192판, 출발은 이음선 5mm 지점에서 관절 ±1°: 이동 중 가로 평균 0.06mm, 95% 0.13mm, 최대 0.46mm, 거리 평균 0.07mm. 레이저 점을 놓쳐 안전 정지 1판. 정답을 넣은 경우(`oracle`)와 거의 같다. 가장자리 3mm(시작·끝)는 따라가지 않는다. 가상 영상(조명·재질·연기 없음, 서보 유격 없음) 기준이다 |
| 연결핀 놓을 범위와 호 | 됨(2026-12-03, `sim/place_pin.py`). 밴드 오른쪽 이음(카메라 쪽) 호 -48°~+12°(60°, 약 22mm)를 데모 호로 정했다. 관절 여유 15°, 입사각 30° 이하, 카메라가 점을 봄, 끊김 없음(2° 간격): x 220~300mm, y ±40mm, 돌린 각 -20°~0°는 모두 합격(+20°는 대부분 안 됨). 역기구학 모음 `ik_plans_pin.npz` 1998/2000곳 |
| 연결핀 과제 (눈 + 손) | 됨(2026-12-03, `seam_follow.py --task pin`). 둥근 면이라 바꾼 것: 레이저 점은 관·밴드·밴드 옆면과 빛줄기의 교점으로 계산, 눈이 표면 법선도 낸다, 제어 중 손목 회전 고정(레이저가 회전축에서 25mm라 돌리면 점이 튄다), 레이저 방향은 법선 쪽으로 한 단계 5%씩, 진행은 이전 목표에서 앞으로(서보 늦음 때문에), 옆 오차 적분, 속도 3mm/s(5mm/s는 정답 눈으로도 최대 1.4mm), 오차는 빛줄기와 이음선 점 사이 거리(이음선이 밴드 옆면에서 0.5mm라 빛이 밴드 모서리를 스치면 처음 닿는 곳이 3mm 튄다). 학습에 안 쓴 자리 192판: 이동 중 가로 평균 0.07mm, 95% 0.26mm, 최대 0.73mm, 1mm 이하 100%, 거리 평균 0.33mm, 안전 정지 0. 정답 눈: 최대 0.64mm |
| 영상 무작위화 (사각 파이프) | 됨(2026-12-03, `seam_follow.py --dr`, `weld_tasks/augment.py`). 렌더한 영상 위에 조명(밝기·대비·감마)·연기(저주파 반투명 막)·아크 불빛(포화 번짐·줄무늬)·스패터(작은 밝은 점)·잡음·흐림을 덧칠해 학습하고, 눈이 "레이저 점이 보이나"도 낸다(흔든 영상에서 97.6% 맞힘). 안전 규칙: 점이 안 보이면 그 자리에서 기다렸다 다시 보이면 이어 가고, 25장(1초) 연속 안 보이면 멈춘다. 새 자리 128판, 이동 중 가로 최대 0.5mm 이하 비율: 깨끗 98%, 연기 0.5 98%, 아크 0.5 98%, 둘 다 94%, 연기 0.8 98%(기다림 22%), 아크 0.9 94%(기다림 30%). 무작위화 없이 학습한 눈은 연기 0.5 39%, 아크 0.5 2%, 둘 다 0%. 멈춘 판 5~6/128은 출발 때 점이 안 보인다고 판단한 경우다. 덧칠은 흉내일 뿐 실제 용접 영상과 맞춰 보지 않았다 |
| 영상 무작위화 (연결핀) | 됨(2026-12-03, 같은 방법). 새 자리 128판, 이동 중 가로 최대 0.5mm 이하 / 1mm 이하: 깨끗 83% / 100%, 연기 0.5 81% / 100%, 아크 0.5 37% / 72%(최대 2.5mm), 둘 다 31% / 71%, 연기 0.8 34% / 65%, 아크 0.9 16% / 47%(1판은 빛이 작업물을 벗어남). 무작위화 없이 학습한 눈은 연기 0.5 1% / 46%, 아크 0.5 0% / 2%. 연결핀은 아크에 사각 파이프보다 약하다(표면이 밝아 점 대비가 낮고, 법선·방향까지 읽어야 한다). 출력 부드럽게 섞기(지수 평균 0.5, 0.75)는 효과가 없거나 더 나빴고, 흔들기를 더 자주(0.75) 넣어 6번 더 학습해도 아크 0.5에서 30% / 76%로 비슷했다(모델은 그대로 둠). 실물에서는 레이저 파장 대역 필터와 짧은 노출로 아크 빛을 광학적으로 줄이는 것이 먼저다(재보지 않음) |
| 연결핀 과제 | 위 두 줄. 밴드 왼쪽 이음, 원 한 바퀴(핀 돌려 놓기)는 아직 |
| MIC-711D에 눈 올리기 (1단계: 보기만) | 실물 첫 영상에서 그대로는 못 씀(2026-12-03). `sim/export_eye.py`로 눈을 ONNX로 바꿔(torch·onnxruntime·OpenCV 차이 1e-5 이하) MIC `~/seam-eye/`에서 `tools/seam-eye/eye_preview.py`(OpenCV dnn, torch 없이, CPU 3~6ms)로 돌림. 가상 영상에서는 DGX와 같은 값. 실제 카메라(Arducam 960x600, 사각 파이프, 레이저만, 관절 0° 넣음) 6장: 눈은 6장 모두 '점이 안 보인다'(p≤0.01)고 답했다. 실제 빨간 점은 가정 자리(640x480 기준 (149, 240))가 아니라 (518, 377) 근처, 또 하나 더 밝은 빨간 점이 (683, 338)(4:3로 자른 밖). 영상이 크게 흐리고(초점), 금속 반사가 강하다. 가정한 카메라 자리·방향이 실물과 다르다(카메라가 레이저 반대쪽이면 점이 x≈491에 와서 가깝다: 확인하지 않은 추측). 그다음 빨간 점 중 진짜 레이저를 사용자가 확인(다른 것은 레이저 난반사). |
| 손목 카메라 실물 보정 | 됨(2026-12-03, 2차 자동, `sim/arm/tool.json` camera). 1차(손으로 거리 잼) 뒤 관절 기준을 잡고(`sim/arm/joint_calib.json`: 사용자가 서보 전원을 끄고 손으로 0점 자세에 맞춤, 방향은 다섯 관절 모두 모델과 같다), 팔이 종이를 수직으로 겨누고 레이저 방향으로 9곳(관절로 계산한 거리 33~66mm)을 스스로 오가며 레이저 점을 찍었다(`tools/seam-eye/jog_server.py`). 관절로 계산한 거리와 점 위치가 최대 0.8px로 맞는다. 점만으로는 카메라 간격 x 초점거리만 정해져서 종이 위 자 눈금(1cm 약 86px)으로 초점거리를 정했다: 간격 35mm, 레이저 출구보다 18.6mm 뒤, 세로 화각 53.3°(960x600). 어깨를 3.4° 돌렸을 때 자 눈금이 밀린 방향으로 카메라가 끝단 -y 쪽에 위아래 뒤집혀 붙었음을 확인(반대 배치면 반대로 밀린다). 서보는 무게로 시킨 자리보다 약 7mm 낮게 선다. 주점·렌즈 왜곡은 재지 않았다 |
| 보정 뒤 가상 환경 정리 | 됨(2026-12-03). Isaac 팔 USD를 새 모델로 다시 변환(옛 USD에 남은 카메라 판이 새 카메라 자리를 가려 화면이 검었다), IK 정답지 다시(1998/2000), 눈 입력 자르기를 새 레이저 점 자리(960x600의 (285~477, 620~812))로. 가상 레이저 점(빨간 공)이 그늘에서 어둡게 그려져 4/32판에서 '점이 안 보인다'로 멈추던 것을, 자를 때 빨강이 뚜렷이 큰 픽셀을 255로 칠해 고쳤다(실물 점은 늘 포화). 정답 눈 64판: 이동 중 가로 최대 0.63mm, 1mm 이하 100%, 멈춤 0 |
| 보정한 카메라로 연결핀 눈 다시 학습 | 됨(2026-12-03, `--task pin --dr`, 데이터 6000단계 + 학습 20회 + DAgger 3회차). 새 자리 128판, 이동 중 가로 최대 0.5mm 이하 / 1mm 이하: 깨끗 84% / 100%(최대 1.00mm), 연기 0.5 84% / 100%, 아크 0.5 36% / 77%, 둘 다 26% / 73%(1판은 빛이 작업물을 벗어남, 200mm로 찍힘), 연기 0.8 30% / 68%. 멈춘 판 0. 보정 전(카메라 어림값) 결과와 비슷하다. 보정 전 모델은 `sim/out/cam0_before_calib/` |
| 새 연결핀 눈, 실물 '보기만' (팔 멈춤) | 일부 됨(2026-12-03, MIC, 관절 값은 jog_server에서 실제로 읽음). ① 점이 핀 옆 책상(약 83mm)에 떨어졌을 때: '안 보임'(p ≤ 0.04)으로 맞게 답함. ② 점이 핀 위 약 46mm(학습 거리 60mm보다 14mm 가까움): p = 0.00, 거리 답 −4~+2mm로 틀림(점 위치로 계산하면 약 −14mm). ③ 팔을 14mm 올려 점이 60mm 자리(718, 381)에 온 뒤: 가로 0.1~0.7mm, 거리 −0.4~+0.8mm, 이음선 방향이 밴드 가장자리를 따라 그려짐, p 0.13~0.51. 점 픽셀은 보정한 빛줄기 선과 세로 1px 안으로 맞음. 가로 오차를 자로 재지는 않음. 문제: 놋쇠 핀이 붉어서 '빨강 → 255' 규칙이 잘라 낸 그림의 절반을 칠함(9천 px), 점 찾기 무게중심도 틀어짐. 팔꿈치(3번)는 올릴 때 54틱 덜 감. ④ 핀을 옆으로 약 1mm(사용자 어림) 밀었을 때: 영상에서 밴드 가장자리가 22~24px(약 2mm) 옮겨졌는데 눈의 가로 값은 평균 −0.27 → −0.35mm로 거의 그대로(장마다 ±0.5mm 흔들림). 따라가는 것을 확인하지 못함. ⑤ 3mm 더 밀었을 때: 밴드 가장자리가 처음보다 약 75px(약 7mm, 어림) 옮겨져 점은 맨 관 위에 있는데, 눈은 여전히 가로 −0.15~+0.9mm, 노란 선을 점 바로 위에 그림. **결론: 지금 눈은 실물에서 이음선을 보지 못하고 '이음선은 점 자리'라고만 답한다.** 짐작 원인(확인 안 함): 구리색 핀을 빨강 규칙이 칠함, 가상 핀 겉모습이 실물과 다름 |
| 연결핀 눈 다시 학습(실물에 맞춤) | 실패(2026-12-03, DGX, 실물 사진 5장으로만 시험, MIC에 올리지 않음). 바꾼 것: ① 붉은 칠 규칙을 '빨강 > 2.2×max(초록, 파랑), 빨강 > 60인 픽셀 중 가장 빽빽한 곳(15×15 평균) 반지름 30px 안만 255'로(학습·MIC 같은 규칙, 실물 사진에서 픽셀 차이 0, 칠한 넓이 9천 → 700~1,450px). ② 가상 핀을 놋쇠색으로, 학습 영상에 길쭉한 반사광과 흐림(3/5/7)을 무작위로. ③ 데이터 절반은 핀을 위아래 ±15mm 옮김(거리 오차 평균 3.78mm). 가상 레이저 점 지름 2.4 → 3.2mm. 가상 평가(DAgger 3회 뒤, 128판, 가로 최대 1mm 이하): 맑음 100%, 연기 0.5 100%, 아크 0.5 70%, 연기+아크 70%, 연기 0.8 59%, 멈춘 판 0. **실물 사진(옆 거리, 기대값 on_seam ≈ 0, off_2mm ≈ 2, off_7mm ≈ 7):** DAgger 전 on_seam_a 0.63, on_seam_b 0.55, off_2mm 0.82, off_7mm 0.37mm. DAgger 뒤 0.50, 0.17, 0.95, 0.87mm. 여전히 구분 못 함. on_seam_b '점 보임' 0.08로 낮음. 원인 짐작(그림을 나란히 놓고 본 것, 재지는 않음): 가상 그림에서 이음선은 크게 휘어진 밝은 띠인데, 실물에서는 거의 곧은 어두운 그림자 선이다. 실물 점은 가상보다 지름이 약 1.5배 크다. 실물에는 핀 축 방향의 가로 줄무늬 반사가 있다. 곧 가상 카메라가 핀을 보는 각도·핀 치수(관 42.7, 밴드 48.6×20mm, 어림값)가 실물과 다를 가능성이 크다. 다음: 실물 핀 치수와 놓인 자리를 재고, 실물 사진을 찍은 관절 값 그대로 가상 장면을 그려 사진과 겹쳐 맞춘 뒤 다시 학습. 이전 모델은 `sim/out/percept_pin_dr_calib_v2.pt` |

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
