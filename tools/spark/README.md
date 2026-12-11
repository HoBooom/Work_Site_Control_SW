# Spark(DGX) 쪽 실험 환경과 보조 스크립트

깊이·지도·생성 모델은 Spark에만 둔다(ADR 0017). 실제로 도는 코드는 저장소의 `reality/`·`sim/`이고, Spark의 `~/welding-hitl`은 맥에서 rsync로 보낸 복사본이다(git 작업 폴더가 아니다). 이 폴더는 **저장소 밖 Spark 홈에만 있던 것**을 옮겨 둔 곳이다.

| 폴더 | 무엇 | 언제 썼나 |
| --- | --- | --- |
| `envs/<가상환경>.txt` | 가상환경마다 첫 줄 파이썬 판 + `pip freeze`(2026-12-11) | 같은 환경을 다시 만들 때 |
| `scratch/dp2/` | Depth Pro 2 실험, 실시간 결과 녹화(`rec_live.py`), 둘러보기 시각표(`scan_rec.py`), 번짐 시험(`blur_*`), 일부 시점만 다시 계산(`subset*`) | ADR 0031·0032, `reality/docs/devlog/2026-12-10-*Depth-Pro-2*`, `…지나며-찍는-둘러보기*` |
| `scratch/ff/` | ReSplat 한 번에 내는 모델 시험 | ADR 0024 시험 7 |
| `scratch/fixer_exp/` | Difix3D+·Fixer 한 걸음 보정기 시험 | ADR 0024 시험 5·6 |
| `scratch/obj/` | TripoSG 물체 뒷면 시험 | ADR 0024 시험 8 |
| `scratch/wm/` | 월드 모델 가중치 받기·Cosmos 실행 보조 | ADR 0025 |

`scratch/`는 **그때 그대로의 보조 스크립트**다. 경로가 Spark 홈(`/home/hobong/...`, `~/src/...`)에 묶여 있고 다듬지 않았다. 다시 쓰려면 경로부터 고친다. MIC 브로커 주소는 `MIC_HOST` 환경변수로 받게만 바꿨다. 결과로 버린 시험(ADR 0024·0025의 '재 보고 버린 것')의 재현 기록으로 남긴다.

## 가상환경

| 가상환경 | 쓰는 곳 | 핵심 |
| --- | --- | --- |
| `~/env_depth` | **기본**. `reality/spark.sh`의 live·world, 지도 2판(RoMa v2·MoGe-2·Grounding DINO·SAM 2.1), 스플랫(gsplat) | 만들기: `bash sim/spark/depth.sh setup` + `bash reality/spark.sh setup` |
| `~/env_dp2` | Depth Pro 2(실시간 깊이 비교). `LIVE_ENV=$HOME/env_dp2 DEPTH=depthpro2-b LIVE_FOV=50.8` | 연구용 |
| `~/env_isaaclab` | Isaac Sim 6.2 + Isaac Lab 3.0, MuJoCo. **아무것도 더 깔지 않는다** | `sim/docs/spark.md` |
| `~/env_cosmos` | Cosmos3-Edge(월드 모델, 버림) | ADR 0025 |
| `~/env_af` | ArtiFixer(버림) | ADR 0025 |
| `~/env_neo` | NeoVerse(버림) | `reality/docs/devlog/2026-12-10-NeoVerse-4D-월드-모델.md` |
| `~/env_fixer`·`~/env_ff`·`~/env_obj` | Fixer·ReSplat·TripoSG(버림) | ADR 0024 |
| `~/env_wm` | 가중치 받기용 작은 환경 | |

가중치는 `~/.cache/huggingface`와 `~/src/wm/weights`(약 250GB), `~/src/weights`에 있다. 저장소에 넣지 않는다.

## 데이터(git 밖)

실물 둘러보기 원본은 Spark `~/welding-hitl/data/scans/<scan_id>/`(52개, 4.6GB)에 있다. 다시 돌리기는 모델이 있는 Spark에서 한다(`--cache`면 저장해 둔 모델 출력을 써서 약 14초):

```bash
cd ~/welding-hitl && ~/env_depth/bin/python reality/world.py --replay data/scans/<scan_id> --depth recon --cache
```

맥에서는 원본 영상만 볼 수 있다(`rsync -az 스파크:welding-hitl/data/scans/<scan_id>/ data/scans/<scan_id>/`). 맥에서 모델 없이 지도를 만들어 보려면 가상 팔(`./init.sh sim` + `world.py --depth recon-sim`)을 쓴다. MIC 쪽 기록(작업 기록·팔 궤적)은 MIC `~/welding-hitl/data/`에 있고 `lab/pull-episodes.sh`로 가져온다.
