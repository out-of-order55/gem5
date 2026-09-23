#!/usr/bin/env python3
"""Summarize FDIP passive-monitor FEC target and four-bit mask counters."""

import argparse
import csv
import re
from collections import Counter
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


PREFIX = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."
HIST_RE = re.compile(
    re.escape(PREFIX)
    + r"(fecTargetsPerTrigger|fecTargetFrequency)::([^\s]+)\s+([0-9.eE+-]+)"
)
VECTOR_RE = re.compile(
    re.escape(PREFIX)
    + r"(fecMaskBitEvents|fecMaskPatterns)::([^\s]+)\s+([0-9.eE+-]+)"
)
COMPLETION_MARKER = "end of SimPoint interval"


def integer(text: str) -> int:
    return int(float(text))


def parse_stats(path: Path) -> dict[str, Counter]:
    values = {
        "targets": Counter(),
        "frequency": Counter(),
        "bits": Counter(),
        "patterns": Counter(),
    }
    # A gem5 stats.txt has one block at the warmup reset and a second block at
    # the end of the measurement interval. Sparse histograms omit zero-valued
    # buckets, so parsing the whole file and overwriting only printed buckets
    # accidentally retains warmup-only buckets. Consume only the final block.
    text = path.read_text(errors="replace")
    marker = "---------- Begin Simulation Statistics ----------"
    if marker not in text:
        raise ValueError(f"missing statistics block in {path}")
    final_block = text.rsplit(marker, 1)[1]
    for line in final_block.splitlines():
        match = HIST_RE.search(line)
        if match and match.group(2) != "samples":
            key = "targets" if match.group(1) == "fecTargetsPerTrigger" else "frequency"
            values[key][integer(match.group(2))] = integer(match.group(3))
            continue
        match = VECTOR_RE.search(line)
        if match and match.group(2) != "total":
            key = "bits" if match.group(1) == "fecMaskBitEvents" else "patterns"
            values[key][match.group(2)] = integer(match.group(3))
    if not values["targets"] or not values["frequency"] or not values["patterns"]:
        raise ValueError(f"missing FEC target/mask counters in {path}")
    return values


