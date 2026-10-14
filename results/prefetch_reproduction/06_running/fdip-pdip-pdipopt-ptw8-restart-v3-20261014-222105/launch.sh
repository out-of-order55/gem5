#!/bin/sh
set -eu
/data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/formal --expected-runs 33 --jobs 16 --interval 30 --wall-timeout 86400 -- python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_ptw8_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-ptw8-restart-v3-20261014-222105 --action formal --jobs 16
