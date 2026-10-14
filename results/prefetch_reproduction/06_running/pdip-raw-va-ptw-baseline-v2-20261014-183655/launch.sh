#!/usr/bin/env bash
set -euo pipefail
cd /data1/GB/gem5
/data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/formal --expected-runs 11 --jobs 16 --interval 30 --wall-timeout 86400 -- env PDIP_REPO_ROOT=/data1/GB/gem5 python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/runtime/util/prefetch_reproduction/plots/01_baseline/prepare_pdip_raw_va.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655 --action formal
