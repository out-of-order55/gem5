#!/usr/bin/env python3
"""Summarize BTB-miss-to-redirect-target-fetch latency by PDIP cohort."""

import argparse
import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


COHORTS = ("Other", "PdipIcacheHit", "PdipPrefetchFill")
PREFIX = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."


def final_stats(path):
    blocks = []
    block = {}
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("---------- Begin Simulation Statistics"):
            block = {}
        elif line.startswith("---------- End Simulation Statistics"):
            if block:
                blocks.append(block)
        else:
            fields = line.split()
            if len(fields) >= 2:
                try:
                    block[fields[0]] = float(fields[1])
                except ValueError:
                    pass
    if not blocks:
        raise RuntimeError(f"no stats block in {path}")
    return blocks[-1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    rows = []
    for path in sorted(args.root.glob("*/pdip/simpoint-*/stats.txt")):
        stats = final_stats(path)
        row = {"workload": path.parts[-4].removeprefix("benchbase-")}
        for cohort in COHORTS:
            detected = stats[PREFIX + "btbTargetFetchDetected" + cohort]
            starts = stats[PREFIX + "btbTargetFetchStarts" + cohort]
            samples = stats[PREFIX + "btbTargetFetchSamples" + cohort]
            cycles = stats[PREFIX + "btbTargetFetchCycles" + cohort]
            row["detected" + cohort] = detected
            row["starts" + cohort] = starts
            row["samples" + cohort] = samples
            row["cycles" + cohort] = cycles
            row["averageCycles" + cohort] = cycles / samples if samples else 0
        row["detectedNotApplied"] = stats[
            PREFIX + "btbTargetFetchDetectedNotApplied"
        ]
        row["superseded"] = stats[PREFIX + "btbTargetFetchSuperseded"]
        row["pendingDetectedAtDump"] = stats[
            PREFIX + "btbTargetFetchPendingDetectedAtDump"
        ]
        row["pendingRedirectedAtDump"] = stats[
            PREFIX + "btbTargetFetchPendingRedirectedAtDump"
        ]
        row["maxPending"] = stats[PREFIX + "btbTargetFetchMaxPending"]
        starts = sum(row["starts" + cohort] for cohort in COHORTS)
        samples = sum(row["samples" + cohort] for cohort in COHORTS)
        detected = sum(row["detected" + cohort] for cohort in COHORTS)
        row["redirectAccountingPct"] = (
            100 * (samples + row["superseded"] +
                   row["pendingRedirectedAtDump"]) / starts
            if starts
            else 0
        )
        row["completionPct"] = 100 * samples / starts if starts else 0
        row["detectionAccountingPct"] = (
            100 * (starts + row["detectedNotApplied"] +
                   row["pendingDetectedAtDump"]) / detected
            if detected
            else 0
        )
        rows.append(row)

    if not rows:
        raise RuntimeError(f"no PDIP stats found below {args.root}")

    fields = ["workload"]
    for cohort in COHORTS:
        fields += [
            "detected" + cohort, "starts" + cohort,
            "samples" + cohort,
            "cycles" + cohort,
            "averageCycles" + cohort,
        ]
    fields += [
        "detectedNotApplied", "superseded",
        "pendingDetectedAtDump", "pendingRedirectedAtDump",
        "maxPending",
        "detectionAccountingPct", "redirectAccountingPct",
        "completionPct",
    ]

    total = {"workload": "raw_total"}
    for cohort in COHORTS:
        for metric in ("detected", "starts", "samples", "cycles"):
            total[metric + cohort] = sum(row[metric + cohort] for row in rows)
        samples = total["samples" + cohort]
        total["averageCycles" + cohort] = (
            total["cycles" + cohort] / samples if samples else 0
        )
    total["detectedNotApplied"] = sum(
        row["detectedNotApplied"] for row in rows
    )
    total["superseded"] = sum(row["superseded"] for row in rows)
    total["pendingDetectedAtDump"] = sum(
        row["pendingDetectedAtDump"] for row in rows
    )
    total["pendingRedirectedAtDump"] = sum(
        row["pendingRedirectedAtDump"] for row in rows
    )
    total["maxPending"] = max(row["maxPending"] for row in rows)
    starts = sum(total["starts" + cohort] for cohort in COHORTS)
    samples = sum(total["samples" + cohort] for cohort in COHORTS)
    detected = sum(total["detected" + cohort] for cohort in COHORTS)
    total["redirectAccountingPct"] = (
        100 * (samples + total["superseded"] +
               total["pendingRedirectedAtDump"]) / starts
        if starts
        else 0
    )
    total["completionPct"] = 100 * samples / starts if starts else 0
    total["detectionAccountingPct"] = (
        100 * (starts + total["detectedNotApplied"] +
               total["pendingDetectedAtDump"]) / detected
        if detected
        else 0
    )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
        writer.writerow(total)

    labels = [row["workload"] for row in rows] + ["raw total"]
    x = list(range(len(labels)))
    width = 0.25
    fig, axis = plt.subplots(figsize=(13, 5.6))
    styles = (
        ("Other", "Other BTB misses", "#777777"),
        ("PdipIcacheHit", "PDIP candidate already in L1I", "#2878b5"),
        ("PdipPrefetchFill", "PDIP prefetch filled L1I", "#d64f4f"),
    )
    for offset, (cohort, label, color) in zip((-width, 0, width), styles):
        values = [row["averageCycles" + cohort] for row in rows]
        values.append(total["averageCycles" + cohort])
        axis.bar([position + offset for position in x], values, width,
                 label=label, color=color)
    axis.set_ylabel("Cycles from detected BTB miss to target instruction fetch")
    axis.set_title("BTB redirect-to-target-fetch latency")
    axis.set_xticks(x, labels, rotation=35, ha="right")
    axis.grid(axis="y", color="#cccccc", linewidth=0.5)
    axis.set_axisbelow(True)
    axis.spines[["top", "right"]].set_visible(False)
    axis.legend(frameon=False, ncol=3)
    fig.tight_layout()
    plot = args.out.with_suffix("")
    fig.savefig(plot.with_suffix(".png"), dpi=220)
    fig.savefig(plot.with_suffix(".pdf"))
    print(
        "raw averages other=%.4f icache-hit=%.4f fill=%.4f cycles; "
        "completion=%.6f%% redirect-accounting=%.6f%% "
        "detection-accounting=%.6f%%"
        % (
            total["averageCyclesOther"],
            total["averageCyclesPdipIcacheHit"],
            total["averageCyclesPdipPrefetchFill"],
            total["completionPct"],
            total["redirectAccountingPct"],
            total["detectionAccountingPct"],
        )
    )


if __name__ == "__main__":
    main()
