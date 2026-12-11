#!/usr/bin/env bash
set -u
cd ~/welding-hitl
SCAN=${1:-scan-spider-1-20261210-175355-1}
OUT=~/dp2/sub/$SCAN; mkdir -p $OUT data/scans_sub
PY=~/env_depth/bin/python
export PATH="$HOME/env_depth/bin:/usr/local/cuda/bin:$PATH"
run() { local t0=$(date +%s.%N); $PY -u reality/world.py --replay "$2" --depth recon --cache --looks none --out $OUT/$1.json > $OUT/$1.log 2>&1; echo "$1 $(echo "$(date +%s.%N) - $t0" | bc)" >> $OUT/times2.txt; }
: > $OUT/times2.txt
for spec in "nearmid20:near,mid:2" "nearfar20:near,far:2" "midfar20:mid,far:2"; do
  IFS=: read name rings step <<< "$spec"
  $PY ~/dp2/subset.py data/scans/$SCAN data/scans_sub/$SCAN-$name $rings $step >> $OUT/times2.txt
  run $name data/scans_sub/$SCAN-$name
done
echo done >> $OUT/times2.txt
