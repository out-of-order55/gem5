#!/usr/bin/env bash
set -euo pipefail
repo=/data1/GB/gem5
root=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
cd "$repo"
for case_name in fdip pdip crft crft-reset pdip-nosnoop crft-standalone; do
    extra=()
    case "$case_name" in
        crft-reset) extra=(--reset-tick 100000000) ;;
        pdip-nosnoop) extra=(--no-snoop) ;;
        crft-standalone) extra=(--standalone) ;;
    esac
    test ! -e "$root/se-$case_name"
    timeout --foreground 120s "$root/binary/gem5.fast" \
        --outdir="$root/se-$case_name" \
        "$root/runtime/prefetch_metrics_v2_smoke.py" \
        --binary "$root/binary/nested-calls" --arm "${case_name%%-*}" \
        "${extra[@]}" > "$root/se-$case_name.log" 2>&1
done
for workload in verilator benchbase-tpcc2.no_security_features; do
    label=verilator
    if [[ "$workload" != verilator ]]; then label=tpcc2; fi
    test ! -e "$root/fs-$label"
    env PDIP_REPO_ROOT="$repo" SERVER_WORKLOAD_ROOT=/data2/cpu_workload/gem5/server_workload \
        PDIP_GEM5_BIN="$root/binary/gem5.fast" \
        PDIP_GEM5_CONFIG="$root/configuration/svr-simpoint-run-x86.py" \
        python3 "$root/runtime/run_prefetchers.py" \
        --config fdip --config pdip --config crft --workload "$workload" \
        --quick-points "$root/quick-points.csv" --jobs 16 --timeout 600 \
        --test-insts 1000000 --out "$root/fs-$label" > "$root/fs-$label.log" 2>&1
done
bash "$root/check-smoke.sh"
