#!/usr/bin/env python3
"""Plot L1I prefetch traffic and fetch-side I-cache wait reductions."""

from __future__ import annotations

import argparse
import csv
import math
import re
from pathlib import Path


CONFIGS = ("fdip", "pdip", "udp-uftq", "eip", "d-jolt")
LABELS = {
    "fdip": "FDIP",
    "pdip": "FDIP+PDIP",
    "udp-uftq": "UDP+UFTQ",
    "eip": "FDIP+EIP",
    "d-jolt": "FDIP+D-JOLT",
}
COLORS = {
    "fdip": "#4c78a8",
    "pdip": "#f58518",
    "udp-uftq": "#b279a2",
    "eip": "#54a24b",
    "d-jolt": "#e45756",
}
STAT_KEYS = {
    "cycles": "board.processor.cores1.core.numCycles",
    "instructions": "board.processor.cores1.core.thread_0.numInsts",
    "l1i_demand_misses": "board.cache_hierarchy.l1icaches1.demandMisses::total",
    "icache_wait_cycles": "board.processor.cores1.core.fetchStats0.icacheStallCycles",
    "prefetch_issued": "board.cache_hierarchy.l1icaches1.prefetcher.pfIssued",
    "prefetch_late": "board.cache_hierarchy.l1icaches1.prefetcher.pfLate",
}
UNUSED_KEYS = {
    "fdip": "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers.pfUnused",
    "pdip": "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.pfUnused",
    "udp-uftq": "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers.uftqUnusefulPrefetches",
    "eip": "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.pfUnused",
    "d-jolt": "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.pfUnused",
}
UNUSED_ISSUED_KEYS = {
    "fdip": "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers.pfIssued",
    "pdip": "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.pfIssued",
    "udp-uftq": "board.cache_hierarchy.l1icaches1.prefetcher.pfIssued",
    "eip": "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.pfIssued",
    "d-jolt": "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.pfIssued",
}


def last_stat(text: str, key: str) -> float:
    values = re.findall(rf"^{re.escape(key)}\s+([-+0-9.eE]+)\s", text, re.MULTILINE)
    if not values:
        raise ValueError(f"missing statistic: {key}")
    return float(values[-1])


def read_stats(path: Path) -> dict[str, float]:
    text = path.read_text(encoding="utf-8", errors="replace")
    return {name: last_stat(text, key) for name, key in STAT_KEYS.items()}


def read_optional_stat(path: Path, key: str) -> float:
    text = path.read_text(encoding="utf-8", errors="replace")
    values = re.findall(rf"^{re.escape(key)}\s+([-+0-9.eE]+)\s", text, re.MULTILINE)
    if not values:
        raise ValueError(f"missing statistic: {key}")
    return float(values[-1])


def shorten(name: str) -> str:
    return name.replace("benchbase-", "").replace(".no_security_features", "")


def collect(root: Path) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for workload_dir in sorted(root.iterdir()):
        if not workload_dir.is_dir() or not (workload_dir / "fdip").is_dir():
            continue
        stats: dict[str, dict[str, float]] = {}
        for config in CONFIGS:
            paths = sorted((workload_dir / config).glob("simpoint-*/stats.txt"))
            if not paths:
                raise ValueError(f"missing stats: {workload_dir.name}/{config}")
            stats[config] = read_stats(paths[0])
            stats[config]["prefetch_unused"] = read_optional_stat(
                paths[0], UNUSED_KEYS[config]
            )
            stats[config]["prefetch_unused_issued"] = read_optional_stat(
                paths[0], UNUSED_ISSUED_KEYS[config]
            )
            # The PDIP child exposes a duplicated shared-cache pfUnused
            # counter, so its ratio is not a valid PDIP-specific quantity.
            if config == "pdip":
                stats[config]["prefetch_unused_issued"] = float("nan")
        base_wait = stats["fdip"]["icache_wait_cycles"]
        base_cycles = stats["fdip"]["cycles"]
        for config, values in stats.items():
            rows.append({
                "workload": workload_dir.name,
                "label": shorten(workload_dir.name),
                "config": config,
                "config_label": LABELS[config],
                **values,
                "prefetch_late_pct": (
                    100.0 * values["prefetch_late"] / values["prefetch_issued"]
                    if values["prefetch_issued"] else float("nan")
                ),
                "prefetch_unused_pct": (
                    100.0 * values["prefetch_unused"] / values["prefetch_unused_issued"]
                    if values["prefetch_unused_issued"] else float("nan")
                ),
                "icache_wait_cycles_reduced_vs_fdip": (
                    base_wait - values["icache_wait_cycles"]
                ),
                "speedup_vs_fdip_pct": 100.0 * (base_cycles / values["cycles"] - 1.0),
            })
    return rows


