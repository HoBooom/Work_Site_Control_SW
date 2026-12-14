#!/bin/bash
cd ~/welding-hitl
export HF_HUB_OFFLINE=1
~/env_cosmos/bin/python -u reality/exp/wm_cosmos.py data/wm/s1 data/wm/cosmos --rings far,high --variants true,zero > data/wm/cosmos-full.log 2>&1
~/env_cosmos/bin/python -u reality/exp/wm_cosmos.py data/wm/s1 data/wm/cosmos-fw --rings far,high --variants true --conv framewise > data/wm/cosmos-fw.log 2>&1
export PATH=$HOME/env_depth/bin:/usr/local/cuda/bin:$PATH
python -u reality/exp/wm_bench.py data/wm/bench-cosmos data/scans/scan-spider-1-20261209-184019-1 data/scans/scan-spider-1-20261208-223144-6 \
  --pred cosmos=data/wm/cosmos/true --pred cosmos_zero=data/wm/cosmos/zero --pred cosmos_fw=data/wm/cosmos-fw/true > data/wm/bench-cosmos.log 2>&1
echo FULL_DONE > data/wm/full-done.txt
