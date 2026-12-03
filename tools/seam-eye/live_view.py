"""DGX: ssh로 MIC의 live_spots.py 영상을 받아 창(tkinter)에 띄운다. 창을 닫거나 시간이 끝나면 멈춘다.
    python3 tools/seam-eye/live_view.py 사용자@MIC주소 [초]
"""
import io, struct, subprocess, sys, tkinter as tk
from PIL import Image, ImageTk

host, secs = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "120"
p = subprocess.Popen(["ssh", host, "python3 -u ~/seam-eye/live_spots.py --seconds " + secs], stdout=subprocess.PIPE)
root = tk.Tk(); root.title("MIC 손목 카메라 - 빨간 점 후보"); lab = tk.Label(root); lab.pack()
alive = [True]
root.protocol("WM_DELETE_WINDOW", lambda: alive.__setitem__(0, False))
while alive[0]:
    h = p.stdout.read(4)
    if len(h) < 4:
        break
    data = p.stdout.read(struct.unpack(">I", h)[0])
    ph = ImageTk.PhotoImage(Image.open(io.BytesIO(data)))
    lab.configure(image=ph); lab.image = ph; root.update()
p.terminate()
