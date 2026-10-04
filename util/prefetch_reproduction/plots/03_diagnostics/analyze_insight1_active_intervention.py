#!/usr/bin/env python3
"""Analyze completed A0/A1/A2 active trigger-key intervention runs."""

from __future__ import annotations

import argparse
import csv
import math
import sqlite3
from collections import Counter
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


VARIANTS = (
    ("A0-baseline", "A0"),
    ("A1-unified-trigger", "A1"),
    ("A2-t1-context", "A2"),
)
WORKLOADS = (
    "verilator", "kafka.final", "benchbase-tpcc2.no_security_features",
    "tomcat.dacapo-new", "benchbase-ycsb", "benchbase-twitter",
    "benchbase-voter", "benchbase-smallbank", "benchbase-tatp",
    "benchbase-sibench", "benchbase-noop",
)
IPC = "board.processor.cores1.core.ipc"
PDIP_PREFIX = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."
METRICS = (
    "ipc", "numCycles", "finalizedFECs", "fecDecodeStallCycles",
    "criticalBlocks", "trainingEvents", "tableLookups", "predictorHits",
    "predictorMisses", "tableInsertions", "tableReplacements", "candidates",
    "issued", "admissionTimelyUsefulPrefetches", "admissionLatePrefetches",
    "admissionUnusedPrefetches", "admissionLiveDuplicateTargetReferences",
    "admissionUniqueLiveTargets", "admissionLiveTargetsWithMultipleTriggers",
    "admissionMaxTriggersPerLiveTarget", "pdipWindowHits", "pdipWindowsClosed",
)
ACTION_ORDER = (
    "train_candidate", "train_accept", "row_allocate", "target_insert",
    "target_update", "lookup", "replacement", "evicted_before_lookup",
    "reuse", "reinsert", "outcome",
)


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = tuple(rows[0]) if rows else ("variant", "workload")
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def read_stats(path: Path) -> dict[str, float]:
    values: dict[str, float] = {}
    for line in path.read_text(errors="replace").splitlines():
        fields = line.split()
        if len(fields) < 2:
            continue
        name = fields[0]
        if name == IPC or name.startswith(PDIP_PREFIX):
            try:
                values[name] = float(fields[1])
            except ValueError:
                continue
    result: dict[str, float] = {}
    if IPC in values:
        result["ipc"] = values[IPC]
    for metric in METRICS:
        key = PDIP_PREFIX + metric
        if key in values:
            result[metric] = values[key]
    return result


def lifecycle_summary(db: Path) -> dict[str, object]:
    with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as conn:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise ValueError(f"{db}: SQLite integrity_check={integrity}")
        columns = {row[1] for row in conn.execute(
            "PRAGMA table_info(active_lifecycle_events)")}
        required = {"action", "useful", "late", "unused", "timely",
                    "live_target_count", "duplicate_target_reference_count"}
        if not required <= columns:
            raise ValueError(f"{db}: incomplete active_lifecycle_events schema")
        counts = Counter()
        for action, count in conn.execute(
                "SELECT action,COUNT(*) FROM active_lifecycle_events GROUP BY action"):
            counts[str(action)] = int(count)
        outcome = conn.execute(
            "SELECT COALESCE(SUM(useful=1),0),COALESCE(SUM(late=1),0),"
            "COALESCE(SUM(unused=1),0),COALESCE(SUM(timely=1),0) "
            "FROM active_lifecycle_events WHERE action='outcome'").fetchone()
        maxima = conn.execute(
            "SELECT COALESCE(MAX(live_target_count),0),"
            "COALESCE(MAX(duplicate_target_reference_count),0) "
            "FROM active_lifecycle_events").fetchone()
    return {
        "lifecycle_integrity": integrity,
        "lifecycle_events": sum(counts.values()),
        **{f"action_{action}": counts[action] for action in ACTION_ORDER},
        "lifecycle_useful": int(outcome[0]),
        "lifecycle_late": int(outcome[1]),
        "lifecycle_unused": int(outcome[2]),
        "lifecycle_timely": int(outcome[3]),
        "lifecycle_max_live_target_count": int(maxima[0]),
        "lifecycle_max_duplicate_target_references": int(maxima[1]),
    }


