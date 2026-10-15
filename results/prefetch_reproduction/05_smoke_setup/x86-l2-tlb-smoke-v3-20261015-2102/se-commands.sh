#!/usr/bin/env bash
set -euo pipefail
cd /data1/GB/gem5
out="${1:-/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/x86-l2-tlb-smoke-v3-20261015-2102}"
script=util/prefetch_reproduction/plots/05_smoke_setup/x86_l2_tlb_se.py
binary=tests/test-progs/hello/bin/x86/linux/hello
for cpu in timing o3 atomic; do
    timeout 120s build/X86/gem5.fast --outdir="$out/se-$cpu-on" "$script" --binary "$binary" --cpu "$cpu" --entries 32 > "$out/se-$cpu-on.log" 2>&1
    cp "$out/se-$cpu-on.log" "$out/se-$cpu-on/gem5.log"
done
for cpu in timing o3; do
    timeout 120s build/X86/gem5.fast --outdir="$out/se-$cpu-off" "$script" --binary "$binary" --cpu "$cpu" --entries 0 > "$out/se-$cpu-off.log" 2>&1
    cp "$out/se-$cpu-off.log" "$out/se-$cpu-off/gem5.log"
done
timeout 120s build/X86/gem5.fast --outdir="$out/se-o3-prefetch" "$script" --binary "$binary" --cpu o3 --entries 32 --prefetch fdip-pdip > "$out/se-o3-prefetch.log" 2>&1
cp "$out/se-o3-prefetch.log" "$out/se-o3-prefetch/gem5.log"
