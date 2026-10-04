#!/usr/bin/env python3
"""Extract FDIP accuracy/timeliness inside and outside PDIP hit windows."""

from __future__ import annotations

import argparse
import csv
import math
from pathlib import Path


METRICS = (
    "pdipWindowIssued", "pdipWindowUseful", "pdipWindowTimelyUseful",
    "pdipWindowLate", "pdipWindowUnused", "pdipWindowDropped",
    "pdipWindowUnresolved",
    "pdipOutsideIssued", "pdipOutsideUseful", "pdipOutsideTimelyUseful",
    "pdipOutsideLate", "pdipOutsideUnused", "pdipOutsideDropped",
    "pdipOutsideUnresolved",
    "pdipWindowAccuracy", "pdipWindowTimelyRate",
    "pdipWindowResolvedAccuracy", "pdipOutsideAccuracy",
    "pdipOutsideTimelyRate", "pdipOutsideResolvedAccuracy",
    "predictorHits", "pdipWindowsClosed", "pdipWindowsUnclosed",
)


def stats_blocks(path: Path) -> list[dict[str, float]]:
    blocks: list[dict[str, float]] = []
    current: dict[str, float] | None = None
    for line in path.read_text(errors="replace").splitlines():
        if "Begin Simulation Statistics" in line:
            current = {}
        elif "End Simulation Statistics" in line:
            if current is not None:
                blocks.append(current)
            current = None
        elif current is not None:
            fields = line.split()
            if len(fields) >= 2:
                try:
                    current[fields[0]] = float(fields[1])
                except ValueError:
                    pass
    return blocks


def cache_prefixes(config_path: Path) -> list[tuple[str, str]]:
    """Find L1I caches connected to processor instruction-cache ports."""
    prefixes: list[tuple[str, str]] = []
    section: str | None = None
    for line in config_path.read_text(errors="replace").splitlines():
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            continue
        if not section or not section.startswith("board.cache_hierarchy.l1icaches"):
            continue
        if section.count(".") != 2 or not line.startswith("cpu_side="):
            continue
        if ".core.icache_port" in line:
            cpu = line.split("=", 1)[1].strip().removesuffix(".icache_port")
            prefixes.append((section + ".prefetcher.prefetchers", cpu))
    return prefixes


