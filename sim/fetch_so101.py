"""공식 SO-101 MuJoCo 모델을 받아 sim/vendor/robotstudio_so101/ 에 둔다.

출처: github.com/google-deepmind/mujoco_menagerie 의 robotstudio_so101 (Apache-2.0).
커밋을 고정하고, 받은 파일마다 git blob 해시를 대조한다. 약 18MB.
받은 파일은 저장소에 넣지 않는다(.gitignore).

    uv run --project sim python sim/fetch_so101.py
"""

from __future__ import annotations

import hashlib
import json
import sys
import urllib.request
from pathlib import Path

REPO = "google-deepmind/mujoco_menagerie"
COMMIT = "79a68d43c43bf2a2b281495be4c0fe7759506db2"
FOLDER = "robotstudio_so101"
SKIP = {"so101.png"}  # 소개 그림. 모델에 쓰이지 않는다
DEST = Path(__file__).resolve().parent / "vendor" / FOLDER
AGENT = {"User-Agent": "so101-model-fetch"}


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=120) as r:
        return r.read()


def blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def main() -> int:
    tree = json.loads(get(f"https://api.github.com/repos/{REPO}/git/trees/{COMMIT}?recursive=1"))
    if tree.get("truncated"):
        print("파일 목록이 잘렸다. 중단.", file=sys.stderr)
        return 1
    files = [
        e for e in tree["tree"]
        if e["type"] == "blob" and e["path"].startswith(FOLDER + "/") and Path(e["path"]).name not in SKIP
    ]
    total = 0
    for e in files:
        rel = Path(e["path"]).relative_to(FOLDER)
        out = DEST / rel
        if out.exists() and blob_sha(out.read_bytes()) == e["sha"]:
            total += e["size"]
            continue
        data = get(f"https://raw.githubusercontent.com/{REPO}/{COMMIT}/{e['path']}")
        if blob_sha(data) != e["sha"]:
            print(f"해시 불일치: {e['path']}", file=sys.stderr)
            return 1
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        total += len(data)
        print(f"{len(data):>9}  {rel}")
    (DEST / "SOURCE.txt").write_text(f"{REPO} @ {COMMIT} / {FOLDER}\n", encoding="utf-8")
    print(f"파일 {len(files)}개, {total / 1e6:.1f} MB → {DEST}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
