#!/bin/sh
set -eu
ROOT=/data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105
if [ -e "$ROOT/formal/run-status.json" ]; then
  echo "Run already recorded; inspect with run_experiment.sh status before another launch." >&2
  exit 1
fi
nohup /bin/sh "$ROOT/launch.sh" > "$ROOT/launch-console.log" 2>&1 < /dev/null &
TASK_WRAPPER_PID=$!
printf '%s
' "$TASK_WRAPPER_PID" > "$ROOT/wrapper.pid"
printf 'Wrapper PID: %s
' "$TASK_WRAPPER_PID"
printf 'Log: %s/launch-console.log
' "$ROOT"
