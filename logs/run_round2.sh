#!/bin/bash
# Round 2 bench launcher: wait for the other session's read-only scan
# (PID 14848, report_ety_suppression.py) to exit, then run the clean
# pragma variants. Max wait 20 min (80 x 15s), then proceed anyway.
cd /d/etylearn || exit 1
i=0
while [ $i -lt 80 ]; do
  if ! powershell -NoProfile -Command "Get-Process -Id 14848 -ErrorAction SilentlyContinue" 2>/dev/null | grep -q python; then
    break
  fi
  sleep 15
  i=$((i+1))
done
echo "run_round2: wait finished after $i polls ($(date)), starting bench"
python -X utf8 logs/full_bench.py --variants combo500k,combo500k_single,combo