def summarize(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    summary: list[dict[str, object]] = []
    baselines = {
        str(row["workload"]): row
        for row in rows if row["config"] == "fdip"
    }
    for config in CONFIGS:
        selected = [row for row in rows if row["config"] == config]
        issued = sum(float(row["prefetch_issued"]) for row in selected)
        late = sum(float(row["prefetch_late"]) for row in selected)
        unused_pairs = [
            (float(row["prefetch_unused"]), float(row["prefetch_unused_issued"]))
            for row in selected
            if math.isfinite(float(row["prefetch_unused_issued"]))
        ]
        unused = sum(pair[0] for pair in unused_pairs)
        unused_issued = sum(pair[1] for pair in unused_pairs)
        cycles = sum(float(row["cycles"]) for row in selected)
        base_cycles = sum(
            float(baselines[str(row["workload"])]["cycles"]) for row in selected
        )
        summary.append({
            "config": config,
            "config_label": LABELS[config],
            "workloads": len(selected),
            "prefetch_issued": issued,
            "prefetch_late": late,
            "prefetch_late_pct": 100.0 * late / issued if issued else float("nan"),
            "prefetch_unused": unused,
            "prefetch_unused_issued": unused_issued,
            "prefetch_unused_pct": 100.0 * unused / unused_issued if unused_issued else float("nan"),
            "speedup_vs_fdip_pct": 100.0 * (base_cycles / cycles - 1.0),
            "icache_wait_cycles_reduced_vs_fdip": sum(
                float(row["icache_wait_cycles_reduced_vs_fdip"]) for row in selected
            ),
            "l1i_demand_misses_reduced_vs_fdip": sum(
                float(baselines[str(row["workload"])]["l1i_demand_misses"])
                - float(row["l1i_demand_misses"])
                for row in selected
            ),
        })
    return summary


def plot(rows: list[dict[str, object]], output: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    workloads = sorted({str(row["workload"]) for row in rows})
    labels = [shorten(name) for name in workloads] + ["geomean"]
    lookup = {(str(row["workload"]), str(row["config"])): row for row in rows}
    x = list(range(len(labels)))
    width = 0.15
    offsets = [index - (len(CONFIGS) - 1) / 2 for index in range(len(CONFIGS))]
    def geo(values: list[float]) -> float:
        return math.exp(sum(math.log(value) for value in values if value > 0) / len(values))

    def field_values(config: str, field: str) -> list[float]:
        selected = [lookup[(workload, config)] for workload in workloads]
        values = [float(row[field]) for row in selected]
        if field == "speedup_vs_fdip_pct":
            return values + [100.0 * (geo([1.0 + value / 100.0 for value in values]) - 1.0)]
        if field == "icache_wait_cycles_reduced_vs_fdip":
            return values + [sum(values) / len(values)]
        return values + [geo(values)]

    fig, axes = plt.subplots(5, 1, figsize=(16, 17), sharex=True)

    for config, offset in zip(CONFIGS, offsets):
        positions = [point + offset * width for point in x]
        axes[0].bar(
            positions, [value / 1e6 for value in field_values(config, "prefetch_issued")],
            width, label=LABELS[config], color=COLORS[config]
        )
        axes[1].bar(positions, field_values(config, "prefetch_late_pct"),
                    width, label=LABELS[config], color=COLORS[config])
        axes[2].bar(
            positions,
            field_values(config, "prefetch_unused_pct"),
            width, label=LABELS[config], color=COLORS[config]
        )
        axes[3].bar(
            positions,
            [value / 1e6 for value in field_values(config, "icache_wait_cycles_reduced_vs_fdip")],
            width, label=LABELS[config], color=COLORS[config]
        )
        axes[4].bar(
            positions, field_values(config, "speedup_vs_fdip_pct"),
            width, label=LABELS[config], color=COLORS[config]
        )

    axes[0].set_ylabel("L1I prefetches issued (M)")
    axes[1].set_ylabel("Late prefetches / issued (%)")
    axes[2].set_ylabel("Unused prefetches / issued (%)")
    axes[3].set_ylabel("Fetch I-cache wait cycles\nsaved vs FDIP (M)")
    axes[3].axhline(0, color="#444444", linewidth=0.8)
    axes[4].set_ylabel("Speedup vs FDIP (%)")
    axes[4].axhline(0, color="#444444", linewidth=0.8)
    axes[4].set_xticks(x, labels, rotation=35, ha="right")
    for ax in axes:
        ax.grid(axis="y", color="#c7c7c7", linewidth=0.6)
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
    axes[0].legend(loc="upper center", ncol=len(CONFIGS), frameon=False,
                   bbox_to_anchor=(0.5, 1.23))
    fig.tight_layout()
    fig.savefig(output / "prefetch-traffic-and-icache-wait.png", dpi=200)
    fig.savefig(output / "prefetch-traffic-and-icache-wait.pdf")
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("results", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output = args.output or args.results / "prefetch-metrics"
    output.mkdir(parents=True, exist_ok=True)
    rows = collect(args.results)
    traffic_path = output / "prefetch-traffic-and-icache-wait.csv"
    with traffic_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    summary = summarize(rows)
    summary_path = output / "prefetch-traffic-summary.csv"
    with summary_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(summary[0]))
        writer.writeheader()
        writer.writerows(summary)
    plot(rows, output)
    print(f"wrote {traffic_path}")
    print(f"wrote {summary_path}")
    print(f"wrote {output / 'prefetch-traffic-and-icache-wait.png'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
