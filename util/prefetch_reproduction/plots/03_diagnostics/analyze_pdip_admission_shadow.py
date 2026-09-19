#!/usr/bin/env python3
"""Analyze observation-only PDIP admission, lifetime, and outcome counters."""

from __future__ import annotations

import argparse
import csv
import math
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


PREFIX = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."
COUNT_NAMES = ("Count1", "Count2", "Count3", "Count4", "Count5To16", "Count17Plus")
COUNT_LABELS = ("1", "2", "3", "4", "5-16", "17+")
GAP_NAMES = ("Gap0", "Gap1", "Gap2To3", "Gap4To7", "Gap8To15", "Gap16To31", "Gap32To63", "Gap64Plus")
GAP_LABELS = ("0", "1", "2-3", "4-7", "8-15", "16-31", "32-63", "64+")
LIFETIME_NAMES = ("Gap0", "Gap1", "Gap2To3", "Gap4To7", "Gap8To15", "Gap16Plus")
LIFETIME_LABELS = ("0", "1", "2-3", "4-7", "8-15", "16+")
FANOUT_NAMES = ("Trigger1", "Trigger2", "Trigger3To4", "Trigger5To8", "Trigger9Plus")
FANOUT_LABELS = ("1", "2", "3-4", "5-8", "9+")
OUTCOME_NAMES = ("TimelyUseful", "Late", "Unused")
COLORS = ("#4c78a8", "#f58518", "#e45756", "#54a24b", "#b279a2", "#79706e", "#9d755d", "#bab0ac")
SUMMARY_SCALARS = (
    "admissionConfirmedNewTriggerAllocations",
    "admissionConfirmedExistingTriggerUpdates",
    "admissionAllocatedIntoInvalidWay",
    "admissionAllocationsCausingReplacement",
    "admissionEvictedBeforeFirstLookup",
    "admissionTimelyUsefulPrefetches",
    "admissionLatePrefetches",
    "admissionUnusedPrefetches",
    "admissionOutcomesWithoutMeasuredCorrelation",
)


def parse_stats(path: Path) -> dict[str, int]:
    values: dict[str, int] = {}
    pattern = re.compile(rf"^{re.escape(PREFIX)}(admission\S+)\s+([0-9]+)", re.MULTILINE)
    for name, value in pattern.findall(path.read_text(errors="replace")):
        values[name] = int(value)
    return values


def require(stats: dict[str, int], name: str, path: Path) -> int:
    if name not in stats:
        raise ValueError(f"missing {PREFIX + name}: {path}")
    return stats[name]


