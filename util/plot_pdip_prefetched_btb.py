#!/usr/bin/env python3
"""Summarize taken-BTB misses on resident PDIP-prefetched L1I lines."""

from __future__ import annotations

import argparse
import csv
import math
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


COUNTERS = (
    "pdipPrefetchFills",
    "btbMissesOnPrefetchedLines",
    "btbMissesOnNonPrefetchedLines",
    "btbMissesOnUnknownLines",
)
OFFSETS = ("BaseFec", "Successor1", "Successor2", "Successor3",
           "Successor4Plus")


def final_stats(path: Path) -> dict[str, float]:
    blocks = []
    current = {}
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("---------- Begin Simulation Statistics"):
            current = {}
        elif line.startswith("---------- End Simulation Statistics"):
            if current:
                blocks.append(current)
        else:
            fields = line.split()
            if len(fields) >= 2:
                try:
                    current[fields[0]] = float(fields[1])
                except ValueError:
                    pass
    if not blocks:
        raise RuntimeError(f"no statistics block in {path}")
    return blocks[-1]


def active_index(config: Path) -> int:
    section = None
    pattern = re.compile(
        r"\[board\.cache_hierarchy\.l1icaches1\.prefetcher\.prefetchers(\d+)\]$"
    )
    for line in config.read_text(errors="replace").splitlines():
        match = pattern.match(line)
        if match:
            section = int(match.group(1))
        elif line.startswith("["):
            section = None
        elif section is not None and line.strip() == "monitor_only=false":
            return section
    raise RuntimeError(f"active PDIP instance not found in {config}")


def read_rows(root: Path) -> list[dict[str, object]]:
    rows = []
    for workload in sorted(root.iterdir()):
        paths = sorted((workload / "pdip").glob("simpoint-*/stats.txt"))
        if not paths:
            continue
        weighted = {counter: 0.0 for counter in COUNTERS}
        total_weight = 0.0
        for stats_path in paths:
            stats = final_stats(stats_path)
            index = active_index(stats_path.with_name("config.ini"))
            suffix = f"l1icaches1.prefetcher.prefetchers{index}."
            values = {
                counter: sum(value for name, value in stats.items()
                             if name.endswith(suffix + counter))
                for counter in COUNTERS
            }
            for offset in OFFSETS:
                values[f"pdipFill__{offset}"] = sum(
                    value for name, value in stats.items()
                    if name.endswith(
                        f"{suffix}pdipPrefetchFillsByOffset::{offset}"))
                values[f"btbPrefetched__{offset}"] = sum(
                    value for name, value in stats.items()
                    if name.endswith(
                        f"{suffix}btbMissesOnPrefetchedLineOffset::{offset}"))
            # A selected quick point has one SimPoint per workload. For a
            # general directory, average points equally unless weights exist.
            total_weight += 1.0
            for counter, value in values.items():
                weighted[counter] += value
        row = {"workload": workload.name.removeprefix("benchbase-")}
        row.update({counter: weighted[counter] / total_weight
                    for counter in (*COUNTERS,
                                    *(f"pdipFill__{o}" for o in OFFSETS),
                                    *(f"btbPrefetched__{o}" for o in OFFSETS))})
        known = row["btbMissesOnPrefetchedLines"] + row["btbMissesOnNonPrefetchedLines"]
        row["prefetched_share_known_pct"] = (
            100.0 * row["btbMissesOnPrefetchedLines"] / known if known else 0.0
        )
        row["unknown_share_pct"] = (
            100.0 * row["btbMissesOnUnknownLines"] /
            (known + row["btbMissesOnUnknownLines"])
            if known + row["btbMissesOnUnknownLines"] else 0.0
        )
        rows.append(row)
    return rows


