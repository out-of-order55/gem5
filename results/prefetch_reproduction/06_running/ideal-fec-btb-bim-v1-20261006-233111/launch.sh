#!/usr/bin/env bash
set -euo pipefail
cd /data1/GB/gem5
export IDEAL_FEC_BTB_ROOT=/data1/GB/gem5
exec python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/runtime/util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-bim-v1-20261006-233111
