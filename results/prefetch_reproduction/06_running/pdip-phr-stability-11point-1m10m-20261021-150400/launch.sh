#!/bin/sh
set -eu
cd /data1/GB/gem5
exec bash util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-stability-11point-1m10m-20261021-150400/formal --expected-runs 11 --jobs 16 --wall-timeout 28800 -- /usr/bin/python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-stability-11point-1m10m-20261021-150400/runtime/run_phr_stability.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-stability-11point-1m10m-20261021-150400 --action run --jobs 16
