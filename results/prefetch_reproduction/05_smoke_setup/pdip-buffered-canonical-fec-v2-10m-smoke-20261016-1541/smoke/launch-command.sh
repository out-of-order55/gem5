#!/bin/sh
set -eu
exec env PYTHONPATH=/data1/GB/gem5/util/prefetch_reproduction python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-canonical-fec-v2-10m-smoke-20261016-1541/run_smoke.py
