#!/usr/bin/env python3
"""Summarize the single-workload PDIP V1 target-dictionary smoke run."""

from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path

import matplotlib.pyplot as plt


PREFIX = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."
METRICS = (
    "targetDictionaryLookups",
    "targetDictionaryHits",
    "targetDictionaryMisses",
    "targetDictionaryAllocations",
    "targetDictionarySetFull",
    "targetDictionaryRebases",
    "targetDictionaryLiveEntries",
    "targetDictionaryValidEntries",
    "targetDictionaryPeakEntries",
    "trainingEvents",
    "predictorHits",
    "candidates",
    "issued",
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    return parser.parse_args()


def read_last_stats(path: Path) -> dict[str, float]:
    values: dict[str, float] = {}
    pattern = re.compile(r"^(\S+)\s+([-+0-9.eE]+)\s")
    for line in path.read_text(encoding="utf-8").splitlines():
        match = pattern.match(line)
        if not match or not match.group(1).startswith(PREFIX):
            continue
        name = match.group(1)[len(PREFIX):]
        if name in METRICS:
            values[name] = float(match.group(2))
    missing = set(METRICS) - values.keys()
    if missing:
        raise RuntimeError(f"{path} is missing stats: {sorted(missing)}")
    return values


def main() -> int:
    args = parse_args()
    run_dir = args.root / "verilator/pdip/simpoint-0"
    log_path = run_dir / "gem5.log"
    stats_path = run_dir / "stats.txt"
    if "end of SimPoint interval" not in log_path.read_text(encoding="utf-8"):
        raise RuntimeError(f"incomplete smoke run: {log_path}")

    values = read_last_stats(stats_path)
    if values["targetDictionaryLookups"] <= 0:
        raise RuntimeError("PDIP V1 target dictionary was not exercised")
    if values["targetDictionaryAllocations"] <= 0:
        raise RuntimeError("PDIP V1 target dictionary did not allocate an entry")
    if values["targetDictionaryLiveEntries"] <= 0:
        raise RuntimeError("PDIP V1 target dictionary has no live entries")

    csv_path = args.root / "pdip-target-dictionary-smoke.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=("workload", *METRICS))
        writer.writeheader()
        writer.writerow({"workload": "verilator", **values})

    plot_metrics = (
        "targetDictionaryLookups",
        "targetDictionaryAllocations",
        "targetDictionaryLiveEntries",
        "targetDictionarySetFull",
        "predictorHits",
        "issued",
    )
    labels = ("lookups", "allocations", "live", "set full", "pred hits", "issued")
    plot_values = [values[name] for name in plot_metrics]
    colors = ["#3b6ea8", "#4c956c", "#7f8c8d", "#c44e52", "#8172b2", "#dd8452"]

    fig, ax = plt.subplots(figsize=(8.0, 4.4))
    bars = ax.bar(labels, plot_values, color=colors)
    ax.bar_label(bars, fmt="%.0f", padding=3)
    ax.set_ylabel("Events")
    ax.set_title("PDIP V1 target dictionary smoke")
    ax.set_ylim(0, max(plot_values) * 1.16)
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    fig.savefig(args.root / "pdip-target-dictionary-smoke.png", dpi=180)
    fig.savefig(args.root / "pdip-target-dictionary-smoke.pdf")
    plt.close(fig)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
