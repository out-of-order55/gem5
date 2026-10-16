#!/bin/sh
set -eu
exec python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-candidate-1m10m-20261016-173033/code/run_pdip_buffered_return_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-candidate-1m10m-20261016-173033 --jobs 16 --timeout 3600
