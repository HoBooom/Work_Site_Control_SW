#!/bin/bash
# wait until the job that makes the inputs is gone and the folders exist
until ! pgrep -f "reality/exp/devfig_chase|reality/exp/chase_export" > /dev/null && [ -f ~/welding-hitl/data/chase/s6/cams.json ] && [ -d ~/welding-hitl/reality/docs/img/v6/held ] && [ -d ~/welding-hitl/reality/docs/img/v6/chase ]; do sleep 10; done
date
ls ~/welding-hitl/data/chase/s6
ls ~/welding-hitl/reality/docs/img/v6/held | wc -l
ls ~/welding-hitl/reality/docs/img/v6/chase
