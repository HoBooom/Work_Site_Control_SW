# reality: 실물 카메라 실시간 인식(ADR 0018)과 작업 전 둘러보기 지도(ADR 0019, 2판 ADR 0020, 다듬기 ADR 0021, 시점 자세 다듬기 ADR 0022, 보이는 모습 두 안 ADR 0023, 뒤 위에서 보는 혼합 장면 ADR 0024, 월드 모델 접목 ADR 0025)

팔 카메라 영상 한 장 한 장에서 '지금 보이는 세계'를 세워 관제 화면 `/live`에 Tesla 자율주행 화면처럼 띄운다. 용접할 자리는 정확히(제 색 점, 이음선) 그리고, 주변 물체는 대충 모양(회색 덩어리)만 그린다.

![실물 카메라로 본 세계](img/live-real.jpg)

## 한눈에

```
MIC(팔)                       Spark(모델)                                  맥(관제 화면)
weld-arm-bridge ──arm/frame──▶ reality/live.py ─────map(phase live)────▶ /live
(영상에 선·레이저 표시)  arm/plan   깊이 모델 → 작업판 → 레이저 배율 →        (보기만 한다)
                               덩어리 → 대상 고르기 → map 메시지
            (토픽은 모두 MIC 브로커 1883 / 웹소켓 9001)
```

## 띄우기

실물(Spark에서 돈다. 모델은 Spark에만 있다, ADR 0017):

```bash
rsync -az reality digital-twin/site-config contracts 스파크:welding-hitl/ --relative
```

```bash
ssh 스파크 'cd ~/welding-hitl && bash reality/spark.sh setup'
```

```bash
ssh 스파크 'cd ~/welding-hitl && BROKER=MIC주소:1883 bash reality/spark.sh start'
```

화면(맥): 개발 서버를 MIC 브로커에 붙여 `/live`를 연다.

```bash
VITE_BROKER_URL=ws://MIC주소:9001 npm run dev -w frontend
```

그리고 `http://localhost:5173/live`. 다른 셀은 `/live?site=…&cell=…`. 상태·기록은 `bash reality/spark.sh status|logs`, 내리기는 `bash reality/spark.sh stop`(Spark에서).

맥 Mock(모델·팔 없이 끝까지): 브로커 + 가짜 카메라(실물 영상 한 장 되풀이) + 가짜 깊이(평면 + 상자 둘)

```bash
npm run broker
```

```bash
uv run --project sim python reality/live.py --broker localhost --depth flat --feed tests/reality/data/arm-frame.jpg
```

```bash
npm run dev -w frontend
```

브로커 없이 영상 한 장만: `uv run --project sim python reality/live.py --image 장면.jpg --depth flat`. 검사: `npm run test:reality`.

## 위에서 아래로 따라가기(배우는 순서)

1. **무엇을 보여 주나** — 화면 `frontend/src/live/LivePage.tsx`(HUD·MQTT), `LiveWorld3D.tsx`(3D). 받은 메시지를 그리기 좋게 푸는 일은 `live-world.ts`(`buildWorld`).
2. **어떤 메시지인가** — `contracts/schemas/map.schema.json`. `phase: live`, `points`(Int16 사이트 mm), `objects[]`(바닥 윤곽 + 높이), `seams[]`, `laser_spot_mm`, `camera`, `scale_source`.
3. **한 장면을 어떻게 세우나** — `reality/pipeline.py`의 `LiveScene.step` 한 함수에 순서대로 있다.
   1. `overlay_mask`: 브리지가 그린 글자·선을 뺀다.
   2. `fit_plane`: 배율 모르는 깊이에서 가장 큰 평면 = 작업판.
   3. `find_laser` → `laser_depth`: 레이저 점 삼각측량 `z = f·b/r`. 점이 작업판 위면 '평면이 레이저 점을 지나게' 배율을 잡는다(`_update_scale`). 점 한가운데의 모델 깊이는 밝아서 볼록하게 나오므로 둘레 고리(16~40px)로 판정한다.
   4. `ground_frame`: 작업판 좌표(z=0, 원점은 카메라 바로 아래, 앞은 광축. 거의 바로 아래를 보면 영상 위쪽).
   5. `objects_from_points`: 솟은 점 → 바닥 칸 격자 이웃 묶음 → 볼록 윤곽 + 95% 높이. 높이와 상관없이 모두 물체다(도구 거르기 `ego_rel`은 기본으로 꺼져 있다. 원기둥을 도구로 잘못 본 적이 있다).
   6. `overlay_path`(경로가 없을 때) → `_on_ground` → `pick_target`: 경로에 가장 가까운 덩어리가 대상.
   7. `live_message`: 보낼 점을 고른다(대상·이음선 띠는 전부, 작업판은 성기게).
