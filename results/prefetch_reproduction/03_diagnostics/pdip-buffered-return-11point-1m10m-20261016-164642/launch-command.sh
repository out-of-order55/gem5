#!/bin/sh
set -eu
exec python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-return-11point-1m10m-20261016-164642/code/run_pdip_buffered_return_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-return-11point-1m10m-20261016-164642 --jobs 16 --timeout 3600
