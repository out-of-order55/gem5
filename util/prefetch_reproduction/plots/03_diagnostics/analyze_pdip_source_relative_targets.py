#!/usr/bin/env python3
"""Compare query-relative XOR PDIP targets with matched bare PDIP."""

from __future__ import annotations

import argparse
import csv
import math
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


ACTIVE = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."
IPC = "board.processor.cores1.core.ipc"
COUNTERS = (
    "decodeStallEvents", "trainingEvents", "predictorHits", "tableLookups",
    "issued", "targetEncodingMissingTriggerPaddr", "targetEncodingVictimEvictions",
    "targetTranslationRequests", "targetTranslationSuccess",
    "targetTranslationFailures", "targetTranslationQueueFull",
)
MODES = ("Mode1Target", "Mode2Targets", "Mode3Targets", "Mode4Targets")


def final_stats(path: Path) -> dict[str, float]:
    marker = "---------- Begin Simulation Statistics ----------"
    text = path.read_text(errors="replace")
    if marker not in text:
        raise ValueError(f"no statistics block: {path}")
    result: dict[str, float] = {}
    for line in text.rsplit(marker, 1)[1].splitlines():
        fields = line.split()
        if len(fields) >= 2:
            try:
                result[fields[0]] = float(fields[1])
            except ValueError:
                pass
    return result


def runs(root: Path, expected: int | None) -> dict[str, Path]:
    result: dict[str, Path] = {}
    for stats in sorted(root.glob("*/pdip/simpoint-*/stats.txt")):
        log = stats.with_name("gem5.log")
        if log.is_file() and "end of SimPoint interval" in log.read_text(errors="replace"):
            workload = stats.parents[2].name
            if workload in result:
                raise ValueError(f"duplicate workload {workload}: {root}")
            result[workload] = stats.parent
    if expected is not None and len(result) != expected:
        raise SystemExit(f"completed {len(result)}/{expected} below {root}")
    return result


def require(stats: dict[str, float], name: str, path: Path) -> float:
    if name not in stats:
        raise ValueError(f"missing {name} in {path}")
    return stats[name]


def geomean(values: list[float]) -> float:
    return math.exp(sum(math.log(value) for value in values) / len(values))


def collect(baseline_root: Path, candidate_root: Path, expected: int | None,
            allow_partial_intersection: bool) -> list[dict[str, object]]:
    baseline, candidate = runs(baseline_root, expected), runs(candidate_root, expected)
    if not allow_partial_intersection and baseline.keys() != candidate.keys():
        raise ValueError("baseline/candidate workload sets differ")
    if allow_partial_intersection:
        candidate = {workload: run for workload, run in candidate.items()
                     if workload in baseline}
        if not candidate:
            raise ValueError("baseline/candidate workload intersection is empty")
    rows: list[dict[str, object]] = []
    for workload in sorted(candidate):
        base_run, candidate_run = baseline[workload], candidate[workload]
        if base_run.name != candidate_run.name:
            raise ValueError(f"SimPoint mismatch for {workload}")
        config = (candidate_run / "config.ini").read_text(errors="replace")
        if "source_relative_target_encoding=true" not in config:
            raise ValueError(f"candidate encoding is not enabled: {candidate_run}")
        base, cand = final_stats(base_run / "stats.txt"), final_stats(candidate_run / "stats.txt")
        base_ipc, cand_ipc = require(base, IPC, base_run / "stats.txt"), require(cand, IPC, candidate_run / "stats.txt")
        base_fec = require(base, ACTIVE + "decodeStallEvents", base_run / "stats.txt")
        cand_fec = require(cand, ACTIVE + "decodeStallEvents", candidate_run / "stats.txt")
        row: dict[str, object] = {
            "workload": workload,
            "simpoint": candidate_run.name.removeprefix("simpoint-"),
            "baseline_ipc": base_ipc, "candidate_ipc": cand_ipc,
            "ipc_ratio": cand_ipc / base_ipc,
            "fec_stall_ratio": cand_fec / base_fec if base_fec else math.nan,
            "baseline_fec_stall": int(base_fec), "candidate_fec_stall": int(cand_fec),
        }
        for counter in COUNTERS[1:]:
            row[counter] = int(require(cand, ACTIVE + counter, candidate_run / "stats.txt"))
        requests = int(row["targetTranslationRequests"])
        row["targetTranslationSuccessRate"] = (
            float(row["targetTranslationSuccess"]) / requests if requests else math.nan
        )
        mode_total = 0
        for mode in MODES:
            value = int(require(cand, ACTIVE + f"targetEncodingModeEntries::{mode}", candidate_run / "stats.txt"))
            row[mode] = value
            mode_total += value
        row["encoded_rows"] = mode_total
        for mode in MODES:
            row[f"{mode}_pct"] = 100 * int(row[mode]) / mode_total if mode_total else math.nan
        rows.append(row)
    return rows


