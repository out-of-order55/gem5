#!/usr/bin/env python3
"""Plot the completed PDIP dynamic-FEC evaluation summary."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np


def read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def display_name(profile: str) -> str:
    return {
        "compact-capacity-only-25pct": "capacity-only",
        "compact-capacity-only": "capacity-only",
        "compact-bloom": "Bloom-confirm",
    }.get(profile, profile)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    overall = {row["profile"]: row for row in read(args.summary / "count-weighted.csv")}
    grouped = read(args.summary / "grouped-count-weighted.csv")
    # Preserve summary order so focused experiments do not depend on every
    # historical profile being supplied.
    profiles = list(overall)
    labels = [display_name(profile) for profile in profiles]
    colors = plt.get_cmap("tab10").colors

    fig, axes = plt.subplots(1, 3, figsize=(10.5, 3.3), constrained_layout=True)
    x = np.arange(len(profiles))
    width = 0.36
    ipc = [float(overall[p]["ipc_geomean_vs_baseline"]) for p in profiles]
    cycles = [float(overall[p]["cycles_geomean_vs_baseline"]) for p in profiles]
    axes[0].bar(x - width / 2, ipc, width, label="IPC", color="#4c78a8")
    axes[0].bar(x + width / 2, cycles, width, label="cycles", color="#f58518")
    axes[0].axhline(1.0, color="black", linewidth=0.7)
    axes[0].set_xticks(x, labels, rotation=25, ha="right")
    axes[0].set_ylabel("relative to baseline")
    axes[0].set_title("Overall performance")
    axes[0].legend(frameon=False, fontsize=8)
    axes[0].set_ylim(0.9, 1.13)

    groups = ["dynamic-fec", "static-fec"]
    gx = np.arange(len(groups))
    for i, profile in enumerate(profiles):
        rows = {r["fec_group"]: r for r in grouped if r["profile"] == profile}
        vals = [float(rows[g]["ipc_geomean_vs_baseline"]) if g in rows else np.nan for g in groups]
        axes[1].plot(gx, vals, marker="o", label=display_name(profile),
                     color=colors[i % len(colors)])
    axes[1].axhline(1.0, color="black", linewidth=0.7)
    axes[1].set_xticks(gx, ["dynamic-FEC", "static-FEC"])
    axes[1].set_ylabel("IPC geomean / baseline")
    axes[1].set_title("FEC-behavior groups")
    axes[1].legend(frameon=False, fontsize=7)
    axes[1].set_ylim(0.95, 1.04)

    storage = [100 * (1 - float(overall[p]["storage_reduction_vs_baseline"])) for p in profiles]
    axes[2].bar(labels, storage, color=colors)
    axes[2].set_ylabel("remaining table storage (%)")
    axes[2].set_title("PDIP table capacity")
    axes[2].set_ylim(0, 115)
    for index, value in enumerate(storage):
        axes[2].text(index, value + 4, f"{value:.0f}%", ha="center", fontsize=8)

    workload_count = len({row["workload"] for row in read(args.summary / "per-workload.csv")})
    fig.suptitle(f"PDIP dynamic-FEC quick-checkpoint evaluation ({workload_count} workloads)", fontsize=11)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.out, dpi=180, bbox_inches="tight")
    print(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