def collect(root: Path, expected: int,
            config_name: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    incomplete: list[Path] = []
    for stats_path in sorted(root.glob(
            f"*/{config_name}/simpoint-*/stats.txt")):
        log = stats_path.with_name("gem5.log")
        if not log.exists() or "end of SimPoint interval" not in log.read_text(errors="replace"):
            incomplete.append(stats_path.parent)
            continue
        stats = parse_stats(stats_path)
        require(stats, "admissionUniqueTargets", stats_path)
        rows.append({
            "workload": stats_path.parents[2].name,
            "simpoint": stats_path.parent.name,
            "path": stats_path,
            "stats": stats,
        })
    if len(rows) != expected:
        suffix = f"; {len(incomplete)} discovered runs lack completion marker" if incomplete else ""
        raise SystemExit(f"incomplete PDIP result: completed {len(rows)}/{expected} below {root}{suffix}")
    return rows


def overall(rows: list[dict[str, object]], name: str) -> int:
    return sum(require(row["stats"], name, row["path"]) for row in rows)  # type: ignore[arg-type]


def write_csv(path: Path, fields: list[str], records: list[dict[str, object]]) -> None:
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows({
            key: ("N/A" if isinstance(value, float) and math.isnan(value) else value)
            for key, value in record.items()
        } for record in records)


def display_name(workload: object) -> str:
    return str(workload).removeprefix("benchbase-").replace(
        ".no_security_features", "").replace(".dacapo-new", "").replace(
        ".final", "")


def rate(numerator: int, denominator: int) -> float:
    return 100.0 * numerator / denominator if denominator else math.nan


def geomean(values: list[float]) -> tuple[float, int]:
    valid = [value for value in values if not math.isnan(value)]
    if not valid:
        return math.nan, 0
    if any(value == 0.0 for value in valid):
        return 0.0, len(valid)
    return math.exp(sum(math.log(value) for value in valid) / len(valid)), len(valid)


def save_grouped_rates(path: Path, title: str, ylabel: str,
                       labels: list[str], series: list[tuple[str, list[float]]]) -> None:
    width = 0.78 / len(series)
    x = list(range(len(labels)))
    fig, ax = plt.subplots(figsize=(16, 6.2))
    for index, (name, values) in enumerate(series):
        positions = [value + (index - (len(series) - 1) / 2) * width for value in x]
        bars = ax.bar(positions, [0.0 if math.isnan(value) else value for value in values],
                      width=width, label=name, color=COLORS[index])
        for bar, value in zip(bars, values):
            if math.isnan(value):
                ax.text(bar.get_x() + bar.get_width() / 2, 1.0, "N/A",
                        ha="center", va="bottom", rotation=90, fontsize=7)
    if len(labels) >= 2:
        ax.axvline(len(labels) - 2.5, color="black", linestyle="--", alpha=0.45)
    ax.set_xticks(x, labels, rotation=30, ha="right")
    ax.set_ylim(0, 100)
    ax.set_ylabel(ylabel)
    ax.set_title(title)
    ax.legend(frameon=False, ncol=min(4, len(series)))
    ax.grid(axis="y", alpha=0.2)
    fig.tight_layout()
    fig.savefig(path.with_suffix(".png"), dpi=220)
    fig.savefig(path.with_suffix(".pdf"))
    plt.close(fig)


def save_stacked(path: Path, title: str, ylabel: str, xlabels: tuple[str, ...],
                 series: list[tuple[str, list[int]]]) -> None:
    totals = [sum(values[i] for _, values in series) for i in range(len(xlabels))]
    bottom = [0.0] * len(xlabels)
    fig, ax = plt.subplots(figsize=(11, 5.8))
    for index, (label, values) in enumerate(series):
        shares = [100.0 * value / total if total else 0.0 for value, total in zip(values, totals)]
        ax.bar(xlabels, shares, bottom=bottom, label=label, color=COLORS[index % len(COLORS)])
        bottom = [a + b for a, b in zip(bottom, shares)]
    ax.set_ylim(0, 100)
    ax.set_ylabel(ylabel)
    ax.set_title(title)
    ax.legend(frameon=False, ncol=min(4, len(series)))
    ax.grid(axis="y", alpha=0.2)
    fig.tight_layout()
    fig.savefig(path.with_suffix(".png"), dpi=220)
    fig.savefig(path.with_suffix(".pdf"))
    plt.close(fig)


def target_fanout(rows: list[dict[str, object]], out: Path) -> None:
    scalar_names = (
        "admissionUniqueTargets", "admissionUniqueCorrelations",
        "admissionCorrelationsOnMultiTriggerTargets", "admissionUniqueLiveTargets",
        "admissionLiveTargetsWithMultipleTriggers", "admissionLiveDuplicateTargetReferences",
        "admissionMaxTriggersPerLiveTarget", "admissionTargetInsertionsAlreadyReferenced",
    )
    records: list[dict[str, object]] = []
    for row in rows:
        record: dict[str, object] = {"workload": row["workload"], "simpoint": row["simpoint"]}
        for name in scalar_names:
            record[name] = require(row["stats"], name, row["path"])  # type: ignore[arg-type]
        for bucket in FANOUT_NAMES:
            record[bucket] = require(row["stats"], f"admissionTargetTriggerFanout::{bucket}", row["path"])  # type: ignore[arg-type]
        if sum(int(record[b]) for b in FANOUT_NAMES) != record["admissionUniqueTargets"]:
            raise ValueError(f"fanout bucket sum mismatch: {row['path']}")
        records.append(record)
    total = {"workload": "Overall", "simpoint": "-"}
    for name in (*scalar_names, *FANOUT_NAMES):
        counter = name if name.startswith("admission") else f"admissionTargetTriggerFanout::{name}"
        total[name] = (max(require(row["stats"], counter, row["path"]) for row in rows)  # type: ignore[arg-type]
                       if name == "admissionMaxTriggersPerLiveTarget" else overall(rows, counter))
    records.append(total)
    write_csv(out / "target-trigger-fanout.csv", ["workload", "simpoint", *scalar_names, *FANOUT_NAMES], records)
    values = [[overall(rows, f"admissionTargetTriggerFanout::{bucket}") for bucket in FANOUT_NAMES]]
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.bar(FANOUT_LABELS, values[0], color=COLORS[:len(FANOUT_NAMES)])
    ax.set_xlabel("Unique triggers per physical target")
    ax.set_ylabel("Unique physical targets")
    ax.set_title("PDIP target-to-trigger fanout (all completed workloads)")
    ax.grid(axis="y", alpha=0.2)
    fig.tight_layout(); fig.savefig(out / "target-trigger-fanout.png", dpi=220); fig.savefig(out / "target-trigger-fanout.pdf"); plt.close(fig)


def count_gap(rows: list[dict[str, object]], out: Path, stem: str, vector: str, title: str) -> None:
    records: list[dict[str, object]] = []
    series: list[tuple[str, list[int]]] = []
    for gap, gap_label in zip(GAP_NAMES, GAP_LABELS):
        values = []
        for count, count_label in zip(COUNT_NAMES, COUNT_LABELS):
            name = f"{vector}::{count}_{gap}"
            value = overall(rows, name)
            records.append({"final_count": count_label, "gap_epochs": gap_label, "adjacent_pairs": value})
            values.append(value)
        series.append((gap_label, values))
    write_csv(out / f"{stem}.csv", ["final_count", "gap_epochs", "adjacent_pairs"], records)
    save_stacked(out / stem, title, "Adjacent-pair share within final-count group (%)", COUNT_LABELS, series)


def lifetime(rows: list[dict[str, object]], out: Path) -> None:
    vectors = (
        ("ConfirmationToFirstLookup", "admissionConfirmationToFirstLookupGap"),
        ("InsertionToEarlyEviction", "admissionInsertionToEvictionGap"),
        ("VictimReuse", "admissionVictimReuseGap"),
        ("VictimReinsert", "admissionVictimReinsertGap"),
    )
    records = []
    by_vector: dict[str, list[int]] = {}
    for label, vector in vectors:
        values = []
        for gap, gap_label in zip(LIFETIME_NAMES, LIFETIME_LABELS):
            value = overall(rows, f"{vector}::{gap}")
            records.append({"lifetime": label, "gap_epochs": gap_label, "events": value})
            values.append(value)
        by_vector[label] = values
    write_csv(out / "admission-lifetime.csv", ["lifetime", "gap_epochs", "events"], records)
    series = [
        (gap_label, [by_vector[label][gap_index] for label, _ in vectors])
        for gap_index, gap_label in enumerate(LIFETIME_LABELS)
    ]
    save_stacked(out / "admission-lifetime", "PDIP allocation and victim lifetime gaps",
                 "Gap share within event class (%)", tuple(label for label, _ in vectors), series)


def outcomes(rows: list[dict[str, object]], out: Path) -> None:
    records = []
    series = []
    for outcome in OUTCOME_NAMES:
        values = []
        for count, count_label in zip(COUNT_NAMES, COUNT_LABELS):
            value = overall(rows, f"admissionOutcomesByCorrelationCount::{count}_{outcome}")
            records.append({"final_correlation_count": count_label, "outcome": outcome, "events": value})
            values.append(value)
        series.append((outcome, values))
    write_csv(out / "prefetch-outcome-by-admission.csv", ["final_correlation_count", "outcome", "events"], records)
    save_stacked(out / "prefetch-outcome-by-admission", "PDIP outcome by final correlation count",
                 "Outcome share within final-count group (%)", COUNT_LABELS, series)


def summary(rows: list[dict[str, object]], out: Path) -> None:
    records: list[dict[str, object]] = []
    for row in rows:
        record: dict[str, object] = {"workload": row["workload"], "simpoint": row["simpoint"]}
        for name in SUMMARY_SCALARS:
            record[name] = require(row["stats"], name, row["path"])  # type: ignore[arg-type]
        first_lookups = sum(
            require(row["stats"], f"admissionConfirmationToFirstLookupGap::{gap}", row["path"])  # type: ignore[arg-type]
            for gap in LIFETIME_NAMES
        )
        bucketed_outcomes = sum(
            require(row["stats"], f"admissionOutcomesByCorrelationCount::{count}_{outcome}", row["path"])  # type: ignore[arg-type]
            for count in COUNT_NAMES for outcome in OUTCOME_NAMES
        )
        if record["admissionConfirmedNewTriggerAllocations"] != (
            record["admissionAllocatedIntoInvalidWay"] +
            record["admissionAllocationsCausingReplacement"]
        ):
            raise ValueError(f"new-allocation breakdown mismatch: {row['path']}")
        all_outcomes = sum(int(record[name]) for name in (
            "admissionTimelyUsefulPrefetches", "admissionLatePrefetches",
            "admissionUnusedPrefetches"))
        if bucketed_outcomes + int(record["admissionOutcomesWithoutMeasuredCorrelation"]) != all_outcomes:
            raise ValueError(f"outcome attribution mismatch: {row['path']}")
        record["admissionFirstLookups"] = first_lookups
        record["admissionStillPendingFirstLookupAtDump"] = (
            int(record["admissionConfirmedNewTriggerAllocations"]) - first_lookups -
            int(record["admissionEvictedBeforeFirstLookup"])
        )
        record["admissionBucketedOutcomes"] = bucketed_outcomes
        records.append(record)
    total: dict[str, object] = {"workload": "Overall", "simpoint": "-"}
    for field in (*SUMMARY_SCALARS, "admissionFirstLookups",
                  "admissionStillPendingFirstLookupAtDump", "admissionBucketedOutcomes"):
        total[field] = sum(int(record[field]) for record in records)
    records.append(total)
    fields = ["workload", "simpoint", *SUMMARY_SCALARS, "admissionFirstLookups",
              "admissionStillPendingFirstLookupAtDump", "admissionBucketedOutcomes"]
    write_csv(out / "admission-summary.csv", fields, records)


def workload_target_fanout(rows: list[dict[str, object]], out: Path) -> None:
    records: list[dict[str, object]] = []
    for row in rows:
        total = require(row["stats"], "admissionUniqueTargets", row["path"])  # type: ignore[arg-type]
        buckets = {
            label: require(row["stats"], f"admissionTargetTriggerFanout::{name}", row["path"])  # type: ignore[arg-type]
            for name, label in zip(FANOUT_NAMES, FANOUT_LABELS)
        }
        record: dict[str, object] = {
            "workload": row["workload"], "unique_targets": total,
            "multi_trigger_targets": total - buckets["1"],
            "multi_trigger_pct": rate(total - buckets["1"], total),
        }
        for label, value in buckets.items():
            record[f"fanout_{label}_targets"] = value
            record[f"fanout_{label}_pct"] = rate(value, total)
        records.append(record)
    pooled_total = overall(rows, "admissionUniqueTargets")
    pooled_one = overall(rows, "admissionTargetTriggerFanout::Trigger1")
    overall_record: dict[str, object] = {
        "workload": "Overall", "unique_targets": pooled_total,
        "multi_trigger_targets": pooled_total - pooled_one,
        "multi_trigger_pct": rate(pooled_total - pooled_one, pooled_total),
    }
    for name, label in zip(FANOUT_NAMES, FANOUT_LABELS):
        value = overall(rows, f"admissionTargetTriggerFanout::{name}")
        overall_record[f"fanout_{label}_targets"] = value
        overall_record[f"fanout_{label}_pct"] = rate(value, pooled_total)
    gm_record: dict[str, object] = {
        "workload": "GeoMean", "unique_targets": "",
        "multi_trigger_targets": "",
    }
    gm_record["multi_trigger_pct"], gm_record["multi_trigger_pct_valid_workloads"] = geomean(
        [float(record["multi_trigger_pct"]) for record in records])
    for label in FANOUT_LABELS:
        gm_record[f"fanout_{label}_targets"] = "N/A"
        gm_record[f"fanout_{label}_pct"] = "N/A"
    records.extend((overall_record, gm_record))
    fields = ["workload", "unique_targets", "multi_trigger_targets",
              "multi_trigger_pct"]
    for label in FANOUT_LABELS:
        fields.extend((f"fanout_{label}_targets", f"fanout_{label}_pct"))
    fields.append("multi_trigger_pct_valid_workloads")
    for record in records:
        for field in fields:
            record.setdefault(field, "")
    write_csv(out / "target-trigger-fanout-by-workload.csv", fields, records)

    breakdown_records = records[:-1]
    breakdown_labels = [
        f"{display_name(record['workload'])}\nN={int(record['unique_targets']):,}"
        for record in breakdown_records
    ]
    geomean_multi = float(gm_record["multi_trigger_pct"])
    fig, breakdown_ax = plt.subplots(figsize=(17, 7.5))
    x_breakdown = list(range(len(breakdown_records)))
    bottom = [0.0] * len(breakdown_records)
    for index, label in enumerate(FANOUT_LABELS):
        values = [float(record[f"fanout_{label}_pct"])
                  for record in breakdown_records]
        bars = breakdown_ax.bar(x_breakdown, values, bottom=bottom,
                                label=f"Fanout {label}", color=COLORS[index])
        for bar, value, base in zip(bars, values, bottom):
            if value >= 3.0:
                breakdown_ax.text(
                    bar.get_x() + bar.get_width() / 2, base + value / 2,
                    f"{value:.1f}%", ha="center", va="center", fontsize=7,
                    color="white" if index in (0, 2, 4) else "black")
        bottom = [old + value for old, value in zip(bottom, values)]
    breakdown_ax.axvline(len(breakdown_records) - 1.5, color="black",
                         linestyle="--", alpha=0.45)
    for index, record in enumerate(breakdown_records):
        breakdown_ax.text(
            index, 101.2, f">1: {float(record['multi_trigger_pct']):.1f}%",
            ha="center", va="bottom", fontsize=8, fontweight="bold")
    breakdown_ax.set_xticks(x_breakdown, breakdown_labels, rotation=28,
                            ha="right")
    breakdown_ax.set_ylim(0, 108)
    breakdown_ax.set_ylabel("Physical-target fanout breakdown (%)")
    breakdown_ax.set_title(
        "Physical-target unique-trigger fanout by workload "
        f"(Fanout > 1 GeoMean: {geomean_multi:.1f}%)")
    breakdown_ax.legend(frameon=False, ncol=5, loc="upper center",
                        bbox_to_anchor=(0.5, 1.0))
    breakdown_ax.grid(axis="y", alpha=0.2)
    fig.tight_layout()
    fig.savefig(out / "target-trigger-fanout-by-workload.png", dpi=220)
    fig.savefig(out / "target-trigger-fanout-by-workload.pdf")
    plt.close(fig)


def workload_count_gap(rows: list[dict[str, object]], out: Path,
                       stem: str, vector: str, title: str) -> None:
    count_pairs = (
        ("Count2", "2"), ("Count3", "3"), ("Count4", "4"),
        ("Count5To16", "5-16"), ("Count17Plus", "17+"),
    )
    records: list[dict[str, object]] = []
    for row in rows:
        record: dict[str, object] = {"workload": row["workload"]}
        for count, label in count_pairs:
            buckets = {
                gap: require(row["stats"], f"{vector}::{count}_{gap}", row["path"])  # type: ignore[arg-type]
                for gap in GAP_NAMES
            }
            total = sum(buckets.values())
            record[f"count{label}_pairs"] = total
            for gap, value in buckets.items():
                record[f"count{label}_{gap}_pairs"] = value
                record[f"count{label}_{gap}_pct"] = rate(value, total)
            record[f"count{label}_gap64plus_pct"] = rate(
                buckets["Gap64Plus"], total)
        records.append(record)
    overall_record: dict[str, object] = {"workload": "Overall"}
    gm_record: dict[str, object] = {"workload": "GeoMean"}
    for count, label in count_pairs:
        total = sum(int(record[f"count{label}_pairs"]) for record in records)
        overall_record[f"count{label}_pairs"] = total
        for gap in GAP_NAMES:
            value = overall(rows, f"{vector}::{count}_{gap}")
            overall_record[f"count{label}_{gap}_pairs"] = value
            overall_record[f"count{label}_{gap}_pct"] = rate(value, total)
            gm_record[f"count{label}_{gap}_pairs"] = "N/A"
            gm_record[f"count{label}_{gap}_pct"] = "N/A"
        overall_record[f"count{label}_gap64plus_pct"] = rate(
            int(overall_record[f"count{label}_Gap64Plus_pairs"]), total)
        gm_record[f"count{label}_pairs"] = ""
        gm_record[f"count{label}_gap64plus_pct"], gm_record[f"count{label}_valid_workloads"] = geomean(
            [float(record[f"count{label}_gap64plus_pct"]) for record in records]
        )
    records.extend((overall_record, gm_record))
    fields = ["workload"]
    for _, label in count_pairs:
        fields.append(f"count{label}_pairs")
        for gap in GAP_NAMES:
            fields.extend((f"count{label}_{gap}_pairs",
                           f"count{label}_{gap}_pct"))
        fields.extend((f"count{label}_gap64plus_pct",
                       f"count{label}_valid_workloads"))
    for record in records:
        for field in fields:
            record.setdefault(field, "")
    write_csv(out / f"{stem}-by-workload.csv", fields, records)

    plot_records = records[:-1]
    x = list(range(len(plot_records)))
    xlabels = [display_name(record["workload"]) for record in plot_records]
    fig, axes = plt.subplots(
        len(count_pairs), 1, figsize=(17, 22.5), sharex=True)
    for axis, (_, label) in zip(axes, count_pairs):
        bottom = [0.0] * len(plot_records)
        for index, (gap, gap_label) in enumerate(zip(GAP_NAMES, GAP_LABELS)):
            values = [float(record[f"count{label}_{gap}_pct"])
                      for record in plot_records]
            bars = axis.bar(x, values, bottom=bottom, label=gap_label,
                            color=COLORS[index])
            for bar, value, base in zip(bars, values, bottom):
                if value >= 5.0:
                    axis.text(bar.get_x() + bar.get_width() / 2,
                              base + value / 2, f"{value:.1f}%",
                              ha="center", va="center", fontsize=7,
                              color="white" if index in (0, 2, 5, 7)
                              else "black")
            bottom = [old + value for old, value in zip(bottom, values)]
        for position, record in enumerate(plot_records):
            axis.text(
                position, 101.0,
                f"64+: {float(record[f'count{label}_gap64plus_pct']):.1f}%\n"
                f"N={int(record[f'count{label}_pairs']):,}",
                ha="center", va="bottom", fontsize=7, fontweight="bold")
        gm = float(gm_record[f"count{label}_gap64plus_pct"])
        axis.axvline(len(plot_records) - 1.5, color="black",
                     linestyle="--", alpha=0.45)
        axis.set_ylim(0, 112)
        axis.set_ylabel("Adjacent-pair breakdown (%)")
        axis.set_title(f"Final count {label} (64+ gap GeoMean: {gm:.1f}%)")
        axis.grid(axis="y", alpha=0.2)
    handles, legend_labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, legend_labels, title="Epoch gap", frameon=False,
               ncol=8, loc="upper center", bbox_to_anchor=(0.5, 0.965))
    axes[-1].set_xticks(x, xlabels, rotation=28, ha="right")
    fig.suptitle(title, fontsize=16, y=0.995)
    fig.tight_layout(rect=(0, 0, 1, 0.935))
    fig.savefig(out / f"{stem}-by-workload.png", dpi=220)
    fig.savefig(out / f"{stem}-by-workload.pdf")
    plt.close(fig)


