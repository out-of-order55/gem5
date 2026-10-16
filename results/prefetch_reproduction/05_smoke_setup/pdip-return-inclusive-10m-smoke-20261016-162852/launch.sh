#!/bin/sh
set -eu
cd /data1/GB/gem5
util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-return-inclusive-10m-smoke-20261016-162852/smoke --expected-runs 2 --jobs 2 --marker "end of short instruction test" --interval 10 --wall-timeout 1800 -- python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-return-inclusive-10m-smoke-20261016-162852/run_smoke.py
