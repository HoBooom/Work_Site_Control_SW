set -euo pipefail
ENV=$HOME/env_dp2
[ -x "$ENV/bin/python" ] || python3 -m venv "$ENV"
"$ENV/bin/python" -m pip install -q -U pip wheel
"$ENV/bin/python" -m pip install -q torch==2.14.1 torchvision==0.29.1 --index-url https://download.pytorch.org/whl/cu130
"$ENV/bin/python" -m pip install "git+https://github.com/apple-aiml-research/ml-depth-pro-2"
"$ENV/bin/python" -m pip install -q scipy paho-mqtt
"$ENV/bin/python" - <<PY
import torch, depth_pro_2
print("torch", torch.__version__, "cuda", torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else "")
print("depth_pro_2", depth_pro_2.__file__)
PY
echo SETUP_DONE
