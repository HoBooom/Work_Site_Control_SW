#!/usr/bin/env bash
# 짧게 다시 둘러보기 실험: 한 둘러보기에서 줄을 덜어 내고 지도를 다시 만든다
set -u
cd ~/welding-hitl
SCAN=${1:-scan-spider-1-20261210-175355-1}
OUT=~/dp2/sub/$SCAN; mkdir -p $OUT data/scans_sub
PY=~/env_depth/bin/python
export PATH="$HOME/env_depth/bin:/usr/local/cuda/bin:$PATH"
run() { # 이름 폴더
  local t0=$(date +%s.%N)
  $PY -u reality/world.py --replay "$2" --depth recon --cache --looks none --out $OUT/$1.json > $OUT/$1.log 2>&1
  echo "$1 $(echo "$(date +%s.%N) - $t0" | bc)" >> $OUT/times.txt
}
: > $OUT/times.txt
run full data/scans/$SCAN            # 시점별 모델 결과(cache)를 만든다
run full2 data/scans/$SCAN           # cache가 있을 때(둘러보는 동안 뒤에서 끝낸 것과 같다)
for spec in "near:near:1" "nearmid:near,mid:1" "nearfar:near,far:1" "near10:near:2" "mid:mid:1" "all30:near,mid,far:2"; do
  IFS=: read name rings step <<< "$spec"
  $PY ~/dp2/subset.py data/scans/$SCAN data/scans_sub/$SCAN-$name $rings $step >> $OUT/times.txt
  run $name data/scans_sub/$SCAN-$name
done
echo done >> $OUT/times.txt
