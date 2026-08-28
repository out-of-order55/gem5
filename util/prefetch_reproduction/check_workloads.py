#!/usr/bin/env python3
"""Short checkpoint-restore test for every paper workload.

This does not run the paper measurement.  It restores each supplied checkpoint
and runs a small instruction budget, writing one log and stats file per test.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from common import (CHECKPOINT_KINDS, NONPAPER_WORKLOADS, PAPER_TO_GEM5,
                    PAPER_CKPT_ROOT, RUNNER_WORKLOADS, WORKLOADS, GEM5_ROOT,
                    checkpoint_source, prepare_paper_inputs,
                    run_paper_tasks)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=8,
                        help="Concurrent gem5 jobs (default: 8).")
    parser.add_argument("--timeout", type=int, default=300,
                        help="Per-test timeout in seconds (default: 300).")
    parser.add_argument("--instructions", type=int, default=1000,
                        help="Instruction budget per test (default: 1000).")
    parser.add_argument("--out", type=Path,
                        default=GEM5_ROOT / "results/prefetch_reproduction/workload-check")
    parser.add_argument("--checkpoints", type=Path, default=PAPER_CKPT_ROOT)
    parser.add_argument("--checkpoint-kind", choices=CHECKPOINT_KINDS,
                        default="simpoint")
    parser.add_argument("--workload", action="append", choices=RUNNER_WORKLOADS)
    parser.add_argument("--non-paper", action="store_true",
                        help="Check supported non-paper workloads by default.")
    parser.add_argument("--config", choices=("fdip", "pdip"), default="pdip")
    args = parser.parse_args()
    if args.jobs < 1 or args.timeout < 0 or args.instructions < 1:
        parser.error("jobs and instructions must be positive; timeout must be non-negative")
    if args.non_paper and args.workload:
        parser.error("--non-paper cannot be combined with --workload")
    selected = (list(NONPAPER_WORKLOADS) if args.non_paper else
                args.workload or list(WORKLOADS))
    import common
    common.PAPER_CKPT_ROOT = args.checkpoints.resolve()
    missing = [name for name in selected
               if checkpoint_source(name, args.checkpoint_kind) is None]
    if missing:
        parser.error("no paper checkpoint directory: " + ", ".join(missing))
    # The common runner uses the default paper checkpoint root.  Temporarily
    # override it for this checker so --checkpoints remains useful.
    args.out.mkdir(parents=True, exist_ok=True)
    checkpoint_root, simpoint_root = prepare_paper_inputs(
        args.out, selected, args.checkpoint_kind
    )
    tasks = [(name, args.config) for name in selected]
    failures = run_paper_tasks(
        args.out, tasks, checkpoint_root, simpoint_root,
        pdip_sets=512, pdip_assoc=8, btb_entries=8192, l2_rp="lru",
        fec_monitor=False, jobs_limit=args.jobs, timeout=args.timeout,
        force=True, checkpoint_kind=args.checkpoint_kind,
        test_insts=args.instructions,
    )
    print(f"checked={len(tasks)} passed={len(tasks) - failures} failed={failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
