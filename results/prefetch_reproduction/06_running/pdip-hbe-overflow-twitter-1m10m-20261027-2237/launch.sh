#!/bin/sh
set -eu
cd /data1/GB/gem5
exec bash /data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh run \
  --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-hbe-overflow-twitter-1m10m-20261027-2237 \
  --expected-runs 1 --jobs 1 --interval 30 --wall-timeout 14400 -- \
  timeout --foreground 12000 \
  /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-delta34-four-arm-20261027-152820/binary/gem5.fast \
  --outdir=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-hbe-overflow-twitter-1m10m-20261027-2237 \
  /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-delta34-four-arm-20261027-152820/configuration/svr-simpoint-run-x86.py \
  --workload benchbase-twitter --sid 3 \
  --kernel /data2/cpu_workload/gem5/server_workload/kernel/amd64-java/kernel \
  --disk /data2/cpu_workload/gem5/server_workload/disk/amd64-java/disk.img \
  --checkpoint-dir /data2/cpu_workload/gem5/server_workload/checkpoints/simpoint/amd64-java \
  --simpoint-dir /data2/cpu_workload/gem5/server_workload/simpoints/clusters/amd64-java \
  --warmup-insts 1000000 --measurement-insts 10000000 \
  --pdip-table-sets 512 --pdip-table-assoc 8 --ptw-cache-size 32KiB \
  --l2-tlb-entries 1536 --l2-tlb-latency 8 --pdip-training-probability 25 \
  --pdip-key-mode unified-trigger --pdip-source-virtualization --pdip-local-assoc 8 \
  --pdip-mmio-base 0x100000000000 --pdip-target-encoding-payload-bits 60 \
  --no-pdip-target-encoding-usefulness-feedback --btb-entries 8192 --l2-rp lru --pdip \
  --pdip-local-entries 512 --pdip-backing-size 40KiB \
  --pdip-debug-db /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-hbe-overflow-twitter-1m10m-20261027-2237/pdip.sqlite \
  --pdip-debug-mode full --pdip-source-relative-target-encoding \
  --pdip-target-encoding-confidence-bits 2 --pdip-buffered-trigger-training \
  --pdip-buffered-trigger-entries 6 --pdip-buffered-trigger-queue-margin 10 \
  --pdip-row-replacement max-confidence
