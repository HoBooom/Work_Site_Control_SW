#!/bin/bash
# install missing pure-python deps of cosmos-predict2 one at a time into the side folder
cd ~/src/fixer_exp
export HF_HOME=~/src/fixer_exp/hf_home
for k in $(seq 1 25); do
  out=$(~/env_fixer/bin/python try_import.py 2>&1)
  mod=$(echo "$out" | grep -oE "No module named '[^']+'" | tail -1 | sed -E "s/No module named '([^'.]+).*/\1/")
  if [ -z "$mod" ]; then echo "$out" | tail -15; break; fi
  case "$mod" in
    cv2) pkg=opencv-python-headless;; PIL) pkg=pillow;; yaml) pkg=pyyaml;; sklearn) pkg=scikit-learn;; av) pkg=av;; nvidia_smi|pynvml) pkg=pynvml;; *) pkg=$mod;;
  esac
  echo "== round $k: missing $mod -> pip install $pkg"
  ~/env_fixer/bin/pip install -q --target fixer_pkgs "$pkg" 2>&1 | grep -v "already exists" | tail -3
done
echo LOOP_DONE
