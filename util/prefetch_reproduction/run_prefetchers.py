#!/usr/bin/env python3
"""Run the current FDIP instruction-prefetcher configurations.

The default matrix compares FDIP, PDIP, FDIP+D-JOLT, EIP, and pure UDP. Pure
D-JOLT is available as an explicit configuration. Results
are stored below ``results/prefetch_reproduction/prefetchers``.
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from common import (CHECKPOINT_KINDS, NONPAPER_WORKLOADS, RUNNER_WORKLOADS,
                    WORKLOADS, run_configs)
from pdip_baseline import BASELINE_KEY, RAW34_BASELINE_PROFILE


CONFIGS = (
    "fdip", "pdip", "crft", "crft-physical", "pdip-monitor",
    "d-jolt", "eip", "udp",
)
EXTRA_CONFIGS = ("pure-d-jolt",)


def load_quick_points(path: Path) -> tuple[dict[str, int], list[dict[str, str]]]:
    """Select the highest complete speedup point for each workload."""
    required = {"workload", "sid", "speedup_over_fdip_pct"}
    best: dict[str, dict[str, str]] = {}
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if not required.issubset(row):
                missing = ", ".join(sorted(required - set(row)))
                raise ValueError(f"{path} is missing columns: {missing}")
            workload = row["workload"]
            try:
                int(row["sid"])
                speedup = float(row["speedup_over_fdip_pct"])
            except ValueError as error:
                raise ValueError(f"invalid quick-point row in {path}: {row}") from error
            if workload not in best or speedup > float(best[workload]["speedup_over_fdip_pct"]):
                best[workload] = row
    if not best:
        raise ValueError(f"no quick points found in {path}")
    return {workload: int(row["sid"]) for workload, row in best.items()}, list(best.values())


def write_quick_points(path: Path, rows: list[dict[str, str]]) -> None:
    fields = ("workload", "sid", "weight", "config", "fdip_ipc",
              "candidate_ipc", "speedup_over_fdip_pct",
              "weight_scaled_contribution_pp")
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def load_points(path: Path) -> dict[str, int]:
    """Select explicit workload/SimPoint pairs, without selecting on speedup."""
    points = {}
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if not {"workload", "sid"}.issubset(reader.fieldnames or ()):
            raise ValueError("--points requires workload,sid columns")
        for row in reader:
            work, sid = row["workload"], int(row["sid"])
            if work not in RUNNER_WORKLOADS or sid < 0 or work in points:
                raise ValueError(f"invalid or duplicate point: {work}/{sid}")
            points[work] = sid
    if not points:
        raise ValueError("--points is empty")
    return points


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint-kind", choices=CHECKPOINT_KINDS,
                        default="simpoint")
    parser.add_argument("--config", action="append",
                        choices=(*CONFIGS, *EXTRA_CONFIGS, "udp-uftq"),
                        help="Configuration to run; repeat for a subset.")
    parser.add_argument("--workload", action="append", choices=RUNNER_WORKLOADS)
    parser.add_argument(
        "--non-paper", action="store_true",
        help="Run the supported non-paper functional workloads by default.",
    )
    parser.add_argument("--jobs", type=int, default=16)
    parser.add_argument("--timeout", type=int, default=7200)
    parser.add_argument(
        "--btb-entries", type=int, default=8 * 1024,
        help="Primary BTB entries (must be divisible by associativity).",
    )
    parser.add_argument("--victim-btb-entries", type=int, default=0,
                        help="Victim BTB entries; 0 disables it.")
    parser.add_argument("--warmup-insts", type=int, default=10_000_000,
                        help="Warmup instructions per job (default: 10000000).")
    parser.add_argument("--measurement-insts", type=int, default=100_000_000,
                        help="Measured instructions per job (default: 100000000).")
    parser.add_argument("--test-insts", type=int, default=0,
                        help="Short smoke run instruction count; disables SimPoint marker.")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--fec-monitor", action="store_true",
                        help="Enable the monitor-only FEC stall counter.")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--call-cond-monitor", action="store_true",
                        help="Observe call first-taken conditional targets without issuing requests.")
    parser.add_argument("--pdip-target-encode", action="store_true",
                        help="Enable variable-width signed line-displacement payload encoding; default is fixed signed 34-bit displacement.")
    parser.add_argument("--pdip-shared-base-target-encoding", action="store_true",
                        help="Use shared target base; requires --pdip-target-encode.")
    parser.add_argument("--pdip-overflow-extra-entries", type=int, default=0,
                        help="L1 HBE overflow target table entries (0 disables; maximum 64).")
    parser.add_argument("--pdip-overflow-extra-policy", choices=["original", "useful2"],
                        default="original", help="Extra policy (default: original).")
    parser.add_argument("--pdip-source-virtualization", action="store_true",
                        help="Use a small source-resident PDIP L1 with L2 metadata backing.")
    parser.add_argument("--pdip-local-entries", type=int, default=512,
                        help="Virtualized PDIP local entries; 0 selects direct L2 (default: 512).")
    parser.add_argument("--pdip-local-assoc", type=int, default=8,
                        help="Virtualized PDIP L1 associativity (default: 8).")
    parser.add_argument("--pdip-backing-size", default="44KiB",
                        help="L2 metadata reservation; raw34 requires 44KiB/4096 rows.")
    parser.add_argument("--pdip-mmio-base", type=lambda value: int(value, 0),
                        default=None,
                        help="Per-core PDIP metadata MMIO base address.")
    parser.add_argument("--pdip-include-returns", action="store_true",
                        help="Include returns in PDIP event, buffered and "
                             "committed last-taken triggers.")
    parser.add_argument(
        "--ptw-cache-size", choices=("2KiB", "8KiB", "32KiB", "256KiB"),
        help=("Override per-core page-table data cache capacity. Default: "
              "32KiB for both target layouts."),
    )
    parser.add_argument("--disable-ptw-cache", action="store_true")
    parser.add_argument("--l2-tlb-entries", type=int, default=None)
    parser.add_argument("--l2-tlb-latency", type=int, default=8)
    parser.add_argument("--pdip-training-probability", type=int, default=25)
    parser.add_argument("--pdip-buffered-trigger-entries", type=int, default=6)
    parser.add_argument("--pdip-buffered-trigger-queue-margin", type=int, default=10)
    parser.add_argument(
        "--pdip-key-mode",
        choices=("baseline", "unified-trigger"),
        default=BASELINE_KEY,
        help="PDIP key; default T0 uses the same FTQ trigger for lookup/training.",
    )
    parser.add_argument("--mshr-trace-db", action="store_true",
                        help="Record per-core L1I request/MSHR provenance per SimPoint.")
    parser.add_argument("--mshr-trace-mode", choices=("full", "pdip-mshr"),
                        default="full",
                        help="MSHR SQL scope; full preserves historical records.")
    parser.add_argument(
        "--pdip-debug-db", action="store_true",
        help="Write full PDIP lifecycle SQLite trace per SimPoint.",
    )
    parser.add_argument(
        "--pdip-debug-mode", choices=("full", "branch-events", "sampled-pairs"),
        default="full",
        help="PDIP SQLite schema mode when --pdip-debug-db is enabled.",
    )
    parser.add_argument("--max-weight-only", action="store_true")
    parser.add_argument("--points", type=Path,
                        help="CSV of workload,sid; compatible with baseline-pdip.csv.")
    parser.add_argument(
        "--quick-points", type=Path,
        help=("Select one highest-speedup complete SimPoint per workload from "
              "a per-simpoint-speedup.csv file."),
    )
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if not 0 <= args.pdip_training_probability <= 100:
        parser.error("--pdip-training-probability must be in [0, 100]")
    if args.pdip_buffered_trigger_entries < 1 or args.pdip_buffered_trigger_queue_margin < 0:
        parser.error("buffer entries must be positive and margin non-negative")
    if args.disable_ptw_cache and args.ptw_cache_size:
        parser.error("--disable-ptw-cache conflicts with --ptw-cache-size")
    if args.points and (args.quick_points or args.non_paper):
        parser.error("--points cannot be combined with --quick-points or --non-paper")
    if (args.jobs < 1 or args.timeout < 0 or args.btb_entries < 1
            or args.victim_btb_entries < 0
            or args.warmup_insts < 1
            or args.test_insts < 0
            or args.measurement_insts < 1):
        parser.error("jobs, BTB entries, warmup, and measurement must be positive; timeout must be non-negative")
    if args.victim_btb_entries and (args.victim_btb_entries < 4 or
            args.victim_btb_entries % 4 or
            ((args.victim_btb_entries // 4) &
             (args.victim_btb_entries // 4 - 1))):
        parser.error("--victim-btb-entries must be four times a power of two")
    configs = args.config or list(CONFIGS)
    if args.mshr_trace_mode != "full" and not args.mshr_trace_db:
        parser.error("--mshr-trace-mode requires --mshr-trace-db")
    if args.pdip_source_virtualization:
        if args.pdip_local_entries < 0 or args.pdip_local_assoc < 1:
            parser.error("local entries must be nonnegative and associativity positive")
        if args.pdip_local_entries % args.pdip_local_assoc:
            parser.error("--pdip-local-entries must be divisible by --pdip-local-assoc")
        if args.pdip_mmio_base is None:
            parser.error("--pdip-mmio-base is required with --pdip-source-virtualization")
    if args.pdip_overflow_extra_entries < 0 or args.pdip_overflow_extra_entries > 64:
        parser.error("--pdip-overflow-extra-entries must be in [0, 64]")
    if args.pdip_overflow_extra_entries and (
            not args.pdip_source_virtualization or not args.pdip_target_encode):
        parser.error("--pdip-overflow-extra-entries requires source virtualization and --pdip-target-encode")
    if args.pdip_debug_mode == "branch-events" and (
            configs != ["pdip"] or not args.pdip_debug_db or args.fec_monitor):
        parser.error("--pdip-debug-mode branch-events requires exactly "
                     "--config pdip and --pdip-debug-db, without --fec-monitor")
    pdip_sets, pdip_assoc, pdip_options = RAW34_BASELINE_PROFILE
    options = list(pdip_options)
    options[options.index('--pdip-training-probability') + 1] = str(args.pdip_training_probability)
    if args.disable_ptw_cache:
        index = options.index('--ptw-cache-size')
        del options[index:index + 2]
        options.append('--disable-ptw-cache')
    if args.pdip_debug_mode == "sampled-pairs":
        if (configs != ["pdip-monitor"] or not args.pdip_debug_db or
                args.fec_monitor or args.mshr_trace_db or
                args.pdip_source_virtualization or args.call_cond_monitor):
            parser.error("sampled-pairs requires exactly --config pdip-monitor "
                         "and --pdip-debug-db, without other SQL monitors or virtualization")
        options.remove('--pdip-event-trigger-training')
        options += ['--pdip-buffered-trigger-training',
                    '--pdip-buffered-trigger-entries', str(args.pdip_buffered_trigger_entries),
                    '--pdip-buffered-trigger-queue-margin', str(args.pdip_buffered_trigger_queue_margin)]
    pdip_options = tuple(options)
    if args.l2_tlb_entries is not None:
        if args.l2_tlb_entries < 0 or args.l2_tlb_latency < 0:
            parser.error("L2 TLB entries and latency must be non-negative")
        pdip_options += ('--l2-tlb-entries', str(args.l2_tlb_entries),
                         '--l2-tlb-latency', str(args.l2_tlb_latency))
    if args.pdip_shared_base_target_encoding and not args.pdip_target_encode:
        parser.error("shared-base encoding requires --pdip-target-encode")
    if args.pdip_target_encode:
        pdip_options = (*pdip_options, '--pdip-source-relative-target-encoding')
        if args.pdip_shared_base_target_encoding:
            pdip_options = (*pdip_options, '--pdip-shared-base-target-encoding')
    elif args.pdip_source_virtualization and args.pdip_backing_size != '44KiB':
        parser.error('fixed delta34 virtualization requires --pdip-backing-size 44KiB')
    if args.pdip_include_returns:
        pdip_options = (*pdip_options, "--pdip-include-returns")
    if args.ptw_cache_size is not None:
        # Replace the profile's capacity rather than emitting duplicate flags.
        options = list(pdip_options)
        if "--ptw-cache-size" in options:
            index = options.index("--ptw-cache-size")
            del options[index:index + 2]
        pdip_options = (*options, "--ptw-cache-size", args.ptw_cache_size)
    pdip_options = (*pdip_options, "--pdip-key-mode", args.pdip_key_mode)
    if args.pdip_source_virtualization:
        pdip_options = (*pdip_options, "--pdip-source-virtualization",
                        "--pdip-local-entries", str(args.pdip_local_entries),
                        "--pdip-local-assoc", str(args.pdip_local_assoc),
                        "--pdip-backing-size", args.pdip_backing_size,
                        "--pdip-mmio-base", hex(args.pdip_mmio_base))
    if args.pdip_overflow_extra_entries:
        pdip_options = (*pdip_options, "--pdip-overflow-extra-entries",
                        str(args.pdip_overflow_extra_entries))
    pdip_options = (*pdip_options, "--pdip-overflow-extra-policy",
                    args.pdip_overflow_extra_policy)
    if args.pdip_key_mode != "unified-trigger":
        parser.error("event-trigger baseline requires --pdip-key-mode "
                     "unified-trigger")
    if args.call_cond_monitor:
        if configs != ["pdip-monitor"]:
            parser.error("--call-cond-monitor requires exactly --config pdip-monitor")
        pdip_options = (*pdip_options, "--call-cond-monitor")
    if args.mshr_trace_db:
        pdip_options = (*pdip_options, "--mshr-trace-db=@MSHR_DB@",
                        "--mshr-trace-mode", args.mshr_trace_mode)
    if args.pdip_debug_db:
        pdip_options = (*pdip_options,
                        "--pdip-debug-db=@RUN_OUTPUT@",
                        "--pdip-debug-mode", args.pdip_debug_mode)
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
    simpoint_selection = None
    if args.points:
        simpoint_selection = load_points(args.points.resolve())
    if args.quick_points:
        simpoint_selection, selected_points = load_quick_points(args.quick_points.resolve())
        output.mkdir(parents=True, exist_ok=True)
        write_quick_points(output / "quick-points.csv", selected_points)
        print(f"selected {len(simpoint_selection)} quick SimPoints")
    run_configs(
        output, configs, jobs=args.jobs, timeout=args.timeout,
        btb_entries=args.btb_entries,
        pdip_sets=pdip_sets, pdip_assoc=pdip_assoc,
        force=args.force, dry_run=args.dry_run, workloads=workloads,
        max_weight_only=args.max_weight_only,
        checkpoint_kind=args.checkpoint_kind,
        test_insts=args.test_insts,
        fec_monitor=args.fec_monitor,
        warmup_insts=args.warmup_insts,
        measurement_insts=args.measurement_insts,
        simpoint_selection=simpoint_selection,
        victim_btb_entries=args.victim_btb_entries,
        pdip_options=pdip_options,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
