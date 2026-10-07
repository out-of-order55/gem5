#!/bin/sh
set -eu
exp_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
arm=${1:?legacy-crft or crft or pdip required}
mode=${2:?smoke or formal required}
case "$arm" in legacy-crft|crft|pdip) ;; *) exit 2 ;; esac
case "$mode" in smoke|formal) ;; *) exit 2 ;; esac
cd /data1/GB/gem5
(cd "$exp_dir/binary" && sha256sum -c SHA256SUMS)
config="$exp_dir/configuration"
if [ "$arm" = legacy-crft ]; then
    config="$exp_dir/configuration-legacy"
fi
(cd "$config" && sha256sum -c SHA256SUMS)
out="$exp_dir/$mode/$arm/benchbase-tpcc2.no_security_features/simpoint-2"
test ! -e "$out"
mkdir -p "$out"
if [ "$mode" = smoke ]; then
    set -- --test-insts 100000
else
    set -- --warmup-insts 1000000 --measurement-insts 1000000
fi
if [ "$arm" = pdip ]; then
    set -- "$@" --pdip --pdip-key-mode unified-trigger
else
    set -- "$@" --crft --fdp
fi
/usr/bin/time -v -o "$out/time.txt" timeout 24000 \
    "$exp_dir/binary/gem5.fast" --outdir="$out" \
    "$config/svr-simpoint-run-x86.py" \
    --workload benchbase-tpcc --sid 2 \
    --kernel /data1/GB/gem5-svr-bench/wkdir/amd64-java/kernel \
    --disk /data1/GB/gem5-svr-bench/wkdir/amd64-java/disk.img \
    --checkpoint-dir /data1/GB/gem5-svr-bench/results/amd64-java/simpoint-checkpoints \
    --simpoint-dir /data1/GB/gem5-svr-bench/results/amd64-java/simpoint-clusters \
    --btb-entries 8192 "$@" > "$out/gem5.log" 2>&1
