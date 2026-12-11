import sys, os, time, torch
sys.path.insert(0, os.path.expanduser("~/src/fixer_exp/Difix3D/src"))
from pipeline_difix import DifixPipeline
from PIL import Image
t = time.time()
pipe = DifixPipeline.from_pretrained(os.path.expanduser("~/src/fixer_exp/models/difix_ref"))
pipe.to("cuda"); pipe.set_progress_bar_config(disable=True); torch.cuda.synchronize()
print("load", round(time.time() - t, 2), pipe.unet.dtype)
S6 = os.path.expanduser("~/welding-hitl/data/chase/s6/images")
x = Image.open(f"{S6}/010.jpg").convert("RGB"); r = Image.open(f"{S6}/011.jpg").convert("RGB")
print(x.size)
for i in range(6):
    torch.cuda.synchronize(); t = time.perf_counter()
    y = pipe("remove degradation", image=x, ref_image=r, num_inference_steps=1, timesteps=[199], guidance_scale=0.0).images[0]
    torch.cuda.synchronize(); print(i, round(time.perf_counter() - t, 3), y.size)
print("peak GB", round(torch.cuda.max_memory_allocated() / 2**30, 2))
os.makedirs(os.path.expanduser("~/src/fixer_exp/smoke"), exist_ok=True)
w = Image.new("RGB", (1920, 600)); w.paste(x, (0, 0)); w.paste(y, (960, 0)); w.save(os.path.expanduser("~/src/fixer_exp/smoke/difix-real010.jpg"), quality=85)
