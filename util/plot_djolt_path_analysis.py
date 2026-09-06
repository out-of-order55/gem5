#!/usr/bin/env python3
"""Analyze D-JOLT's fetched-path, branch, and I-cache behavior."""

from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path


CONFIGS = ("fdip", "d-jolt")
LABELS = {"fdip": "FDIP", "d-jolt": "FDIP+D-JOLT"}
COLORS = {"fdip": "#4c78a8", "d-jolt": "#e45756"}
STAT_KEYS = {
    "cycles": "board.processor.cores1.core.numCycles",
    "fetched_insts": "board.processor.cores1.core.fetchStats0.numInsts",
    "committed_insts": "board.processor.cores1.core.commitStats0.numInsts",
    "fetched_branches": "board.processor.cores1.core.fetchStats0.numBranches",
    "branch_mispredicts": "board.processor.cores1.core.iew.branchMispredicts",
    "icache_squashes": "board.processor.cores1.core.fetch.icacheSquashes",
    "icache_wait_cycles": "board.processor.cores1.core.fetchStats0.icacheStallCycles",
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
        for config in CONFIGS:
            paths = sorted((workload_dir / config).glob("simpoint-*/stats.txt"))
            if not paths:
                raise ValueError(f"missing stats: {workload_dir.name}/{config}")
            values = read_stats(paths[0])
            fetched = values["fetched_insts"]
            committed = values["committed_insts"]
            branches = values["fetched_branches"]
            rows.append({
                "workload": workload_dir.name,
                "label": shorten(workload_dir.name),
                "config": config,
                "config_label": LABELS[config],
                **values,
                # This is a path-speculation proxy, not an architectural
                # wrong-path bit: fetched instructions include warmup's
                # speculative work, while committed instructions are the
                # fixed measurement target.
                "fetched_minus_committed": fetched - committed,
                "fetched_minus_committed_pct": 100.0 * (fetched - committed) / committed,
                "branch_mispredict_rate_pct": 100.0 * values["branch_mispredicts"] / branches,
                "prefetch_late_pct": 100.0 * values["prefetch_late"] / values["prefetch_issued"],
            })
    return rows


def summarize(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    summary: list[dict[str, object]] = []
    for config in CONFIGS:
        selected = [row for row in rows if row["config"] == config]
        fetched = sum(float(row["fetched_insts"]) for row in selected)
        committed = sum(float(row["committed_insts"]) for row in selected)
        branches = sum(float(row["fetched_branches"]) for row in selected)
        mispredicts = sum(float(row["branch_mispredicts"]) for row in selected)
        issued = sum(float(row["prefetch_issued"]) for row in selected)
        summary.append({
            "config": config,
            "config_label": LABELS[config],
            "workloads": len(selected),
            "fetched_insts": fetched,
            "committed_insts": committed,
            "fetched_minus_committed": fetched - committed,
            "fetched_minus_committed_pct": 100.0 * (fetched - committed) / committed,
            "fetched_branches": branches,
            "branch_mispredicts": mispredicts,
            "branch_mispredict_rate_pct": 100.0 * mispredicts / branches,
            "icache_squashes": sum(float(row["icache_squashes"]) for row in selected),
            "prefetch_issued": issued,
            "prefetch_late": sum(float(row["prefetch_late"]) for row in selected),
            "prefetch_late_pct": 100.0 * sum(float(row["prefetch_late"]) for row in selected) / issued,
        })
    return summary


def plot(rows: list[dict[str, object]], output: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    workloads = sorted({str(row["workload"]) for row in rows})
    labels = [shorten(name) for name in workloads]
    lookup = {(str(row["workload"]), str(row["config"])): row for row in rows}
    x = list(range(len(workloads)))
    width = 0.36
    fig, axes = plt.subplots(4, 1, figsize=(16, 14), sharex=True)
    for index, config in enumerate(CONFIGS):
        selected = [lookup[(workload, config)] for workload in workloads]
        positions = [point + (index - 0.5) * width for point in x]
        axes[0].bar(positions, [float(row["fetched_minus_committed"]) / 1e6 for row in selected],
                    width, label=LABELS[config], color=COLORS[config])
        axes[1].bar(positions, [float(row["branch_mispredict_rate_pct"]) for row in selected],
                    width, label=LABELS[config], color=COLORS[config])
        axes[2].bar(positions, [float(row["icache_squashes"]) / 1e6 for row in selected],
                    width, label=LABELS[config], color=COLORS[config])
        axes[3].bar(positions, [float(row["prefetch_late_pct"]) for row in selected],
                    width, label=LABELS[config], color=COLORS[config])

    axes[0].set_ylabel("Fetched - committed instructions (M)\n(path-speculation proxy)")
    axes[1].set_ylabel("Branch mispredicts / fetched branches (%)")
    axes[2].set_ylabel("Squashed outstanding I-cache misses (M)")
    axes[3].set_ylabel("Late prefetches / issued (%)")
    axes[3].set_xticks(x, labels, rotation=35, ha="right")
    for ax in axes:
        ax.grid(axis="y", color="#c7c7c7", linewidth=0.6)
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
    axes[0].legend(loc="upper center", ncol=2, frameon=False, bbox_to_anchor=(0.5, 1.22))
    fig.tight_layout()
    fig.savefig(output / "djolt-path-analysis.png", dpi=200)
    fig.savefig(output / "djolt-path-analysis.pdf")
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("results", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output = args.output or args.results / "prefetch-metrics"
    output.mkdir(parents=True, exist_ok=True)
    rows = collect(args.results)
    traffic_path = output / "djolt-path-analysis.csv"
    with traffic_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    summary = summarize(rows)
    summary_path = output / "djolt-path-summary.csv"
    with summary_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(summary[0]))
        writer.writeheader()
        writer.writerows(summary)
    plot(rows, output)
    print(f"wrote {traffic_path}")
    print(f"wrote {summary_path}")
    print(f"wrote {output / 'djolt-path-analysis.png'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