4. **기하 계산 하나하나** — `reality/perceive.py`(numpy만, 모델 없이 돈다). 검사 `tests/reality/test_perceive.py`가 하나씩 확인한다.
5. **깊이 모델** — `reality/depth.py`: `mapanything`(K도 낸다), `da3-mono`(K는 `--fov`로), `flat`(Mock). 견줘 본 것: `depthpro2-s`·`depthpro2-b`(Apple Depth Pro 2, Spark `~/env_dp2`, 연구용. 평가 `eval_rewatch.py --depth depthpro2-b`, 흔들림 `depth_jitter.py`, 기록 `devlog/2026-12-10-실시간-깊이-모델-Depth-Pro-2.md`). 실시간에 붙이기: `LIVE_ENV=$HOME/env_dp2 DEPTH=depthpro2-b LIVE_FOV=50.8 bash reality/spark.sh start live`(초당 1.9 → 3.7장, 지연 0.95 → 0.53초. `spark.sh` 기본값은 `mapanything` 그대로이고 채택은 아직 정하지 않았다). 지도 채우기에도 넣어 봤지만 MoGe-2가 낫다(`eval_fill.py`, 기록 `devlog/2026-12-10-Depth-Pro-2-실시간-서비스와-지도-채우기.md`).
6. **서비스** — `reality/live.py`: 최신 영상만 처리한다(초당 3장 상한, 밀린 영상은 건너뛴다). 모델 K는 지수 평균으로 고르게 하고, `map`은 retain으로 낸다.

## 숫자(2026-12-08, 실물)

- 초당 2.6~3장. 깊이 310ms + 장면 60ms. 영상을 받은 뒤 화면까지 0.5~0.7초.
- 카메라 높이 86mm, 레이저 삼각측량 깊이 91mm. 작업판 판정 90%. 옆에 세워 둔 원기둥이 물체 1(높이 71mm, 경로 옆이라 대상)로 잡힌다.
- 레이저-카메라 간격 28mm는 어림값이다. 실물 보정 전까지 mm는 대략이다(ADR 0018 한계).

## 작업 전 둘러보기 지도(ADR 0019, `world.py`)

한 장면만 보면 시야 밖 물체를 모른다. 작업 전에 팔을 19자세로 돌려 찍고(브리지 `tools/arm-bridge/arm_scan.py`), 그 시점들을 한 지도로 합친다.

```
웹 '주변 둘러보기' ─cmd/scan─▶ 서버(팔이 쉴 때만) ─arm/scan─▶ MIC 브리지(우리 서보 드라이버 sts.py)
      ▲                                                          │ arm/view: 원본 JPEG·보정한 관절 각·레이저 점
      └──────────── world(map 형식, retained) ◀── Spark reality/world.py
```

띄우기(Spark, `live`와 함께 또는 따로):

```bash
ssh 스파크 'cd ~/welding-hitl && BROKER=MIC주소:1883 bash reality/spark.sh start world'
```

맥 Mock(가상 팔): `./init.sh sim`과 함께 아래를 띄우고 `http://localhost:5173/live?site=weld-lab`에서 **주변 둘러보기**를 누른다.

```bash
uv run --project sim python reality/world.py --broker localhost --site weld-lab
```

받은 시점은 `data/scans/<scan_id>/`에 남는다. 다시 계산: `world.py --replay 폴더 [--depth mapanything-mv --as-real] [--report x.html] [--broker <MIC>:1883 --publish]`(`--as-real`은 가상 팔의 렌더러 깊이·진짜 자세를 버리고 실물처럼 계산, `--publish`는 결과를 `world` retained로 내 `/live`에 띄운다). 다시점 모델의 작업대는 이 둘러보기의 작업대 비율(면 거리 ÷ 카메라 높이, 실물 약 1.85) 0.65~1.5배 안의 면만 고른다(먼 고리에서 바닥·의자 면을 작업대로 잡지 않게).

**실패 화면 모음**(`report.py`): `--report`를 주면 시점마다 원본·깊이·높이·지도 되투영 네 장을 갤러리로 깔고, 문제를 색 꼬리표 개조식으로 뽑는다. 개발 기록은 [devlog.md](devlog.md).

**실물 카메라 장착**(`real_camera.json`): 실물 손목 카메라는 가상 팔 카메라보다 광축 둘레로 180° 돌아 달렸다(2026-12-08 실물 6장에서 찾음). 깊이 모델로 실물을 계산하면 이 값을 쓴다(`--camera-roll-deg`로 바꾼다).

`WorldBuilder.add` 한 시점의 순서:

1. **자세**: 관절 각 → 손목 카메라(`kinematics.Arm`, 사슬 `arm_chain.json`은 `export_chain.py`가 MuJoCo 모델에서 뽑는다). 가상 팔은 진짜 자세를 함께 보내지만 둘은 같다.
2. **깊이**: 가상 팔은 렌더러 깊이(mm). 실물은 `mapanything-mv`(Spark 기본): 그때까지의 모든 시점을 관절 자세와 함께 한 번에 넣고 처음부터 다시 쌓는다. `mapanything`은 한 장씩.
3. **작업대 맞추기**(`_snap`): 카메라가 아래를 보면 모델 깊이에서 '아래'에 가까운 가장 큰 면을 찾아 그 기울기를 관절 자세의 '위'로 돌리고 `카메라 높이 ÷ 면까지 거리`로 배율. 못 찾으면 '보이는 가장 낮은 곳 = 작업대'(floor), 아니면 중앙값. 배율을 아직 모르는 시점은 미뤘다가 쌓는다.
4. **쌓기**(`_integrate`): 밑동 좌표의 칸(렌더러 4mm, 깊이 모델 6mm), 밑동에서 520mm 안만.
5. **깎기**(`_carve`, 깊이 모델만): 빛줄기가 잰 깊이 앞에서 지나간 칸에 '비었다' 표. 지도에는 빈 표보다 많이 맞힌 칸 중 작업대 칸(±12mm, 한 시점이면 된다)과 두 시점 넘게 맞힌 솟은 칸만 남긴다.
6. **시작 자세의 레이저 점**: 대상 고르기에 쓴다(없으면 광축이 작업대에 닿는 자리).

