#!/usr/bin/env python3
"""Analyze the baseline plus seven active PDIP trigger-key configurations."""

from __future__ import annotations

import argparse
import csv
import math
import sqlite3
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


VARIANTS = (
    ("baseline", "baseline", "baseline", ("baseline", "A0-baseline")),
    ("T0", "T0", "unified-trigger", ("unified-trigger", "A1-unified-trigger")),
    ("T0C", "T0C", "t0c-context", ("t0c-context",)),
    ("T1a", "T1a", "t1a-context", ("t1a-context",)),
    ("T1b", "T1b", "t1b-context", ("t1b-context",)),
    ("T1", "T1", "t1-context", ("t1-context", "A2-t1-context")),
    ("T2", "T2", "t2-context", ("t2-context",)),
    ("T3", "T3", "t3-context", ("t3-context",)),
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
PARENT = {"T0": "baseline", "T0C": "T0", "T1a": "T0", "T1b": "T0",
          "T1": "T0", "T2": "T1", "T3": "T2"}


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
        counts = {str(action): int(count) for action, count in conn.execute(
            "SELECT action,COUNT(*) FROM active_lifecycle_events GROUP BY action")}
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
        **{f"action_{action}": counts.get(action, 0) for action in ACTION_ORDER},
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
        "lifecycle_useful": "", "lifecycle_late": "", "lifecycle_unused": "",
        "lifecycle_timely": "", "lifecycle_max_live_target_count": "",
        "lifecycle_max_duplicate_target_references": "",
    }


def variant_root(root: Path, aliases: tuple[str, ...]) -> Path:
    for alias in aliases:
        candidate = root / alias
        if candidate.is_dir():
            return candidate
    raise ValueError(f"missing variant directory below {root}: {aliases[0]}")


def collect(root: Path, marker: str, allow_missing_db: bool = False
            ) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    rows: list[dict[str, object]] = []
    lifecycle_rows: list[dict[str, object]] = []
    for directory, variant, mode, aliases in VARIANTS:
        arm = variant_root(root, aliases)
        for workload in WORKLOADS:
            run = arm / workload / "pdip" / "simpoint-0"
            log = run / "gem5.log"
            stats = run / "stats.txt"
            db = run / "pdip-debug.sqlite.core1"
            if not log.is_file() or marker not in log.read_text(errors="replace"):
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
            hits = stats_values.get("predictorHits", 0.0)
            misses = stats_values.get("predictorMisses", 0.0)
            lookups = stats_values["tableLookups"]
            if abs(hits + misses - lookups) > 0.5:
                raise ValueError(f"{stats}: predictor hit/miss closure failed")
            if abs(stats_values.get("pdipWindowHits", 0.0) - hits) > 0.5:
                raise ValueError(f"{stats}: pdip window-hit closure failed")
            if stats_values.get("pdipWindowsClosed", 0.0) > \
                    stats_values.get("pdipWindowHits", 0.0) + 0.5:
                raise ValueError(f"{stats}: closed windows exceed hits")
            row: dict[str, object] = {
                "variant": variant, "key_mode": mode, "variant_dir": directory,
                "workload": workload, "path": str(run),
            }
            row.update(stats_values)
            life = lifecycle_summary(db) if db.is_file() else \
                unavailable_lifecycle_summary()
            row.update(life)
            rows.append(row)
            lifecycle_rows.append({
                "variant": variant, "key_mode": mode, "workload": workload,
                "path": str(db), **life,
            })
    return rows, lifecycle_rows


def geomean(values: list[float]) -> float:
    positive = [value for value in values if value > 0]
    return math.prod(positive) ** (1.0 / len(positive)) if positive else math.nan