def unavailable_lifecycle_summary() -> dict[str, object]:
    """Formal light runs omit SQLite to avoid per-event tracing overhead."""
    return {
        "lifecycle_integrity": "not_collected",
        "lifecycle_events": "",
        **{f"action_{action}": "" for action in ACTION_ORDER},
        "lifecycle_useful": "",
        "lifecycle_late": "",
        "lifecycle_unused": "",
        "lifecycle_timely": "",
        "lifecycle_max_live_target_count": "",
        "lifecycle_max_duplicate_target_references": "",
    }


def collect(
    root: Path, allow_missing_db: bool = False,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    rows: list[dict[str, object]] = []
    lifecycle_rows: list[dict[str, object]] = []
    for directory, variant in VARIANTS:
        for workload in WORKLOADS:
            run = root / directory / workload / "pdip" / "simpoint-0"
            log = run / "gem5.log"
            stats = run / "stats.txt"
            db = run / "pdip-debug.sqlite.core1"
            if not log.is_file() or "end of SimPoint interval" not in log.read_text(
                    errors="replace"):
                raise ValueError(f"incomplete run: {run}")
            if not stats.is_file() or not stats.stat().st_size:
                raise ValueError(f"missing stats.txt: {run}")
            if not db.is_file() and not allow_missing_db:
                raise ValueError(f"missing core1 database: {run}")
            stats_values = read_stats(stats)
            missing = [metric for metric in ("ipc", "finalizedFECs",
                                              "fecDecodeStallCycles",
                                              "tableLookups", "trainingEvents")
                       if metric not in stats_values]
            if missing:
                raise ValueError(f"{stats}: missing stats {missing}")
            row: dict[str, object] = {
                "variant": variant, "variant_dir": directory,
                "workload": workload, "path": str(run),
            }
            row.update(stats_values)
            life = lifecycle_summary(db) if db.is_file() else \
                unavailable_lifecycle_summary()
            row.update(life)
            rows.append(row)
            lifecycle_rows.append({
                "variant": variant, "variant_dir": directory,
                "workload": workload, "path": str(db), **life,
            })
    return rows, lifecycle_rows


def geomean(values: list[float]) -> float:
    positive = [value for value in values if value > 0]
    return math.prod(positive) ** (1.0 / len(positive)) if positive else math.nan


def make_comparison(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    by_workload = {(str(row["variant"]), str(row["workload"])): row
                   for row in rows}
    result: list[dict[str, object]] = []
    for workload in WORKLOADS:
        base = by_workload[("A0", workload)]
        for variant in ("A0", "A1", "A2"):
            row = by_workload[(variant, workload)]
            result.append({
                "variant": variant, "workload": workload,
                "ipc": row["ipc"],
                "ipc_ratio_vs_A0": float(row["ipc"]) / float(base["ipc"]),
                "ipc_change_pct_vs_A0": 100.0 * (
                    float(row["ipc"]) / float(base["ipc"]) - 1.0),
                "fec_stall_cycle_ratio_vs_A0": float(row["fecDecodeStallCycles"]) /
                    max(1.0, float(base["fecDecodeStallCycles"])),
                "table_hit_rate": float(row["predictorHits"]) /
                    max(1.0, float(row["tableLookups"])),
            })
    for variant in ("A0", "A1", "A2"):
        values = [float(r["ipc_ratio_vs_A0"]) for r in result
                  if r["variant"] == variant]
        result.append({
            "variant": variant, "workload": "GeoMean",
            "ipc": "", "ipc_ratio_vs_A0": geomean(values),
            "ipc_change_pct_vs_A0": 100.0 * (geomean(values) - 1.0),
            "fec_stall_cycle_ratio_vs_A0": "", "table_hit_rate": "",
        })
    return result


def plot_comparison(out: Path, comparison: list[dict[str, object]]) -> None:
    workloads = list(WORKLOADS) + ["GeoMean"]
    positions = list(range(len(workloads)))
    fig, axes = plt.subplots(2, 1, figsize=(14, 9), constrained_layout=True)
    for index, variant in enumerate(("A0", "A1", "A2")):
        values = [next(float(r["ipc_ratio_vs_A0"]) for r in comparison
                       if r["variant"] == variant and r["workload"] == workload)
                  for workload in workloads]
        axes[0].bar([p + (index - 1) * 0.25 for p in positions], values,
                    width=0.24, label=variant)
    axes[0].axhline(1.0, color="black", linewidth=0.8)
    axes[0].set_ylabel("IPC ratio vs A0")
    axes[0].set_title("Active trigger-key intervention IPC")
    axes[0].set_xticks(positions, workloads, rotation=35, ha="right")
    axes[0].legend(frameon=False)
    for index, variant in enumerate(("A0", "A1", "A2")):
        values = [next(float(r["fec_stall_cycle_ratio_vs_A0"])
                       if r["fec_stall_cycle_ratio_vs_A0"] != "" else math.nan
                       for r in comparison
                       if r["variant"] == variant and r["workload"] == workload)
                  for workload in WORKLOADS]
        axes[1].bar([p + (index - 1) * 0.25 for p in positions[:-1]], values,
                    width=0.24, label=variant)
    axes[1].axhline(1.0, color="black", linewidth=0.8)
    axes[1].set_ylabel("FEC stall cycles ratio vs A0")
    axes[1].set_xticks(positions, workloads, rotation=35, ha="right")
    axes[1].legend(frameon=False)
    for axis in axes:
        axis.grid(axis="y", alpha=0.25)
        axis.set_axisbelow(True)
        axis.spines[["top", "right"]].set_visible(False)
    fig.savefig(out / "active-intervention-ipc.png", dpi=200)
    fig.savefig(out / "active-intervention-ipc.pdf")
    plt.close(fig)


def plot_outcomes(out: Path, rows: list[dict[str, object]]) -> None:
    workloads = list(WORKLOADS)
    positions = list(range(len(workloads)))
    fig, axis = plt.subplots(figsize=(14, 5.5))
    for index, variant in enumerate(("A0", "A1", "A2")):
        values = [next(float(r["admissionTimelyUsefulPrefetches"])
                       for r in rows if r["variant"] == variant and
                       r["workload"] == workload) for workload in workloads]
        axis.bar([p + (index - 1) * 0.25 for p in positions], values,
                 width=0.24, label=f"{variant} useful")
    axis.set_ylabel("Timely useful prefetches")
    axis.set_title("Active PDIP usefulness outcomes")
    axis.set_xticks(positions, workloads, rotation=35, ha="right")
    axis.legend(frameon=False, ncol=3)
    axis.grid(axis="y", alpha=0.25)
    axis.set_axisbelow(True)
    axis.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(out / "active-intervention-outcomes.png", dpi=200)
    fig.savefig(out / "active-intervention-outcomes.pdf")
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--allow-missing-db", action="store_true",
        help="Accept formal light runs without per-event SQLite tracing.",
    )
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    rows, lifecycle_rows = collect(args.root, args.allow_missing_db)
    write_csv(args.out / "active-intervention-per-workload.csv", rows)
    write_csv(args.out / "active-intervention-lifecycle.csv", lifecycle_rows)
    comparison = make_comparison(rows)
    write_csv(args.out / "active-intervention-comparison.csv", comparison)
    plot_comparison(args.out, comparison)
    plot_outcomes(args.out, rows)
    print(f"validated_runs={len(rows)} workloads={len(WORKLOADS)} variants={len(VARIANTS)}")
    print(f"wrote {args.out / 'active-intervention-comparison.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
