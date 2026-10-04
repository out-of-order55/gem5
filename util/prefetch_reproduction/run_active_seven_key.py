#!/usr/bin/env python3
"""Run the eight active PDIP key configurations in four two-arm batches."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from pathlib import Path
import shlex
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "util/prefetch_reproduction/run_prefetchers.py"
WORKLOADS = (
    "verilator", "kafka.final", "benchbase-tpcc2.no_security_features",
    "tomcat.dacapo-new", "benchbase-ycsb", "benchbase-twitter",
    "benchbase-voter", "benchbase-smallbank", "benchbase-tatp",
    "benchbase-sibench", "benchbase-noop",
)
BATCHES = {
    "B0": (("baseline", "baseline"), ("unified-trigger", "T0")),
    "B1": (("t0c-context", "T0C"), ("t1a-context", "T1a")),
    "B2": (("t1b-context", "T1b"), ("t1-context", "T1")),
    "B3": (("t2-context", "T2"), ("t3-context", "T3")),
}


def command_for(output: Path, mode: str, workloads: list[str], jobs: int,
                timeout: int, warmup: int, measurement: int,
                test_insts: int) -> list[str]:
    command = [
        sys.executable, str(RUNNER), "--checkpoint-kind", "simpoint",
        "--config", "pdip", "--pdip-profile", "baseline",
        "--pdip-key-mode", mode, "--jobs", str(jobs),
        "--timeout", str(timeout), "--out", str(output),
    ]
    for workload in workloads:
        command.extend(("--workload", workload))
    if test_insts:
        command.extend(("--test-insts", str(test_insts)))
    else:
        command.extend(("--warmup-insts", str(warmup),
                        "--measurement-insts", str(measurement)))
    return command


def valid_runs(output: Path, workloads: list[str], marker: str) -> tuple[int, list[str]]:
    missing = []
    for workload in workloads:
        run = output / workload / "pdip" / "simpoint-0"
        log = run / "gem5.log"
        stats = run / "stats.txt"
        if not (log.is_file() and marker in log.read_text(errors="replace")
                and stats.is_file() and stats.stat().st_size):
            missing.append(workload)
    return len(workloads) - len(missing), missing


def run_arm(arm: str, mode: str, output: Path, workloads: list[str], jobs: int,
            timeout: int, warmup: int, measurement: int, test_insts: int,
            dry_run: bool) -> bool:
    output.mkdir(parents=True, exist_ok=True)
    command = command_for(output, mode, workloads, jobs, timeout, warmup,
                          measurement, test_insts)
    (output / "command.sh").write_text(shlex.join(command) + "\n",
                                       encoding="utf-8")
    if dry_run:
        print(f"[{arm}] {shlex.join(command)}")
        return True
    marker = "end of short instruction test" if test_insts else \
        "end of SimPoint interval"
    log_path = output / "launch.log"
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(command, cwd=ROOT, stdout=log,
                                   stderr=subprocess.STDOUT,
                                   start_new_session=True)
        (output / "runner.pid").write_text(f"{process.pid}\n", encoding="utf-8")
        return_code = process.wait()
    count, missing = valid_runs(output, workloads, marker)
    status = {
        "arm": arm, "key_mode": mode, "return_code": return_code,
        "completed": count, "total": len(workloads), "missing": missing,
        "marker": marker,
    }
    (output / "status.json").write_text(json.dumps(status, indent=2) + "\n",
                                         encoding="utf-8")
    print(f"[{arm}] completed={count}/{len(workloads)} return_code={return_code}",
          flush=True)
    return return_code == 0 and not missing


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", choices=("B0", "B1", "B2", "B3", "all"),
                        default="all")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workload", action="append", choices=WORKLOADS)
    parser.add_argument("--jobs", type=int, default=16)
    parser.add_argument("--timeout", type=int, default=24_000)
    parser.add_argument("--warmup-insts", type=int, default=10_000_000)
    parser.add_argument("--measurement-insts", type=int, default=100_000_000)
    parser.add_argument("--test-insts", type=int, default=0)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.jobs <= 16:
        parser.error("--jobs must be between 1 and 16")
    if args.timeout < 0 or args.warmup_insts < 1 or args.measurement_insts < 1:
        parser.error("timeout must be non-negative; warmup and measurement must be positive")
    if args.test_insts < 0:
        parser.error("--test-insts must be non-negative")
    workloads = args.workload or list(WORKLOADS)
    batches = list(BATCHES) if args.batch == "all" else [args.batch]
    for batch in batches:
        arms = BATCHES[batch]
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(
                run_arm, label, mode, args.out.resolve() / mode, workloads,
                args.jobs, args.timeout, args.warmup_insts,
                args.measurement_insts, args.test_insts, args.dry_run)
                for mode, label in arms]
            if not all(future.result() for future in futures):
                print(f"[{batch}] failed; later batches were not started",
                      file=sys.stderr)
                return 2
    if not args.dry_run:
        (args.out / "last-completed.txt").write_text(
            datetime.now().astimezone().isoformat() + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
