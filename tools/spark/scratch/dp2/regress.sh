#!/usr/bin/env bash
cd ~/welding-hitl
rm -f data/rewatch_eval_t/*/result.json data/rewatch_eval_t_dp2b/*/result.json ~/dp2/regress.done
~/env_depth/bin/python /tmp/reality_head/eval_rewatch.py --depth cache --scans ~/welding-hitl/data/scans --out ~/welding-hitl/data/rewatch_eval_head > ~/dp2/rewatch_head.log 2>&1
~/env_depth/bin/python reality/exp/eval_rewatch.py --depth cache --out data/rewatch_eval_t > ~/dp2/rewatch_t_ma.log 2>&1
~/env_depth/bin/python reality/exp/eval_rewatch.py --depth cache --fov 50.8 --out data/rewatch_eval_t_dp2b > ~/dp2/rewatch_t_b.log 2>&1
echo done > ~/dp2/regress.done