def workload_lifetime(rows: list[dict[str, object]], out: Path) -> None:
    vectors = (
        ("FirstLookup", "admissionConfirmationToFirstLookupGap"),
        ("EarlyEviction", "admissionInsertionToEvictionGap"),
        ("VictimReuse", "admissionVictimReuseGap"),
        ("VictimReinsert", "admissionVictimReinsertGap"),
    )
    records: list[dict[str, object]] = []
    for row in rows:
        record: dict[str, object] = {"workload": row["workload"]}
        for label, vector in vectors:
            total = sum(
                require(row["stats"], f"{vector}::{gap}", row["path"])  # type: ignore[arg-type]
                for gap in LIFETIME_NAMES
            )
            long_gap = require(row["stats"], f"{vector}::Gap16Plus", row["path"])  # type: ignore[arg-type]
            record[f"{label}_events"] = total
            record[f"{label}_gap16plus_pct"] = rate(long_gap, total)
        records.append(record)
    overall_record: dict[str, object] = {"workload": "Overall"}
    gm_record: dict[str, object] = {"workload": "GeoMean"}
    for label, vector in vectors:
        total = sum(int(record[f"{label}_events"]) for record in records)
        long_gap = overall(rows, f"{vector}::Gap16Plus")
        overall_record[f"{label}_events"] = total
        overall_record[f"{label}_gap16plus_pct"] = rate(long_gap, total)
        gm_record[f"{label}_events"] = ""
        gm_record[f"{label}_gap16plus_pct"], gm_record[f"{label}_valid_workloads"] = geomean(
            [float(record[f"{label}_gap16plus_pct"]) for record in records]
        )
    records.extend((overall_record, gm_record))
    fields = ["workload"]
    for label, _ in vectors:
        fields.extend((f"{label}_events", f"{label}_gap16plus_pct",
                       f"{label}_valid_workloads"))
    for record in records:
        for field in fields:
            record.setdefault(field, "")
    write_csv(out / "admission-lifetime-by-workload.csv", fields, records)
    labels = [display_name(record["workload"]) for record in records]
    series = [
        (label, [float(record[f"{label}_gap16plus_pct"]) for record in records])
        for label, _ in vectors
    ]
    save_grouped_rates(out / "admission-lifetime-by-workload",
                       "Long allocation and victim lifetime gaps by workload",
                       "Events with gap 16+ epochs (%)", labels, series)


