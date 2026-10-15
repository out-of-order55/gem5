#!/bin/sh
set -eu
cd /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631
sha256sum --check frozen.sha256
python3 runtime/check_inputs.py
if [ -e formal/run-status.json ]; then
 echo "Run already recorded; use monitor.sh" >&2
 exit 1
fi
exec /data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/formal --expected-runs 1 --jobs 16 --interval 30 --wall-timeout 7800 -- env PDIP_REPO_ROOT=/data1/GB/gem5 PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/binary/gem5.fast PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/configuration/svr-simpoint-run-x86.py PDIP_CKPT_ROOT=/data2/cpu_workload/gem5/server_workload python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/runtime/run_prefetchers.py --config pdip --pdip-profile baseline --pdip-key-mode unified-trigger --ptw-cache-size 8KiB --mshr-trace-db --workload benchbase-twitter --quick-points /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/inputs/quick-points.csv --warmup-insts 1000000 --measurement-insts 10000000 --jobs 16 --timeout 7200 --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/formal