`message`: 작업대 높이 다시 맞추기 → 덩어리(높이 기준 렌더러 8mm·깊이 모델 15mm) → 점이 레이저 점에 가장 가까이 닿은 덩어리가 대상 → 사이트 좌표로 `world`.

숫자(2026-12-08): 렌더러 깊이로 둘레 물체 셋 25mm 안·높이 ±12mm. 실제 깊이 모델(Spark MapAnything, 가상 팔 기록을 실물처럼)로는 작업물 27mm·높이 50/50mm(대상), 원기둥 30mm·77/70mm, 먼 상자·기둥은 놓쳤다. 가짜 덩어리 5개가 남았다. 먼 고리는 지평선까지 보여 배율이 틀린다(정답 대비 190~300mm). 실물(2026-12-08, 6장에서 끊긴 첫 둘러보기를 다시 계산): 지도 점 194 → 5,429, 연결핀 높이 38~48mm(실제 42.7~48.6mm), 시점끼리 핀 위치가 약 50mm 어긋난다(남은 일, [devlog.md](devlog.md)).

## 둘러보기 지도 2판(ADR 0020, `recon.py`·`recon_map.py`)

1판(위)은 깊이 모델 하나에 길이·자세·모양을 다 맡겨 실물에서 실패했다. 2판은 일을 나눈다. Spark 서비스의 기본이다(`WORLD_DEPTH=recon`).

| 일 | 파일 | 쓰는 것 |
| --- | --- | --- |
| 대응점 | `recon.py` `RoMa`, `match_pair` | RoMa v2. 이웃 쌍(같은 고리 밑동 20° 안, 이웃 고리 10° 안) |
| 보정 | `recon.py` `calibrate` | 관절 자세 + 에피폴라 오차 + '작업대 = 높이 0'. 카메라 장착·초점거리·렌즈 휨 8개 → `arm_calib.json` |
| 삼각측량 | `recon.py` `triangulate`, `recon_map.py` `sparse_depths` | 보정한 자세의 두 빛줄기 |
| 채우기 | `recon_map.py` `align_depth`, `flat_on_table`, `assemble` | MoGe-2 깊이·법선을 삼각측량에 맞추고, 평평한 곳은 작업대에 붙이고, 두 시점 넘게 본 칸만 |
| 물체 | `recon_map.py` `merge_detections`, `ReconWorld._objects` | MM-Grounding-DINO + SAM 2.1 → 3D에서 합치기. 이름 없는 솟은 덩어리도 더한다 |

```bash
python reality/recon.py match data/scans/<id>            # 대응점만 → <id>/matches.npz (Spark)
python reality/recon.py calib data/scans/<id> --save     # 보정 → <id>/calib.json, reality/arm_calib.json
python reality/world.py --replay data/scans/<id> --depth recon --report data/reports/x.html [--broker <MIC>:1883 --publish]
python reality/world.py --replay data/scans/<id> --depth recon-sim --site weld-lab   # 맥 Mock(가상 팔 기록, 모델 없음)
```

- 둘러보는 동안(`scanning`)에는 새 시점을 앞 시점들과 맞춰 삼각측량 점만 내고, 한 장 깊이·물체 찾기·윤곽 따기는 뒤에서 미리 돌린다. 마지막 시점에서 보정 확인 → 채우기 → 물체(끝난 뒤 약 13초) → `ready`.
- 결과는 `data/scans/<id>/map_v2.npz`(점·색, 작업대 좌표)·`map_v2.json`(보고·물체)·`matches.npz`에도 남는다.
- 찾을 물체 이름은 `recon_map.PROMPTS`. 현장마다 `--prompts 파일.json`(`{"target": [...], "objects": [...]}`).
- 모델에는 영상을 바로 세워 넣는다(실물 카메라는 180° 뒤집혀 달렸다).
- 숫자·실험·막힌 것은 [devlog.md](devlog.md)의 '지도 2판'. 채우기 식 비교 실험은 `exp_fill.py`.

### 다듬기(ADR 0021)

| 일 | `recon_map.py` | 무엇을 하나 |
| --- | --- | --- |
| 면마다 맞추기 | `align_segments` | 깊이가 끊긴 넓은 조각마다 따로 맞춘다(책상과 그 아래 의자) |
| 윤곽마다 맞추기 | `refine_in_mask`, `erode` | SAM 윤곽 안의 삼각측량 점에 한 번 더 |
| 작업대 판정 | `segments`, `table_snap` | 조각에 면을 맞춰(기울기 8° 안) 판정. 삼각측량과 어긋나는 조각은 버린다 |
| 작업대 휨 | `table_surface`, `Surface` | 삼각측량으로 느린 휨을 재서 뺀다. 높이는 '그 자리 작업대에서' |
| 이름 | `Detector`(구문마다 점수), `merge_detections` | 1·2등 투표. 몫 55% 못 미치면 이름을 비운다 |
| 모양 | `height_grid` → `map.objects[].shape` | 4mm 높이 격자. 10mm보다 낮은 것(종이)은 화면에 안 낸다(`FLAT_MM`) |
| 속도 | `ReconWorld._submit`, `_work`, `Lazy` | 모델 일을 둘러보는 동안 뒤에서. `--cache`는 모델 결과를 `<id>/cache/`에 |

