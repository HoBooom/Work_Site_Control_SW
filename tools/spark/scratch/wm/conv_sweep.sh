#!/bin/bash
# 행동 규약 시험: 두 먼 고리 에피소드의 앞 49장(3묶음), 규약 × 대조군
cd ~/welding-hitl
export HF_HUB_OFFLINE=1
P=~/env_cosmos/bin/python
for c in "anchored16" "anchored16 --rot-t" "framewise" "anchored16 --tscale 0.3"; do
  tag=$(echo $c | tr ' ' '_' | tr -d '-')
  $P -u reality/exp/wm_cosmos.py data/wm/s1 data/wm/conv/$tag --rings far --variants true,zero,reverse --limit 49 --conv $c > data/wm/conv-$tag.log 2>&1
done
echo SWEEP_DONE > data/wm/conv-done.txt
