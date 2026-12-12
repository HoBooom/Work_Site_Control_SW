#!/usr/bin/env bash
# 움직이며 찍은 번짐을 실물 둘러보기에 입혀 지도를 다시 만든다(ADR 0032). 실행마다 캐시를 따로 둔다(원본 캐시를 읽지 않게)
set -u
cd ~/welding-hitl
SCAN=${1:-scan-spider-1-20261210-175355-1}
OUT=~/dp2/blur/$SCAN; mkdir -p $OUT data/scans_blur
PY=~/env_depth/bin/python
export PATH="$HOME/env_depth/bin:/usr/local/cuda/bin:$PATH"
rm -f $OUT/done; : > $OUT/times.txt
for e in 0 10 20 33; do
  $PY reality/exp/sweep_blur.py data/scans/$SCAN data/scans_blur/$SCAN-e$e --exposure-ms $e >> $OUT/times.txt 2>&1
  SD=data/scans_blur_out/e$e; rm -rf $SD; mkdir -p $SD/$SCAN
  cp data/scans/$SCAN/look.jpg data/scans/$SCAN/look.json $SD/$SCAN/ 2>/dev/null
  t0=$(date +%s.%N)
  $PY -u reality/world.py --replay data/scans_blur/$SCAN-e$e --depth recon --cache --save-dir $SD --looks none --out $OUT/e$e.json > $OUT/e$e.log 2>&1
  echo "e$e $(echo "$(date +%s.%N) - $t0" | bc) cache $(ls $SD/$SCAN/cache 2>/dev/null | wc -l)" >> $OUT/times.txt
done
echo done > $OUT/done
