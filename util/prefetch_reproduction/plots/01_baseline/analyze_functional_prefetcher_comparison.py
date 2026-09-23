#!/usr/bin/env python3
"""Summarize completed functional-checkpoint prefetcher comparisons."""

from __future__ import annotations

import argparse
import csv
import math
import re
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np


CONFIGS = ("fdip", "pdip", "udp", "eip", "d-jolt")
IPC = "board.processor.cores1.core.ipc"
NUMBER = r"([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)"
IPC_RE = re.compile(rf"^{re.escape(IPC)}\s+{NUMBER}(?:\s|$)")


def read_final_ipc(path: Path) -> float:
    values = [float(match.group(1)) for line in path.read_text(errors="replace").splitlines()
              if (match := IPC_RE.match(line))]
    if not values:
        raise ValueError(f"{path}: missing {IPC}")
    return values[-1]


def geomean(values: list[float]) -> float:
    if not values or any(value <= 0 for value in values):
        raise ValueError("GeoMean requires positive values")
    return math.exp(sum(math.log(value) for value in values) / len(values))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--expected-workloads", type=int, default=13)
    args = parser.parse_args()

    workloads: dict[str, dict[str, float]] = {}
    for config in CONFIGS:
        paths = sorted(args.root.glob(f"*/{config}/simpoint-0/stats.txt"))
        if len(paths) != args.expected_workloads:
            raise ValueError(f"{config}: expected {args.expected_workloads} stats files, found {len(paths)}")
        for stats in paths:
            log = stats.with_name("gem5.log")
            if not log.is_file() or "end of SimPoint interval" not in log.read_text(errors="replace"):
                raise ValueError(f"incomplete run: {log}")
            workload = stats.parents[2].name
            workloads.setdefault(workload, {})[config] = read_final_ipc(stats)

    if len(workloads) != args.expected_workloads:
        raise ValueError(f"expected {args.expected_workloads} unique workloads, found {len(workloads)}")
    rows: list[dict[str, object]] = []
    for workload in sorted(workloads):
        values = workloads[workload]
        if set(values) != set(CONFIGS):
            raise ValueError(f"{workload}: incomplete configuration set {sorted(values)}")
        base = values["fdip"]
        row: dict[str, object] = {"workload": workload}
        for config in CONFIGS:
            row[f"{config}_ipc"] = values[config]
            row[f"{config}_speedup_vs_fdip"] = values[config] / base
        rows.append(row)
    geo: dict[str, object] = {"workload": "GeoMean"}
    for config in CONFIGS:
        geo[f"{config}_ipc"] = ""
        geo[f"{config}_speedup_vs_fdip"] = geomean(
            [float(row[f"{config}_speedup_vs_fdip"]) for row in rows])
    rows.append(geo)

    args.out.mkdir(parents=True, exist_ok=True)
    csv_path = args.out / "functional-prefetcher-comparison.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    labels = [str(row["workload"]) for row in rows]
    x = np.arange(len(labels))
    width = 0.15
    fig, ax = plt.subplots(figsize=(14, 5), constrained_layout=True)
    colors = ("#555555", "#4c78a8", "#f58518", "#54a24b", "#e45756")
    for index, config in enumerate(CONFIGS):
        values = [float(row[f"{config}_speedup_vs_fdip"]) for row in rows]
        ax.bar(x + (index - 2) * width, values, width, label=config.upper(),
               color=colors[index])
    ax.axhline(1.0, color="black", linewidth=0.8)
    ax.set_ylabel("IPC speedup relative to FDIP")
    ax.set_xticks(x, labels, rotation=35, ha="right")
    ax.legend(frameon=False, ncol=len(CONFIGS))
    fig.savefig(args.out / "functional-prefetcher-comparison.png", dpi=180,
                bbox_inches="tight")
    fig.savefig(args.out / "functional-prefetcher-comparison.pdf",
                bbox_inches="tight")

    per_workload_dir = args.out / "per-workload"
    per_workload_dir.mkdir(exist_ok=True)
    for row in rows[:-1]:
        workload = str(row["workload"])
        values = [float(row[f"{config}_speedup_vs_fdip"]) for config in CONFIGS]
        fig, ax = plt.subplots(figsize=(7, 4), constrained_layout=True)
        bars = ax.bar(CONFIGS, values, color=colors)
        ax.axhline(1.0, color="black", linewidth=0.8)
        ax.set_ylabel("IPC speedup relative to FDIP")
        ax.set_title(workload)
        ax.bar_label(bars, fmt="%.3f", padding=3, fontsize=9)
        ax.set_ylim(0, max(1.08, max(values) * 1.15))
        fig.savefig(per_workload_dir / f"{workload}.png", dpi=180,
                    bbox_inches="tight")
        fig.savefig(per_workload_dir / f"{workload}.pdf",
                    bbox_inches="tight")
        plt.close(fig)

    print(csv_path)
    print(per_workload_dir)
    for config in CONFIGS:
        print(f"{config}: {geo[f'{config}_speedup_vs_fdip']:.6f}x")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
