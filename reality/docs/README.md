# reality: 실물 카메라 실시간 인식(ADR 0018)과 작업 전 둘러보기 지도(ADR 0019, 2판 ADR 0020, 다듬기 ADR 0021, 시점 자세 다듬기 ADR 0022)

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
5. **깊이 모델** — `reality/depth.py`: `mapanything`(K도 낸다), `da3-mono`(K는 `--fov`로), `flat`(Mock).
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
python reality/devfig.py data/scans/<id> reality/docs/img/v3 --mid 5 --edge 15 --near 4            # 개발 기록의 그림·표(data.json)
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
python reality/devfig_pose.py reality/docs/img/v4 data/scans/<id> [data/scans/<id> …]   # 앞(다듬기 끔)·뒤 그림과 표(data.json). 첫 둘러보기가 그림의 주인공
```

- 끄고 견주기: `ReconWorld(..., refine_views=False)`. 검증 쌍을 남기고 풀기: `refine_views(hold={(i, j), …})`.
- 보고는 `map_v2.json`의 `report.view_refine`(에피폴라 앞뒤, 작업대 대응점 높이 10·50·90%, 레이저 줄기, 고친 회전·옮김).
- 풀이는 BLAS 한 스레드로 돈다(`threadpoolctl`). Spark 20코어에서 나눠 돌리면 세 배 느리다.
- 숫자·그림·버린 실험은 [devlog.md](devlog.md)의 '먼 작업대와 핀의 둥근 등'.

## 지켜야 할 것

- `live.py`·`world.py`는 MIC 브리지(`weld-arm-bridge`)를 건드리지 않는다. 영상·시점을 구독만 한다. 카메라를 직접 열지 않는다(한 프로세스만 열 수 있다).
- `--feed`(가짜 영상)는 맥 브로커에서만 쓴다(코드가 막는다).
- 모델은 Spark에만 둔다. 맥은 관제 서버·화면만 맡는다.
