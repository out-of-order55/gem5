#!/usr/bin/env python3
"""Plot prefetch accuracy from useful and issued L1I prefetch counts."""

from __future__ import annotations

import argparse
import csv
import math
import re
from pathlib import Path


CONFIGS = ("fdip", "pdip", "udp-uftq", "eip", "d-jolt")
LABELS = {
    "fdip": "FDIP",
    "pdip": "PDIP",
    "udp-uftq": "UDP+UFTQ",
    "eip": "EIP",
    "d-jolt": "D-JOLT",
}
COLORS = {
    "fdip": "#4c78a8",
    "pdip": "#f58518",
    "udp-uftq": "#b279a2",
    "eip": "#54a24b",
    "d-jolt": "#e45756",
}
# Select the child belonging to the named prefetcher. This deliberately
# excludes FDIP traffic in combined configurations.
STAT_PREFIXES = {
    "fdip": ("board.cache_hierarchy.l1icaches1.prefetcher.prefetchers",),
    "pdip": ("board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1",),
    "udp-uftq": ("board.cache_hierarchy.l1icaches1.prefetcher.prefetchers",),
    "eip": ("board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1",),
    "d-jolt": ("board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1",),
}


def last_stat(text: str, key: str) -> float:
    values = re.findall(rf"^{re.escape(key)}\s+([-+0-9.eE]+)\s", text, re.MULTILINE)
    if not values:
        raise ValueError(f"missing statistic: {key}")
    return float(values[-1])


def read_stats(path: Path, config: str) -> dict[str, float | None]:
    text = path.read_text(encoding="utf-8", errors="replace")
    prefixes = STAT_PREFIXES[config]
    issued = sum(last_stat(text, prefix + ".pfIssued") for prefix in prefixes)
    useful_values = [last_stat(text, prefix + ".pfUseful") for prefix in prefixes]
    useful = sum(useful_values)
    # D-JOLT does not currently feed BasePrefetcher::pfUseful, so its zero
    # is an unrecorded value rather than a measured zero-accuracy result.
    valid = not (config == "d-jolt" and useful_values[-1] == 0)
    return {
        "pfIssued": issued,
        "pfUseful": useful,
        "accuracy": useful / issued if valid and issued else None,
    }


def collect(root: Path) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for workload_dir in sorted(root.iterdir()):
        # The results root also contains helper directories (for example
        # .paper-links) that are not workload runs.
        if (
            not workload_dir.is_dir()
            or workload_dir.name.startswith(".")
            or not (workload_dir / "fdip").is_dir()
        ):
            continue
        for config in CONFIGS:
            paths = sorted((workload_dir / config).glob("simpoint-*/stats.txt"))
            if not paths:
                raise ValueError(f"missing stats: {workload_dir.name}/{config}")
            values = read_stats(paths[0], config)
            rows.append({
                "workload": workload_dir.name,
                "config": config,
                "config_label": LABELS[config],
                **values,
                "accuracy_pct": (
                    100.0 * float(values["pfUseful"]) / float(values["pfIssued"])
                    if values["accuracy"] is not None else None
                ),
            })
    return rows


def geometric_mean(values: list[float]) -> float | None:
    values = [value for value in values if value > 0]
    return math.exp(sum(math.log(value) for value in values) / len(values)) if values else None


def summarize(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    summary: list[dict[str, object]] = []
    for config in CONFIGS:
        selected = [row for row in rows if row["config"] == config]
        issued = sum(float(row["pfIssued"]) for row in selected)
        useful = sum(float(row["pfUseful"]) for row in selected)
        accuracies = [float(row["accuracy_pct"]) for row in selected if row["accuracy_pct"] is not None]
        summary.append({
            "config": config,
            "config_label": LABELS[config],
            "workloads": len(selected),
            "pfIssued": issued,
            "pfUseful": useful,
            "accuracy_pct": 100.0 * useful / issued if accuracies else None,
            "accuracy_geomean_pct": geometric_mean(accuracies),
        })
    return summary


def plot(summary: list[dict[str, object]], output: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    x = list(range(len(CONFIGS)))
    width = 0.34
    aggregate = [
        float(row["accuracy_pct"])
        if row["accuracy_pct"] is not None else float("nan")
        for row in summary
    ]
    geomean = [float(row["accuracy_geomean_pct"]) if row["accuracy_geomean_pct"] is not None else float("nan") for row in summary]
    issued = [float(row["pfIssued"]) / 1e6 for row in summary]
    useful = [float(row["pfUseful"]) / 1e6 for row in summary]

    fig, axes = plt.subplots(2, 1, figsize=(12, 8), sharex=True)
    axes[0].bar([v - width / 2 for v in x], aggregate, width, label="Useful / issued", color="#4c78a8")
    axes[0].bar([v + width / 2 for v in x], geomean, width, label="Per-workload accuracy geomean", color="#f58518")
    axes[0].set_ylabel("Accuracy (%)")
    axes[0].set_ylim(0, 100)
    for index, value in enumerate(aggregate):
        if math.isnan(value):
            axes[0].text(index - width / 2, 3, "N/A", ha="center", va="bottom", fontsize=9)
        else:
            axes[0].text(index - width / 2, value + 1.5, f"{value:.2f}%", ha="center", va="bottom", fontsize=8)
    for index, value in enumerate(geomean):
        if math.isnan(value):
            axes[0].text(index + width / 2, 3, "N/A", ha="center", va="bottom", fontsize=9)
        else:
            axes[0].text(index + width / 2, value + 1.5, f"{value:.2f}%", ha="center", va="bottom", fontsize=8)
    axes[0].legend(frameon=False, loc="upper right")

    axes[1].bar([v - width / 2 for v in x], issued, width, label="Issued", color="#999999")
    axes[1].bar([v + width / 2 for v in x], useful, width, label="Useful", color="#54a24b")
    axes[1].set_ylabel("Prefetches (M)")
    axes[1].set_xticks(x, [LABELS[config] for config in CONFIGS], rotation=15, ha="right")
    axes[1].legend(frameon=False, loc="upper right")
    for index, value in enumerate(issued):
        axes[1].text(index - width / 2, value + 2, f"{value:.2f}", ha="center", va="bottom", fontsize=8)
    for index, value in enumerate(useful):
        suffix = "*" if index == len(useful) - 1 else ""
        axes[1].text(index + width / 2, value + 2, f"{value:.2f}{suffix}", ha="center", va="bottom", fontsize=8)
    for ax in axes:
        ax.grid(axis="y", color="#c7c7c7", linewidth=0.6)
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
    fig.tight_layout()
    fig.text(0.01, 0.01, "D-JOLT: pfUseful is not recorded, so its accuracy is unavailable.", fontsize=8)
    fig.savefig(output / "prefetch-accuracy.png", dpi=200)
    fig.savefig(output / "prefetch-accuracy.pdf")
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("results", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output = args.output or args.results / "prefetch-metrics"
    output.mkdir(parents=True, exist_ok=True)
    rows = collect(args.results)
    rows_path = output / "prefetch-accuracy.csv"
    with rows_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    summary = summarize(rows)
    summary_path = output / "prefetch-accuracy-summary.csv"
    with summary_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(summary[0]))
        writer.writeheader()
        writer.writerows(summary)
    plot(summary, output)
    print(f"wrote {rows_path}")
    print(f"wrote {summary_path}")
    print(f"wrote {output / 'prefetch-accuracy.png'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
