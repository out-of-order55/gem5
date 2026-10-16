#!/bin/sh
set -eu
cd /data1/GB/gem5
util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-return-11point-1m10m-20261016-164642 --expected-runs 22 --jobs 16 --marker 'end of SimPoint interval' --interval 15 --wall-timeout 14400 -- python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-return-11point-1m10m-20261016-164642/code/run_pdip_buffered_return_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-return-11point-1m10m-20261016-164642 --jobs 16 --timeout 3600
python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-return-11point-1m10m-20261016-164642/code/analyze_pdip_buffered_return_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-return-11point-1m10m-20261016-164642
