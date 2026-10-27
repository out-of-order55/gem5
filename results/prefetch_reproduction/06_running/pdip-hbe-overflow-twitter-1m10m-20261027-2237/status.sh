#!/bin/sh
set -eu
cd /data1/GB/gem5
exec bash /data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh status \
  --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-hbe-overflow-twitter-1m10m-20261027-2237 --follow
