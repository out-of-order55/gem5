#!/usr/bin/env python3
"""Run functional-checkpoint prefetcher configurations one group at a time.

Each group contains at most the 13 functional checkpoints currently available
under the wkdir benchmark tree. The next configuration starts only after the
previous runner exits successfully.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys


GEM5_ROOT = Path(__file__).resolve().parents[2]
RUNNER = GEM5_ROOT / "util/prefetch_reproduction/run_prefetchers.py"
DEFAULT_CONFIGS = ("fdip", "pdip", "udp", "eip", "d-jolt")
WKDIR_FUNCTIONAL_WORKLOADS = (
    "cassandra-new1",
    "verilator",
    "kafka.final",
    "finagle-http",
    "benchbase-tpcc2.no_security_features",
    "tomcat.dacapo-new",
    "benchbase-ycsb",
    "benchbase-twitter",
    "benchbase-voter",
    "benchbase-smallbank",
    "benchbase-tatp",
    "benchbase-sibench",
    "benchbase-noop",
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True,
                        help="Shared output root for all configuration groups.")
    parser.add_argument("--config", action="append", choices=DEFAULT_CONFIGS,
                        help="Configuration group to run; repeat to select a subset.")
    parser.add_argument("--workload", action="append", choices=WKDIR_FUNCTIONAL_WORKLOADS,
                        help="Functional workload to run; repeat for a subset.")
    parser.add_argument("--jobs", type=int, default=13,
                        help="Maximum concurrent jobs in one group (default: 13).")
    parser.add_argument("--timeout", type=int, default=12000)
    parser.add_argument("--warmup-insts", type=int, default=10_000_000)
    parser.add_argument("--measurement-insts", type=int, default=100_000_000)
    parser.add_argument("--btb-entries", type=int, default=8192)
    parser.add_argument("--fec-monitor", action="store_true")
    parser.add_argument("--gem5-bin", type=Path,
                        default=GEM5_ROOT / "build/X86/gem5.fast")
    args = parser.parse_args()

    if not 1 <= args.jobs <= 13:
        parser.error("--jobs must be between 1 and 13 for this orchestrator")
    if args.timeout < 0 or args.warmup_insts < 1 or args.measurement_insts < 1:
        parser.error("timeout must be non-negative; instruction counts must be positive")
    if args.btb_entries < 1:
        parser.error("--btb-entries must be positive")
    if not args.gem5_bin.is_file():
        parser.error(f"gem5 binary not found: {args.gem5_bin}")

    configs = args.config or DEFAULT_CONFIGS
    workloads = args.workload or WKDIR_FUNCTIONAL_WORKLOADS
    env = os.environ.copy()
    env["PDIP_GEM5_BIN"] = str(args.gem5_bin.resolve())

    for config in configs:
        command = [
            sys.executable, str(RUNNER),
            "--checkpoint-kind", "functional",
            "--config", config,
            "--jobs", str(args.jobs),
            "--timeout", str(args.timeout),
            "--warmup-insts", str(args.warmup_insts),
            "--measurement-insts", str(args.measurement_insts),
            "--btb-entries", str(args.btb_entries),
            "--out", str(args.out),
        ]
        for workload in workloads:
            command.extend(("--workload", workload))
        if args.fec_monitor:
            command.append("--fec-monitor")

        print(f"=== START {config}: {len(workloads)} workloads, jobs={args.jobs} ===",
              flush=True)
        result = subprocess.run(command, cwd=GEM5_ROOT, env=env)
        if result.returncode:
            print(f"=== STOP after {config}: runner exit={result.returncode} ===",
                  file=sys.stderr, flush=True)
            return result.returncode
        print(f"=== DONE {config} ===", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
