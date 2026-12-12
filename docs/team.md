# 팀원 실험 안내

처음 받은 팀원이 **무엇이 어디서 돌고, 무엇부터 해 보면 되는지** 한 장으로 보는 문서다. 자세한 조작은 [사용법](usage.md), 구조는 [아키텍처](architecture.md), 결정 이유는 [ADR](adr/)에 있다.

## 1. 기계 세 대와 코드가 있는 곳

```
맥(관제·화면·개발)            MIC-711D(젯슨, 팔 옆)                 DGX Spark(모델)
 frontend/ 화면                 브로커 mosquitto 1883·9001            reality/live.py  실시간 인식
 server/  관제 서버(Mock)        server/ 관제 서버(실물)                reality/world.py 둘러보기 지도·바라보기·이음선 경로
 sim/     가상 팔(MuJoCo)        tools/arm-bridge/ 팔 브리지(상주)      sim/spark, lab/  학습·분석
           ── rsync ──▶          ~/welding-hitl (복사본)   ◀── rsync ──  ~/welding-hitl (복사본)
```

| 기계 | 저장소 복사본 | 그 밖에 그 기계에만 있는 것 | git에서 보는 곳 |
| --- | --- | --- | --- |
| 맥 | 이 저장소(원본) | — | — |
| MIC | `~/welding-hitl`(`./init.sh edge`가 보낸다. git 아님) | 팀원 팔 코드 `~/aiot/laser_tracker`·`~/so101_arm`, 눈 모델 도구 `~/seam-eye`, TensorRT 측정 `~/welding-hitl-bench` | 팀원 코드에 MIC에서 더한 수정: [`tools/arm-bridge/teammate-patches/`](../tools/arm-bridge/teammate-patches/README.md). 눈 도구: 브랜치 `spark/weldsim-eye`의 `tools/seam-eye/` |
| Spark | `~/welding-hitl`(rsync. git 작업 폴더가 아니다) | 가상환경 10개, 모델 가중치(약 260GB), 실험 보조 스크립트, 2026-12-03 눈 모델 학습 줄기 | 환경·스크립트: [`tools/spark/`](../tools/spark/README.md). 학습 줄기: 브랜치 `spark/weldsim-eye` |

**git에 넣지 않는 것**: `data/`(둘러보기 영상·작업 기록·평가 결과. Spark 4.6GB+), 모델 가중치, `sim/vendor/`, 발표 판넬 pptx·pdf. 기계 주소·계정은 저장소에 적지 않는다(팀 채널에서 받는다).

## 2. 브랜치

