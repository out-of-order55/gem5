#!/bin/sh
set -eu
cd /data1/GB/gem5
exec python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-twitter-1m10m-20261015-213902/runtime/util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_compact_mshr.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-twitter-1m10m-20261015-213902
