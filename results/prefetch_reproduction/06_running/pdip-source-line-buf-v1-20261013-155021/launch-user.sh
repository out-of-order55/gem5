#!/usr/bin/env bash
set -euo pipefail
cd /data1/GB/gem5
exec util/prefetch_reproduction/run_experiment.sh run --out results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/buffer-on --expected-runs 11 --jobs 16 --interval 30 --wall-timeout 604800 -- python3 results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_pdip_buffered_refill_arm.py --root results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021 --arm buffer-on --jobs 16 --timeout 24000
