#!/usr/bin/env python3
"""Plot weighted L1 instruction-cache MPKI from a PDIP run matrix."""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from common import (BENCH_ROOT, PAPER_LABELS, WORKLOADS, measurement,
                    paper_rc, weights, write_csv)


CONFIGS = ("fdip", "pdip", "eip", "udp-uftq", "d-jolt")
CONFIG_LABELS = {
    "fdip": "FDIP",
    "pdip": "FDIP+PDIP",
    "eip": "FDIP+EIP",
    "udp-uftq": "UDP+UFTQ",
    "d-jolt": "FDIP+D-JOLT",
}
COLORS = ("#4c78a8", "#f58518", "#54a24b", "#b279a2", "#e45756")
FIGURE_CONFIGS = {
    # Figure 16 is a PDIP-only trigger-distribution experiment.
    "fig16": ("pdip",),
}
INSTRUCTIONS = "board.processor.cores1.core.thread_0.numInsts"
MISSES = "board.cache_hierarchy.l1icaches1.demandMisses::total"


def weighted_mpki(root: Path, workload: str, config: str) -> float | None:
    weighted_misses = 0.0
    weighted_instructions = 0.0
    for sid, weight in weights(workload).items():
        stats = measurement(root / workload / config / f"simpoint-{sid}")
        if stats is None or MISSES not in stats or INSTRUCTIONS not in stats:
            continue
        misses = stats[MISSES]
        instructions = stats[INSTRUCTIONS]
        if not math.isfinite(misses) or not math.isfinite(instructions):
            continue
        if instructions <= 0:
            continue
        weighted_misses += weight * misses
        weighted_instructions += weight * instructions
    if weighted_instructions == 0:
        return None
    return 1000.0 * weighted_misses / weighted_instructions


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--results",
        type=Path,
        default=(BENCH_ROOT / "results/prefetch-reproduction/"
                 "pdip-workloads-udp-uftq-warm100m-measure100m"),
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--figure",
        choices=tuple(FIGURE_CONFIGS),
        help="Restrict the plot to the configurations used by this figure.",
    )
    args = parser.parse_args()

    root = args.results.resolve()
    output = args.output or root / "summary"
    output.mkdir(parents=True, exist_ok=True)

    configs = FIGURE_CONFIGS.get(args.figure, CONFIGS)
    rows: list[dict[str, object]] = []
    for workload in WORKLOADS:
        for config in configs:
            mpki = weighted_mpki(root, workload, config)
            if mpki is not None:
                rows.append({"workload": workload, "config": config, "mpki": mpki})
    if not rows:
        raise SystemExit(f"No complete L1I statistics below {root}")

    available = [workload for workload in WORKLOADS
                 if any(row["workload"] == workload for row in rows)]
    for config in configs:
        values = [float(row["mpki"]) for row in rows
                  if row["config"] == config]
        if values:
            rows.append({"workload": "mean", "config": config,
                         "mpki": sum(values) / len(values)})
    write_csv(output / "icache-mpki.csv", rows)

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    paper_rc()
    labels = [PAPER_LABELS[workload] for workload in available] + ["mean"]
    x = list(range(len(labels)))
    width = min(0.72 / len(configs), 0.28)
    fig, ax = plt.subplots(figsize=(7.2, 2.35))
    for index, config in enumerate(configs):
        points = {str(row["workload"]): float(row["mpki"])
                  for row in rows if row["config"] == config}
        values = [points.get(workload, float("nan"))
                  for workload in available + ["mean"]]
        ax.bar([value + (index - (len(configs) - 1) / 2) * width
                for value in x], values, width,
               label=CONFIG_LABELS[config], color=COLORS[index], edgecolor="none")
    ax.set_ylabel("L1I MPKI")
    ax.set_xticks(x, labels, rotation=35, ha="right")
    ax.grid(axis="y", color="#b0b0b0", linewidth=0.55)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="upper center", ncol=len(configs), frameon=False,
              bbox_to_anchor=(0.5, 1.25), columnspacing=0.8)
    fig.tight_layout()
    fig.savefig(output / "icache-mpki.png", dpi=180)
    fig.savefig(output / "icache-mpki.pdf")


if __name__ == "__main__":
    main()
