# 팀원 팔 코드에 MIC에서 더한 수정

팀원 팔 코드는 팀원 저장소([nth0709/Adventech-Aiot](https://github.com/nth0709/Adventech-Aiot))가 원본이다. 우리 저장소에는 넣지 않는다(CLAUDE.md: 팀원 코드는 `server/adapters/` 안에서만 import).

그런데 MIC에서 실제로 도는 `~/aiot/laser_tracker`는 팀원 저장소의 마지막 커밋(`1da15f9`, 2026-11-26)과 다섯 파일이 다르다(2026-11-26~30 MIC에서 고친 것). 그 차이를 `laser_tracker-mic.patch`로 떠 두었다(2026-12-11).

| 파일 | 무엇이 다른가(대략) |
| --- | --- |
| `follow5.py` | 영상 안 PI 제어(`--ctrl pi`, 지연 보정), 자코비안 보정 학습(`--adapt`), 레이저 픽셀은 `--recalibrate` 때만 다시 잼(가장 큰 차이) |
| `arc_mode.py` | 아크 밑으로 지나는 선·가려진 모서리(Z·S자) 잇기, 시뮬레이터에서 레이저 둘레만 찾기 |
| `vision.py` | 카메라 번호가 바뀌면 `/dev/v4l/by-id`의 Arducam으로 다시 찾기 |
| `marks.py` | 이번 장에 시작·끝 표시가 보이는 선 조각만, 레이저가 올라탄 선만 남기기 |
| `laser_pixel.json` | 2026-11-30 다시 잰 레이저 픽셀(525,466 → 571,347) |

팀원 저장소에 합치려면 팀원 저장소 루트에서:

```bash
git apply --check /경로/laser_tracker-mic.patch
```

```bash
git apply /경로/laser_tracker-mic.patch
```

MIC의 `~/aiot/laser_tracker`에는 `*_backup_*.py`도 여럿 있다. 패치에 넣지 않았다.
