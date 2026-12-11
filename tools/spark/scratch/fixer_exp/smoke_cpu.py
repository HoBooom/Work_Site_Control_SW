import sys, os, time, torch
sys.path.insert(0, os.path.expanduser("~/src/fixer_exp/Difix3D/src"))
from pipeline_difix import DifixPipeline
from PIL import Image
t=time.time()
pipe = DifixPipeline.from_pretrained(os.path.expanduser("~/src/fixer_exp/models/difix_ref"), trust_remote_code=True)
print("loaded", time.time()-t, type(pipe.unet), type(pipe.vae))
x = Image.open(os.path.expanduser("~/src/fixer_exp/Difix3D/assets/example_input.png")).convert("RGB").resize((256,160))
r = Image.open(os.path.expanduser("~/src/fixer_exp/Difix3D/assets/example_ref.png")).convert("RGB").resize((256,160))
y = pipe("remove degradation", image=x, ref_image=r, num_inference_steps=1, timesteps=[199], guidance_scale=0.0).images[0]
print("with ref ok", y.size)
try:
    y = pipe("remove degradation", image=x, num_inference_steps=1, timesteps=[199], guidance_scale=0.0).images[0]
    print("no ref ok", y.size)
except Exception as e:
    print("no ref failed:", type(e).__name__, str(e)[:300])
