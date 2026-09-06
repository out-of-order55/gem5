#!/usr/bin/env python3
"""Plot speedup and cache MPKI for an instruction-prefetcher matrix."""

from __future__ import annotations

import argparse
import csv
import math
import re
from pathlib import Path


CONFIGS = ("fdip", "pdip", "udp-uftq", "eip", "d-jolt")
SPEEDUP_CONFIGS = ("pdip", "eip", "udp-uftq", "d-jolt")
CONFIG_LABELS = {
    "fdip": "FDIP",
    "pdip": "FDIP+PDIP",
    "eip": "FDIP+EIP",
    "udp-uftq": "UDP+UFTQ",
    "d-jolt": "FDIP+D-JOLT",
}
COLORS = {
    "fdip": "#4c78a8",
    "pdip": "#f58518",
    "eip": "#54a24b",
    "udp-uftq": "#b279a2",
    "d-jolt": "#e45756",
}

STAT_KEYS = {
    "cycles": "board.processor.cores1.core.numCycles",
    "instructions": "board.processor.cores1.core.thread_0.numInsts",
    "l1i_misses": "board.cache_hierarchy.l1icaches1.demandMisses::total",
    "l1d_misses": "board.cache_hierarchy.l1dcaches1.demandMisses::total",
    "l2_misses": "board.cache_hierarchy.l2caches1.demandMisses::total",
}


def last_stat(text: str, key: str) -> float:
    values = re.findall(rf"^{re.escape(key)}\s+([-+0-9.eE]+)\s", text, re.MULTILINE)
    if not values:
        raise ValueError(f"missing statistic: {key}")
    return float(values[-1])


def read_row(stats_path: Path, workload: str, config: str) -> dict[str, object]:
    text = stats_path.read_text(encoding="utf-8", errors="replace")
    values = {name: last_stat(text, key) for name, key in STAT_KEYS.items()}
    instructions = values["instructions"]
    if instructions <= 0:
        raise ValueError(f"non-positive instruction count in {stats_path}")
    return {
        "workload": workload,
        "config": config,
        **values,
        "ipc": instructions / values["cycles"] if values["cycles"] else float("nan"),
        "l1i_mpki": 1000.0 * values["l1i_misses"] / instructions,
        "l1d_mpki": 1000.0 * values["l1d_misses"] / instructions,
        "l2_mpki": 1000.0 * values["l2_misses"] / instructions,
    }


def collect(root: Path) -> tuple[list[dict[str, object]], list[str]]:
    rows: list[dict[str, object]] = []
    missing: list[str] = []
    for workload_dir in sorted(path for path in root.iterdir() if path.is_dir()):
        if workload_dir.name.startswith("."):
            continue
        # Ignore output/helper directories living below the results root.
        if not any((workload_dir / config).is_dir() for config in CONFIGS):
            continue
        for config in CONFIGS:
            config_dir = workload_dir / config
            simpoints = sorted(config_dir.glob("simpoint-*/stats.txt"))
            stats = simpoints[0] if simpoints else config_dir / "simpoint-0" / "stats.txt"
            if not stats.is_file():
                missing.append(f"{workload_dir.name}/{config}")
                continue
            try:
                rows.append(read_row(stats, workload_dir.name, config))
            except ValueError as error:
                missing.append(str(error))
    if not rows:
        raise SystemExit(f"no usable stats.txt files below {root}")
    return rows, missing


