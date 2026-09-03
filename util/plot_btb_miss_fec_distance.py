#!/usr/bin/env python3
"""Export and plot FEC FTQ distance after a BTB-miss resteer."""

from __future__ import annotations

import argparse
import csv
import math
import re
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


BUCKETS = (
    ("Direct", "Direct (FTQ 0)", "#e45756"),
    ("Ftq1To3", "FTQ 1-3", "#f2cf5b"),
    ("Ftq4To7", "FTQ 4-7", "#72b7b2"),
    ("Ftq8To23", "FTQ 8-23", "#4c78a8"),
)
METRICS = (
    ("btbMissToFecDistance", "all_fec", "All FEC after BTB miss"),
    ("btbMissToHighCostFecDistance", "high_cost_fec",
     "High-cost FEC after BTB miss"),
    ("btbMissToHighCostIqEmptyFecDistance", "high_cost_iq_empty_fec",
     "High-cost + IQ-empty FEC after BTB miss"),
)
BUCKET_INDEX = {name: index for index, (name, _, _) in enumerate(BUCKETS)}


def final_stats(path: Path) -> dict[str, float]:
    blocks: list[dict[str, float]] = []
    current: dict[str, float] = {}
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


def monitor_index(config: Path) -> int:
    section: int | None = None
    pattern = re.compile(
        r"\[board\.cache_hierarchy\.l1icaches1\.prefetcher\.prefetchers(\d+)\]$"
    )
    for line in config.read_text(errors="replace").splitlines():
        match = pattern.match(line)
        if match:
            section = int(match.group(1))
        elif line.startswith("["):
            section = None
        elif section is not None and line.strip() == "monitor_only=true":
            return section
    raise RuntimeError(f"monitor-only PDIP instance not found in {config}")


def counter(stats: dict[str, float], index: int, metric: str, bucket: str) -> float:
    suffix = f"l1icaches1.prefetcher.prefetchers{index}.{metric}::{bucket}"
    return sum(value for name, value in stats.items() if name.endswith(suffix))


def quick_weights(root: Path) -> dict[tuple[str, int], float]:
    path = root / "quick-points.csv"
    if not path.is_file():
        return {}
    result: dict[tuple[str, int], float] = {}
    with path.open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            try:
                result[(str(row["workload"]), int(row["sid"]))] = float(row["weight"])
            except (KeyError, TypeError, ValueError):
                continue
    return result


def simpoint_id(stats_path: Path) -> int:
    match = re.fullmatch(r"simpoint-(\d+)", stats_path.parent.name)
    if not match:
        raise RuntimeError(f"unexpected SimPoint directory: {stats_path.parent}")
    return int(match.group(1))


def read_rows(root: Path) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    missing: list[Path] = []
    weights = quick_weights(root)
    for workload in sorted(root.iterdir()):
        stat_paths = sorted((workload / "pdip").glob("simpoint-*/stats.txt"))
        if not stat_paths:
            continue
        weighted: defaultdict[tuple[str, str], float] = defaultdict(float)
        weight_total = 0.0
        label = workload.name.removeprefix("benchbase-")
        for stats_path in stat_paths:
            stats = final_stats(stats_path)
            index = monitor_index(stats_path.with_name("config.ini"))
            values = {(name, bucket): counter(stats, index, metric, bucket)
                      for metric, name, _ in METRICS for bucket, _, _ in BUCKETS}
            if not any(values.values()):
                missing.append(stats_path)
                continue
            sid = simpoint_id(stats_path)
            weight = weights.get((workload.name, sid), weights.get((label, sid), 1.0))
            weight_total += weight
            for key, value in values.items():
                weighted[key] += weight * value
        if not weight_total:
            continue
        row: dict[str, object] = {"workload": label, "simpoint_weight": weight_total}
        for _, name, _ in METRICS:
            for bucket, _, _ in BUCKETS:
                row[f"{name}__{bucket}"] = weighted[name, bucket] / weight_total
        rows.append(row)
    if missing:
        examples = "\n  ".join(str(path) for path in missing[:5])
        raise RuntimeError(
            "BTB-miss FEC-distance counters are absent; rebuild gem5 and rerun. "
            f"First missing runs:\n  {examples}"
        )
    return rows


