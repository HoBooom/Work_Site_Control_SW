#!/usr/bin/env bash
set -u
cd ~/welding-hitl
OUT=~/dp2/sweep_real; rm -f $OUT/done2
PY=~/env_depth/bin/python
export PATH="$HOME/env_depth/bin:/usr/local/cuda/bin:$PATH"
mv $OUT/sweep.log $OUT/sweep-recal.log; mv $OUT/sweep.json $OUT/sweep-recal.json
t0=$(date +%s.%N)
$PY -u reality/world.py --replay data/scans/scan-spider-1-20261210-204335-1 --depth recon --cache --looks none --out $OUT/sweep.json > $OUT/sweep.log 2>&1
echo "sweep-norecal $(echo "$(date +%s.%N) - $t0" | bc)" >> $OUT/times.txt
echo done > $OUT/done2
