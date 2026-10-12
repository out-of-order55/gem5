#!/bin/sh
set -eu
exec python3 results/prefetch_reproduction/06_running/pdip-buffered-refill-pair-v1-20261011-233254/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_pdip_buffered_refill_arm.py --root results/prefetch_reproduction/06_running/pdip-buffered-refill-pair-v1-20261011-233254 --arm buffer-on --jobs 16 --timeout 24000
