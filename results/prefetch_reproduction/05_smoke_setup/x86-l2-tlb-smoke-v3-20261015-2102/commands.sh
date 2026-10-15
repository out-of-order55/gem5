#!/usr/bin/env bash
set -euo pipefail
cd /data1/GB/gem5
out="${1:-/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/x86-l2-tlb-smoke-v3-20261015-2102}"
if [[ -e "$out/timing8" ]]; then
    echo 'Use a fresh timestamped output directory with its completed EXPERIMENT.md.' >&2
    exit 1
fi
[[ -f "$out/EXPERIMENT.md" ]]
script=util/prefetch_reproduction/plots/05_smoke_setup/x86_l2_tlb_smoke.py
timeout 120s build/X86/gem5.fast --outdir="$out/timing8" "$script" --latency 8 --checkpoint > "$out/timing8.log" 2>&1
timeout 120s build/X86/gem5.fast --outdir="$out/timing0" "$script" --latency 0 > "$out/timing0.log" 2>&1
timeout 120s build/X86/gem5.fast --outdir="$out/restore" "$script" --latency 8 --restore "$out/timing8/checkpoint" > "$out/restore.log" 2>&1
python3 util/prefetch_reproduction/plots/05_smoke_setup/prepare_x86_l2_legacy.py --input "$out/timing8/checkpoint" --output "$out/legacy-checkpoint"
timeout 120s build/X86/gem5.fast --outdir="$out/legacy" "$script" --latency 8 --restore "$out/legacy-checkpoint" --legacy > "$out/legacy.log" 2>&1
for case in timing8 timing0 restore legacy; do
    cp "$out/$case.log" "$out/$case/gem5.log"
done
bash "$(dirname "$0")/se-commands.sh" "$out"
python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_x86_l2_tlb.py --out "$out"
