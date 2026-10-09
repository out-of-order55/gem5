#!/bin/sh
set -eu
cd /data1/GB/gem5
EXPERIMENT_ROOT=/data1/GB/gem5/results/prefetch_reproduction/06_running/crft-only-11workloads-history-20261009-1128
python3 "$EXPERIMENT_ROOT/runtime/verify_inputs.py" --root "$EXPERIMENT_ROOT"
util/prefetch_reproduction/run_experiment.sh run \
  --out "$EXPERIMENT_ROOT" --expected-runs 11 --jobs 16 \
  --interval 30 --wall-timeout 604800 -- \
  env PDIP_REPO_ROOT=/data1/GB/gem5 \
  PDIP_BENCH_ROOT=/data1/GB/gem5-svr-bench \
  PDIP_CKPT_ROOT=/data1/GB/gem5-svr-bench \
  PDIP_GEM5_BIN="$EXPERIMENT_ROOT/binary/gem5.fast" \
  PDIP_GEM5_CONFIG="$EXPERIMENT_ROOT/configuration/svr-simpoint-run-x86.py" \
  python3 "$EXPERIMENT_ROOT/runtime/run_prefetchers.py" \
  --config crft --checkpoint-kind simpoint \
  --workload verilator --workload kafka.final \
  --workload benchbase-tpcc2.no_security_features --workload tomcat.dacapo-new \
  --workload benchbase-ycsb --workload benchbase-twitter \
  --workload benchbase-voter --workload benchbase-smallbank \
  --workload benchbase-tatp --workload benchbase-sibench --workload benchbase-noop \
  --quick-points "$EXPERIMENT_ROOT/inputs/quick-points.csv" \
  --jobs 16 --timeout 24000 --warmup-insts 10000000 --measurement-insts 100000000 \
  --out "$EXPERIMENT_ROOT/formal"
python3 "$EXPERIMENT_ROOT/runtime/verify_inputs.py" --root "$EXPERIMENT_ROOT"
python3 "$EXPERIMENT_ROOT/runtime/analyze_crft_11workloads.py" --history \
  --root "$EXPERIMENT_ROOT" --out "$EXPERIMENT_ROOT/analysis"