```bash
python reality/world.py --replay data/scans/<id> --depth recon --cache --report data/reports/x.html   # 두 번째부터 14초
python reality/exp/devfig.py data/scans/<id> reality/docs/img/v3 --mid 5 --edge 15 --near 4            # 개발 기록의 그림·표(data.json)
```

- 개발 기록의 형식: 처리된 영상 → 구조 → 그림 + 데이터 시트 → 해석([devlog.md](devlog.md)의 '지도 다듬기').

### 시점마다 자세 다듬기(ADR 0022)

팔 보정(장착 값 8개)은 모든 시점에 같은 오차만 잡는다. 실물 팔은 서보 유격·처짐으로 시점마다 0.3°·1.6mm쯤 따로 틀어져, 쌍마다 삼각측량한 작업대가 통째로 −7~+10mm 떠 있었다. 시점마다 6개 값을 더 푼다.

| 일 | 코드 | 무엇을 하나 |
| --- | --- | --- |
| 자세 다듬기 | `recon.refine_views` | 시점마다 회전 3 + 옮김 3. ① 에피폴라 ② 작업대 대응점은 높이 0 ③ 레이저 점은 작업대 위. 관절 자세에서 0.5°·3mm(σ)로 묶는다 |
| 작업대 점 고르기 | `recon.table_pick` | 쌍마다 삼각측량 높이의 가장 낮은 넓은 꼭대기. 물체 윤곽의 픽셀은 뺀다(`ReconWorld._not_table`) |
| 지도 구역 | `refine_views(zone=…)` | 밑동 700mm, 높이 −80~+500mm 안의 대응점만. 책상 밖 바닥·의자의 되풀이 무늬가 자세를 끌지 않게 |
| 레이저 줄기 | `recon.fit_beam`, `beam_depth` | 점의 자리 ↔ 깊이(`x = x∞ + b / z`)를 이 둘러보기로 맞춘다. 간격 b 약 30.4mm |
| 미리 시작 | `ReconWorld._start_refine` | 마지막 고리 시점이 들어오면 뒤에서 풀기 시작 |
| 휨 재기 | `sparse_depths(...)["obj"]` | 물체 픽셀에서 나온 삼각측량 점은 휨 면에서 뺀다 |
| 모양 | `ReconWorld._shape` | 윤곽 안 삼각측량 점(칸마다 중앙값). 점 300개·칸 50% 못 미치면 채운 점으로 |

```bash
python reality/exp/devfig_pose.py reality/docs/img/v4 data/scans/<id> [data/scans/<id> …]   # 앞(다듬기 끔)·뒤 그림과 표(data.json). 첫 둘러보기가 그림의 주인공
```

- 끄고 견주기: `ReconWorld(..., refine_views=False)`. 검증 쌍을 남기고 풀기: `refine_views(hold={(i, j), …})`.
- 보고는 `map_v2.json`의 `report.view_refine`(에피폴라 앞뒤, 작업대 대응점 높이 10·50·90%, 레이저 줄기, 고친 회전·옮김).
- 풀이는 BLAS 한 스레드로 돈다(`threadpoolctl`). Spark 20코어에서 나눠 돌리면 세 배 느리다.
- 숫자·그림·버린 실험은 [devlog.md](devlog.md)의 '먼 작업대와 핀의 둥근 등'.

## 지켜야 할 것

- `live.py`·`world.py`는 MIC 브리지(`weld-arm-bridge`)를 건드리지 않는다. 영상·시점을 구독만 한다. 카메라를 직접 열지 않는다(한 프로세스만 열 수 있다).
- `--feed`(가짜 영상)는 맥 브로커에서만 쓴다(코드가 막는다).
- 모델은 Spark에만 둔다. 맥은 관제 서버·화면만 맡는다.

### 보이는 모습 두 안(ADR 0023)

인식(`world`)은 그대로 두고, 그 위에 **보이는 모습**을 둘 만든다. 둘 다 `world`가 나간 뒤 뒤쪽 스레드에서 만들어 따로 보낸다. 채택은 사용자가 정한다.

| 일 | 코드 | 무엇을 하나 |
| --- | --- | --- |
| 뒤에서 만들기 | `looks.Looks` | `world` 뒤에 사진 → 스플랫 순서로 만들어 낸다. 새 둘러보기가 시작되면 그만둔다 |
| 재료 넘기기 | `ReconWorld.look`(`keep_look`) | 영상·다듬은 자세·시점별 깊이·휨 면·물체·지도 점 |
| A 사진 지도 | `photo.build`, `photo.encode` | 윗면(작업대 0 + 물체 높이 격자)의 1mm 칸마다 그 칸을 본 시점의 색. 가림은 깊이로, 무게⁴으로 섞기, 시점 밝기 배율, 같은 종류끼리 메우기 |
| B 스플랫 | `splat.prepare`, `splat.train`, `splat.encode` | gsplat 2000걸음. 깊이에서 촘촘히 시작(ADR 0024. 전에는 지도 점에서 시작해 늘렸다), 자세 고정, 깊이 정답, 구역 밖은 비어야 함, 시점 밝기 배율, 바늘 누르기. `splat32`(하나 32바이트) |
| 견주기 | `devfig_look.py` | 여덟 시점마다 하나를 빼고 만든 뒤 그 시점을 다시 그려 실제 영상과 견준다(같은 픽셀) |

