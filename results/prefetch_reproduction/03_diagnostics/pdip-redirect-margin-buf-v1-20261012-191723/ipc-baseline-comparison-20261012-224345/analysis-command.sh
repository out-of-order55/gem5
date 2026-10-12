#!/usr/bin/env bash
set -euo pipefail
cd /data1/GB/gem5
python3 util/prefetch_reproduction/plots/03_diagnostics/compare_pdip_redirect_margin_ipc.py --registry results/prefetch_reproduction/01_baseline/registry/fdip-pdip-unified-nosql-11workload-20261008-160802.json --baseline-root results/prefetch_reproduction/01_baseline/fdip-pdip-unified-nosql-11workload-20261008-160802 --buf-root results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723 --buf-analysis results/prefetch_reproduction/03_diagnostics/pdip-redirect-margin-buf-v1-20261012-191723/analysis-v2-20261012-220721 --out /tmp/pdip-redirect-margin-ipc-baseline-recheck-new