def geomean(rows: list[dict[str, object]]) -> dict[str, object]:
    result = {"workload": "geomean"}
    for field in ("prefetched_share_known_pct", "unknown_share_pct"):
        values = [float(row[field]) for row in rows]
        result[field] = (math.prod(values) ** (1.0 / len(values))
                         if values and all(value > 0 for value in values)
                         else 0.0)
    for field in COUNTERS:
        result[field] = ""
    for offset in OFFSETS:
        result[f"pdipFill__{offset}"] = ""
        result[f"btbPrefetched__{offset}"] = ""
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    rows = read_rows(args.root)
    if not rows:
        raise SystemExit("no completed PDIP runs found")
    geo = geomean(rows)
    out = args.root / "pdip-prefetched-btb"
    fields = ["workload", *COUNTERS]
    fields += [f"pdipFill__{o}" for o in OFFSETS]
    fields += [f"btbPrefetched__{o}" for o in OFFSETS]
    fields += ["prefetched_share_known_pct", "unknown_share_pct"]
    with out.with_suffix(".csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
        writer.writerow(geo)

    labels = [str(row["workload"]) for row in rows] + ["geomean"]
    shares = [float(row["prefetched_share_known_pct"]) for row in rows] + [geo["prefetched_share_known_pct"]]
    fig, axis = plt.subplots(figsize=(max(10, len(labels) * 0.8), 4.8))
    axis.bar(range(len(labels)), shares, color="#e45756")
    axis.set_ylim(0, 100)
    axis.set_ylabel("BTB misses on resident PDIP-prefetched lines (%)")
    axis.set_title("Taken BTB misses after PDIP L1I prefetch fill")
    axis.set_xticks(range(len(labels)), labels, rotation=35, ha="right")
    axis.grid(axis="y", color="#c8c8c8", linewidth=0.55)
    axis.set_axisbelow(True)
    axis.spines["top"].set_visible(False)
    axis.spines["right"].set_visible(False)
    fig.subplots_adjust(bottom=0.28, left=0.09, right=0.98, top=0.88)
    fig.savefig(out.with_suffix(".png"), dpi=220)
    fig.savefig(out.with_suffix(".pdf"))
    # Offset-specific view: among BTB misses on resident PDIP lines, show
    # whether the line was the base FEC or a mask-selected successor.
    offset_out = out.with_name(out.name + "-offset")
    fig2, axis2 = plt.subplots(figsize=(max(10, len(labels) * 0.8), 4.8))
    bottom = [0.0] * len(labels)
    colors = ("#e45756", "#f2cf5b", "#72b7b2", "#4c78a8", "#9d755d")
    for offset, color in zip(OFFSETS, colors):
        values = []
        for row in rows:
            total = float(row["btbMissesOnPrefetchedLines"])
            values.append(100.0 * float(row[f"btbPrefetched__{offset}"]) / total
                          if total else 0.0)
        total = float(geo.get("btbMissesOnPrefetchedLines", 0) or 0)
        values.append(0.0)
        axis2.bar(range(len(labels)), values, bottom=bottom,
                  label=offset, color=color, edgecolor="white", linewidth=0.3)
        bottom = [a + b for a, b in zip(bottom, values)]
    axis2.set_ylim(0, 100)
    axis2.set_ylabel("Share of BTB misses on resident PDIP lines (%)")
    axis2.set_title("BTB misses by PDIP target-line offset")
    axis2.set_xticks(range(len(labels)), labels, rotation=35, ha="right")
    axis2.legend(loc="upper left", bbox_to_anchor=(0, 1.2), ncol=5,
                 frameon=False, fontsize=8)
    axis2.grid(axis="y", color="#c8c8c8", linewidth=0.55)
    axis2.set_axisbelow(True)
    axis2.spines["top"].set_visible(False)
    axis2.spines["right"].set_visible(False)
    fig2.subplots_adjust(bottom=0.28, left=0.09, right=0.98, top=0.78)
    fig2.savefig(offset_out.with_suffix(".png"), dpi=220)
    fig2.savefig(offset_out.with_suffix(".pdf"))
    plt.close(fig2)
    print(f"workloads={len(rows)} wrote {out.with_suffix('.csv')}")
    print(f"wrote {out.with_suffix('.png')} and {out.with_suffix('.pdf')}")
    print(f"wrote {offset_out.with_suffix('.png')} and {offset_out.with_suffix('.pdf')}")


if __name__ == "__main__":
    main()