```bash
python reality/world.py --replay data/scans/<id> --depth recon --cache --looks photo,splat --broker <MIC>:1883 --publish   # 지도 + 두 모습
python reality/exp/devfig_look.py reality/docs/img/v5 data/scans/<id> [data/scans/<id> …]                                  # 그림과 표(data.json)
```

- 스플랫은 GPU와 gsplat이 필요하다(Spark `~/env_depth`, `PATH`에 `/usr/local/cuda/bin`). 맥 Mock은 `--looks photo`만.
- 토픽 `world/photo`(약 0.1MB), `world/splat`(약 4MB). 둘 다 retained이고 `map_id`가 `world`와 같을 때만 화면이 쓴다.
- 실물 셋: 남겨 둔 시점(같은 픽셀) A 25.1dB · B 27.8~28.1dB, 시간 4초 · 40초. B는 둘러보지 않은 각도에서 얼룩지고 형태가 인식과 2~6mm 어긋난다.
- 숫자·그림·틀렸던 것은 [devlog/2026-12-09-보이는-모습-두-안.md](devlog/2026-12-09-보이는-모습-두-안.md).

### 월드 모델 평가와 출처(ADR 0025)

생성 월드 모델이 지도를 이기는지 같은 자로 잰다. 지도 자체가 명시적 월드 모델이다.

| 일 | 코드 | 무엇을 하나 |
| --- | --- | --- |
| 에피소드 | `wm_bench.episodes` | 먼 고리·높은 줄을 통째로 빼고 찍은 순서대로: 첫 장 = 문맥, 카메라 자세 = 행동, 실제 영상 = 정답 |
| 기준선 | `wm_bench.warp`, `lowres` | copy(첫 장 그대로) · warp(첫 장 깊이로 옮기기) · map(뺀 고리 없이 배운 스플랫) · map320 · real320(생성 모델과 같은 320px) |
| 출처 등급 | `wm_bench.support_classes` | 정답 픽셀마다 배운 시점 몇이 봤나: 못 봄 · 한두 시점 · 셋 넘게 |
| 내보내기 | `wm_bench.one_scan --export` | 문맥 영상, 길 위 자세 12fps(`ep.json`), 지도를 길 따라 그린 rgb·alpha·depth 영상, 뒤 위로 넘어가는 길 |
| 출처 칸 | `photo.support_grid` | 사진 지도 칸마다 255 셋 넘게 봄 · 192 한두 시점 · 128 메움 · 64 생성 · 0 못 봄 → `world/photo.support_png` |
| Cosmos3-Edge | `wm_cosmos.py`(Spark `~/env_cosmos`) | 첫 장 + camera_pose 9D(묶음 기준 상대 자세, rot6d, asinh 정규화) → 생성 영상, 가드레일 끔. 대조군 제자리·거꾸로·섞기 |
| Sim-Transfer | `wm_transfer.py`(Spark cosmos-framework 환경) | 지도를 길 따라 그린 영상 → 흐림·윤곽 조건으로 사진처럼. 16:9로 채워 넣고 잘라 되돌림, GB10 메모리 물음은 띄울 때 바꿔 끼움 |
| ArtiFixer | `wm_bench.py --export … --artifixer`, `wm_artifixer.py`(`~/env_af`) | 우리 둘러보기에서 ArtiFixer 장면(실제 사진 = 참조, 지도 그림 = 고칠 것, OpenGL 축)을 바로 만들고 1.3B로 고친다 |
| NeoVerse | `wm_bench.py --export … --context=16`, `wm_neoverse.py`(`~/env_neo`, NeoVerse 저장소 안에서, `--context 16 --prior`) | 첫 장(+ 뺀 고리 밖의 실제 영상 16장)으로 NeoVerse가 3D를 짓고 우리 길을 따라 생성. 한 장은 깊이 비로 배율, 여러 장은 닮음 변환으로 자세를 맞춘다. 버림(지도보다 7~10dB 낮음) |
| 그림 | `devfig_wm.py`(맥) | 출처별 PSNR, 모델별 PSNR, 걸음마다 화면 이동, 고치는 모델 둘 → `docs/img/v8/` |

```bash
python reality/exp/wm_bench.py reality/docs/img/v7 data/scans/<id> … [--export data/wm/s1] [--pred 이름=폴더]
HF_HUB_OFFLINE=1 ~/env_cosmos/bin/python reality/exp/wm_cosmos.py data/wm/s1 data/wm/cosmos --rings far,high --variants true,zero
```

- 실물: 지도 그림은 셋 넘게 본 곳 23.2~25.7dB, 못 본 곳 18.8~21.9dB(다섯 에피소드 모두 3.8~4.9dB 차이).
- Cosmos3-Edge(학습 없이): 9.9~12.9dB = 첫 장 그대로와 같다. Sim-Transfer 흐림 21.2~22.7 · 윤곽 7.2~11.5dB, ArtiFixer 22.2~23.6dB(지도 23.2~25.7dB). 숫자·그림은 [devlog/2026-12-09-월드-모델-접목.md](devlog/2026-12-09-월드-모델-접목.md).

