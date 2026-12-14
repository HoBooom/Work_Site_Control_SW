#!/usr/bin/env bash
# 줄 단위 셔터 + 번짐을 실물 둘러보기에 입혀 다시 계산(ADR 0032)
set -u
cd ~/welding-hitl
SCAN=scan-spider-1-20261210-175355-1
OUT=~/dp2/blur/$SCAN/rs; mkdir -p $OUT
PY=~/env_depth/bin/python
export PATH="$HOME/env_depth/bin:/usr/local/cuda/bin:$PATH"
rm -f $OUT/done; : > $OUT/times.txt
ln -sf ../fix/e0.log $OUT/e0.log; ln -sf ../fix/e0.json $OUT/e0.json
for spec in "r16e10:16:10" "r33e20:33:20"; do
  IFS=: read n r e <<< "$spec"
  $PY reality/exp/sweep_blur.py data/scans/$SCAN data/scans_blur/$SCAN-$n --exposure-ms $e --rolling-ms $r >> $OUT/times.txt 2>&1
  SD=data/scans_blur_out/$n; rm -rf $SD; mkdir -p $SD/$SCAN
  cp data/scans/$SCAN/look.jpg data/scans/$SCAN/look.json $SD/$SCAN/ 2>/dev/null
  $PY -u reality/world.py --replay data/scans_blur/$SCAN-$n --depth recon --cache --save-dir $SD --looks none --out $OUT/$n.json > $OUT/$n.log 2>&1
done
echo done > $OUT/done
