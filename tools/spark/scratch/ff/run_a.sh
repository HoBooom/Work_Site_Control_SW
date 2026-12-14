#!/bin/bash
# Experiment A, in order, one GPU job at a time; logs the other GPU users before each timed step.
L=~/src/logs/run_a.log
D=~/welding-hitl/data/chase/s6
who() { echo "== $1 $(date +%H:%M:%S) gpu_util=$(nvidia-smi --query-gpu=utilization.gpu --format=csv,noheader) apps: $(nvidia-smi --query-compute-apps=pid,name,used_memory --format=csv,noheader | tr '\n' ';')" >> $L; }
export PATH=$HOME/env_ff/bin:$HOME/env_depth/bin:/usr/local/cuda/bin:$PATH
who resplat-timing
(cd ~/src/ff && ~/env_ff/bin/python -W ignore resplat_infer.py --data $D --out /tmp/resplat-timing.npz --configs 10:0.01:200,10:0.01:200,10:0.01:200 --stats $D/ff/resplat-ring.timing.json 2>&1 | tr '\r' '\n' | grep "^{\|model load" >> $L)
who resplat-timing-end
export PATH=$HOME/env_depth/bin:/usr/local/cuda/bin:$PATH
cd ~/welding-hitl
S=data/scans/scan-spider-1-20261208-223144-6
who chase_ff
python -u reality/exp/chase_ff.py $S --cond ring --init-npz data/chase/s6/ff/resplat-ring.npz --out data/chase/s6/ff/resplat-ring.json >> $L 2>&1
who chase_ff-cap150k
python -u reality/exp/chase_ff.py $S --cond ring --init-npz data/chase/s6/ff/resplat-ring.npz --cap 150000 --out data/chase/s6/ff/resplat-ring-cap150k.json >> $L 2>&1
who fig
python -u ~/src/ff/fig_ff.py $S --init-npz data/chase/s6/ff/resplat-ring.npz --model ReSplat --out reality/docs/img/v6/41-ff-held.jpg --stats data/chase/s6/ff/fig-ff.json >> $L 2>&1
who end
echo ALL_DONE >> $L
