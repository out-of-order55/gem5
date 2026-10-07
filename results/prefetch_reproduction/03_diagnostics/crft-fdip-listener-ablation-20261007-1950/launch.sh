#!/bin/sh
set -eu
exp_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
arm=${1:?guard-on or guard-off required}
mode=${2:?smoke or formal required}
case "$arm" in guard-on|guard-off) ;; *) exit 2 ;; esac
case "$mode" in smoke|formal) ;; *) exit 2 ;; esac
cd /data1/GB/gem5
bin_dir="$exp_dir/binary/$arm"
(cd "$bin_dir" && sha256sum -c SHA256SUMS)
(cd "$exp_dir/configuration" && sha256sum -c SHA256SUMS)
out="$exp_dir/$mode/$arm/benchbase-tpcc2.no_security_features/simpoint-2"
test ! -e "$out"
mkdir -p "$out"
if [ "$mode" = smoke ]; then
    set -- --test-insts 100000
else
    set -- --warmup-insts 1000000 --measurement-insts 1000000
fi
/usr/bin/time -v -o "$out/time.txt" timeout 24000 \
    "$bin_dir/gem5.fast" --outdir="$out" \
    "$exp_dir/configuration/svr-simpoint-run-x86.py" \
    --workload benchbase-tpcc --sid 2 \
    --kernel /data1/GB/gem5-svr-bench/wkdir/amd64-java/kernel \
    --disk /data1/GB/gem5-svr-bench/wkdir/amd64-java/disk.img \
    --checkpoint-dir /data1/GB/gem5-svr-bench/results/amd64-java/simpoint-checkpoints \
    --simpoint-dir /data1/GB/gem5-svr-bench/results/amd64-java/simpoint-clusters \
    --btb-entries 8192 --crft --fdp "$@" > "$out/gem5.log" 2>&1
