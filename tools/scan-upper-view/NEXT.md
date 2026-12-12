# 2026-12-12 낮: 막대기로 손으로 가르치고 되짚기 (최신)

- 레이저 대신 막대기. 큰 틀을 눕혔다(`flat-20261212/`). 쉬는 자세는 사용자가 손으로 잡은 [-4.9, -114.0, 25.8, 111.0, -7.3](MIC `~/data/robot/rest_q.json`, 옛 값 `rest_q-20261211.json`).
- 막대기 끝: 손으로 닿게 한 두 자세에서 영상 (602,455)px · 카메라 앞 100mm(`rod-touch-20261212/`). 막대기가 마운트에서 돌아 끝 픽셀이 흔들린다 → **사용자가 고정하는 중**, 고정 뒤 다시 재기.
- 가르치기: 서보 힘 빼고(`arm/servo` torque false) 손으로 대 놓고 `bash ~/scan-upper-view/teach_one.sh <폴더> C1`(사진 + 관절 각 한 점). C1 다섯 점 `teach-20261212/manual/`.
- 되짚기: `python reality/teach_replay.py points.jsonl --corner C1 --hover 5 --waypoint --out teach_vis.json` → MIC `python3 -u run_traces.py teach_vis.json --order C1 --no-align --exposure 0 --max-laser-miss 0 --waypoint`.
  - waypoint: 0.5°씩 자르면 서보 데드밴드·유격으로 뚝뚝 끊긴다 → 가르친 점만, 관절 빠르기를 나눠 같이 닿게(`sts.set_speeds`), 점에서 settle.
  - 사진 보정(`tools/arm-bridge/view_match.py`, `Scanner._vis_fix`): 막대기 지우고 화면 가운데 장면 밀림 → J(2×4)로 관절 고침, 0.4씩 최대 6번. 15:49 실행은 0.5 없이(1.0) 번갈아 넘쳐 55~120px 남음(실제 움직임 = 모델 1.1~4.8배).
- 결과: 15:25(33점) 끊김, 15:37 waypoint 끝까지지만 1.7~2.0° 모자람, 15:49 사진 보정 못 짚음(막대기 돌아감). 손 자세 ↔ 힘 준 자세 차이(유격·처짐)로 같은 관절 각에서 장면 35~90px 다름.
- 다음: 막대기 고정 → 끝 다시 재기 → C1 다섯 점 다시 찍기 → 보정 켜고 실행.

# 내일 이어 하기 (2026-12-11 밤 정리, 브랜치 scan-upper-view)

## 지금 된 것
- 프레임 위 모서리(C2·C1)의 이음선 3개를 사람이 그은 선 → 3D → 레이저로 한 경로 따라가기(`reality/frame_seam_labels.py`, `reality/frame_trace.py`, `run_traces.py`).
- **C2 다시 찍고 다시 레이블링(22:26)**: 마디가 처음 레이블보다 35mm 옮겨 있었다. 새 경로로 레이저가 브래킷 이음새 위, 53점 중 52점에서 점(`frame-seams-20261211/run-2226-c2-relabel/res2_tiles.jpg`).
- 22:15 실행은 실패: 옛 레이블로 레이저가 브래킷 오른쪽 흰 판에 찍혔는데 '찾음'으로 셌다(`run-2215/`).
- 손목 돌림 한 바퀴(줄 꼬임) 막음: 돌림 0점이 서보 눈금 이음매 옆 → `arm_scan.HOLD_ROLL`(돌림은 지금 자리를 쥔다) + 반 바퀴 넘는 목표 거절. 지금 돌림은 352.7°(= −7.3°)로 읽힌다.
- 레이저 점: 빨간 테두리 + 흰 가운데, 맞춘 줄기 꺾은선(`beam_px`), 갈라진 점은 한 점으로, 3점 연달아 없으면 멈춤. 노출 낮추기(`--exposure 20`)는 있지만 사용자 요청으로 끄고(`--exposure 0`) 돌렸다.

## 남은 것 (순서대로)
1. MIC 상태 확인: 밤에 MIC가 닿지 않아 **내 브리지를 못 끄고 팀원 서비스(weld-arm-bridge)를 못 되돌렸다**. `ssh mic-711on@192.168.0.72` → `bash ~/scan-upper-view/bridge.sh status|stop`.
2. 브래킷 검은 면 번짐: 사용자가 테이프 다시 붙일 수 있음 → 모습이 바뀌면 C2 다시 찍기(`visit_corners.py --only C2`) + 레이블링(`data/label/index.html`, 서버 seam-label 8765).
3. 이음새에서 mm로 얼마나 벗어났나 재기(지금은 '점을 찾았나'만). 흰 판처럼 엉뚱한 곳에 찍혀도 '찾음'이 되므로 점이 이음새 선 위인지도 판정에 넣기.
4. C1도 같은 방식으로(다시 찍기 + 레이블링). `run_traces.py --only`가 거르지 않고 C1까지 돈다(고칠 것).
5. 근본 해결 후보(팀원과 상의): 손목 돌림 서보 0점을 이음매 반대편으로(서보 메모리 오프셋), 레이저 모듈은 초점 고정이라 점 지름 2~3mm.
6. 결과를 저장소·Spark 쪽으로 정리(devlog, ADR).

## 다시 돌리는 명령 (MIC)
```
bash ~/scan-upper-view/bridge.sh start            # 내 브리지(팀원 서비스는 멈춘다)
cd ~/scan-upper-view
python3 -u visit_corners.py --only C2              # 모서리 C2 5각도 사진 → Spark corners/
python3 -u run_traces.py traces.json --no-align --exposure 0   # 따라가기(지금 traces.json = C2 새 레이블 + C1 옛 레이블)
bash ~/scan-upper-view/bridge.sh stop             # 끝나면 팀원 서비스로 되돌림
```
계산(이 PC): `python reality/frame_seam_labels.py <corners> labels.json` → `python reality/frame_trace.py <corners>`.
