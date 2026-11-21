#!/usr/bin/env bash
# One shared scheduler: 11 workloads x metadata weights 1/2/4, jobs32 total.
set -euo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
repo_root=$(cd -- "$script_dir/../../../.." && pwd)
binary="$repo_root/results/prefetch_reproduction/05_smoke_setup/h2dv-atd-masks-hit124-validated-20261121-130709/binary/gem5.fast"
reference=/data1/GB/gem5/results/prefetch_reproduction/06_running/e2dv-bitreverse-20261113-131144/commands.json
jobs=32
timeout=12000
out=""
extra=()

usage() {
  cat <<'EOF'
Usage: bash run_h2dv_atd_masks_hit124.sh [options]
  --binary FILE  Simulator binary (default: frozen validated hit124 binary)
  --jobs N       Total concurrency across all 33 tasks (default: 32, max: 32)
  --timeout N    Per-task timeout seconds (default: 12000)
  --out DIR      New output directory (default: timestamped under 06_running)
  --dry-run      Prepare commands without launching gem5
  -h, --help     Show this help

S512W6 warmup/start; 15 candidates; metadata survival masks 6/12/18;
ordinary ATD sees L1 demand misses and demand hits on prefetched lines.
10M warmup / 100M measurement; 100K access windows; 3K switch warmup; PTW off.
EOF
}

while (($#)); do
  case "$1" in
    --binary|--jobs|--timeout|--out)
      if (($# < 2)); then echo "Missing value for $1" >&2; exit 2; fi
      case "$1" in
        --binary) binary=$2 ;;
        --jobs) jobs=$2 ;;
        --timeout) timeout=$2 ;;
        --out) out=$2 ;;
      esac
      shift 2 ;;
    --dry-run) extra=(--dry-run); shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done
if [[ ! "$jobs" =~ ^[1-9][0-9]?$ ]] || ((jobs > 32)); then
  echo '--jobs must be between 1 and 32' >&2; exit 2
fi
if [[ ! "$timeout" =~ ^[1-9][0-9]*$ ]]; then
  echo '--timeout must be positive' >&2; exit 2
fi
if [[ -z "$out" ]]; then
  out="/data1/GB/gem5/results/prefetch_reproduction/06_running/h2dv-atd-masks-v4-S512W6-hit124-100k-core1-10m100m-$(date +%Y%m%d-%H%M%S)"
fi
exec python3 "$script_dir/run_h2dv_ducb.py" \
  --reference-commands "$reference" \
  --binary "$binary" \
  --workload all --pdip-measurement-core-only --online-only --lazy-claim \
  --disable-ptw-cache --atd-weights 1 2 4 --atd-seed 1 \
  --step-accesses 100000 --switch-warmup-accesses 3000 \
  --warmup-insts 10000000 --measurement-insts 100000000 \
  --jobs "$jobs" --timeout "$timeout" --out "$out" "${extra[@]}"
