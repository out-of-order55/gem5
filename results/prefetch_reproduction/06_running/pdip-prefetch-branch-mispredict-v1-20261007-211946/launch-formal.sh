#!/bin/sh
set -eu
cd /data1/GB/gem5
args=""
if [ "${PDIP_DRY_RUN:-0}" = 1 ]; then
  args="--dry-run"
fi
exec python3 util/prefetch_reproduction/run_prefetchers.py $args \
  --config pdip \
  --workload verilator \
  --workload kafka.final \
  --workload benchbase-tpcc2.no_security_features \
  --workload tomcat.dacapo-new \
  --workload benchbase-ycsb \
  --workload benchbase-twitter \
  --workload benchbase-voter \
  --workload benchbase-smallbank \
  --workload benchbase-tatp \
  --workload benchbase-sibench \
  --workload benchbase-noop \
  --quick-points /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/quick-points.csv \
  --pdip-profile baseline \
  --pdip-key-mode unified-trigger \
  --btb-entries 8192 \
  --victim-btb-entries 0 \
  --warmup-insts 10000000 \
  --measurement-insts 100000000 \
  --jobs 16 \
  --timeout 86400 \
  --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/formal
