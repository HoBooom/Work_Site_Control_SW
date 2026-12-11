#!/usr/bin/env bash
# 채우기 모델을 바꾼 둘러보기(data/scans_fill/<variant>/<scan>)를 다시 계산해 한 브로커에 world·world/photo·world/splat으로 낸다(비교 화면용)
set -u
cd ~/welding-hitl
export PATH="$HOME/env_depth/bin:/usr/local/cuda/bin:$PATH"
V=$1; SCAN=$2; BROKER=$3
t0=$(date +%s.%N)
~/env_depth/bin/python -u reality/world.py --replay data/scans_fill/$V/$SCAN --depth recon --cache --looks photo,splat --broker $BROKER --publish --out ~/dp2/pub_$V.json > ~/dp2/pub_$V.log 2>&1
echo "$V $(echo "$(date +%s.%N) - $t0" | bc)" > ~/dp2/pub_$V.done
