#!/usr/bin/env python3
"""Summarize physical FEC-line recurrence gaps from completed FDIP runs."""

from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


PREFIX = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."
COUNTERS = (
    "fecLineRepeatPairs",
    "fecLineRepeatEpochs",
    "fecLineRepeatSameEpoch",
    "fecLineRepeatAfter1Epoch",
    "fecLineRepeatAfter2To3Epochs",
    "fecLineRepeatAfter4To7Epochs",
    "fecLineRepeatAfter8To15Epochs",
    "fecLineRepeatAfter16PlusEpochs",
)
BUCKETS = COUNTERS[2:]
BUCKET_LABELS = ("0", "1", "2-3", "4-7", "8-15", "16+")
COLORS = ("#4c78a8", "#f58518", "#e45756", "#54a24b", "#b279a2", "#79706e")


def last_counter(stats: Path, counter: str) -> int:
    values = re.findall(
        rf"^{re.escape(PREFIX + counter)}\s+([0-9]+)",
        stats.read_text(errors="replace"),
        flags=re.MULTILINE,
    )
    if not values:
        raise ValueError(f"missing {counter}: {stats}")
    return int(values[-1])


def display_name(workload: str) -> str:
    return workload.removeprefix("benchbase-").replace(
        ".no_security_features", ""
    ).replace(".dacapo-new", "")


def collect(root: Path, expected_workloads: int) -> list[dict[str, int | float | str]]:
    rows = []
    for stats in sorted(root.glob("*/fdip/simpoint-*/stats.txt")):
        log = stats.with_name("gem5.log")
        if "end of SimPoint interval" not in log.read_text(errors="replace"):
            continue
        row: dict[str, int | float | str] = {
            "workload": stats.parents[2].name,
            "simpoint": stats.parent.name,
        }
        row.update({counter: last_counter(stats, counter) for counter in COUNTERS})
        bucket_sum = sum(int(row[counter]) for counter in BUCKETS)
        if bucket_sum != row["fecLineRepeatPairs"]:
            raise ValueError(
                f"bucket sum {bucket_sum} != repeat pairs "
                f"{row['fecLineRepeatPairs']}: {stats}"
            )
        pairs = int(row["fecLineRepeatPairs"])
        row["mean_gap_epochs"] = (
            float(row["fecLineRepeatEpochs"]) / pairs if pairs else 0.0
        )
        rows.append(row)
    if len(rows) != expected_workloads:
        raise SystemExit(
            f"incomplete FDIP result: completed {len(rows)}/{expected_workloads} "
            f"below {root}"
        )
    return rows


def write_outputs(rows: list[dict[str, int | float | str]], out_prefix: Path) -> None:
    total: dict[str, int | float | str] = {"workload": "Overall", "simpoint": "-"}
    for counter in COUNTERS:
        total[counter] = sum(int(row[counter]) for row in rows)
    total["mean_gap_epochs"] = (
        float(total["fecLineRepeatEpochs"]) / int(total["fecLineRepeatPairs"])
        if total["fecLineRepeatPairs"] else 0.0
    )
    table = [*rows, total]
    fields = ("workload", "simpoint", *COUNTERS, "mean_gap_epochs")
    with out_prefix.with_suffix(".csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(table)

    labels = [display_name(str(row["workload"])) for row in rows] + ["Overall"]
    bottom = [0.0] * len(table)
    figure, axis = plt.subplots(figsize=(14, 6.5))
    for bucket, label, color in zip(BUCKETS, BUCKET_LABELS, COLORS):
        values = [int(row[bucket]) for row in table]
        pairs = [int(row["fecLineRepeatPairs"]) for row in table]
        shares = [100.0 * value / pair if pair else 0.0 for value, pair in zip(values, pairs)]
        axis.bar(labels, shares, bottom=bottom, label=f"{label} epoch", color=color)
        bottom = [old + share for old, share in zip(bottom, shares)]
    axis.set_ylim(0, 100)
    axis.set_ylabel("Adjacent repeated FEC-line pairs (%)")
    axis.set_title("FDIP physical FEC-line recurrence gap (core1 monitor)")
    axis.tick_params(axis="x", rotation=30)
    axis.legend(title="Epoch gap", ncol=3, frameon=False)
    axis.grid(axis="y", alpha=0.2)
    figure.tight_layout()
    figure.savefig(out_prefix.with_suffix(".png"), dpi=220)
    figure.savefig(out_prefix.with_suffix(".pdf"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path,
        default=Path("results/prefetch_reproduction/fdip-fec-line-gap-v1"),
    )
    parser.add_argument("--expected-workloads", type=int, default=11)
    parser.add_argument("--out-prefix", type=Path)
    args = parser.parse_args()
    if args.expected_workloads < 1:
        parser.error("--expected-workloads must be positive")
    out_prefix = args.out_prefix or args.root / "fec-line-epoch-gap"
    rows = collect(args.root, args.expected_workloads)
    write_outputs(rows, out_prefix)
    print(f"wrote {out_prefix}.csv/.png/.pdf for {len(rows)} workloads")


if __name__ == "__main__":
    main()