def add_summary(rows: list[dict[str, object]]) -> None:
    workloads = sorted({str(row["workload"]) for row in rows})
    for config in CONFIGS:
        config_rows = [row for row in rows if row["config"] == config]
        if not config_rows:
            continue
        summary: dict[str, object] = {"workload": "mean", "config": config}
        for metric in ("cycles", "instructions", "l1i_mpki", "l1d_mpki", "l2_mpki"):
            values = [float(row[metric]) for row in config_rows]
            summary[metric] = sum(values) / len(values)
        summary["ipc"] = float(summary["instructions"]) / float(summary["cycles"])
        rows.append(summary)
        # The speedup summary is calculated after all per-workload rows exist.
    for workload in workloads:
        base = next((row for row in rows if row["workload"] == workload and row["config"] == "fdip"), None)
        if base is None:
            continue
        base_cycles = float(base["cycles"])
        for row in rows:
            if row["workload"] == workload:
                row["speedup"] = 100.0 * (base_cycles / float(row["cycles"]) - 1.0)
    base_mean = next((row for row in rows if row["workload"] == "mean" and row["config"] == "fdip"), None)
    if base_mean is not None:
        for row in rows:
            if row["workload"] == "mean":
                row["speedup"] = 100.0 * (float(base_mean["cycles"]) / float(row["cycles"]) - 1.0)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("results", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    root = args.results.resolve()
    output = (args.output or root / "prefetch-metrics").resolve()
    output.mkdir(parents=True, exist_ok=True)
    rows, missing = collect(root)
    add_summary(rows)

    fields = ("workload", "config", "cycles", "instructions", "ipc", "speedup",
              "l1i_misses", "l1i_mpki", "l1d_misses", "l1d_mpki", "l2_misses", "l2_mpki")
    with (output / "metrics.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    workloads = sorted({str(row["workload"]) for row in rows if row["workload"] != "mean"})
    labels = workloads + ["mean"]
    x = list(range(len(labels)))
    lookup = {(str(row["workload"]), str(row["config"])): row for row in rows}
    width = min(0.78 / len(SPEEDUP_CONFIGS), 0.2)

    fig, ax = plt.subplots(figsize=(14, 5.8))
    for index, config in enumerate(SPEEDUP_CONFIGS):
        values = [float(lookup[(workload, config)]["speedup"]) if (workload, config) in lookup else math.nan for workload in labels]
        ax.bar([point + (index - (len(SPEEDUP_CONFIGS) - 1) / 2) * width for point in x], values,
               width, label=CONFIG_LABELS[config], color=COLORS[config], edgecolor="none")
    ax.axhline(0.0, color="#555555", linewidth=0.8)
    ax.set_ylabel("Speedup vs FDIP (%)")
    ax.set_xticks(x, labels, rotation=40, ha="right")
    ax.grid(axis="y", color="#b0b0b0", linewidth=0.55)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="upper center", ncol=len(SPEEDUP_CONFIGS), frameon=False, bbox_to_anchor=(0.5, 1.18))
    fig.tight_layout()
    fig.savefig(output / "speedup.png", dpi=200)
    fig.savefig(output / "speedup.pdf")
    plt.close(fig)

    fig, axes = plt.subplots(3, 1, figsize=(14, 11), sharex=True)
    for ax, metric, ylabel in zip(axes, ("l1i_mpki", "l1d_mpki", "l2_mpki"), ("L1I MPKI", "L1D MPKI", "L2 MPKI")):
        for index, config in enumerate(CONFIGS):
            values = [float(lookup[(workload, config)][metric]) if (workload, config) in lookup else math.nan for workload in labels]
            ax.bar([point + (index - (len(CONFIGS) - 1) / 2) * width for point in x], values,
                   width, label=CONFIG_LABELS[config], color=COLORS[config], edgecolor="none")
        ax.set_ylabel(ylabel)
        ax.grid(axis="y", color="#b0b0b0", linewidth=0.55)
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
    axes[-1].set_xticks(x, labels, rotation=40, ha="right")
    axes[0].legend(loc="upper center", ncol=len(CONFIGS), frameon=False, bbox_to_anchor=(0.5, 1.22))
    fig.tight_layout()
    fig.savefig(output / "mpki.png", dpi=200)
    fig.savefig(output / "mpki.pdf")
    plt.close(fig)

    if missing:
        (output / "missing.txt").write_text("\n".join(missing) + "\n", encoding="utf-8")
        print(f"warning: skipped {len(missing)} entries; see {output / 'missing.txt'}")
    print(f"wrote {output / 'speedup.png'}")
    print(f"wrote {output / 'mpki.png'}")
    print(f"wrote {output / 'metrics.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
