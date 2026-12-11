#!/usr/bin/env bash
# 실물: 서서 찍은 둘러보기와 지나며 찍은 둘러보기를 같은 코드로 다시 계산(ADR 0032)
set -u
cd ~/welding-hitl
OUT=~/dp2/sweep_real; mkdir -p $OUT; rm -f $OUT/done; : > $OUT/times.txt
PY=~/env_depth/bin/python
export PATH="$HOME/env_depth/bin:/usr/local/cuda/bin:$PATH"
run() { # 이름 scan_id [환경]
  t0=$(date +%s.%N)
  env ${3:-X=1} $PY -u reality/world.py --replay data/scans/$2 --depth recon --cache --looks none --out $OUT/$1.json > $OUT/$1.log 2>&1
  echo "$1 $(echo "$(date +%s.%N) - $t0" | bc)" >> $OUT/times.txt
}
run stop scan-spider-1-20261210-203416-1
run sweep scan-spider-1-20261210-204335-1
run sweep-nofix scan-spider-1-20261210-204335-1 WORLD_TIME_FIX=0
echo done > $OUT/done
