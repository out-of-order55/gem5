#!/usr/bin/env python3
"""Plot per-workload PDIP IPC relative to each workload's baseline."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    with (args.summary / "per-workload.csv").open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    with (args.summary / "count-weighted.csv").open(newline="", encoding="utf-8") as stream:
        aggregates = {row["profile"]: row for row in csv.DictReader(stream)}
    available = set(aggregates)
    capacity_profile = ("compact-capacity-only-25pct"
                        if "compact-capacity-only-25pct" in available
                        else "compact-capacity-only")
    profiles = ["deterministic", "confirmed", "compact", "compact-no-aging",
                capacity_profile]
    colors = ["#f58518", "#54a24b", "#e45756", "#72b7b2", "#b279a2"]
    workloads = sorted({row["workload"] for row in rows})
    values = {
        profile: [
            float(next(row["ipc_vs_baseline"] for row in rows
                       if row["workload"] == workload and row["profile"] == profile))
            for workload in workloads
        ] + [float(aggregates[profile]["ipc_geomean_vs_baseline"])]
        for profile in profiles
    }
    labels = [*workloads, "geomean"]
    x = np.arange(len(labels))
    width = 0.15
    fig, ax = plt.subplots(figsize=(13, 5), constrained_layout=True)
    for i, (profile, color) in enumerate(zip(profiles, colors)):
        bars = ax.bar(x + (i - 2) * width, values[profile], width,
                      label=profile, color=color)
        ax.bar_label(bars, labels=[f"{value:.3f}" for value in values[profile]],
                     padding=2, fontsize=5, rotation=90)
    ax.axhline(1.0, color="black", linewidth=0.8)
    ax.axvline(len(workloads) - 0.5, color="black", linewidth=0.6,
               linestyle="--")
    ax.set_xticks(x, labels, rotation=35, ha="right")
    ax.set_ylabel("IPC relative to baseline")
    ax.set_ylim(0.85, 1.06)
    ax.set_title(f"PDIP per-benchmark IPC ({len(workloads)} quick checkpoints)")
    ax.legend(frameon=False, ncol=5)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.out, dpi=180, bbox_inches="tight")
    print(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
