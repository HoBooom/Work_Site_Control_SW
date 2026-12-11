#!/bin/bash
# try the real transformer_engine on ARM64 (only to check the pure-torch stand-ins against it)
cd ~/src/fixer_exp
mkdir -p te_real
export PATH=/usr/local/cuda/bin:$HOME/env_fixer/bin:$PATH
export CUDA_HOME=/usr/local/cuda CUDA_PATH=/usr/local/cuda
echo "== core"; ~/env_fixer/bin/pip install --no-deps --target te_real transformer_engine==2.21.0 transformer_engine_cu13==2.21.0 2>&1 | tail -3
echo "== torch ext"; PYTHONPATH=$HOME/src/fixer_exp/te_real ~/env_fixer/bin/pip install --no-deps --no-build-isolation --target te_real transformer_engine_torch==2.21.0 2>&1 | tail -40
echo BUILD_TE_DONE
