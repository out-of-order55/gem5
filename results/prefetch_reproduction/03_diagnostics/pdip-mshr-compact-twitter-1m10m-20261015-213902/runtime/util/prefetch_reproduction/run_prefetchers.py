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
from pdip_baseline import (BASELINE_KEY, BASELINE_PROFILE,
                           RAW_VA_BASELINE_PROFILE,
                           EVENT_TRIGGER_BASELINE_PROFILE)


CONFIGS = (
    "fdip", "pdip", "crft", "crft-physical", "pdip-monitor",
    "d-jolt", "eip", "udp",
)
EXTRA_CONFIGS = ("pure-d-jolt",)
FEC_BTB_CONFIG = "pdip-fec-btb"

PDIP_PROFILES = {
    "baseline": EVENT_TRIGGER_BASELINE_PROFILE,
    "raw-va-ftq-v2": RAW_VA_BASELINE_PROFILE,
    "physical-targets-legacy": BASELINE_PROFILE,
    "timely-trigger": (
        512,
        8,
        ("--pdip-training-probability", "25", "--pdip-timely-trigger"),
    ),
    "buffered-trigger": (
        512,
        8,
        ("--pdip-training-probability", "25",
         "--pdip-buffered-trigger-training",
         "--pdip-buffered-trigger-entries", "6"),
    ),
    "source-relative-targets": (
        512,
        8,
        ("--pdip-training-probability", "25",
         "--pdip-source-relative-target-encoding",
         "--pdip-target-encoding-payload-bits", "60",
         "--pdip-target-encoding-confidence-bits", "2"),
    ),
    "buffered-va": (
        512, 8,
        ("--pdip-training-probability", "25",
         "--pdip-buffered-trigger-training", "--pdip-buffered-trigger-entries", "6",
         "--pdip-source-relative-target-encoding",
         "--pdip-target-encoding-payload-bits", "60",
         "--pdip-target-encoding-confidence-bits", "2"),
    ),
    "buffered-va-walk-cache": (
        512, 8,
        ("--pdip-training-probability", "25",
         "--pdip-buffered-trigger-training", "--pdip-buffered-trigger-entries", "6",
         "--pdip-source-relative-target-encoding",
         "--pdip-target-encoding-payload-bits", "60",
         "--pdip-target-encoding-confidence-bits", "2",
         "--ptw-cache-size", "32KiB"),
    ),
    "source-relative-targets-nru-old-confidence": (
        512,
        8,
        ("--pdip-training-probability", "25",
         "--pdip-source-relative-target-encoding",
         "--pdip-target-encoding-payload-bits", "60",
         "--pdip-target-encoding-confidence-bits", "2",
         "--pdip-row-replacement", "nru",
         "--no-pdip-target-encoding-usefulness-feedback"),
    ),
    "source-relative-targets-nru-usefulness-gated": (
        512,
        8,
        ("--pdip-training-probability", "25",
         "--pdip-source-relative-target-encoding",
         "--pdip-target-encoding-payload-bits", "60",
         "--pdip-target-encoding-confidence-bits", "2",
         "--pdip-row-replacement", "nru"),
    ),
    "source-relative-targets-nru-usefulness-gated-100": (
        512,
        8,
        ("--pdip-training-probability", "100",
         "--pdip-source-relative-target-encoding",
         "--pdip-target-encoding-payload-bits", "60",
         "--pdip-target-encoding-confidence-bits", "2",
         "--pdip-row-replacement", "nru"),
    ),
    "source-relative-targets-nru-usefulness-gated-100": (
        512,
        8,
        ("--pdip-training-probability", "100",
         "--pdip-source-relative-target-encoding",
         "--pdip-target-encoding-payload-bits", "60",
         "--pdip-target-encoding-confidence-bits", "2",
         "--pdip-row-replacement", "nru"),
    ),
    "source-relative-targets-sum-confidence": (
        512,
        8,
        ("--pdip-training-probability", "25",
         "--pdip-source-relative-target-encoding",
         "--pdip-target-encoding-payload-bits", "60",
         "--pdip-target-encoding-confidence-bits", "2",
         "--pdip-row-replacement", "sum-confidence"),
    ),
    "source-relative-targets-max-confidence-coverage": (
        512,
        8,
        ("--pdip-training-probability", "25",
         "--pdip-source-relative-target-encoding",
         "--pdip-target-encoding-payload-bits", "60",
         "--pdip-target-encoding-confidence-bits", "2",
         "--pdip-row-replacement", "max-confidence-coverage"),
    ),
    "target-dictionary-v1": (
        512,
        8,
        ("--pdip-training-probability", "25",
         "--pdip-v1",
         "--pdip-target-dictionary-entries", "2048",
         "--pdip-target-dictionary-assoc", "4"),
    ),
    "target-dictionary-xor-index": (
        512,
        8,
        ("--pdip-training-probability", "25",
         "--pdip-v1",
         "--pdip-target-dictionary-entries", "2048",
         "--pdip-target-dictionary-assoc", "4",
         "--pdip-target-dictionary-xor-index"),
    ),
    "target-dictionary-8way": (
        512,
        8,
        ("--pdip-training-probability", "25",
         "--pdip-v1",
         "--pdip-target-dictionary-entries", "2048",
         "--pdip-target-dictionary-assoc", "8"),
    ),
    "position-explicit-1target": (
        512,
        8,
        ("--pdip-training-probability", "25",
         "--pdip-trigger-position",
         "--pdip-targets-per-entry", "1"),
    ),
    "deterministic": (512, 8, ("--pdip-training-probability", "100")),
    "confirmed": (512, 8, ("--pdip-training-probability", "100",
                             "--pdip-fec-filter-confirmation")),
    "compact": (256, 4, ("--pdip-training-probability", "100",
                          "--pdip-fec-filter-confirmation")),
    "compact-capacity-only": (256, 4, ("--pdip-training-probability", "25")),
    "compact-bloom": (256, 4, ("--pdip-training-probability", "100",
                                "--pdip-fec-filter-confirmation",
                                "--pdip-fec-bloom-filter")),
    "capacity-512": (64, 8, ("--pdip-training-probability", "25")),
    "capacity-1024": (128, 8, ("--pdip-training-probability", "25")),
    "capacity-1536": (192, 8, ("--pdip-training-probability", "25")),
    "capacity-2048": (256, 8, ("--pdip-training-probability", "25")),
    "capacity-bloom-512": (64, 8, ("--pdip-training-probability", "100",
                                    "--pdip-fec-filter-confirmation",
                                    "--pdip-fec-bloom-filter")),
    "capacity-bloom-1024": (128, 8, ("--pdip-training-probability", "100",
                                      "--pdip-fec-filter-confirmation",
                                      "--pdip-fec-bloom-filter")),
    "capacity-bloom-1536": (192, 8, ("--pdip-training-probability", "100",
                                      "--pdip-fec-filter-confirmation",
                                      "--pdip-fec-bloom-filter")),
    "capacity-bloom-2048": (256, 8, ("--pdip-training-probability", "100",
                                      "--pdip-fec-filter-confirmation",
                                      "--pdip-fec-bloom-filter")),
    "tiered-bloom-2048": (256, 8, ("--pdip-training-probability", "100",
                                    "--pdip-fec-filter-confirmation",
                                    "--pdip-fec-bloom-filter")),
    "tiered-bloom-4096": (512, 8, ("--pdip-training-probability", "100",
                                     "--pdip-fec-filter-confirmation",
                                     "--pdip-fec-bloom-filter")),
}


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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint-kind", choices=CHECKPOINT_KINDS,
                        default="simpoint")
    parser.add_argument("--config", action="append",
                        choices=(*CONFIGS, *EXTRA_CONFIGS, "udp-uftq", FEC_BTB_CONFIG),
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
    parser.add_argument(
        "--fec-btb", action="store_true",
        help=("Run PDIP with the separate FEC-BTB. Results are written under "
              "pdip-fec-btb/ so baseline PDIP results are preserved."),
    )
    parser.add_argument(
        "--fec-btb-entries", type=int, default=512,
        help="FEC-BTB entries; must be four times a power of two (default: 512).",
    )
    parser.add_argument(
        "--fec-btb-branch-policy",
        choices=("all-direct", "direct-uncond-call", "optimized", "all-candidate"),
        default="all-direct",
        help="FEC-BTB insertion policy (default: all-direct).",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--call-cond-monitor", action="store_true",
                        help="Observe call first-taken conditional targets without issuing requests.")
    parser.add_argument("--pdip-profile", choices=tuple(PDIP_PROFILES),
                        default="baseline",
                        help="PDIP table/training ablation profile.")
    parser.add_argument("--pdip-buffered-trigger-queue-margin", type=int, default=10,
                        help="PQ margin in cycles for the buffered-trigger profile.")
    parser.add_argument(
        "--ptw-cache-size", choices=("2KiB", "8KiB", "32KiB", "256KiB"),
        help=("Override per-core page-table data cache capacity. Default: "
              "32KiB for baseline and buffered-va-walk-cache; "
              "8KiB for other profiles."),
    )
    parser.add_argument(
        "--pdip-key-mode",
        choices=("baseline", "unified-trigger", "t0c-context", "t1a-context",
                 "t1b-context", "t1-context", "t2-context", "t3-context"),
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
        help="Write full PDIP target-dictionary SQLite trace per SimPoint.",
    )
    parser.add_argument(
        "--pdip-debug-mode", choices=("full", "branch-events"),
        default="full",
        help="PDIP SQLite schema mode when --pdip-debug-db is enabled.",
    )
    parser.add_argument("--max-weight-only", action="store_true")
    parser.add_argument(
        "--quick-points", type=Path,
        help=("Select one highest-speedup complete SimPoint per workload from "
              "a per-simpoint-speedup.csv file."),
    )
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if (args.jobs < 1 or args.timeout < 0 or args.btb_entries < 1
            or args.victim_btb_entries < 0
            or args.warmup_insts < 1
            or args.test_insts < 0
            or args.measurement_insts < 1):
        parser.error("jobs, BTB entries, warmup, and measurement must be positive; timeout must be non-negative")
    if (args.fec_btb_entries < 4 or args.fec_btb_entries % 4
            or ((args.fec_btb_entries // 4)
                & (args.fec_btb_entries // 4 - 1))):
        parser.error("--fec-btb-entries must be four times a power of two")
    if args.victim_btb_entries and (args.victim_btb_entries < 4 or
            args.victim_btb_entries % 4 or
            ((args.victim_btb_entries // 4) &
             (args.victim_btb_entries // 4 - 1))):
        parser.error("--victim-btb-entries must be four times a power of two")
    configs = args.config or list(CONFIGS)
    if args.mshr_trace_mode != "full" and not args.mshr_trace_db:
        parser.error("--mshr-trace-mode requires --mshr-trace-db")
    if args.pdip_debug_mode == "branch-events" and (
            configs != ["pdip"] or not args.pdip_debug_db or args.fec_monitor):
        parser.error("--pdip-debug-mode branch-events requires exactly "
                     "--config pdip and --pdip-debug-db, without --fec-monitor")
    pdip_sets, pdip_assoc, pdip_options = PDIP_PROFILES[args.pdip_profile]
    if args.ptw_cache_size is not None:
        # Replace the profile's capacity rather than emitting duplicate flags.
        options = list(pdip_options)
        if "--ptw-cache-size" in options:
            index = options.index("--ptw-cache-size")
            del options[index:index + 2]
        pdip_options = (*options, "--ptw-cache-size", args.ptw_cache_size)
    if args.pdip_buffered_trigger_queue_margin < 0:
        parser.error("--pdip-buffered-trigger-queue-margin must be nonnegative")
    if args.pdip_profile in ("buffered-trigger", "buffered-va", "buffered-va-walk-cache"):
        pdip_options = (*pdip_options, "--pdip-buffered-trigger-queue-margin",
                        str(args.pdip_buffered_trigger_queue_margin))
    pdip_options = (*pdip_options, "--pdip-key-mode", args.pdip_key_mode)
    if (args.pdip_profile == "baseline" and
            args.pdip_key_mode != "unified-trigger"):
        parser.error("event-trigger baseline requires --pdip-key-mode "
                     "unified-trigger; raw-va-ftq-v2 preserves historical keys")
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
    if args.fec_btb:
        configs = [FEC_BTB_CONFIG if config == "pdip" else config for config in configs]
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
        fec_btb_entries=(args.fec_btb_entries if FEC_BTB_CONFIG in configs else None),
        fec_btb_branch_policy=args.fec_btb_branch_policy,
        warmup_insts=args.warmup_insts,
        measurement_insts=args.measurement_insts,
        simpoint_selection=simpoint_selection,
        victim_btb_entries=args.victim_btb_entries,
        pdip_options=pdip_options,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
