#!/bin/bash
# 손으로 막대기 끝을 점에 대 놓고 부르면 그 순간의 사진 + 관절 각을 한 점으로 남긴다(2026-12-12).
#   bash teach_one.sh <폴더> <코너>     → <폴더>/points.jsonl 에 한 줄, 사진은 camera-snaps/<시각>-teach-<코너>-NN.jpg
D="$1"; C="$2"; B=innoworks/ship-block/spider-up
mkdir -p "$D"; K=$(cat "$D/points.jsonl" 2>/dev/null | wc -l); SID=$(printf "teach-%s-%02d" "$C" "$K")
Q=$(timeout 5 mosquitto_sub -h localhost -t $B/arm/servo_state -C 1 -W 4 & sleep 0.3; mosquitto_pub -h localhost -q 1 -t $B/arm/servo -m '{"id": 5, "torque": false}'; wait)
mosquitto_pub -h localhost -q 1 -t $B/arm/camera -m "{\"exposure\": \"auto\", \"snap_id\": \"$SID\", \"settle_s\": 0.3}"
sleep 2
F=$(ls -t ~/scan-upper-view/data/robot/camera-snaps/*"$SID".jpg 2>/dev/null | head -1)
python3 - "$D" "$K" "$SID" "$F" "$Q" <<'PY'
import json, sys, time
d, k, sid, f, q = sys.argv[1:]
q = json.loads(q)["joints_deg"]
row = {"k": int(k), "t": int(time.time() * 1000), "q": [round(v, 2) for v in q], "snap": sid, "file": f}
open(d + "/points.jsonl", "a").write(json.dumps(row) + "\n")
print("점 %s %s %s" % (k, row["q"], f.split("/")[-1] if f else "사진 없음"))
PY