def plot(rows: list[dict[str, object]], output: Path) -> None:
    labels = [str(row["workload"]).removeprefix("benchbase-") for row in rows]
    ratios = [float(row["ipc_ratio"]) for row in rows]
    ratios.append(geomean(ratios))
    labels.append("GeoMean")
    x = np.arange(len(labels))
    fig, axes = plt.subplots(2, 1, figsize=(13, 8.5), constrained_layout=True)
    bars = axes[0].bar(x, ratios, color="#4c78a8")
    axes[0].axhline(1.0, color="black", linewidth=.8)
    axes[0].set_ylabel("IPC / bare PDIP")
    axes[0].set_title("Query-relative XOR VA target coding")
    axes[0].set_ylim(min(0.75, min(ratios) - 0.04), max(1.08, max(ratios) + 0.06))
    axes[0].grid(axis="y", alpha=.25)
    for bar, ratio in zip(bars, ratios):
        axes[0].text(
            bar.get_x() + bar.get_width() / 2,
            ratio + 0.008,
            f"{ratio:.3f}x\n{100 * (ratio - 1):+.1f}%",
            ha="center", va="bottom", fontsize=8,
        )
    left = np.zeros(len(rows))
    colors = ("#e45756", "#f2cf5b", "#72b7b2", "#54a24b")
    for mode, color in zip(MODES, colors):
        values = np.array([float(row[f"{mode}_pct"]) for row in rows])
        bars = axes[1].bar(x[:-1], values, bottom=left,
                            label=mode.replace("Mode", "M").replace("Target", " target").replace("Targets", " targets"), color=color)
        for bar, value, bottom in zip(bars, values, left):
            if value >= 5:
                axes[1].text(
                    bar.get_x() + bar.get_width() / 2,
                    bottom + value / 2,
                    f"{value:.1f}%",
                    ha="center", va="center", fontsize=7,
                )
        left += values
    axes[1].set_ylim(0, 100)
    axes[1].set_ylabel("Live encoded rows (%)")
    axes[1].set_title("Destination-code modes at final measurement dump")
    axes[1].legend(frameon=False, ncol=4)
    axes[1].grid(axis="y", alpha=.25)
    for axis in axes:
        axis.set_xticks(x, labels, rotation=30, ha="right")
    fig.savefig(output.with_suffix(".png"), dpi=220)
    fig.savefig(output.with_suffix(".pdf"))
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-root", required=True, type=Path)
    parser.add_argument("--candidate-root", required=True, type=Path)
    parser.add_argument("--output-prefix", required=True, type=Path)
    parser.add_argument("--expected-workloads", default=11, type=int)
    parser.add_argument(
        "--allow-partial-intersection", action="store_true",
        help="Analyze only the completed baseline/candidate workload intersection.",
    )
    args = parser.parse_args()
    expected = None if args.allow_partial_intersection else args.expected_workloads
    rows = collect(baseline_root=args.baseline_root, candidate_root=args.candidate_root,
                   expected=expected,
                   allow_partial_intersection=args.allow_partial_intersection)
    args.output_prefix.parent.mkdir(parents=True, exist_ok=True)
    with args.output_prefix.with_name(args.output_prefix.name + "-per-workload.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader(); writer.writerows(rows)
    summary = {
        "workloads": len(rows),
        "ipc_geomean_ratio": geomean([float(row["ipc_ratio"]) for row in rows]),
        "fec_stall_geomean_ratio": geomean([float(row["fec_stall_ratio"]) for row in rows if not math.isnan(float(row["fec_stall_ratio"]))]),
        "target_encoding_missing_trigger_paddr": sum(int(row["targetEncodingMissingTriggerPaddr"]) for row in rows),
        "target_encoding_victim_evictions": sum(int(row["targetEncodingVictimEvictions"]) for row in rows),
        "translation_requests": sum(int(row["targetTranslationRequests"]) for row in rows),
        "translation_success": sum(int(row["targetTranslationSuccess"]) for row in rows),
        "translation_failures": sum(int(row["targetTranslationFailures"]) for row in rows),
    }
    with args.output_prefix.with_name(args.output_prefix.name + "-summary.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=summary.keys())
        writer.writeheader(); writer.writerow(summary)
    plot(rows, args.output_prefix)
    print(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
