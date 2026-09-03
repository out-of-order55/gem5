#!/usr/bin/env python3
"""Export and plot the PDIP monitor's FEC cause breakdown.

Each panel has its own denominator.  For example, the high-cost + IQ-empty
panel shows the causes of FECs in PDIP's training scope, not all FECs.
"""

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


CAUSES = (
    ("DirectionMispredict", "branch direction\nmispredict", "#4c78a8"),
    ("BtbTargetMiss", "BTB target miss", "#e45756"),
    ("Resteer", "other resteer", "#72b7b2"),
    ("LastTaken", "last-taken\nfallback", "#f2cf5b"),
    ("NoControlFlow", "no control-flow /\nlong-latency miss", "#bab0ac"),
)
METRICS = (
    ("fecLinesByCause", "all_fec_lines", "All FEC lines"),
    ("highCostFecsByCause", "high_cost_fecs", "High-cost FEC"),
    ("highCostIqEmptyFecsByCause", "high_cost_iq_empty_fecs",
     "High-cost + IQ-empty FEC"),
    ("decodeStallCyclesByCause", "decode_stall_cycles",
     "Decode-stall cycles"),
)
CAUSE_INDEX = {cause: index for index, (cause, _, _) in enumerate(CAUSES)}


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


def counter(stats: dict[str, float], index: int, metric: str, cause: str) -> float:
    suffix = f"l1icaches1.prefetcher.prefetchers{index}.{metric}::{cause}"
    return sum(value for name, value in stats.items() if name.endswith(suffix))


def quick_weights(root: Path) -> dict[tuple[str, int], float]:
    """Read the quick-point selection weights when the matrix has them."""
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
        run_root = workload / "pdip"
        stat_paths = sorted(run_root.glob("simpoint-*/stats.txt"))
        if not stat_paths:
            continue
        weighted: defaultdict[tuple[str, str], float] = defaultdict(float)
        total_weight = 0.0
        workload_name = workload.name.removeprefix("benchbase-")
        for stats_path in stat_paths:
            stats = final_stats(stats_path)
            index = monitor_index(stats_path.with_name("config.ini"))
            values = {
                (name, cause): counter(stats, index, metric, cause)
                for metric, name, _ in METRICS
                for cause, _, _ in CAUSES
            }
            if not any(values.values()):
                missing.append(stats_path)
                continue
            sid = simpoint_id(stats_path)
            weight = weights.get((workload.name, sid),
                                 weights.get((workload_name, sid), 1.0))
            if weight <= 0:
                raise RuntimeError(f"non-positive SimPoint weight for {stats_path}")
            total_weight += weight
            for key, value in values.items():
                weighted[key] += weight * value
        if not total_weight:
            continue
        row: dict[str, object] = {"workload": workload_name,
                                  "simpoint_weight": total_weight}
        for _, name, _ in METRICS:
            for cause, _, _ in CAUSES:
                row[f"{name}__{cause}"] = weighted[name, cause] / total_weight
        rows.append(row)
    if missing:
        examples = "\n  ".join(str(path) for path in missing[:5])
        raise RuntimeError(
            "FEC cause counters are absent from completed runs; rebuild gem5 "
            f"and rerun them. First missing runs:\n  {examples}"
        )
    return rows


def shares(row: dict[str, object], metric: str) -> list[float]:
    values = [float(row[f"{metric}__{cause}"]) for cause, _, _ in CAUSES]
    total = sum(values)
    return [100.0 * value / total if total else 0.0 for value in values]


def add_geomean(rows: list[dict[str, object]]) -> dict[str, object]:
    geo: dict[str, object] = {"workload": "geomean", "simpoint_weight": ""}
    for _, metric, _ in METRICS:
        geometric_shares: list[float] = []
        for cause, _, _ in CAUSES:
            index = CAUSE_INDEX[cause]
            values = [shares(row, metric)[index] / 100.0 for row in rows]
            geometric_shares.append(
                math.prod(values) ** (1.0 / len(values)) if all(values) else 0.0
            )
        normalization = sum(geometric_shares)
        for (cause, _, _), value in zip(CAUSES, geometric_shares):
            geo[f"{metric}__{cause}"] = 100.0 * value / normalization if normalization else 0.0
    return geo


def write_csv(path: Path, rows: list[dict[str, object]], geo: dict[str, object]) -> None:
    fields = ["workload", "simpoint_weight"]
    for _, metric, _ in METRICS:
        fields.extend(f"{metric}__{cause}" for cause, _, _ in CAUSES)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
        writer.writerow(geo)


def plot(path: Path, rows: list[dict[str, object]], geo: dict[str, object]) -> None:
    plot_rows = rows + [geo]
    labels = [str(row["workload"]) for row in plot_rows]
    x = list(range(len(plot_rows)))
    fig, axes = plt.subplots(2, 2, figsize=(15.5, 8.2), sharex=True, sharey=True)
    for axis, (_, metric, title) in zip(axes.flat, METRICS):
        bottom = [0.0] * len(plot_rows)
        for cause, label, color in CAUSES:
            values = [shares(row, metric)[CAUSE_INDEX[cause]] for row in plot_rows]
            axis.bar(x, values, bottom=bottom, label=label, color=color,
                     edgecolor="white", linewidth=0.35)
            bottom = [a + b for a, b in zip(bottom, values)]
        axis.set_title(title)
        axis.set_ylim(0, 100)
        axis.set_yticks(range(0, 101, 20))
        axis.grid(axis="y", color="#c8c8c8", linewidth=0.55)
        axis.set_axisbelow(True)
        axis.spines["top"].set_visible(False)
        axis.spines["right"].set_visible(False)
    for axis in axes[-1]:
        axis.set_xticks(x, labels, rotation=35, ha="right")
    for axis in axes[:, 0]:
        axis.set_ylabel("Cause share (%)")
    axes[0, 0].legend(loc="upper left", bbox_to_anchor=(0, 1.28), ncol=3,
                      frameon=False, fontsize=8)
    fig.suptitle("FEC cause breakdown from monitor-only PDIP counters", y=0.98)
    fig.text(0.5, 0.01,
             "Each panel is normalized to its own metric. Geomean is the normalized geometric mean of per-workload cause shares.",
             ha="center", fontsize=8)
    fig.subplots_adjust(left=0.07, right=0.99, bottom=0.18, top=0.86, hspace=0.35)
    fig.savefig(path.with_suffix(".png"), dpi=220)
    fig.savefig(path.with_suffix(".pdf"))
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path,
                        help="Result root containing workload/pdip/simpoint-*/stats.txt")
    parser.add_argument("--out", type=Path,
                        help="Output stem (default: ROOT/fec-cause-breakdown)")
    args = parser.parse_args()
    rows = read_rows(args.root)
    if not rows:
        raise SystemExit("no completed PDIP runs found")
    geo = add_geomean(rows)
    out = args.out or args.root / "fec-cause-breakdown"
    write_csv(out.with_suffix(".csv"), rows, geo)
    plot(out, rows, geo)
    print(f"workloads={len(rows)} wrote {out.with_suffix('.csv')}")
    print(f"wrote {out.with_suffix('.png')} and {out.with_suffix('.pdf')}")


if __name__ == "__main__":
    main()