def write_long_csv(path: Path, rows: list[dict[str, object]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=("workload", "metric", "value", "count"))
        writer.writeheader()
        writer.writerows(rows)


def collapsed(histogram: Counter, limit: int) -> tuple[list[str], list[int]]:
    labels = [str(value) for value in range(1, limit + 1)] + [f"{limit + 1}+"]
    counts = [histogram[value] for value in range(1, limit + 1)]
    counts.append(sum(count for value, count in histogram.items() if value > limit))
    return labels, counts


def target_count_buckets(histogram: Counter) -> tuple[list[str], list[int]]:
    """Return the architecture-relevant 1/2/3/4/5-8/9+ fan-out buckets."""
    labels = ["1", "2", "3", "4", "5-8", "9+"]
    counts = [
        histogram[1],
        histogram[2],
        histogram[3],
        histogram[4],
        sum(count for value, count in histogram.items() if 5 <= value <= 8),
        sum(count for value, count in histogram.items() if value >= 9),
    ]
    return labels, counts


def save(fig: plt.Figure, stem: Path) -> None:
    fig.tight_layout()
    fig.savefig(stem.with_suffix(".png"), dpi=220)
    fig.savefig(stem.with_suffix(".pdf"))
    plt.close(fig)


def write_target_count_by_workload(
    path: Path, histograms: dict[str, Counter], overall: Counter
) -> None:
    """Write compact-target fan-out buckets for every workload and Overall."""
    labels, _ = target_count_buckets(overall)
    fieldnames = ["workload", "triggers"] + [
        field
        for label in labels
        for field in (f"count_{label}", f"share_{label}_pct")
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for workload, histogram in [*histograms.items(), ("Overall", overall)]:
            _, counts = target_count_buckets(histogram)
            total = sum(counts)
            row: dict[str, object] = {"workload": workload, "triggers": total}
            for label, count in zip(labels, counts):
                row[f"count_{label}"] = count
                row[f"share_{label}_pct"] = round(100 * count / total, 6) if total else 0
            writer.writerow(row)


def plot_target_count_by_workload(
    stem: Path, histograms: dict[str, Counter], overall: Counter
) -> None:
    """Plot each workload's compact-target fan-out as a 100% stacked bar."""
    labels, _ = target_count_buckets(overall)
    workloads = [*histograms, "Overall"]
    colors = ["#4c78a8", "#72b7b2", "#f2cf5b", "#f58518", "#e45756", "#b279a2"]
    fig, axis = plt.subplots(figsize=(11.8, 7.0))
    left = [0.0] * len(workloads)
    for label, color in zip(labels, colors):
        shares = []
        for workload in workloads:
            histogram = overall if workload == "Overall" else histograms[workload]
            _, counts = target_count_buckets(histogram)
            total = sum(counts)
            shares.append(100 * counts[labels.index(label)] / total if total else 0)
        axis.barh(workloads, shares, left=left, label=f"{label} targets", color=color)
        left = [start + value for start, value in zip(left, shares)]
    axis.set_xlim(0, 100)
    axis.set_xlabel("Share of triggers (%)")
    axis.set_title("Compact base targets per trigger by workload")
    axis.grid(axis="x", alpha=0.25)
    axis.set_axisbelow(True)
    axis.legend(loc="upper center", bbox_to_anchor=(0.5, -0.11), ncol=3, frameon=False)
    axis.invert_yaxis()
    save(fig, stem)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--expected-workloads", type=int, default=11)
    args = parser.parse_args()

    aggregate = {name: Counter() for name in ("targets", "frequency", "bits", "patterns")}
    target_histograms: dict[str, Counter] = {}
    long_rows: list[dict[str, object]] = []
    summary_rows: list[dict[str, object]] = []
    stats_paths = sorted(args.root.glob("*/fdip/simpoint-*/stats.txt"))
    if len(stats_paths) != args.expected_workloads:
        raise SystemExit(
            f"expected {args.expected_workloads} stats files, found {len(stats_paths)}"
        )

    for stats_path in stats_paths:
        log_path = stats_path.with_name("gem5.log")
        if not log_path.exists() or COMPLETION_MARKER not in log_path.read_text(errors="replace"):
            raise SystemExit(f"incomplete workload: {stats_path}")
        workload = stats_path.parts[-4]
        values = parse_stats(stats_path)
        target_histograms[workload] = values["targets"]
        for metric, histogram in values.items():
            aggregate[metric].update(histogram)
            for value, count in sorted(histogram.items(), key=lambda item: str(item[0])):
                long_rows.append(
                    {"workload": workload, "metric": metric, "value": value, "count": count}
                )
        triggers = sum(values["targets"].values())
        targets = sum(value * count for value, count in values["targets"].items())
        base_events = sum(value * count for value, count in values["frequency"].items())
        mask_events = sum(values["bits"].values())
        summary_rows.append(
            {
                "workload": workload,
                "triggers": triggers,
                "compact_targets": targets,
                "targets_per_trigger": targets / triggers if triggers else 0,
                "base_target_events": base_events,
                "mask_successor_events": mask_events,
                "events_per_target": (base_events + mask_events) / targets if targets else 0,
            }
        )

    for metric, histogram in aggregate.items():
        for value, count in sorted(histogram.items(), key=lambda item: str(item[0])):
            long_rows.append(
                {"workload": "Overall", "metric": metric, "value": value, "count": count}
            )
    total_triggers = sum(aggregate["targets"].values())
    total_targets = sum(value * count for value, count in aggregate["targets"].items())
    total_base_events = sum(value * count for value, count in aggregate["frequency"].items())
    total_mask_events = sum(aggregate["bits"].values())
    summary_rows.append(
        {
            "workload": "Overall",
            "triggers": total_triggers,
            "compact_targets": total_targets,
            "targets_per_trigger": total_targets / total_triggers if total_triggers else 0,
            "base_target_events": total_base_events,
            "mask_successor_events": total_mask_events,
            "events_per_target": (
                (total_base_events + total_mask_events) / total_targets if total_targets else 0
            ),
        }
    )

    write_long_csv(args.root / "fec-target-mask-distributions.csv", long_rows)
    with (args.root / "fec-target-mask-summary.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=summary_rows[0].keys())
        writer.writeheader()
        writer.writerows(summary_rows)
    write_target_count_by_workload(
        args.root / "fec-target-count-by-workload.csv", target_histograms, aggregate["targets"]
    )
    plot_target_count_by_workload(
        args.root / "fec-target-count-by-workload", target_histograms, aggregate["targets"]
    )

    fig, axes = plt.subplots(1, 2, figsize=(13, 4.8))
    for axis, metric, title, xlabel in (
        (axes[0], "targets", "Compact targets per trigger", "Targets per trigger"),
        (axes[1], "frequency", "Base-target dynamic frequency", "FEC events per target"),
    ):
        labels, counts = (
            target_count_buckets(aggregate[metric])
            if metric == "targets"
            else collapsed(aggregate[metric], 12)
        )
        total = sum(counts)
        percentages = [100 * count / total if total else 0 for count in counts]
        axis.bar(labels, percentages, color="#3274a1")
        axis.set_title(title)
        axis.set_xlabel(xlabel)
        axis.set_ylabel("Share (%)")
        axis.tick_params(axis="x", rotation=45)
        axis.grid(axis="y", alpha=0.25)
    save(fig, args.root / "fec-target-distributions")

    bit_names = [
        "Bit0_Successor1", "Bit1_Successor2", "Bit2_Successor3", "Bit3_Successor4"
    ]
    pattern_names = [f"Mask{value:04b}" for value in range(16)]
    fig, axes = plt.subplots(1, 2, figsize=(14, 4.8))
    bit_counts = [aggregate["bits"][name] for name in bit_names]
    bit_total = sum(bit_counts)
    axes[0].bar(range(4), [100 * value / bit_total if bit_total else 0 for value in bit_counts],
                color="#e1812c")
    axes[0].set_xticks(range(4), ["bit0 (+1)", "bit1 (+2)", "bit2 (+3)", "bit3 (+4)"])
    axes[0].set_ylabel("Share of mask-successor events (%)")
    axes[0].set_title("Dynamic events by mask bit")
    axes[0].grid(axis="y", alpha=0.25)
    pattern_counts = [aggregate["patterns"][name] for name in pattern_names]
    pattern_total = sum(pattern_counts)
    axes[1].bar(
        range(16),
        [100 * value / pattern_total if pattern_total else 0 for value in pattern_counts],
        color="#3a923a",
    )
    axes[1].set_xticks(range(16), [f"{value:04b}" for value in range(16)], rotation=60)
    axes[1].set_ylabel("Share of compact targets (%)")
    axes[1].set_title("Four-bit mask patterns")
    axes[1].grid(axis="y", alpha=0.25)
    save(fig, args.root / "fec-mask-breakdown")

    print(f"workloads={len(stats_paths)} triggers={total_triggers} targets={total_targets}")
    print(f"base_events={total_base_events} mask_events={total_mask_events}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
