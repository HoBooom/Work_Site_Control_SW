#!/usr/bin/env bash
# 같은 원본(e0)을 캐시 없이 한 번 더: 실행마다의 흔들림 크기
set -u
cd ~/welding-hitl
SCAN=scan-spider-1-20261210-175355-1
OUT=~/dp2/blur/$SCAN
PY=~/env_depth/bin/python
export PATH="$HOME/env_depth/bin:/usr/local/cuda/bin:$PATH"
rm -f $OUT/done2
for n in e0b e0c; do
  SD=data/scans_blur_out/$n; rm -rf $SD; mkdir -p $SD/$SCAN
  cp data/scans/$SCAN/look.jpg data/scans/$SCAN/look.json $SD/$SCAN/ 2>/dev/null
  $PY -u reality/world.py --replay data/scans_blur/$SCAN-e0 --depth recon --cache --save-dir $SD --looks none --out $OUT/$n.json > $OUT/$n.log 2>&1
done
echo done > $OUT/done2
