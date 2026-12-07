#!/usr/bin/env bash
# 연구실(Spark)이 현장(MIC)에서 작업 기록을 가져온다(ADR 0014). 한 방향이고, 어느 쪽도 지우지 않는다.
#
#   lab/pull-episodes.sh 사용자@MIC주소 [MIC의 저장 폴더] [받을 폴더]
#   lab/pull-episodes.sh 사용자@MIC주소                       # ~/welding-hitl/data → 이 저장소의 data/episodes
#   lab/pull-episodes.sh 사용자@MIC주소 '~/welding-hitl/data' ~/weld-data/episodes
#   DRY=1 lab/pull-episodes.sh …                                       # 무엇을 가져올지만 본다
#
# 이미 가져온 것은 건너뛴다. 관리자 확인이 나중에 적혀 episode.json이 바뀐 것은 다시 가져온다.
# Spark에서 실행하므로 MIC에는 Spark 접속 정보가 필요 없다. 하루 한 번 돌리면 된다(자동 실행은 아직 없다).
set -eu
src="${1:?사용법: lab/pull-episodes.sh 사용자@MIC주소 [MIC의 저장 폴더] [받을 폴더]}"
remote="${2:-~/welding-hitl/data}"
here="$(cd "$(dirname "$0")/.." && pwd)"
dest="${3:-$here/data/episodes}"
mkdir -p "$dest"
flags=(-a --partial --exclude 'episode.json.tmp' --itemize-changes)
[ "${DRY:-0}" = 1 ] && flags+=(--dry-run)
# 끝의 /: episodes 폴더의 안쪽(날짜 폴더들)을 받을 폴더 안에 둔다
changed="$(rsync "${flags[@]}" "$src:$remote/episodes/" "$dest/" | grep -c 'episode\.json$' || true)"
echo "가져옴: 새로 받거나 바뀐 작업 기록 ${changed}건 → $dest$([ "${DRY:-0}" = 1 ] && echo ' (미리 보기, 받지 않았다)')"
