#!/bin/sh
set -eu
cd /data1/GB/gem5
exec bash /data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-baseline-vs-virtual-11workloads-1m10m-j22-20261023-130434-utc --expected-runs 22 --jobs 22 --wall-timeout 28800 -- python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-baseline-vs-virtual-11workloads-1m10m-j22-20261023-130434-utc/runtime/run_pdip_virtual_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-baseline-vs-virtual-11workloads-1m10m-j22-20261023-130434-utc --jobs 22