### 화각 칸 다시 보기와 지도 바뀜(ADR 0028)

| 무엇 | 코드 | 하는 일 |
| --- | --- | --- |
| 자세 | `live.Rewatch.pose` | 관절 각(`arm/status.joints_deg`, 모델 이름, 1.5초 안) → 둘러보기 시작 자세(`views.jsonl` 첫 시점 + `map_v2.json`의 `rig`, `000.jpg`와 조각 닮음 0.25 · 어긋남 6px) → 가상 팔 `arm/depth.camera`. 일하는 중(running·scanning)이면 `no_pose` |
| 지도 깊이 | `live_world.world_grid`, `march` | world 물체 높이 격자(4mm) + 작업대 0, 4픽셀마다 빛줄기 행진 |
| 맞추기 | `fit_scale`, `tile_scale` | 비의 중앙값 → 8% 밖 빼고 다시 → 화면 4×3 조각마다(지도대로 맞은 점 40개 넘을 때), 조각 사이 겹선형 |
| 바뀜 | `LiveWorld.step`, `_regions` | 카메라 70mm 안·카메라 높이 40mm 안쪽 점 버림, 칸마다 중앙값, 이웃 5×5와 견줌, 기준 max(15, 2.5e), e > 15mm면 판단 쉼, 밑동 480mm 너머 판단 안 함, 3장 연달음 / 3장 되돌림, 6칸 넘는 덩어리, 없어짐은 물체 단위 60% |
| 화각 칸 | `_view`, `_footprint` | 본 칸의 높이(`height_png`)와 지금 색(`jpeg`), 화각 테두리 |
| 실물 평가 | `eval_rewatch.py`(Spark) · `devfig_rewatch.py`(맥) | 지도 그대로 · 물체 빼기 · 가짜 상자 넣기, 둘러보기 차례로 → `docs/img/v10/` |

```bash
# 맥 Mock: 가상 팔이 둘러보기 25초 뒤 원기둥을 옮긴다
SIM_ARGS="--change-after-scan 25" ./init.sh sim
uv run --project sim --with scipy python reality/world.py --broker localhost --site weld-lab --cell arm-1 --depth recon-sim
uv run --project sim --with scipy python reality/live.py --broker localhost --site weld-lab --cell arm-1 --depth sim --rate 3
# Spark 실물 평가(깊이를 한 번 재면 다음부터 --depth cache)
~/env_depth/bin/python reality/exp/eval_rewatch.py --depth mapanything --cross
```

- `live.py`는 기본으로 화각 칸을 다시 본다(`--no-rewatch`로 끔, 시작 자세 기준 `--pose-min 0.25`, 둘러보기 폴더 `--scans data/scans`). 가상 팔 깊이는 `--depth sim`(렌더러 깊이를 `arm/depth`에서 받는다).
- 실물 셋(172장, MapAnything): 가짜 상자 40mm 9/9(자리 0~4.5mm, 높이 40mm), 지도 그대로의 거짓 경보 1.6만~2.5만 mm², 판단한 장 47~56%, 장면 190~220ms. 숫자·그림은 [devlog/2026-12-10-화각-칸-다시-보기.md](devlog/2026-12-10-화각-칸-다시-보기.md).

### 둘러보기 뒤 대상을 바라보는 자세(ADR 0029)

| 무엇 | 코드 | 하는 일 |
| --- | --- | --- |
| 자세 풀기 | `look_pose.solve` | 바라보는 점(대상 윤곽 가운데, 높이 절반)이 영상 가운데에 오고 190mm(안 되면 230·270·160)·45° 내려다보는 관절 각. 둘러보기 범위(`BOUNDS`) 안, 손목 돌림 그대로, 카메라 70mm·손목 마디 30mm 위. 거친 격자 → least_squares, 실물 0.8초 |
| 메시지 | `recon_map.ReconWorld.look_message` | 지도가 끝나면 `world/look`(ok·no_target·unreachable). `world.py`가 지도 바로 뒤에 낸다(`--replay … --publish`도 낸다. 서버가 거른다) |
| 팔까지 | 서버 `adapters/arm_mqtt.ArmRobot.look` → `arm/look` → 브리지 `Scanner.goto` | 서버는 자기가 시킨 둘러보기이고 팔이 쉴 때만, 팔은 둘러보기와 같은 길(`arm_scan.look_route`) |

- 실물(2026-12-10): 핀이 가운데서 20~25px, 152~160mm, 58~61° 내려다봄. 둘러보기 끝 → 지도 42초 → 팔이 닿기까지 9초. 그 자리에서 화각 다시 보기가 관절 각으로 돌지만, 15cm 근접이라 깊이 모델이 핀을 늘여 거짓 '새로 생김'이 선다(남음). 기록 [devlog/2026-12-10-대상-바라보기-자세.md](devlog/2026-12-10-대상-바라보기-자세.md).

### 지도로 낸 이음선 경로를 레이저로 따라가기(ADR 0030)

