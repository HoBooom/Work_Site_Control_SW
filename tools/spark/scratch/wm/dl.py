import os, sys, time
os.environ.setdefault("HF_HOME", os.path.expanduser("~/src/wm/hf"))
from huggingface_hub import snapshot_download
W = os.path.expanduser("~/src/wm/weights")
jobs = [
    ("nvidia/Cosmos3-Edge", None),
    ("nvidia/Cosmos3-Nano-Sim-Transfer", None),
    ("nvidia/ArtiFixer", ["artifixer-1.3b.pt", "config.json", "README.md", "licenses/*", "SHA256SUMS"]),
    ("kvuong2711/fix-anything", None),
    ("Wan-AI/Wan2.1-I2V-14B-480P", None),
    ("Yuppie1204/NeoVerse", None),
]
for repo, pat in jobs:
    t = time.time()
    d = os.path.join(W, repo.split("/")[1])
    for attempt in range(5):
        try:
            snapshot_download(repo, local_dir=d, allow_patterns=pat, max_workers=8)
            break
        except Exception as e:
            print("retry", repo, attempt, repr(e)[:200], flush=True); time.sleep(20)
    sz = sum(os.path.getsize(os.path.join(a, f)) for a, _, fs in os.walk(d) for f in fs) / 1e9
    print("DONE", repo, f"{sz:.2f}GB", f"{time.time()-t:.0f}s", flush=True)
print("ALL_DONE", flush=True)
