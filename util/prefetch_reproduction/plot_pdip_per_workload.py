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
    # Preserve the order supplied to the summarizer.  This lets a focused
    # comparison (for example, capacity-only versus Bloom confirmation) plot
    # without requiring unrelated historical profiles to be present.
    profiles = list(aggregates)
    colors = plt.get_cmap("tab10").colors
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
    width = min(0.72 / len(profiles), 0.2)
    fig, ax = plt.subplots(figsize=(13, 5), constrained_layout=True)
    for i, profile in enumerate(profiles):
        bars = ax.bar(x + (i - (len(profiles) - 1) / 2) * width,
                      values[profile], width,
                      label=profile, color=colors[i % len(colors)])
        ax.bar_label(bars, labels=[f"{value:.3f}" for value in values[profile]],
                     padding=2, fontsize=5, rotation=90)
    ax.axhline(1.0, color="black", linewidth=0.8)
    ax.axvline(len(workloads) - 0.5, color="black", linewidth=0.6,
               linestyle="--")
    ax.set_xticks(x, labels, rotation=35, ha="right")
    ax.set_ylabel("IPC relative to baseline")
    ax.set_ylim(0.85, 1.06)
    ax.set_title(f"PDIP per-benchmark IPC ({len(workloads)} quick checkpoints)")
    ax.legend(frameon=False, ncol=min(len(profiles), 5))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.out, dpi=180, bbox_inches="tight")
    print(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