| 무엇 | 코드 | 하는 일 |
| --- | --- | --- |
| 레이저 줄기 | `weld_path.beam_from_views` | 둘러보기 시점들의 레이저 점이 작업대에 맺혔다고 보고 `x = x∞ + b/z`(실물 22시점 0.37px, 간격 30.2mm). 시작 자세 시점은 뺀다 |
| 핀·칼라 | `weld_path.fit_pin` | 지도 대상의 높이 격자로 어림 → 바라보기 영상의 윤곽에 원기둥 → 레이저 점 가림(`laser_mask`) → 축을 따라 윤곽이 굵은 구간 + 축 방향 밝기 변화(`_axis_profile`)로 칼라 두 끝 |
| 관절 경로 | `weld_path.plan` | 칼라 끝 0.8mm 바깥 둘레를 점마다: 줄기가 지나고(0.6mm) 거리 110mm·입사 50°·링크·카메라 여유·영상 안·앞 점과 6° 안. 경계가 센 끝부터 |
| 메시지 | `recon_map.ReconWorld.weld_message`, `world.weld_from_look` | 바라보기 한 장(`arm/view` ring `look`, 둘러보기 폴더에 `look.jpg`·`look.json`) → `world/weld`. `--replay` 폴더에 `look.json`이 있으면 다시 계산(`--publish`로 낸다) |
| 재기 | `eval_weld.py`, 그림 `devfig_weld.py` | 따라가기 기록의 점마다: 모델 이음선까지, 영상의 진짜 칼라 끝까지(`edge_offset`), 예상 점 ↔ 찍힌 점, 관절 차이 |

- 실물(2026-12-10, 23점·22mm): 레이저 점 → 모델 이음선 −0.5mm, → 진짜 칼라 끝 +6.7mm(4.3~10mm). 가상 팔 0.2mm. 기록 [devlog/2026-12-10-연결핀-이음선-레이저-따라가기.md](devlog/2026-12-10-연결핀-이음선-레이저-따라가기.md).

### 서지 않고 지나며 찍은 둘러보기(ADR 0032)

| 무엇 | 코드 | 하는 일 |
| --- | --- | --- |
| 시각 차이 풀기 | `recon.time_offset`, `recon.shifted`, `ReconWorld._time_fix` | 움직이며 찍은 시점(`arm/view.joint_rate_deg_s`)의 관절 각을 영상이 찍힌 때로 옮긴다: 관절 각 = 읽은 값 + 빠르기 × dt. dt 하나를 에피폴라 오차가 가장 작게(10ms → 1ms 눈금). 빠르기가 다른 쌍만 쓴다(같은 줄끼리는 함께 돌 뿐이다). 오차가 10% 넘게 줄지 않으면 0. 읽은 값은 `joints_read`에 남긴다. 지도 계산의 맨 앞에서 한 번 |
| 짝짓기 여유 | `recon.pair_list` | 밑동 각 여유 0.5° → 4°(지나며 찍은 시점은 10° 눈금에서 벗어난다). 서서 찍은 시점은 그대로 |
| 가상 팔로 재기 | `eval_sweep.py` | 서서 찍기 ↔ 지나며 찍기(읽기 지연 0·60·120ms, 흔들림 15ms, 풀기 켬·끔, 두 줄·세 줄) → `data/sweep/eval.json` |
| 실물 영상에 번짐 입히기 | `sweep_blur.py` | 서서 찍은 실물 둘러보기에 노출 10·20·33ms의 번짐을 입힌 사본(작업대 면을 거친 호모그래피 아홉 장 평균) → `world.py --replay`로 다시 계산 |
| 그림 | `devfig_sweep.py` | `docs/img/v15/` |

### 대상이 사라지면 다시 세팅(ADR 0031)

| 무엇 | 코드 | 하는 일 |
| --- | --- | --- |
| 대상 판단 | `live_world.target_status`, `LiveWorld.gone_share` | 지도의 대상(kind target)이 제자리에 있나: 물체 단위 '없어짐'이 걸리거나, 카메라가 300mm 안일 때 몸통의 20%(12칸 넘게)가 세 장 연달아 꺼져 보이면 lost. `lost_ts`는 처음 빈 것으로 본 장 |
| 절반이 바뀐 장면 | `LiveWorld.step`의 3b, `fit_scale(mode=True)` | 판단을 쉬는 장(높이 오차 > 15mm)만 배율을 최빈값에서 다시 맞추고, 지도대로 맞은 칸의 오차가 작으면 물체 몸통의 꺼짐만 따로 센다(`t_down`·`t_gone`). 화면에 내는 바뀜에는 쓰지 않는다 |
| 내기 | `live.Live.publish_target` | `world/target`(retained): 바뀔 때와 5초마다 |
| 시간 재기 | `eval_retarget.py` | 토픽 시각표(JSONL) → 사라짐 확정·서버·팔 출발·둘러보기·지도·바라보기·이음선 경로·제안까지 단계별 초. 듣기만 한다(`--scan`은 둘러보기를 시킨다) |
| 실물 영상 판단 | `eval_target.py` | 받아 둔 실물 영상과 깊이(`data/retarget/tl/`)로 대상 판단을 다시 돌린다(제자리 5 + 옮긴 뒤 1, 모델 둘) |
| 화면 떠 두기 | `snap_export.py` | 한 셀의 화면 토픽 마지막 값을 `data/snaps/<이름>/`에. `/field?snap=`·`/admin?view=compare`가 읽는다 |
| 그림 | `devfig_retarget.py` | `docs/img/v14/` |