def workload_outcomes(rows: list[dict[str, object]], out: Path) -> None:
    records: list[dict[str, object]] = []
    for row in rows:
        useful = require(row["stats"], "admissionTimelyUsefulPrefetches", row["path"])  # type: ignore[arg-type]
        late = require(row["stats"], "admissionLatePrefetches", row["path"])  # type: ignore[arg-type]
        unused = require(row["stats"], "admissionUnusedPrefetches", row["path"])  # type: ignore[arg-type]
        fills = useful + unused
        records.append({
            "workload": row["workload"], "timely_useful": useful,
            "late": late, "unused": unused,
            "useful_fill_pct": rate(useful, fills),
            "unused_fill_pct": rate(unused, fills),
            "late_per_fill_pct": rate(late, fills),
        })
    useful = overall(rows, "admissionTimelyUsefulPrefetches")
    late = overall(rows, "admissionLatePrefetches")
    unused = overall(rows, "admissionUnusedPrefetches")
    fills = useful + unused
    overall_record: dict[str, object] = {
        "workload": "Overall", "timely_useful": useful, "late": late,
        "unused": unused, "useful_fill_pct": rate(useful, fills),
        "unused_fill_pct": rate(unused, fills), "late_per_fill_pct": rate(late, fills),
    }
    gm_record: dict[str, object] = {
        "workload": "GeoMean", "timely_useful": "", "late": "", "unused": "",
    }
    for field in ("useful_fill_pct", "unused_fill_pct", "late_per_fill_pct"):
        gm_record[field], gm_record[f"{field}_valid_workloads"] = geomean(
            [float(record[field]) for record in records])
    records.extend((overall_record, gm_record))
    fields = ["workload", "timely_useful", "late", "unused", "useful_fill_pct",
              "unused_fill_pct", "late_per_fill_pct", "useful_fill_pct_valid_workloads",
              "unused_fill_pct_valid_workloads", "late_per_fill_pct_valid_workloads"]
    for record in records:
        for field in fields:
            record.setdefault(field, "")
    write_csv(out / "prefetch-outcome-by-workload.csv", fields, records)
    labels = [display_name(record["workload"]) for record in records]
    series = [
        ("Useful / resolved fills", [float(record["useful_fill_pct"]) for record in records]),
        ("Unused / resolved fills", [float(record["unused_fill_pct"]) for record in records]),
        ("Late / resolved fills", [float(record["late_per_fill_pct"]) for record in records]),
    ]
    save_grouped_rates(out / "prefetch-outcome-by-workload",
                       "PDIP prefetch outcomes by workload",
                       "Event rate (%)", labels, series)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--expected-workloads", type=int, default=11)
    parser.add_argument("--config-name", choices=("fdip", "pdip"),
                        default="pdip")
    parser.add_argument("--plot-group",
                        choices=("all", "characterization", "admission"),
                        default="all")
    parser.add_argument("--out-dir", type=Path)
    args = parser.parse_args()
    if args.expected_workloads < 1:
        parser.error("--expected-workloads must be positive")
    out = args.out_dir or args.root / "analysis"
    out.mkdir(parents=True, exist_ok=True)
    rows = collect(args.root, args.expected_workloads, args.config_name)
    if args.plot_group in ("all", "characterization"):
        target_fanout(rows, out)
        count_gap(rows, out, "fec-line-count-gap", "admissionFecLineCountGap", "Physical FEC-line adjacent epoch gaps")
        count_gap(rows, out, "correlation-count-gap", "admissionCorrelationCountGap", "Trigger-target adjacent epoch gaps")
        workload_target_fanout(rows, out)
        workload_count_gap(
            rows, out, "fec-line-count-gap", "admissionFecLineCountGap",
            "Long physical FEC-line recurrence gaps by workload")
        workload_count_gap(
            rows, out, "correlation-count-gap", "admissionCorrelationCountGap",
            "Long trigger-target recurrence gaps by workload")
    if args.plot_group in ("all", "admission"):
        lifetime(rows, out)
        outcomes(rows, out)
        summary(rows, out)
        workload_lifetime(rows, out)
        workload_outcomes(rows, out)
    print(f"wrote aggregate and per-workload CSV/PNG/PDF groups to {out} "
          f"for {len(rows)} completed workloads")


if __name__ == "__main__":
    main()