| 브랜치 | 무엇 |
| --- | --- |
| `main` | **기본·최신**. ADR 0001~0033 전부(디지털 트윈, 관제, 실물 팔, 둘러보기 지도, 대시보드, 이음선 레이저 따라가기 …). 2026-12-11 `arm-mqtt-integration`(PR #1)을 합쳤다. 새 작업은 `main`에서 브랜치를 따서 PR로 올린다 |
| `spark/weldsim-eye` | Spark에만 있던 2026-12-02~03 줄기: Isaac Lab 역기구학 선생 → 눈(PerceptNet)+손 학생, so101-welder URDF와 `/lab/robot?live`, MIC용 눈 도구 `tools/seam-eye`. `main`과 `0ba6994`에서 갈라졌고 **합치지 않았다**(그 뒤 지도 쪽으로 방향을 바꿨다. 가상 팔 모델 파일이 서로 다르다) |

```bash
git clone https://github.com/HoBooom/Work_Site_Control_SW.git welding-hitl
```

받으면 바로 `main`(최신)이다. 눈 학습 줄기를 보려면 `git switch spark/weldsim-eye`.

## 3. 장비 없이 맥에서 바로 (10분)

필요한 것: Node 20+, [uv](https://docs.astral.sh/uv/). 나머지는 `./init.sh`가 깐다.

| 해 볼 것 | 명령 | 열 주소 |
| --- | --- | --- |
| 관제 전체(Mock 서버·로봇) | `./init.sh` | `http://localhost:5173/` |
| 가상 팔 시연: 둘러보기 → 지도 → 이음선 → 승인 → 레이저 추종 | `./init.sh sim` | `http://localhost:5173/field?site=weld-lab` |
| 연결핀 장면 + 바라보기 자세 + 이음선 경로 | `SIM_ARGS="--scene pin --look-hold-s 300" ./init.sh sim`, 다른 창에서 `uv run --project sim python reality/world.py --broker localhost --site weld-lab --depth recon-sim` | `/field?site=weld-lab`, `/live?site=weld-lab` |
| 대상을 옮기면 스스로 다시 세팅(ADR 0031) | 위 명령의 `SIM_ARGS`에 `--move-target-after-look 60`, 셋째 창에서 `uv run --project sim python reality/live.py --broker localhost --site weld-lab --cell arm-1 --depth sim` | `/field?site=weld-lab` |
| 연구자 대시보드(가짜 기록) | `LAB=fake npm run dev` | `http://localhost:5173/admin` |

가상 팔 명령의 자세한 설명은 [sim/docs/demo.md](../sim/docs/demo.md).

## 4. 검사 (고친 뒤에 돌린다)

```bash
npm run test:server && npm run test:lab && npm run test:sim
```

```bash
npm run test:reality
```

```bash
cd frontend && npx vitest run && npx tsc --noEmit -p .
```

화면 전체 검사는 `digital-twin/harness/check.sh`(L0~L4). L4 기준 이미지는 화면 변경 뒤 어긋나 있어 사람이 보고 갱신한다([사용법 7절](usage.md#7-검사)).

2026-12-11 기준: 서버 80, 연구실 17, 가상 팔 24, 실물 인식 98(1 건너뜀), 프론트 199 모두 통과.

## 5. 실물로 실험하기

### MIC와 팔

1. 맥에서 코드를 보내고 브로커·서버를 띄운다: `LAN=1 ./init.sh edge 사용자@MIC주소`.
2. 팔은 MIC의 상주 서비스 `weld-arm-bridge`가 돌린다(맥은 신호만). 상태·로그: [tools/arm-bridge/README.md](../tools/arm-bridge/README.md).
3. 맥 화면을 MIC 브로커에 붙인다: `VITE_BROKER_URL=ws://MIC주소:9001 npm run dev -w frontend` → `/field`, `/live`.

주의:

- **팔을 움직이기 전에 주변에 알린다.** 긴급정지는 화면 오른쪽 위.
- 카메라는 한 프로그램만 연다. 브리지가 잡고 있으면 다른 프로그램(`eye_preview.py --camera` 등)은 못 연다.
- 서보 보드(CH343)는 USB 리셋 직후 첫 연결만 잘 된다. 브리지는 연결을 한 번 열고 쥐고 있는다. 둘러보기를 눌러도 팔이 2분쯤 안 움직이면 통신이 아니라 보드 리셋이다(브리지 로그에 '장치가 빠졌다').
- MIC에서 다른 사람(또는 다른 Claude 세션)이 팔을 쓰고 있을 수 있다. `systemctl --user status weld-arm-bridge`와 로그를 먼저 본다.

### Spark와 모델

```bash
rsync -az reality digital-twin/site-config contracts 스파크:welding-hitl/ --relative
```

```bash
ssh 스파크 'cd ~/welding-hitl && BROKER=MIC주소:1883 bash reality/spark.sh start'
```

- 상태·로그·내리기: `bash reality/spark.sh status|logs|stop`. 서비스는 live(실시간 인식)·world(둘러보기 지도, 바라보기 자세, 이음선 경로) 둘.
- 가상환경과 패키지 목록: [tools/spark/README.md](../tools/spark/README.md). **`~/env_isaaclab`에는 아무것도 깔지 않는다.**
- 지난 둘러보기 다시 돌리기: `~/env_depth/bin/python reality/world.py --replay data/scans/<scan_id> --depth recon --cache`.
- Spark ssh가 멈춘 것처럼 보이면 Tailscale 확인 링크가 떠 있는 것이다(출력이 `#`로 시작해 가려지기 쉽다). 링크를 브라우저로 열어 승인한다.

## 6. 실험 주제별 시작점

| 주제 | 코드 | 기록(왜·결과) |
| --- | --- | --- |
| 둘러보기 지도(대응점·팔 보정·삼각측량) | `reality/recon.py`, `recon_map.py`, `world.py` | ADR 0020~0022, `reality/docs/devlog.md` |
| 보이는 모습(사진·스플랫·혼합) | `reality/photo.py`, `splat.py`, `looks.py`, `frontend/src/live/` | ADR 0023·0024·0033 |
| 화각 다시 보기·바뀜·대상 사라짐 | `reality/live.py`, `live_world.py` | ADR 0028·0031 |
| 바라보기 자세·이음선 레이저 따라가기 | `reality/look_pose.py`, `weld_path.py`, `tools/arm-bridge/arm_scan.py` | ADR 0029·0030 |
| 지나며 찍는 둘러보기 | `tools/arm-bridge/arm_scan.py`, `reality/recon.py`(`time_offset`) | ADR 0032 |
| 용접 외란(아크·연기) 복원 | `reality/exp/weld_fx.py` | ADR 0027 |
| 월드 모델 비교(버림) | `reality/exp/wm_*.py`, `tools/spark/scratch/` | ADR 0025 |
| 이음선 인식 모델(가상 영상 학습, TensorRT) | `sim/make_seam_data.py`, `sim/train_seam.py`, `sim/edge/bench_trt.py` | ADR 0015 |
| 눈(PerceptNet) 학습·MIC 실행 | 브랜치 `spark/weldsim-eye`의 `sim/isaac/`, `tools/seam-eye/` | 그 브랜치의 `sim/docs/spark.md` |
| 현장 기록·분석 | `server/storage/`, `lab/` | ADR 0013·0014·0016 |

개발 기록은 `reality/docs/devlog/날짜-제목.md`(목록 `reality/docs/devlog/README.md`)에 한 작업 한 파일로 쓴다. 그림 만드는 스크립트는 `reality/exp/devfig_*.py`.

## 7. 고칠 때 지킬 것

- 메시지 형식은 `contracts/schemas`에서만 고치고 `npm run gen:types`로 프론트 타입을 다시 만든다. 구획을 넘는 변경은 contracts부터.
- 작업 상태의 기준은 서버다. 화면은 서버가 보낸 상태를 받은 뒤 바뀐다.
- 팀원 코드(팔 제어·비전)는 `server/adapters/`와 `tools/arm-bridge/`에서만 부른다. 팀원 코드를 고쳤으면 팀원 저장소에 올린다.
- 새 기능은 가상 팔·Mock으로 끝까지 돌린 뒤 실물에 붙인다.
- 설계를 바꾸면 `docs/adr/`에 한 장. 큰 실험은 개발 기록 한 파일.
- 단위: 길이 mm, 각도 deg, 시간 epoch ms.
