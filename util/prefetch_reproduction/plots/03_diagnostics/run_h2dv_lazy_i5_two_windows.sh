#!/usr/bin/env bash
# Two concurrent lazy I5 profiles, sharing the existing eager reward references.
set -euo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
repo_root=$(cd -- "$script_dir/../../../.." && pwd)
results_root=/data1/GB/gem5/results/prefetch_reproduction
jobs_per_profile=16
binary="$repo_root/results/prefetch_reproduction/05_smoke_setup/h2dv-lazy-validated-20261118/binary/gem5.fast"
reference_options=()
out_root=""
dry_run=()
start_options=()
timeout=12000

usage() {
  cat <<'EOF'
Usage: bash run_h2dv_lazy_i5_two_windows.sh [options]
  --jobs-per-profile N  Parallel jobs per profile (default: 16)
  --out DIR             New parent output directory (default: timestamped)
  --binary FILE         Simulator binary (default: original validated lazy binary)
  --allow-reference-binary-mismatch  Reuse old reward scale with a new binary
  --max-snake-start     S1024W18 global warmup and max-first snake initialization
  --timeout SECONDS     Per-workload timeout (default: 12000)
  --dry-run             Prepare both profiles without starting gem5
  -h, --help            Show this help

Runs step50k-warm1k and step100k-warm3k concurrently, 11 online tasks each.
Reuses eager reward references; launches no fixed or Base PDIP simulations.
EOF
}

while (($#)); do
  case "$1" in
    --jobs-per-profile|--out|--binary|--timeout)
      if (($# < 2)); then echo "Missing value for $1" >&2; exit 2; fi
      case "$1" in
        --jobs-per-profile) jobs_per_profile=$2 ;;
        --out) out_root=$2 ;;
        --binary) binary=$2 ;;
        --timeout) timeout=$2 ;;
      esac
      shift 2
      ;;
    --dry-run) dry_run=(--dry-run); shift ;;
    --allow-reference-binary-mismatch) reference_options=(--allow-reference-binary-mismatch); shift ;;
    --max-snake-start) start_options=(--max-snake-start); shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done
if [[ ! "$jobs_per_profile" =~ ^[1-9][0-9]*$ ]] || ((${#jobs_per_profile} > 2)) ||
    ((jobs_per_profile > 16)); then
  echo '--jobs-per-profile must be between 1 and 16 (combined limit: 32)' >&2
  exit 2
fi
if [[ ! "$timeout" =~ ^[1-9][0-9]*$ ]]; then
  echo '--timeout must be a positive integer' >&2
  exit 2
fi
if [[ -z "$out_root" ]]; then
  out_root="$results_root/06_running/h2dv-lazy-I5-two-windows-core1-10m100m-$(date +%Y%m%d-%H%M%S)"
fi
mkdir -- "$out_root"
out_root=$(cd -- "$out_root" && pwd)
cd -- "$repo_root"
echo "Output: $out_root"
echo "Concurrent profiles: 2; jobs per profile: $jobs_per_profile"

pids=()
for variant in step50k-warm1k step100k-warm3k; do
  case "$variant" in
    step50k-warm1k) step=50000; switch_warmup=1000 ;;
    step100k-warm3k) step=100000; switch_warmup=3000 ;;
  esac
  python3 "$script_dir/run_h2dv_ducb.py" \
    --reference-commands "$results_root/06_running/e2dv-bitreverse-20261113-131144/commands.json" \
    --binary "$binary" \
    --workload all \
    --pdip-measurement-core-only \
    --online-only \
    --lazy-claim \
    "${start_options[@]}" \
    --reuse-reference-experiment "$results_root/06_running/h2dv-lazy-vs-eager-I5-core1-10m100m-20261118-144157/eager" \
    "${reference_options[@]}" \
    --selection-modes legacy \
    --reward-mode ipc \
    --step-accesses "$step" \
    --switch-warmup-accesses "$switch_warmup" \
    --gamma 0.990 \
    --exploration 0.010 \
    --ipc-bandwidth-penalty 0.05 \
    --warmup-insts 10000000 \
    --measurement-insts 100000000 \
    --jobs "$jobs_per_profile" \
    --timeout "$timeout" \
    --out "$out_root/$variant" \
    "${dry_run[@]}" >"$out_root/$variant.log" 2>&1 &
  pids+=("$!")
  echo "$variant: PID $!; log $out_root/$variant.log"
done

result=0
for pid in "${pids[@]}"; do
  wait "$pid" || result=$?
done
exit "$result"
