#!/usr/bin/env python3
"""Compare paper and refill-latency-aware PDIP trigger selection."""

from __future__ import annotations

import argparse
import csv
import math
import re
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np


ACTIVE = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."
METRICS = {
    "ipc": "board.processor.cores1.core.ipc",
    "fec_stalls": ACTIVE + "decodeStallEvents",
    "timely_fecs": ACTIVE + "timelyTriggerFecs",
    "no_refill": ACTIVE + "timelyTriggerNoRefill",
    "no_eligible_history": ACTIVE + "timelyTriggerNoEligibleHistory",
    "lead_samples": ACTIVE + "timelyTriggerLeadCycles::samples",
}


def completed_stats(root: Path) -> dict[str, Path]:
    """Return one final stats file per workload, rejecting partial runs."""
    output: dict[str, Path] = {}
    for log in sorted(root.glob("*/pdip/simpoint-*/gem5.log")):
        if "end of SimPoint interval" not in log.read_text(errors="replace"):
            raise ValueError(f"incomplete SimPoint: {log}")
        stats = log.with_name("stats.txt")
        if not stats.is_file() or not stats.stat().st_size:
            raise ValueError(f"missing stats: {stats}")
        workload = log.parents[2].name
        if workload in output:
            raise ValueError(f"multiple SimPoints for {workload} under {root}")
        output[workload] = stats
    if not output:
        raise ValueError(f"no completed PDIP outputs in {root}")
    return output


def final_values(path: Path) -> dict[str, float]:
    """Use the final occurrence because gem5 dumps stats at interval boundaries."""
    wanted = set(METRICS.values())
    values: dict[str, float] = {}
    number = r"([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)"
    pattern = re.compile(rf"^({'|'.join(map(re.escape, wanted))})\s+{number}(?:\s|$)")
    for line in path.read_text(errors="replace").splitlines():
        match = pattern.match(line)
        if match:
            values[match.group(1)] = float(match.group(2))
    missing = wanted - values.keys()
    if missing:
        raise ValueError(f"{path} missing statistics: {', '.join(sorted(missing))}")
    return {key: values[name] for key, name in METRICS.items()}


def geomean(values: list[float]) -> float:
    if not values or any(value <= 0 for value in values):
        return float("nan")
    return math.exp(sum(math.log(value) for value in values) / len(values))


def write_csv(path: Path, rows: list[dict[str, float | str]]) -> None:
    fields = list(rows[0])
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def plot(rows: list[dict[str, float | str]], path: Path) -> None:
    labels = [str(row["workload"]) for row in rows]
    ipc_ratio = [float(row["ipc_ratio"]) for row in rows]
    fec_ratio = [float(row["fec_stall_ratio"]) for row in rows]
    x = np.arange(len(labels))
    fig, axes = plt.subplots(1, 2, figsize=(12, 4), constrained_layout=True)
    axes[0].bar(x, ipc_ratio, color="#4c78a8")
    axes[0].axhline(1.0, color="black", linewidth=0.8)
    axes[0].set_title("IPC: timely / paper trigger")
    axes[0].set_ylabel("ratio")
    axes[1].bar(x, fec_ratio, color="#f58518")
    axes[1].axhline(1.0, color="black", linewidth=0.8)
    axes[1].set_title("FEC decode stalls: timely / paper trigger")
    axes[1].set_ylabel("ratio")
    for axis in axes:
        axis.set_xticks(x, labels, rotation=35, ha="right")
    fig.savefig(path, dpi=180, bbox_inches="tight")
    fig.savefig(path.with_suffix(".pdf"), bbox_inches="tight")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--paper", type=Path, required=True)
    parser.add_argument("--timely", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    paper = completed_stats(args.paper)
    timely = completed_stats(args.timely)
    if paper.keys() != timely.keys():
        raise ValueError("paper and timely workload sets differ")

    rows: list[dict[str, float | str]] = []
    for workload in sorted(paper):
        old, new = final_values(paper[workload]), final_values(timely[workload])
        rows.append({
            "workload": workload,
            "paper_ipc": old["ipc"], "timely_ipc": new["ipc"],
            "ipc_ratio": new["ipc"] / old["ipc"],
            "paper_fec_stalls": old["fec_stalls"],
            "timely_fec_stalls": new["fec_stalls"],
            "fec_stall_ratio": new["fec_stalls"] / old["fec_stalls"] if old["fec_stalls"] else float("nan"),
            "timely_trigger_fecs": new["timely_fecs"],
            "timely_no_refill": new["no_refill"],
            "timely_no_eligible_history": new["no_eligible_history"],
            "timely_lead_samples": new["lead_samples"],
        })
    rows.append({
        "workload": "GeoMean",
        "paper_ipc": float("nan"), "timely_ipc": float("nan"),
        "ipc_ratio": geomean([float(row["ipc_ratio"]) for row in rows]),
        "paper_fec_stalls": float("nan"), "timely_fec_stalls": float("nan"),
        "fec_stall_ratio": geomean([float(row["fec_stall_ratio"]) for row in rows if not math.isnan(float(row["fec_stall_ratio"]))]),
        "timely_trigger_fecs": sum(float(row["timely_trigger_fecs"]) for row in rows),
        "timely_no_refill": sum(float(row["timely_no_refill"]) for row in rows),
        "timely_no_eligible_history": sum(float(row["timely_no_eligible_history"]) for row in rows),
        "timely_lead_samples": sum(float(row["timely_lead_samples"]) for row in rows),
    })
    args.out.mkdir(parents=True, exist_ok=True)
    write_csv(args.out / "pdip-timely-trigger-summary.csv", rows)
    plot(rows, args.out / "pdip-timely-trigger-comparison.png")
    print(args.out / "pdip-timely-trigger-summary.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
