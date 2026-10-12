#!/bin/sh
set -eu
resume=false
case $# in
  0) ;;
  1)
    case "$1" in
      --resume) resume=true ;;
      *) echo "Usage: $0 [--resume]" >&2; exit 2 ;;
    esac
    ;;
  *) echo "Usage: $0 [--resume]" >&2; exit 2 ;;
esac
cd /data1/GB/gem5
PDIP_RUN=results/prefetch_reproduction/06_running/pdip-buffered-refill-pair-v1-20261011-233254
exec 9>"$PDIP_RUN/launch-user.lock"
if ! flock -n 9; then
  echo "Another launch-user.sh owns this pair. Monitor with run_experiment.sh status --follow." >&2
  exit 1
fi

# The initial script did not hold this lock. Detect that still-live shell as
# well, so attaching cannot schedule buffer-on a second time after T0 exits.
owner=$(python3 - "$0" "$$" <<'PY'
from pathlib import Path
import sys

script = Path(sys.argv[1]).resolve()
current = int(sys.argv[2])

def own_descendant(pid):
    while pid > 1:
        if pid == current:
            return True
        status = (Path('/proc') / str(pid) / 'status').read_text()
        pid = int(next(line.split()[1] for line in status.splitlines()
                       if line.startswith('PPid:')))
    return False

for process in Path('/proc').iterdir():
    if not process.name.isdigit() or int(process.name) == current:
        continue
    try:
        argv = (process / 'cmdline').read_bytes().split(b'\0')
        shell = Path(argv[0].decode()).name
        if shell not in ('sh', 'dash', 'bash', 'zsh') or len(argv) < 2:
            continue
        if own_descendant(int(process.name)):
            continue
        target = Path(argv[1].decode())
        if not target.is_absolute():
            target = (process / 'cwd').resolve() / target
        if target.resolve() == script:
            print(process.name)
            break
    except (OSError, UnicodeError):
        pass
PY
)
if [ -n "$owner" ]; then
  if [ "$resume" = false ]; then
    echo "Launch script PID $owner is still running; use $0 --resume to monitor it." >&2
    exit 1
  fi
  echo "Launch script PID $owner continues the pair; attaching only to its current arm."
  arm=t0
  if [ -f "$PDIP_RUN/buffer-on/run-status.json" ]; then
    arm=buffer-on
  fi
  exec util/prefetch_reproduction/run_experiment.sh status \
    --out "$PDIP_RUN/$arm" --follow
fi

for arm in t0 buffer-on; do
  if [ "$resume" = true ] && [ -f "$PDIP_RUN/$arm/run-status.json" ]; then
    # --resume attaches to an existing runner or accepts an already-complete
    # arm. It does not restart interrupted gem5 processes or overwrite data.
    util/prefetch_reproduction/run_experiment.sh run \
      --out "$PDIP_RUN/$arm" --resume --jobs 16 \
      --interval 30 --wall-timeout 604800 || exit "$?"
    continue
  fi
  util/prefetch_reproduction/run_experiment.sh run \
    --out "$PDIP_RUN/$arm" --expected-runs 11 --jobs 16 \
    --interval 30 --wall-timeout 604800 -- \
    python3 "$PDIP_RUN/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_pdip_buffered_refill_arm.py" \
    --root "$PDIP_RUN" --arm "$arm" --jobs 16 --timeout 24000 || exit "$?"
done
