#!/bin/sh
set -eu
python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/runtime/check_result.py
exec python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/runtime/validate_mshr_trace.py --db /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/formal/benchbase-twitter/pdip/simpoint-3/mshr-trace.core1.sqlite --stats /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/formal/benchbase-twitter/pdip/simpoint-3/stats.txt --prefix board.cache_hierarchy.l1icaches1 --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/analysis
