#!/bin/sh
set -eu
cd /data1/GB/gem5
PDIP_RUN=results/prefetch_reproduction/06_running/pdip-buffered-refill-pair-v1-20261011-233254
for arm in t0 buffer-on; do
  util/prefetch_reproduction/run_experiment.sh run \
    --out "$PDIP_RUN/$arm" --expected-runs 11 --jobs 16 \
    --interval 30 --wall-timeout 604800 -- \
    python3 "$PDIP_RUN/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_pdip_buffered_refill_arm.py" \
    --root "$PDIP_RUN" --arm "$arm" --jobs 16 --timeout 24000 || exit "$?"
done