- 실물(2026-12-10): 사람이 핀을 옮김 → 확정 0.4초(그 전 약 60초는 판단 쉼, 고친 뒤 세 장째) → 59곳 둘러보기 140초 → 지도 20초 → 바라보기 7초 → 경로 19초 = 190초. 가상 팔 20곳(`refind`)은 50초.
- 짧게 다시 둘러보기: 실물 59장에서 가까운·가운데 줄 20°마다 20장만 남기면 대상 자리 0.5mm·이음선 0.6mm 차이. 가운데 줄이 없으면 레이저 줄기를 못 맞춘다. 기록 [devlog/2026-12-10-대상-사라짐과-다시-세팅.md](devlog/2026-12-10-대상-사라짐과-다시-세팅.md)

### 용접 외란과 지도 복원(ADR 0027)

| 무엇 | 코드 | 하는 일 |
| --- | --- | --- |
| 외란 생성 | `weld_fx.render_fx`, `Weld`, `Noise3` | 아크(대상 핀 밑동 둘레 한 점, 법선·거리²·높이 칸 그림자·번짐) · 연기(밀도장 40번 행진, 앞 산란 g 0.55) · 불꽃 · 자동 노출·광자 잡음. 짧은·긴(×4) 노출 |
| 되살리기 | `r_2d`, `hdr_merge`, `r_map` | 영상만(포화 메우기·Dark Channel·CLAHE) · 노출 합치기 · 지도 길잡이(배율 두 크기, 결이 눌린 곳만 지도) |
| 이음선 | `Seam`, `seam_score` | 핀 밑동 둘레 2mm마다 투영, 원본 경계 ±6px 안에서 찾기, 0.5mm(2px) 안 + 세기 35% |
| 그림 | `devfig_weldfx.py`(맥) | 띠 그림, 세기별 화질·이음선, 맞바꿈 → `docs/img/v9/` |

```bash
python reality/exp/weld_fx.py data/wm/weldfx data/scans/<id> … --views 8 --export data/wm/weldfx-export   # Spark ~/env_depth
```

- 실물 셋(시점 20), 보통 세기: 외란 그대로 13.8dB · 이음선 36%, 영상만 보정 11.6 · 34%, 지도로 복원 24.0 · 45%, 노출 둘 + 지도 24.2 · 50%, 지도 그림만 24.4 · 27%. 세게는 모두 24~28%. 숫자·그림은 [devlog/2026-12-10-용접-외란과-지도-복원.md](devlog/2026-12-10-용접-외란과-지도-복원.md).


보고 싶은 화면(팔 뒤 위)은 둘러보기 바깥이다. 그래서 '여덟마다 하나'(보간) 대신 **통째로 빼고** 잰다.

| 일 | 코드 | 무엇을 하나 |
| --- | --- | --- |
| 조건 | `devfig_chase.conditions` | 보간 · 먼 고리 통째 · 부채꼴 통째(밑동 +29° 너머) · 높은 줄 통째(chase 둘러보기) |
| 잴 자리 | `splat.seen_masks` | 뺀 시점의 픽셀 가운데 배운 시점 둘 이상이 본 표면만 |
| 뒤 위 시점 | `devfig_chase.chase_cams`, `chase_metrics`, `support_share` | 정답 사진 없이 인식한 지도와 견준다: 구멍, 형태 차이, 책상에서 뜬 정도, 떠다님, 둘러보기가 받치는 몫 |
| 화면 점수 | `devfig_chase.screen_eval`(`--screen`) | 못 그린 픽셀을 깔개 색으로 채우고 구역 안 전부에서: 사진만 · 스플랫 · 사진 책상 혼합 · 사진을 스플랫 위에 |
| 스플랫 시작 | `splat.dense_init`, `looks.SPLAT_OPTS` | 시점마다의 깊이를 되쏘아 2.5mm 칸마다 한 점, 면에 누운 원판 11만 개에서 시작, 늘리기 끔 |
| 다른 시작과 견주기 | `chase_ff.py`, `chase_export.py` | 밖에서 만든 가우시안(`--init-npz`)·깊이·지도 점에서 시작해 걸음마다 잰다. 바깥 모델에 넘길 자료 내보내기 |

```bash
python reality/exp/devfig_chase.py reality/docs/img/v6 data/scans/<id> [data/scans/<id> …]            # 조건 셋 × 안 여섯(data.json, 그림 01~04)
python reality/exp/devfig_chase.py reality/docs/img/v6 data/scans/<id> … --screen [--conds=high,ring]   # 화면 점수(screen.json, 그림 05·06)
```

- 실물 셋: 전 스플랫 보간 24.6 → 먼 고리 21.7 · 부채꼴 20.5dB. 손질 뒤 24.0 · 22.1 · 21.0dB, 뒤 위 형태 3.5 → 1.7mm, 보내는 크기 3.2MB(11만 개), 46초.
- 뒤 위 카메라가 보는 책상의 34~43%만 둘러보기가 받친다. 높은 줄(`arm_scan.py` `preset chase`)을 더해도 +0.4~0.8%p.
- 재 보고 버린 것(면에 눕히기, 받침 없는 것 지우기, 한 걸음 보정기, 물체 뒷면 만들기, 한 번에 내는 모델)과 숫자는 [devlog/2026-12-09-뒤-위에서-보는-혼합-장면.md](devlog/2026-12-09-뒤-위에서-보는-혼합-장면.md).