def shares(row: dict[str, object], metric: str) -> list[float]:
    values = [float(row[f"{metric}__{bucket}"]) for bucket, _, _ in BUCKETS]
    total = sum(values)
    return [100.0 * value / total if total else 0.0 for value in values]


def geomean_row(rows: list[dict[str, object]]) -> dict[str, object]:
    geo: dict[str, object] = {"workload": "geomean", "simpoint_weight": ""}
    for _, metric, _ in METRICS:
        values = []
        for bucket, _, _ in BUCKETS:
            share_values = [shares(row, metric)[BUCKET_INDEX[bucket]] / 100.0 for row in rows]
            values.append(math.prod(share_values) ** (1.0 / len(share_values))
                          if all(share_values) else 0.0)
        total = sum(values)
        for (bucket, _, _), value in zip(BUCKETS, values):
            geo[f"{metric}__{bucket}"] = 100.0 * value / total if total else 0.0
    return geo


def write_csv(path: Path, rows: list[dict[str, object]], geo: dict[str, object]) -> None:
    fields = ["workload", "simpoint_weight"]
    for _, metric, _ in METRICS:
        fields.extend(f"{metric}__{bucket}" for bucket, _, _ in BUCKETS)
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
        writer.writerow(geo)


def plot(out: Path, rows: list[dict[str, object]], geo: dict[str, object]) -> None:
    plot_rows = rows + [geo]
    labels = [str(row["workload"]) for row in plot_rows]
    x = list(range(len(plot_rows)))
    fig, axes = plt.subplots(1, 3, figsize=(16, 4.8), sharex=True, sharey=True)
    for axis, (_, metric, title) in zip(axes, METRICS):
        bottom = [0.0] * len(plot_rows)
        for bucket, label, color in BUCKETS:
            values = [shares(row, metric)[BUCKET_INDEX[bucket]] for row in plot_rows]
            axis.bar(x, values, bottom=bottom, label=label, color=color,
                     edgecolor="white", linewidth=0.35)
            bottom = [a + b for a, b in zip(bottom, values)]
        axis.set_title(title)
        axis.set_ylim(0, 100)
        axis.grid(axis="y", color="#c8c8c8", linewidth=0.55)
        axis.set_axisbelow(True)
        axis.spines["top"].set_visible(False)
        axis.spines["right"].set_visible(False)
        axis.set_xticks(x, labels, rotation=35, ha="right")
    axes[0].set_ylabel("Share of BTB-miss-attributed FECs (%)")
    axes[0].legend(loc="upper left", bbox_to_anchor=(0, 1.27), ncol=4,
                   frameon=False, fontsize=8)
    fig.suptitle("FEC FTQ distance from BTB-miss resteer", y=0.99)
    fig.text(0.5, 0.01,
             "Direct is the first FTQ created after the BTB-miss resteer. Geomean is normalized across per-workload shares.",
             ha="center", fontsize=8)
    fig.subplots_adjust(left=0.065, right=0.99, bottom=0.28, top=0.78, wspace=0.18)
    fig.savefig(out.with_suffix(".png"), dpi=220)
    fig.savefig(out.with_suffix(".pdf"))
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    rows = read_rows(args.root)
    if not rows:
        raise SystemExit("no completed PDIP runs found")
    geo = geomean_row(rows)
    out = args.out or args.root / "btb-miss-fec-distance"
    out.parent.mkdir(parents=True, exist_ok=True)
    write_csv(out.with_suffix(".csv"), rows, geo)
    plot(out, rows, geo)
    print(f"workloads={len(rows)} wrote {out.with_suffix('.csv')}")
    print(f"wrote {out.with_suffix('.png')} and {out.with_suffix('.pdf')}")


if __name__ == "__main__":
    main()
