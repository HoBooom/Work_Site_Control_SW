import os, sys
from PIL import Image
out, cols, paths = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
C = os.path.expanduser("~/welding-hitl/data/chase/s6/fixer/crops/")
S = 400
rows = (len(paths) + cols - 1) // cols
w = Image.new("RGB", (S * cols, S * rows), (40, 40, 40))
for k, p in enumerate(paths):
    if os.path.exists(C + p):
        w.paste(Image.open(C + p).convert("RGB").resize((S, S), Image.LANCZOS), ((k % cols) * S, (k // cols) * S))
    else:
        print("missing", p)
w.save(os.path.expanduser(out), quality=92)