def make_comparison(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    by_workload = {(str(row["variant"]), str(row["workload"])): row
                   for row in rows}
    result: list[dict[str, object]] = []
    labels = [variant for _, variant, _, _ in VARIANTS]
    for workload in WORKLOADS:
        base = by_workload[("baseline", workload)]
        for variant in labels:
            row = by_workload[(variant, workload)]
            parent = PARENT.get(variant, "")
            parent_row = by_workload.get((parent, workload), base)
            ipc_ratio = float(row["ipc"]) / float(base["ipc"])
            parent_ratio = float(row["ipc"]) / float(parent_row["ipc"])
            result.append({
                "variant": variant, "key_mode": row["key_mode"],
                "workload": workload, "ipc": row["ipc"],
                "ipc_ratio_vs_baseline": ipc_ratio,
                "ipc_change_pct_vs_baseline": 100.0 * (ipc_ratio - 1.0),
                "ipc_ratio_vs_parent": parent_ratio,
                "ipc_gain_pct_vs_parent": 100.0 * (parent_ratio - 1.0),
                "fec_stall_cycle_ratio_vs_baseline": (
                    float(row["fecDecodeStallCycles"]) /
                    max(1.0, float(base["fecDecodeStallCycles"]))),
                "table_hit_rate": float(row["predictorHits"]) /
                    max(1.0, float(row["tableLookups"])),
            })
    for variant in labels:
        values = [float(r["ipc_ratio_vs_baseline"]) for r in result
                  if r["variant"] == variant]
        result.append({
            "variant": variant,
            "key_mode": next(mode for _, label, mode, _ in VARIANTS
                              if label == variant),
            "workload": "GeoMean", "ipc": "",
            "ipc_ratio_vs_baseline": geomean(values),
            "ipc_change_pct_vs_baseline": 100.0 * (geomean(values) - 1.0),
            "ipc_ratio_vs_parent": "", "ipc_gain_pct_vs_parent": "",
            "fec_stall_cycle_ratio_vs_baseline": "", "table_hit_rate": "",
        })
    return result


def table_pressure_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    fields = ("variant", "key_mode", "workload", "tableLookups", "predictorHits",
              "predictorMisses", "trainingEvents", "tableInsertions",
              "tableReplacements", "candidates", "issued", "pdipWindowHits",
              "pdipWindowsClosed")
    return [{field: row.get(field, "") for field in fields} for row in rows]


def outcome_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    fields = ("variant", "key_mode", "workload", "admissionTimelyUsefulPrefetches",
              "admissionLatePrefetches", "admissionUnusedPrefetches",
              "admissionLiveDuplicateTargetReferences", "admissionUniqueLiveTargets",
              "admissionLiveTargetsWithMultipleTriggers",
              "admissionMaxTriggersPerLiveTarget")
    return [{field: row.get(field, "") for field in fields} for row in rows]


def grouped_plot(path: Path, comparison: list[dict[str, object]], field: str,
                 ylabel: str, title: str, include_geomean: bool = True) -> None:
    labels = [variant for _, variant, _, _ in VARIANTS]
    workloads = list(WORKLOADS) + (["GeoMean"] if include_geomean else [])
    positions = list(range(len(workloads)))
    fig, axis = plt.subplots(figsize=(max(14, len(workloads) * 0.9), 5.8))
    width = 0.84 / len(labels)
    for index, variant in enumerate(labels):
        values = [next(float(row[field]) for row in comparison
                       if row["variant"] == variant and row["workload"] == workload)
                  for workload in workloads]
        offset = (index - (len(labels) - 1) / 2) * width
        axis.bar([position + offset for position in positions], values,
                 width=width, label=variant)
    if "ratio" in field:
        axis.axhline(1.0, color="black", linewidth=0.8)
    axis.set_ylabel(ylabel)
    axis.set_title(title)
    axis.set_xticks(positions, workloads, rotation=35, ha="right")
    axis.legend(frameon=False, ncol=4)
    axis.grid(axis="y", alpha=0.25)
    axis.set_axisbelow(True)
    axis.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path.with_suffix(".png"), dpi=200)
    fig.savefig(path.with_suffix(".pdf"))
    plt.close(fig)


