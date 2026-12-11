# 발표 포스터 자료

최종 시연 포스터(A4 세로로 그렸고 A1·A0는 비율이 같아 그대로 키운다)의 그림과 숫자 원본이다. 포스터 자체는 Claude Design 캔버스 "용접 관제 시연 포스터"에 있다(저장소 밖, 만든 사람 계정).

- `img/`: 관제 화면(`control-*.jpg`), 실시간 3D 지도(`map-*.jpg`), 손목 영상(`wrist-*.jpg`), 인식 결과(`percep-{pipe,pin}-{clean,smoke,glare}.jpg`), 트윈(`weld-twin.jpg`), 분석 화면(`analysis-fake.jpg`, **가짜 기록**으로 찍었다).
- `data/seam-unet-train.json`: 인식 모델 학습 결과(검증 값과 학습 곡선, `sim/train_seam.py`가 낸 값).
- `data/bench-mic.json`: MIC-711D TensorRT 측정(FP32·FP16·INT8).

숫자의 뜻과 측정 방법은 [`sim/docs/demo.md`](../../sim/docs/demo.md), 설계는 ADR 0015. 숫자를 바꾸면 포스터와 그 문서를 같이 고친다.

포스터 빈칸: 팀 이름·소속·이름(머리 오른쪽 `[팀 이름] · [소속] · [이름]`).
