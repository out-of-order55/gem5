#!/usr/bin/env bash
set -euo pipefail
cd /data1/GB/gem5
python3 util/prefetch_reproduction/plots/03_diagnostics/plot_pdip_redirect_margin_geomean.py --analysis results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/ipc-baseline-comparison-20261012-224345 --out /tmp/pdip-redirect-margin-geomean-recheck-new
