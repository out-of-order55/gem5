#!/usr/bin/env python3
"""Summarize PDIP cache demand-miss MPKI from gem5 stats files."""

from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path


WORKLOADS = (
    "benchbase-noop",
    "benchbase-sibench",
    "benchbase-smallbank",
    "benchbase-tatp",
    "benchbase-tpcc2.no_security_features",
    "benchbase-twitter",
    "benchbase-voter",
    "benchbase-ycsb",
    "cassandra-new1",
    "finagle-http",
    "kafka.final",
    "tomcat.dacapo-new",
    "verilator",
)

STAT_KEYS = {
    "instructions": "simInsts",
    "ICache_misses": "board.cache_hierarchy.l1icaches0.demandMisses::total",
    "DCache_misses": "board.cache_hierarchy.l1dcaches0.demandMisses::total",
    "L2Cache_misses": "board.cache_hierarchy.l2caches0.demandMisses::total",
}


def last_stat(text: str, key: str) -> int:
    matches = re.findall(rf"^{re.escape(key)}\s+(\d+)\s", text, re.MULTILINE)
    if not matches:
        raise ValueError(f"Missing statistic: {key}")
    return int(matches[-1])


def collect(root: Path) -> list[dict[str, int | float | str]]:
    rows: list[dict[str, int | float | str]] = []
    for workload in WORKLOADS:
        stats_path = root / workload / "pdip" / "stats.txt"
        text = stats_path.read_text(encoding="utf-8", errors="replace")
        values = {name: last_stat(text, key) for name, key in STAT_KEYS.items()}
        instructions = values["instructions"]
        rows.append({
            "workload": workload,
            **values,
            "ICache_MPKI": values["ICache_misses"] * 1000 / instructions,
            "DCache_MPKI": values["DCache_misses"] * 1000 / instructions,
            "L2Cache_MPKI": values["L2Cache_misses"] * 1000 / instructions,
        })
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("results", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    root = args.results.resolve()
    output = args.output or root / "cache-mpki"
    output.mkdir(parents=True, exist_ok=True)
    rows = collect(root)

    fields = ("workload", "instructions", "ICache_misses", "ICache_MPKI",
              "DCache_misses", "DCache_MPKI", "L2Cache_misses", "L2Cache_MPKI")
    with (output / "summary.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    x = list(range(len(rows)))
    width = 0.24
    fig, ax = plt.subplots(figsize=(20.48, 9))
    for offset, column, label, color in (
        (-width, "ICache_MPKI", "ICache", "#4c78a8"),
        (0, "DCache_MPKI", "DCache", "#f58518"),
        (width, "L2Cache_MPKI", "L2Cache", "#54a24b"),
    ):
        ax.bar([point + offset for point in x], [row[column] for row in rows],
               width, label=label, color=color)
    ax.set_ylabel("MPKI (misses per 1,000 corel instructions)")
    ax.set_xlabel("Workload")
    ax.set_xticks(x, [str(row["workload"]) for row in rows], rotation=40, ha="right")
    ax.grid(axis="y", color="#b0b0b0", linewidth=1)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="upper left", ncol=3, frameon=False)
    fig.tight_layout()
    fig.savefig(output / "summary.png", dpi=100)
    fig.savefig(output / "summary.pdf")


if __name__ == "__main__":
    main()
