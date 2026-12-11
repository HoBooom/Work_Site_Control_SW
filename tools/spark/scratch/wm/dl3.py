import time
from huggingface_hub import snapshot_download
t=time.time()
p=snapshot_download("Wan-AI/Wan2.1-T2V-1.3B-Diffusers",local_dir="weights/Wan2.1-T2V-1.3B-Diffusers",max_workers=4)
print("DONE wan21t2v",p,int(time.time()-t),flush=True)
