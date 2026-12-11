#!/bin/bash
# download nvidia/difix_ref file by file (no auth needed)
cd ~/src/fixer_exp/models/difix_ref
for f in LICENSE.txt NOTICE README.md model_index.json scheduler/scheduler_config.json text_encoder/config.json tokenizer/merges.txt tokenizer/special_tokens_map.json tokenizer/tokenizer_config.json tokenizer/vocab.json unet/config.json unet/unet_2d_condition.py vae/autoencoder_kl.py vae/config.json vae/diffusion_pytorch_model.safetensors text_encoder/model.safetensors unet/diffusion_pytorch_model.safetensors; do
  mkdir -p "$(dirname $f)"
  curl -sSL -C - --retry 5 -o "$f" "https://huggingface.co/nvidia/difix_ref/resolve/main/$f" || echo "FAIL $f"
done
echo DL_DONE
