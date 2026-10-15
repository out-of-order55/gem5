#!/bin/sh
set -eu
cd /data1/GB/gem5
exec /data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014/formal --expected-runs 33 --jobs 16 --interval 30 --wall-timeout 86400 -- python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_l2_tlb_three_arm.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/fdip-pdip-pdipopt-l2tlb1536-ptwoff-20261015-215014 --action formal --jobs 16 --disable-ptw-cache
