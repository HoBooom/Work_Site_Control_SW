#!/bin/bash
cd ~/src/fixer_exp/models/fixer
for f in README.md base/tokenizer_fast.pth base/model_fast_tokenizer.pt pretrained/pretrained_fixer.pkl; do
  mkdir -p "$(dirname $f)"
  curl -sSL -C - --retry 5 -o "$f" "https://huggingface.co/nvidia/Fixer/resolve/main/$f" || echo "FAIL $f"
done
echo DL_DONE