def table_pressure_plot(path: Path, rows: list[dict[str, object]]) -> None:
    labels = [variant for _, variant, _, _ in VARIANTS]
    workloads = list(WORKLOADS)
    positions = list(range(len(workloads)))
    fig, axes = plt.subplots(3, 1, figsize=(14, 12), constrained_layout=True)
    panels = (
        (("tableLookups", "predictorHits", "predictorMisses"),
         "PDIP lookup and hit pressure"),
        (("trainingEvents", "tableInsertions", "tableReplacements"),
         "PDIP training and table pressure"),
        (("candidates", "issued"), "PDIP candidate and issue volume"),
    )
    for panel, (axis, (fields, title)) in enumerate(zip(axes, panels)):
        width = 0.82 / (len(labels) * len(fields))
        for vindex, variant in enumerate(labels):
            for findex, field in enumerate(fields):
                values = [float(next(row[field] for row in rows
                                     if row["variant"] == variant and
                                     row["workload"] == workload))
                          for workload in workloads]
                offset = (vindex * len(fields) + findex -
                          (len(labels) * len(fields) - 1) / 2) * width
                axis.bar([position + offset for position in positions], values,
                         width=width, label=f"{variant} {field}")
        axis.set_title(title)
        axis.set_xticks(positions, workloads, rotation=35, ha="right")
        axis.grid(axis="y", alpha=0.2)
        axis.set_axisbelow(True)
        axis.spines[["top", "right"]].set_visible(False)
    axes[0].legend(frameon=False, ncol=4, fontsize=7)
    fig.savefig(path.with_suffix(".png"), dpi=200)
    fig.savefig(path.with_suffix(".pdf"))
    plt.close(fig)


def trigger_gain_plot(path: Path, comparison: list[dict[str, object]]) -> None:
    labels = [variant for _, variant, _, _ in VARIANTS if variant != "baseline"]
    workloads = list(WORKLOADS)
    positions = list(range(len(workloads)))
    fig, axis = plt.subplots(figsize=(14, 5.8))
    width = 0.86 / len(labels)
    for index, variant in enumerate(labels):
        values = [next(float(row["ipc_gain_pct_vs_parent"]) for row in comparison
                       if row["variant"] == variant and
                       row["workload"] == workload)
                  for workload in workloads]
        offset = (index - (len(labels) - 1) / 2) * width
        axis.bar([position + offset for position in positions], values,
                 width=width, label=variant)
    axis.axhline(0.0, color="black", linewidth=0.8)
    axis.set_ylabel("IPC gain vs parent key (%)")
    axis.set_title("Incremental active trigger-key IPC gains")
    axis.set_xticks(positions, workloads, rotation=35, ha="right")
    axis.legend(frameon=False, ncol=4)
    axis.grid(axis="y", alpha=0.25)
    axis.set_axisbelow(True)
    axis.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path.with_suffix(".png"), dpi=200)
    fig.savefig(path.with_suffix(".pdf"))
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--marker", default="end of SimPoint interval")
    parser.add_argument("--allow-missing-db", action="store_true",
                        help="Accept formal light runs without per-event SQLite tracing.")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    rows, lifecycle_rows = collect(args.root, args.marker, args.allow_missing_db)
    write_csv(args.out / "active-seven-key-per-workload.csv", rows)
    write_csv(args.out / "active-seven-key-lifecycle.csv", lifecycle_rows)
    comparison = make_comparison(rows)
    write_csv(args.out / "active-seven-key-comparison.csv", comparison)
    write_csv(args.out / "active-seven-key-table-pressure.csv",
              table_pressure_rows(rows))
    write_csv(args.out / "active-seven-key-outcomes.csv", outcome_rows(rows))
    grouped_plot(args.out / "active-seven-key-ipc", comparison,
                 "ipc_ratio_vs_baseline", "IPC ratio vs baseline",
                 "Active seven-key IPC")
    grouped_plot(args.out / "active-seven-key-fec-stall", comparison,
                 "fec_stall_cycle_ratio_vs_baseline",
                 "FEC stall-cycle ratio vs baseline",
                 "Active seven-key FEC stall cycles", include_geomean=False)
    table_pressure_plot(args.out / "active-seven-key-hit-issued-table-pressure", rows)
    trigger_gain_plot(args.out / "active-seven-key-trigger-key-gains", comparison)
    print(f"validated_runs={len(rows)} workloads={len(WORKLOADS)} variants={len(VARIANTS)}")
    print(f"wrote {args.out / 'active-seven-key-comparison.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