def read_stats(path: Path) -> dict[str, float | str]:
    blocks = stats_blocks(path)
    if not blocks:
        raise ValueError(f"no complete statistics block in {path}")
    stats = blocks[-1]
    prefixes = cache_prefixes(path.with_name("config.ini"))
    if not prefixes:
        raise ValueError(f"no processor-connected L1I cache in {path.with_name('config.ini')}")

    # A server checkpoint may instantiate several cores while background
    # services continue to commit instructions. Select the active cache from
    # prefetch activity, then read FDIP child 0 and PDIP child 1 there.
    def activity(item: tuple[str, str]) -> float:
        prefix, _cpu = item
        return sum(stats.get(f"{prefix}{child}.{stat_name}", 0.0)
                   for child, names in (
                       (0, ("pdipWindowIssued", "pdipOutsideIssued")),
                       (1, ("predictorHits",)))
                   for stat_name in names)

    prefix, cpu = max(prefixes, key=activity)
    values: dict[str, float | str] = {
        "cache": prefix.split(".")[-3],
        "cpu": cpu.split(".")[-2],
    }
    for child in (0, 1):
        child_prefix = f"{prefix}{child}."
        for name in METRICS:
            key = child_prefix + name
            if key in stats:
                values[name] = stats[key]
    return values


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path,
                        help="run root containing <workload>/pdip/simpoint-*/stats.txt")
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--plot-prefix", type=Path,
                        help="PNG/PDF output prefix (defaults to <root>/fdip-pdip-window)")
    parser.add_argument("--expected-workloads", type=int)
    args = parser.parse_args()
    rows = []
    for stats in sorted(args.root.glob("*/pdip/simpoint-*/stats.txt")):
        log_path = stats.with_name("gem5.log")
        if not log_path.is_file() or "end of SimPoint interval" not in log_path.read_text(
                errors="replace"):
            continue
        values = read_stats(stats)
        row = {"workload": stats.parents[2].name,
               "simpoint": stats.parent.name.removeprefix("simpoint-")}
        row.update(values)
        row["issued_sum"] = values.get("pdipWindowIssued", 0) + values.get(
            "pdipOutsideIssued", 0)
        row["window_accounted"] = sum(values.get(name, 0) for name in (
            "pdipWindowUseful", "pdipWindowUnused", "pdipWindowDropped",
            "pdipWindowUnresolved"))
        row["outside_accounted"] = sum(values.get(name, 0) for name in (
            "pdipOutsideUseful", "pdipOutsideUnused", "pdipOutsideDropped",
            "pdipOutsideUnresolved"))
        row["window_balance_delta"] = values.get("pdipWindowIssued", 0) - row[
            "window_accounted"]
        row["outside_balance_delta"] = values.get("pdipOutsideIssued", 0) - row[
            "outside_accounted"]
        row["accuracy_delta"] = values.get("pdipWindowAccuracy", math.nan) - values.get(
            "pdipOutsideAccuracy", math.nan)
        row["timely_rate_delta"] = values.get("pdipWindowTimelyRate", math.nan) - values.get(
            "pdipOutsideTimelyRate", math.nan)
        rows.append(row)
    if args.expected_workloads is not None and len(rows) != args.expected_workloads:
        raise SystemExit(
            f"expected {args.expected_workloads} completed workloads, found {len(rows)}"
        )
    args.csv.parent.mkdir(parents=True, exist_ok=True)
    fields = ["workload", "simpoint", "cache", "cpu", *METRICS, "issued_sum",
              "window_accounted", "window_balance_delta", "outside_accounted",
              "outside_balance_delta", "accuracy_delta", "timely_rate_delta"]
    with args.csv.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {len(rows)} rows to {args.csv}")
    if rows:
        import matplotlib.pyplot as plt
        import numpy as np

        plot_prefix = args.plot_prefix or args.root / "fdip-pdip-window"
        plot_prefix.parent.mkdir(parents=True, exist_ok=True)
        workloads = [str(row["workload"]) for row in rows]
        y = np.arange(len(workloads))
        height = 0.36
        fig, axes = plt.subplots(1, 3, figsize=(17, max(4.5, 0.42 * len(rows))),
                                 sharey=True, constrained_layout=True)
        series = (
            ("pdipWindowAccuracy", "pdipOutsideAccuracy", "Accuracy"),
            ("pdipWindowTimelyRate", "pdipOutsideTimelyRate", "Timely rate"),
        )
        colors = ("#2878B5", "#E45756")
        for axis, (inside_key, outside_key, title) in zip(axes, series):
            inside = np.array([float(row.get(inside_key, math.nan)) for row in rows])
            outside = np.array([float(row.get(outside_key, math.nan)) for row in rows])
            axis.barh(y - height / 2, inside * 100, height,
                      label="PDIP hit window", color=colors[0])
            axis.barh(y + height / 2, outside * 100, height,
                      label="Outside window", color=colors[1])
            axis.set_title(title)
            axis.set_xlabel("Percent of FDIP requests")
            axis.set_xlim(0, 100)
            axis.grid(axis="x", alpha=0.25)
            axis.set_axisbelow(True)
        axes[0].set_yticks(y, workloads)
        axes[0].invert_yaxis()
        axes[2].barh(y - height / 2,
                     [float(row["pdipWindowIssued"]) for row in rows], height,
                     label="PDIP hit window", color=colors[0])
        axes[2].barh(y + height / 2,
                     [float(row["pdipOutsideIssued"]) for row in rows], height,
                     label="Outside window", color=colors[1])
        axes[2].set_xscale("log")
        axes[2].set_xlim(left=1)
        axes[2].set_title("Sample size")
        axes[2].set_xlabel("FDIP requests (log scale)")
        axes[2].grid(axis="x", alpha=0.25)
        axes[2].set_axisbelow(True)
        axes[2].legend(loc="lower right", frameon=False)
        fig.savefig(plot_prefix.with_suffix(".png"), dpi=180)
        fig.savefig(plot_prefix.with_suffix(".pdf"))
        plt.close(fig)
        print(f"wrote {plot_prefix.with_suffix('.png')} and .pdf")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
