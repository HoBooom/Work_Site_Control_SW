#!/usr/bin/env bash
# 실험 3(ADR 0017)을 Spark에서 끝까지: 깊이 모델 설치 → 둘러보기 기록 → 모델 깊이 → 평가.
# 모델은 Spark에만 둔다. 맥은 관제 서버로만 쓰고, 결과 JSON(수백 KB)만 가져간다(sim/spark/pull-results.sh).
#
# Spark의 저장소 폴더(루트)에서:
#   bash sim/spark/depth.sh setup     # 한 번: 가상환경 ~/env_depth + 모델 코드(아래 받는 것 참고)
#   bash sim/spark/depth.sh scans     # 둘러보기 기록 data/scans/(MuJoCo, ~/env_isaaclab 파이썬) + 실험 2 결과
#   bash sim/spark/depth.sh models    # 모델 깊이 → data/scans/*/pred/<모델>/ (처음에 가중치를 받는다)
#   bash sim/spark/depth.sh eval      # 평가 → sim/results/depth_models.json
#   bash sim/spark/depth.sh all       # 위 넷을 차례로
#
# 받는 것(모두 Apache-2.0):
#   PyTorch(CUDA 13, aarch64) 휠, GitHub ByteDance-Seed/Depth-Anything-3, facebookresearch/map-anything 코드와 의존 패키지,
#   Hugging Face 가중치 depth-anything/DA3METRIC-LARGE(1.34GB), depth-anything/DA3MONO-LARGE(1.34GB),
#   facebook/map-anything-apache(약 4.9GB). 가중치는 ~/.cache/huggingface 에 쌓인다.
# Isaac Lab 가상환경(~/env_isaaclab)에는 아무것도 설치하지 않는다(깨뜨리지 않게). 기록 만들기에만 그 파이썬을 쓴다.
set -euo pipefail

ENV="${DEPTH_ENV:-$HOME/env_depth}"
SRC="${DEPTH_SRC:-$HOME/src}"
SIM_PY="${SIM_PY:-$HOME/env_isaaclab/bin/python}"
TORCH_INDEX="${TORCH_INDEX:-https://download.pytorch.org/whl/cu130}"
MODELS="${MODELS:-da3-metric da3-mono mapanything-pose mapanything}"
SEEDS="${SEEDS:-4}"

if [ "$(uname -s)" = Darwin ] || ! command -v nvidia-smi >/dev/null 2>&1; then
  echo "이 스크립트는 Spark(NVIDIA GPU)에서 돌린다. 지금 기계: $(uname -sm). 모델은 Spark에만 두고 맥은 관제 서버로만 쓴다(ADR 0017)." >&2
  echo "Spark에 접속한 터미널(ssh 또는 원격 데스크톱)의 저장소 폴더에서 다시 돌린다. 맥에서는 결과만: bash sim/spark/pull-results.sh 사용자@스파크주소" >&2
  exit 2
fi

[ -f sim/depth_models.py ] ||{ echo "저장소 루트에서 돌린다(sim/depth_models.py가 안 보인다). 맥의 새 코드를 먼저 받았나?" >&2; exit 2; }

setup() {
  if [ ! -x "$ENV/bin/python" ]; then
    python3 -m venv "$ENV"
  fi
  "$ENV/bin/python" -m pip install -U pip wheel
  "$ENV/bin/python" -m pip install torch torchvision --index-url "$TORCH_INDEX"
  mkdir -p "$SRC"
  [ -d "$SRC/map-anything" ] || git clone https://github.com/facebookresearch/map-anything.git "$SRC/map-anything"
  [ -d "$SRC/Depth-Anything-3" ] || git clone https://github.com/ByteDance-Seed/Depth-Anything-3.git "$SRC/Depth-Anything-3"
  "$ENV/bin/python" -m pip install -e "$SRC/map-anything"
  # DA3는 의존 목록에 xformers·open3d·pycolmap(aarch64 휠이 없거나 빌드가 길다)이 있다. 추론에 쓰는 것만 깐다
  "$ENV/bin/python" -m pip install --no-deps -e "$SRC/Depth-Anything-3"
  # api.py가 import 하는 것들(내보내기용 포함). pycolmap은 aarch64 휠이 없어 sim/depth_models.py가 빈 모듈로 막는다
  "$ENV/bin/python" -m pip install einops omegaconf imageio trimesh plyfile safetensors huggingface_hub typer requests pillow \
    "moviepy==1.0.3" opencv-python-headless e3nn addict evo
  "$ENV/bin/python" - <<'PY'
import torch
print("torch", torch.__version__, "cuda", torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else "")
import mapanything, depth_anything_3  # noqa: F401
print("모델 코드 import 됨")
PY
}

scans() {
  MUJOCO_GL=egl "$SIM_PY" sim/exp_map_depth.py --seeds "$SEEDS"
}

models() {
  # shellcheck disable=SC2086
  "$ENV/bin/python" sim/depth_models.py data/scans/*/ --models $MODELS --pose bel
}

evaluate() {
  "$ENV/bin/python" sim/exp_depth_models.py data/scans/*/ --out sim/results/depth_models.json
}

case "${1:-}" in
  setup) setup ;;
  scans) scans ;;
  models) models ;;
  eval) evaluate ;;
  all) setup; scans; models; evaluate ;;
  *) sed -n 2,16p "$0"; exit 2 ;;
esac
