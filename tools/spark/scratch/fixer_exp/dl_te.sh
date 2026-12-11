#!/bin/bash
# resume the text encoder download until complete
cd ~/src/fixer_exp/models/difix_ref
want=1361596304
for k in $(seq 1 40); do
  have=$(stat -c %s text_encoder/model.safetensors 2>/dev/null || echo 0)
  [ "$have" -ge "$want" ] && break
  curl -sSL -C - -o text_encoder/model.safetensors "https://huggingface.co/nvidia/difix_ref/resolve/main/text_encoder/model.safetensors" || echo "retry $k"
done
echo TE_DONE $(stat -c %s text_encoder/model.safetensors)
