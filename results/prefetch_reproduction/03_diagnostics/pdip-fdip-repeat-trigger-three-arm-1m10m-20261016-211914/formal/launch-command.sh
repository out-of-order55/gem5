#!/bin/sh
set -eu
exec python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914/code/run_repeat_trigger_matrix.py run --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-fdip-repeat-trigger-three-arm-1m10m-20261016-211914 --jobs 33 --timeout 3600
