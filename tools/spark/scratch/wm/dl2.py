import time
from huggingface_hub import hf_hub_download, snapshot_download
t=time.time()
p=hf_hub_download("Wan-AI/Wan2.2-TI2V-5B","Wan2.2_VAE.pth",revision="921dbaf3f1674a56f47e83fb80a34bac8a8f203e",local_dir="weights/Wan2.2-VAE")
print("DONE wan22vae",p,int(time.time()-t),flush=True)
t=time.time()
p=snapshot_download("Wan-AI/Wan2.1-T2V-1.3B-Diffusers",local_dir="weights/Wan2.1-T2V-1.3B-Diffusers")
print("DONE wan21t2v",p,int(time.time()-t),flush=True)
