#!/usr/bin/env python3
"""Orchestrate Insight 1 FDIP+PDIP experiments in batches of at most two configs."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import re
import shlex
import sqlite3
import subprocess
import sys
import time

from common import WORKLOADS


GEM5_ROOT = Path(__file__).resolve().parents[2]
RESULTS_ROOT = GEM5_ROOT / "results/prefetch_reproduction"
RUNNER = GEM5_ROOT / "util/prefetch_reproduction/run_prefetchers.py"
ANALYZER = GEM5_ROOT / "util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_trigger_events.py"
ACTIVE_ANALYZER = GEM5_ROOT / "util/prefetch_reproduction/plots/03_diagnostics/analyze_insight1_active_coverage.py"
MAX_CONFIGS_PER_BATCH = 2
MAX_WORKLOAD_JOBS = 11


def parser_for() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", choices=("B0", "B1", "B2", "B3", "all"),
                        default="all")
    parser.add_argument("--out", type=Path,
                        default=RESULTS_ROOT / "06_running/insight1-matrix-v1")
    parser.add_argument("--workload", action="append",
                        help="Paper workload name; repeat to select a subset.")
    parser.add_argument("--jobs", type=int, default=11,
                        help="Concurrent workload jobs per experiment, limited to 11.")
    parser.add_argument("--passive-complete", action="store_true",
                        help="Assert B1 was run and validated before B2.")
    parser.add_argument("--wait-for-passive", action="store_true",
                        help="For B2, wait until all selected B1 passive runs validate.")
    parser.add_argument("--timeout", type=int, default=7200)
    parser.add_argument("--dry-run", action="store_true",
                        help="Print planned commands without launching simulations.")
    parser.add_argument("--include-conditional-b3", action="store_true",
                        help="Include B3 offline replay placeholder in --batch all.")
    return parser


def runner_command(output: Path, workloads: list[str], jobs: int,
                   timeout: int, config: str,
                   debug_db: bool = False) -> list[str]:
    command = [
        sys.executable, str(RUNNER), "--checkpoint-kind", "simpoint",
        "--config", config, "--pdip-profile", "baseline",
        "--jobs", str(jobs), "--timeout", str(timeout),
        "--out", str(output),
    ]
    for workload in workloads:
        command.extend(("--workload", workload))
    if debug_db:
        command.append("--pdip-debug-db")
    return command


def completed_runs(root: Path, workloads: list[str]) -> tuple[bool, list[str]]:
    missing: list[str] = []
    for workload in workloads:
        runs = sorted((root / workload / "pdip").glob("simpoint-*/"))
        valid = any(
            (run / "gem5.log").is_file()
            and (run / "stats.txt").is_file()
            and (run / "stats.txt").stat().st_size > 0
            and "end of SimPoint interval" in
            (run / "gem5.log").read_text(errors="replace")
            for run in runs
        )
        if not valid:
            missing.append(workload)
    return not missing, missing


def completed_passive_runs(root: Path, workloads: list[str]) -> tuple[bool, list[str]]:
    missing: list[str] = []
    for workload in workloads:
        runs = sorted((root / workload / "pdip-monitor").glob("simpoint-*/"))
        valid = False
        probe_config = runs[0] / "config.ini" if runs else None
        if probe_config and probe_config.is_file():
            config_text = probe_config.read_text(errors="replace")
            section_header = "[board.cache_hierarchy.l1icaches1.prefetcher.prefetchers"
            if section_header not in config_text:
                missing.append(f"{workload}: cannot verify measurement-core monitor")
                continue
            sections = config_text.split(section_header)[1:]
            blocks = [part.split("]", 1)[1].split("\n[", 1)[0]
                      for part in sections]
            monitor_blocks = [block for block in blocks
                              if "type=PriorityDirectedPrefetcher" in block
                              and "monitor_only=true" in block]
            if not monitor_blocks:
                missing.append(f"{workload}: missing core1 monitor-only PDIP")
                continue
            pdip_blocks = [block for block in blocks
                           if "type=PriorityDirectedPrefetcher" in block]
            if any("monitor_only=false" in block for block in pdip_blocks):
                missing.append(f"{workload}: active PDIP instance found")
                continue
            if "type=FetchDirectedPrefetcher" not in config_text:
                missing.append(f"{workload}: FDIP base instance is missing")
                continue
            monitor_index = next(
                (int(match.group(1)) for part in sections
                 if "type=PriorityDirectedPrefetcher" in
                 part.split("]", 1)[1].split("\n[", 1)[0]
                 and "monitor_only=true" in
                 part.split("]", 1)[1].split("\n[", 1)[0]
                 if (match := re.match(r"(\d+)\]", part))), None
            )
            if monitor_index is None:
                missing.append(f"{workload}: cannot identify monitor stats index")
                continue
        for run in runs:
            log, stats = run / "gem5.log", run / "stats.txt"
            dbs = run / "pdip-debug.sqlite.core1"
            if not (log.is_file() and stats.is_file() and stats.stat().st_size
                    and "end of SimPoint interval" in log.read_text(errors="replace")
                    and dbs.is_file()):
                continue
            try:
                with sqlite3.connect(f"file:{dbs}?mode=ro", uri=True) as conn:
                    table = conn.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' "
                        "AND name='passive_fec_events'").fetchone()
                    event_count = (conn.execute(
                        "SELECT COUNT(*) FROM passive_fec_events").fetchone()[0]
                        if table else 0)
                stat_prefix = (
                    "board.cache_hierarchy.l1icaches1.prefetcher."
                    f"prefetchers{monitor_index}."
                )
                monitor_stats = {}
                for line in stats.read_text(errors="replace").splitlines():
                    fields = line.split()
                    if len(fields) >= 2 and fields[0].startswith(stat_prefix):
                        try:
                            monitor_stats[fields[0][len(stat_prefix):]] = float(fields[1])
                        except ValueError:
                            continue
                if (table and event_count > 0
                        and monitor_stats.get("trainingEvents") == 0
                        and monitor_stats.get("pfIssued") == 0):
                    valid = True
                    break
            except sqlite3.Error:
                pass
        if not valid and workload not in missing:
            missing.append(workload)
    return not missing, missing


def run_experiment(name: str, command: list[str], output: Path,
                   workloads: list[str], dry_run: bool,
                   passive: bool = False) -> bool:
    print(f"[{name}] START\n  {shlex.join(command)}", flush=True)
    if dry_run:
        print(f"[{name}] DRY-RUN (未启动)", flush=True)
        return True
    result = subprocess.run(command, cwd=GEM5_ROOT, check=False)
    complete, missing = (completed_passive_runs(output, workloads) if passive
                         else completed_runs(output, workloads))
    succeeded = result.returncode == 0 and complete
    if succeeded and passive and name == "P-FREQ-TRIGGER":
        analysis_command = [sys.executable, str(ANALYZER), "--root", str(output),
                            "--out", str(output / "analysis")]
        for workload in workloads:
            analysis_command.extend(("--workload", workload))
        print(f"[{name}] ANALYZE\n  {shlex.join(analysis_command)}", flush=True)
        analysis_result = subprocess.run(analysis_command, cwd=GEM5_ROOT,
                                         check=False)
        succeeded = analysis_result.returncode == 0
        if not succeeded:
            print(f"[{name}] 分析失败，exit={analysis_result.returncode}",
                  file=sys.stderr, flush=True)
    if succeeded and name == "A-25P-COVERAGE":
        analysis_command = [sys.executable, str(ACTIVE_ANALYZER),
                            "--root", str(output), "--out", str(output / "analysis")]
        print(f"[{name}] ANALYZE\n  {shlex.join(analysis_command)}", flush=True)
        analysis_result = subprocess.run(analysis_command, cwd=GEM5_ROOT,
                                         check=False)
        succeeded = analysis_result.returncode == 0
        if not succeeded:
            print(f"[{name}] active coverage 分析失败，exit={analysis_result.returncode}",
                  file=sys.stderr, flush=True)
    if succeeded:
        proof = ("完成标记、非空 stats.txt、FDIP+monitor 配置和非空 passive FEC 数据库"
                 if passive else "完成标记和非空 stats.txt")
        print(f"[{name}] 完成: {len(workloads)}/{len(workloads)} workloads，{proof}",
              flush=True)
    else:
        details = []
        if result.returncode:
            details.append(f"runner exit={result.returncode}")
        if missing:
            details.append("未完成 workload=" + ",".join(missing))
        print(f"[{name}] 未完成: {'; '.join(details)}", file=sys.stderr,
              flush=True)
    return succeeded


def main() -> int:
    parser = parser_for()
    args = parser.parse_args()
    if not 1 <= args.jobs <= MAX_WORKLOAD_JOBS:
        parser.error(f"--jobs must be between 1 and {MAX_WORKLOAD_JOBS}")
    if args.timeout < 0:
        parser.error("--timeout must be non-negative")

    batches = ["B0", "B1", "B2"] if args.batch == "all" else [args.batch]

    if "B3" in batches:
        print("B3 is offline replay and is not implemented by this runner; "
              "complete B1/B2 and provide the event trace first.", file=sys.stderr)
        return 2

    passive_verified = False
    for batch in batches:
        workloads = args.workload or list(WORKLOADS)
        experiments: list[tuple[str, str, Path, list[str], bool]]
        if batch == "B0":
            smoke_workloads = args.workload or ["benchbase-noop"]
            active_out = args.out.resolve() / "B0/S-ACTIVE"
            passive_out = args.out.resolve() / "B0/S-PASSIVE"
            experiments = [("S-PASSIVE", "pdip-monitor", passive_out,
                            smoke_workloads, True),
                           ("S-ACTIVE", "pdip", active_out, smoke_workloads, False)]
        elif batch == "B1":
            experiments = [("P-FREQ-TRIGGER", "pdip-monitor",
                            args.out.resolve() / "B1/P-FREQ-TRIGGER", workloads, True)]
        else:
            if not args.passive_complete and not passive_verified:
                print("[B2] 未完成: 需先完成并验收 B1，再传入 --passive-complete",
                      file=sys.stderr)
                return 2
            complete, missing = completed_passive_runs(
                args.out.resolve() / "B1/P-FREQ-TRIGGER", workloads
            )
            if args.wait_for_passive:
                while not complete:
                    print("[B2] 等待 B1 passive 完成: " + ",".join(missing),
                          flush=True)
                    time.sleep(30)
                    complete, missing = completed_passive_runs(
                        args.out.resolve() / "B1/P-FREQ-TRIGGER", workloads
                    )
            if not complete:
                print("[B2] 未完成: B1 passive 数据缺失 workload="
                      + ",".join(missing), file=sys.stderr)
                return 2
            active_out = args.out.resolve() / "B2/A-25P-COVERAGE"
            experiments = [("A-25P-COVERAGE", "pdip", active_out, workloads, False)]

        if len(experiments) > MAX_CONFIGS_PER_BATCH:
            raise AssertionError("batch exceeds the two-experiment limit")

        runnable: list[tuple[str, Path, list[str], list[str], bool]] = []
        for name, config, output, experiment_workloads, passive in experiments:
            command = runner_command(output, experiment_workloads,
                                     args.jobs, args.timeout, config,
                                     debug_db=(batch == "B2"))
            runnable.append((name, output, experiment_workloads, command, passive))

        results = []
        with ThreadPoolExecutor(max_workers=MAX_CONFIGS_PER_BATCH) as pool:
            futures = [pool.submit(run_experiment, name, command, output,
                                   experiment_workloads, args.dry_run, passive)
                       for name, output, experiment_workloads, command, passive
                       in runnable]
            for future in as_completed(futures):
                results.append(future.result())
        if not all(results):
            print(f"[{batch}] 批次未全部完成；后续批次停止", file=sys.stderr)
            return 2
        if batch == "B1":
            passive_verified = True
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
