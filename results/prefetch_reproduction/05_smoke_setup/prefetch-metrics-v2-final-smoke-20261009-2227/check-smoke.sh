#!/usr/bin/env bash
set -euo pipefail
repo=/data1/GB/gem5
root=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
cases=()
for case_name in fdip pdip crft crft-reset pdip-nosnoop crft-standalone; do
    cases+=(--run-dir "$root/se-$case_name")
done
for arm in fdip pdip crft; do
    cases+=(--run-dir "$root/fs-verilator/verilator/$arm/simpoint-0")
    cases+=(--run-dir "$root/fs-tpcc2/benchbase-tpcc2.no_security_features/$arm/simpoint-2")
done
python3 "$repo/util/prefetch_reproduction/plots/05_smoke_setup/validate_prefetch_metrics_v2.py" \
    "${cases[@]}" --out "$root/analysis"
