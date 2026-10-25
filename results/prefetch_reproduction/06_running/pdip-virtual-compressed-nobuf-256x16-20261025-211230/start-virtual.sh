#!/bin/sh
set -eu
cd /data1/GB/gem5
exec bash /data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-compressed-nobuf-256x16-20261025-211230 --expected-runs 11 --jobs 16 --wall-timeout 28800 -- python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-compressed-nobuf-256x16-20261025-211230/runtime/run_pdip_virtual_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-compressed-nobuf-256x16-20261025-211230 --jobs 16
