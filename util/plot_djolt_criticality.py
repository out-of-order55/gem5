#!/usr/bin/env python3
"""Quantify why lower L1I MPKI does not necessarily yield equal speedup."""

from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path


CONFIGS = ("fdip", "d-jolt")
STAT_KEYS = {
    "cycles": "board.processor.cores1.core.numCycles",
    "instructions": "board.processor.cores1.core.thread_0.numInsts",
    "l1i_demand_misses": "board.cache_hierarchy.l1icaches1.demandMisses::total",
    "fetch_icache_wait_cycles": (
        "board.processor.cores1.core.fetchStats0.icacheStallCycles"
    ),
    "fetch_icache_squashes": "board.processor.cores1.core.fetch.icacheSquashes",
    "prefetch_issued": "board.cache_hierarchy.l1icaches1.prefetcher.pfIssued",
    "prefetch_late": "board.cache_hierarchy.l1icaches1.prefetcher.pfLate",
}


def last_stat(text: str, key: str) -> float:
    values = re.findall(rf"^{re.escape(key)}\s+([-+0-9.eE]+)\s", text, re.MULTILINE)
    if not values:
        raise ValueError(f"missing statistic: {key}")
    return float(values[-1])


def read_stats(path: Path) -> dict[str, float]:
    text = path.read_text(encoding="utf-8", errors="replace")
    return {name: last_stat(text, key) for name, key in STAT_KEYS.items()}


def shorten(name: str) -> str:
    return name.replace("benchbase-", "").replace(".no_security_features", "")


def collect(root: Path) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for workload_dir in sorted(root.iterdir()):
        if not workload_dir.is_dir() or not (workload_dir / "fdip").is_dir():
            continue
        inputs: dict[str, dict[str, float]] = {}
        for config in CONFIGS:
            paths = sorted((workload_dir / config).glob("simpoint-*/stats.txt"))
            if not paths:
                raise ValueError(f"missing stats: {workload_dir.name}/{config}")
            inputs[config] = read_stats(paths[0])
        base, djolt = inputs["fdip"], inputs["d-jolt"]
        l1i_reduction = base["l1i_demand_misses"] - djolt["l1i_demand_misses"]
        wait_reduction = base["fetch_icache_wait_cycles"] - djolt["fetch_icache_wait_cycles"]
        cycle_reduction = base["cycles"] - djolt["cycles"]
        rows.append({
            "workload": workload_dir.name,
            "label": shorten(workload_dir.name),
            **{f"fdip_{key}": value for key, value in base.items()},
            **{f"djolt_{key}": value for key, value in djolt.items()},
            "l1i_miss_reduction": l1i_reduction,
            "l1i_miss_reduction_pct": 100.0 * l1i_reduction / base["l1i_demand_misses"],
            "fetch_wait_reduction": wait_reduction,
            "fetch_wait_reduction_pct": 100.0 * wait_reduction / base["fetch_icache_wait_cycles"],
            "cycle_reduction": cycle_reduction,
            "speedup_pct": 100.0 * (base["cycles"] / djolt["cycles"] - 1.0),
            # Fetch wait is a frontend-local counter.  The residual is the
            # portion not translated one-for-one into elapsed core cycles.
            "untranslated_fetch_wait_pct": (
                100.0 * (1.0 - cycle_reduction / wait_reduction)
                if wait_reduction > 0 else float("nan")
            ),
            "djolt_prefetch_late_pct": (
                100.0 * djolt["prefetch_late"] / djolt["prefetch_issued"]
                if djolt["prefetch_issued"] else float("nan")
            ),
        })
    return rows


def plot(rows: list[dict[str, object]], output: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    labels = [str(row["label"]) for row in rows]
    x = list(range(len(rows)))
    width = 0.38
    blue, red, green, gray = "#4c78a8", "#e45756", "#54a24b", "#777777"

    fig, axes = plt.subplots(3, 1, figsize=(15, 12), sharex=True)

    fdip_mpki = [1000 * float(row["fdip_l1i_demand_misses"]) / float(row["fdip_instructions"]) for row in rows]
    djolt_mpki = [1000 * float(row["djolt_l1i_demand_misses"]) / float(row["djolt_instructions"]) for row in rows]
    axes[0].bar([v - width / 2 for v in x], fdip_mpki, width, label="FDIP", color=blue)
    axes[0].bar([v + width / 2 for v in x], djolt_mpki, width, label="FDIP+D-JOLT", color=red)
    axes[0].set_ylabel("Demand L1I MPKI")
    axes[0].legend(frameon=False, ncol=2, loc="upper right")

    wait_saved = [float(row["fetch_wait_reduction"]) / 1e6 for row in rows]
    cycles_saved = [float(row["cycle_reduction"]) / 1e6 for row in rows]
    axes[1].bar([v - width / 2 for v in x], wait_saved, width, label="Fetch I-cache wait cycles saved", color=green)
    axes[1].bar([v + width / 2 for v in x], cycles_saved, width, label="Total core cycles saved", color=gray)
    axes[1].axhline(0, color="#444444", linewidth=0.8)
    axes[1].set_ylabel("Difference vs FDIP (M cycles)")
    axes[1].legend(frameon=False, ncol=2, loc="upper right")

    translated = [
        100 * float(row["cycle_reduction"]) / float(row["fetch_wait_reduction"])
        if float(row["fetch_wait_reduction"]) > 0 else float("nan")
        for row in rows
    ]
    axes[2].bar(x, translated, color=[green if value >= 0 else red for value in translated])
    axes[2].axhline(100, color="#444444", linewidth=0.8, linestyle="--")
    axes[2].set_ylabel("Fetch wait reduction translated\nto total-cycle reduction (%)")
    axes[2].set_ylim(min(-40, min(translated) - 5), max(115, max(translated) + 5))
    axes[2].set_xticks(x, labels, rotation=35, ha="right")

    for ax in axes:
        ax.grid(axis="y", color="#c7c7c7", linewidth=0.6)
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
    fig.tight_layout()
    fig.savefig(output / "djolt-criticality.png", dpi=200)
    fig.savefig(output / "djolt-criticality.pdf")
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("results", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output = args.output or args.results / "prefetch-metrics"
    output.mkdir(parents=True, exist_ok=True)
    rows = collect(args.results)
    fields = list(rows[0]) if rows else []
    with (output / "djolt-criticality.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    plot(rows, output)
    print(f"wrote {output / 'djolt-criticality.csv'}")
    print(f"wrote {output / 'djolt-criticality.png'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
