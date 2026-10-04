#!/usr/bin/env python3
"""Analyze the baseline plus seven active PDIP trigger-key configurations."""

from __future__ import annotations

import argparse
import csv
import math
from pathlib import Path

from active_seven_key_common import load_points, validate_run

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


VARIANTS = (
    ("baseline", "baseline", "baseline", ("baseline", "A0-baseline")),
    ("unified-trigger", "T0", "unified-trigger", ("unified-trigger", "A1-unified-trigger")),
    ("t0c-context", "T0C", "t0c-context", ("t0c-context",)),
    ("t1a-context", "T1a", "t1a-context", ("t1a-context",)),
    ("t1b-context", "T1b", "t1b-context", ("t1b-context",)),
    ("t1-context", "T1", "t1-context", ("t1-context", "A2-t1-context")),
    ("t2-context", "T2", "t2-context", ("t2-context",)),
    ("t3-context", "T3", "t3-context", ("t3-context",)),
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
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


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


def collect(root: Path, points: dict[str, int], warmup: int = 10_000_000,
            measurement: int = 100_000_000
            ) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    rows, lifecycle_rows = [], []
    for directory, variant, mode, aliases in VARIANTS:
        arm = variant_root(root, aliases)
        for workload in WORKLOADS:
            sid = points[workload]
            run = arm / workload / "pdip" / f"simpoint-{sid}"
            values = validate_run(run, mode, sid, warmup=warmup, measurement=measurement)
            life = unavailable_lifecycle_summary()
            rows.append({"variant": variant, "key_mode": mode,
                         "variant_dir": directory, "workload": workload,
                         "simpoint": sid, "path": str(run), **values, **life})
            lifecycle_rows.append({"variant": variant, "key_mode": mode,
                                   "workload": workload, "simpoint": sid,
                                   "path": str(run), **life})
    return rows, lifecycle_rows


def geomean(values: list[float]) -> float:
    if not values or any(not math.isfinite(v) or v <= 0 for v in values):
        raise ValueError("GeoMean requires all positive finite normalized IPC ratios")
    return math.exp(sum(math.log(v) for v in values) / len(values))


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
                "ipc_ratio_vs_A0": ipc_ratio,
                "ipc_change_pct_vs_baseline": 100.0 * (ipc_ratio - 1.0),
                "ipc_ratio_vs_parent": parent_ratio,
                "ipc_gain_pct_vs_parent": 100.0 * (parent_ratio - 1.0),
                "fec_stall_cycle_ratio_vs_baseline": (
                    float(row["fecDecodeStallCycles"]) /
                    float(base["fecDecodeStallCycles"])
                    if float(base["fecDecodeStallCycles"]) else math.nan),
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
            "ipc_ratio_vs_A0": geomean(values),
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
    fig, axes = plt.subplots(3, 2, figsize=(19, 14), constrained_layout=True)
    for axis, field in zip(axes.flat, ("predictorHits", "issued", "tableInsertions",
                                      "tableReplacements", "admissionLiveDuplicateTargetReferences",
                                      "admissionUniqueLiveTargets")):
        width = 0.84 / len(labels)
        for index, label in enumerate(labels):
            values = [float(next(r[field] for r in rows
                                 if r["variant"] == label and r["workload"] == workload))
                      for workload in WORKLOADS]
            axis.bar([x + (index - 3.5) * width for x in range(len(WORKLOADS))],
                     values, width=width, label=label)
        axis.set_title(field)
        axis.set_xticks(range(len(WORKLOADS)), WORKLOADS, rotation=55, ha="right", fontsize=8)
        axis.grid(axis="y", alpha=0.2)
        axis.set_axisbelow(True)
        axis.spines[["top", "right"]].set_visible(False)
    axes[0, 0].legend(frameon=False, ncol=4, fontsize=8)
    fig.savefig(path.with_suffix(".png"), dpi=200)
    fig.savefig(path.with_suffix(".pdf"))
    plt.close(fig)


PAIRS = (("T0", "baseline"), ("T0C", "T0"), ("T1a", "T0"), ("T1b", "T0"),
         ("T1", "T1a"), ("T1", "T1b"), ("T2", "T1"), ("T3", "T2"))


def incremental_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    by_key = {(r["variant"], r["workload"]): r for r in rows}
    output = []
    for child, parent in PAIRS:
        pair_rows = []
        for workload in WORKLOADS:
            left, right = by_key[(child, workload)], by_key[(parent, workload)]
            ratio = float(left["ipc"]) / float(right["ipc"])
            pair_rows.append({"comparison": f"{child} vs {parent}", "workload": workload,
                              "ipc_ratio": ratio, "ipc_gain_pct": 100 * (ratio - 1)})
        ratio = geomean([float(r["ipc_ratio"]) for r in pair_rows])
        output.extend(pair_rows)
        output.append({"comparison": f"{child} vs {parent}", "workload": "GeoMean",
                       "ipc_ratio": ratio, "ipc_gain_pct": 100 * (ratio - 1)})
    return output


def trigger_gain_plot(path: Path, increments: list[dict[str, object]]) -> None:
    fig, axis = plt.subplots(figsize=(15, 6))
    workloads = list(WORKLOADS) + ["GeoMean"]
    width = 0.86 / len(PAIRS)
    for index, (child, parent) in enumerate(PAIRS):
        label = f"{child} vs {parent}"
        values = [next(float(r["ipc_gain_pct"]) for r in increments
                       if r["comparison"] == label and r["workload"] == workload)
                  for workload in workloads]
        axis.bar([x + (index - 3.5) * width for x in range(len(workloads))],
                 values, width=width, label=label)
    axis.axhline(0, color="black", linewidth=0.8)
    axis.set_ylabel("Incremental IPC gain (%)")
    axis.set_xticks(range(len(workloads)), workloads, rotation=40, ha="right")
    axis.legend(frameon=False, ncol=4)
    axis.grid(axis="y", alpha=0.25)
    axis.set_axisbelow(True)
    fig.tight_layout()
    fig.savefig(path.with_suffix(".png"), dpi=200)
    fig.savefig(path.with_suffix(".pdf"))
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--quick-points", type=Path, required=True)
    parser.add_argument("--warmup-insts", type=int, default=10_000_000)
    parser.add_argument("--measurement-insts", type=int, default=100_000_000)
    parser.add_argument("--allow-missing-db", action="store_true",
                        help="Compatibility option; this matrix always omits event SQLite.")
    args = parser.parse_args()
    rows, lifecycle_rows = collect(args.root, load_points(args.quick_points),
                                   args.warmup_insts, args.measurement_insts)
    args.out.mkdir(parents=True, exist_ok=True)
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
    increments = incremental_rows(rows)
    write_csv(args.out / "active-seven-key-increments.csv", increments)
    trigger_gain_plot(args.out / "active-seven-key-trigger-key-gains", increments)
    totals = [{"variant": variant, "key_mode": mode,
               **{metric: sum(float(r[metric]) for r in rows if r["variant"] == variant)
                  for metric in METRICS if metric not in ("ipc", "admissionMaxTriggersPerLiveTarget")}}
              for _, variant, mode, _ in VARIANTS]
    write_csv(args.out / "active-seven-key-counter-totals.csv", totals)
    print(f"validated_runs={len(rows)} workloads={len(WORKLOADS)} variants={len(VARIANTS)}")
    print(f"wrote {args.out / 'active-seven-key-comparison.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
