import os, sys
from PIL import Image
out, paths = sys.argv[1], sys.argv[2:]
paths = [os.path.expanduser(p) for p in paths]
W, H, cols = 480, 300, 3
rows = (len(paths) + cols - 1) // cols
w = Image.new("RGB", (W * cols, H * rows), (40, 40, 40))
for k, p in enumerate(paths):
    if os.path.exists(p):
        w.paste(Image.open(p).convert("RGB").resize((W, H), Image.LANCZOS), ((k % cols) * W, (k // cols) * H))
    else:
        print("missing", p)
w.save(os.path.expanduser(out), quality=90)
