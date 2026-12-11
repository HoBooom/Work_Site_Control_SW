#!/usr/bin/env bash
# 바라보는 점을 넓이 중심으로 고친 코드로 다시(캐시 있음)
set -u
cd ~/welding-hitl
SCAN=scan-spider-1-20261210-175355-1
OUT=~/dp2/blur/$SCAN/fix; mkdir -p $OUT
PY=~/env_depth/bin/python
export PATH="$HOME/env_depth/bin:/usr/local/cuda/bin:$PATH"
rm -f $OUT/done
for e in 0 10 20 33; do
  t0=$(date +%s.%N)
  $PY -u reality/world.py --replay data/scans_blur/$SCAN-e$e --depth recon --cache --save-dir data/scans_blur_out/e$e --looks none --out $OUT/e$e.json > $OUT/e$e.log 2>&1
  echo "e$e $(echo "$(date +%s.%N) - $t0" | bc)" >> $OUT/times.txt
done
echo done > $OUT/done
