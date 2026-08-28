#!/usr/bin/env python3
"""Run the current FDIP instruction-prefetcher configurations.

The default matrix compares FDIP, PDIP, D-JOLT, EIP, and pure UDP. Results
are stored below ``results/prefetch_reproduction/prefetchers``.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from common import (CHECKPOINT_KINDS, NONPAPER_WORKLOADS, RUNNER_WORKLOADS,
                    WORKLOADS, run_configs)


CONFIGS = ("fdip", "pdip", "d-jolt", "eip", "udp")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint-kind", choices=CHECKPOINT_KINDS,
                        default="simpoint")
    parser.add_argument("--config", action="append", choices=(*CONFIGS, "udp-uftq"),
                        help="Configuration to run; repeat for a subset.")
    parser.add_argument("--workload", action="append", choices=RUNNER_WORKLOADS)
    parser.add_argument(
        "--non-paper", action="store_true",
        help="Run the supported non-paper functional workloads by default.",
    )
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--timeout", type=int, default=7200)
    parser.add_argument("--warmup-insts", type=int, default=10_000_000,
                        help="Warmup instructions per job (default: 10000000).")
    parser.add_argument("--measurement-insts", type=int, default=100_000_000,
                        help="Measured instructions per job (default: 100000000).")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--max-weight-only", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if (args.jobs < 1 or args.timeout < 0 or args.warmup_insts < 1
            or args.measurement_insts < 1):
        parser.error("jobs, warmup, and measurement must be positive; timeout must be non-negative")
    configs = args.config or list(CONFIGS)
    workloads = args.workload
    if args.non_paper:
        if workloads:
            parser.error("--non-paper cannot be combined with --workload")
        workloads = list(NONPAPER_WORKLOADS)
    output = args.out or (
        Path(__file__).resolve().parents[2]
        / "results/prefetch_reproduction"
        / ("prefetchers-functional" if args.checkpoint_kind == "functional"
           else "prefetchers")
    )
    run_configs(
        output, configs, jobs=args.jobs, timeout=args.timeout,
        force=args.force, dry_run=args.dry_run, workloads=workloads,
        max_weight_only=args.max_weight_only,
        checkpoint_kind=args.checkpoint_kind,
        warmup_insts=args.warmup_insts,
        measurement_insts=args.measurement_insts,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
