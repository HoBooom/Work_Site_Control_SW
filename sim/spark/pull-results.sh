#!/usr/bin/env bash
# 맥에서: Spark가 낸 실험 3 결과(작은 JSON)만 가져온다. 모델·기록(수백 MB)은 Spark에 둔다.
#   bash sim/spark/pull-results.sh 사용자@스파크주소 [Spark의 저장소 경로, 기본 ~/welding-hitl]
# 실제 계정·주소는 저장소에 적지 않는다(공개 저장소).
set -euo pipefail
[ $# -ge 1 ] || { sed -n 2,4p "$0"; exit 2; }
src="$1"
remote="${2:-welding-hitl}"
cd "$(dirname "$0")/../.."
mkdir -p sim/results
scp "$src:$remote/sim/results/depth_models.json" "$src:$remote/sim/results/map_depth.json" sim/results/
echo "가져옴: sim/results/depth_models.json, map_depth.json"
python3 - <<'PY'
import json
r = json.load(open("sim/results/depth_models.json"))
print("장당 시간:", json.dumps(r["timing"], ensure_ascii=False))
for t in r["summary"]:
    if t["record"] == "arm" and t["pose"] == "bel":
        v = t["seam_median_mm"]
        print(f"{t['scene']:4s} {t['model']:18s} {t['scale']:5s} 이음선 {v if v is None else round(v, 2)}mm ({t['found']}/{t['scans']})")
PY
