#!/usr/bin/env python3
"""Compare PDIP and FEC-BTB quick results, with L1I and BPU attribution."""

import argparse
import csv
import math
import re
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np


WORKLOADS = [
    "verilator",
    "kafka.final",
    "tomcat.dacapo-new",
    "benchbase-ycsb",
    "benchbase-twitter",
    "benchbase-voter",
    "benchbase-tatp",
    "benchbase-sibench",
    "benchbase-smallbank",
    "benchbase-tpcc2.no_security_features",
]

ROOTS = {
    "PDIP": "pdip-btb-triggered-prefetch-quick",
    "FEC-BTB": "fec-btb-call-uncond-quick",
}

KEYS = {
    "cycles": "board.processor.cores1.core.numCycles",
    "ipc": "board.processor.cores1.core.ipc",
    "bpu_pred_misp": "board.processor.cores1.core.branchPred.mispredictDueToPredictor_0::total",
    "bpu_btb_misp": "board.processor.cores1.core.branchPred.mispredictDueToBTBMiss_0::total",
    "bpu_pred_taken_btb_miss": "board.processor.cores1.core.branchPred.predTakenBTBMiss",
    "bpu_early_resteer": "board.processor.cores1.core.branchPred.earlyResteers_0::total",
    "bpu_corrected": "board.processor.cores1.core.branchPred.corrected_0::total",
    "bpu_squashes": "board.processor.cores1.core.branchPred.squashes_0::total",
    "bpu_btb_lookups": "board.processor.cores1.core.branchPred.BTBLookups",
    "bpu_btb_hits": "board.processor.cores1.core.branchPred.BTBHits",
    "bpu_ras_target": "board.processor.cores1.core.branchPred.targetProvider_0::RAS",
    "bpu_ras_squashes": "board.processor.cores1.core.branchPred.ras.squashes",
    "l1i_misses": "board.cache_hierarchy.l1icaches1.demandMisses::processor.cores1.core.inst",
    "l1i_miss_latency": "board.cache_hierarchy.l1icaches1.demandMissLatency::processor.cores1.core.inst",
    "l1i_mshr_misses": "board.cache_hierarchy.l1icaches1.demandMshrMisses::processor.cores1.core.inst",
    "l1i_mshr_latency": "board.cache_hierarchy.l1icaches1.demandMshrMissLatency::processor.cores1.core.inst",
    "fecbtb_lookups": "board.processor.cores1.core.branchPred.fecBtbLookups",
    "fecbtb_hits": "board.processor.cores1.core.branchPred.fecBtbHits",
    "fecbtb_updates": "board.processor.cores1.core.branchPred.fecBtbPredecodeUpdates",
    "fecbtb_fills": "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.fecBtbPrefetchFills",
    "fecbtb_decoded_lines": "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.fecBtbDecodedLines",
    "fecbtb_decoded_insts": "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.fecBtbDecodedInstructions",
    "fecbtb_insertions": "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.fecBtbBranchesInserted",
}

BRANCH_KEYS = {
    "CallDirect": [
        "squashes_0::CallDirect",
        "corrected_0::CallDirect",
        "earlyResteers_0::CallDirect",
        "mispredictDueToBTBMiss_0::CallDirect",
        "targetWrong_0::CallDirect",
    ],
    "DirectUncond": [
        "squashes_0::DirectUncond",
        "corrected_0::DirectUncond",
        "earlyResteers_0::DirectUncond",
        "mispredictDueToBTBMiss_0::DirectUncond",
        "targetWrong_0::DirectUncond",
    ],
    "DirectCond": [
        "squashes_0::DirectCond",
        "corrected_0::DirectCond",
        "earlyResteers_0::DirectCond",
        "mispredictDueToBTBMiss_0::DirectCond",
        "targetWrong_0::DirectCond",
    ],
    "Return": [
        "squashes_0::Return",
        "corrected_0::Return",
        "earlyResteers_0::Return",
        "mispredictDueToPredictor_0::Return",
        "mispredictDueToBTBMiss_0::Return",
        "targetWrong_0::Return",
    ],
}


def last_value(lines, key):
    value = None
    # Vector stats contain optional percentage columns after the count.
    pattern = re.compile(r"^\S+\s+([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\b")
    for line in lines:
        if line.startswith(key + " "):
            match = pattern.search(line)
            if match:
                value = float(match.group(1))
    return value


def stats_path(results_root, root_name, workload):
    matches = sorted((results_root / ROOTS[root_name] / workload).glob("*/*/stats.txt"))
    if not matches:
        raise FileNotFoundError(f"missing stats: {root_name}/{workload}")
    return matches[0]


def read_stats(path):
    lines = path.read_text(errors="replace").splitlines()
    values = {name: last_value(lines, key) for name, key in KEYS.items()}
    for branch, suffixes in BRANCH_KEYS.items():
        for suffix in suffixes:
            values[f"bpu_{branch}_{suffix.split('::')[0]}"] = last_value(
                lines, "board.processor.cores1.core.branchPred." + suffix
            )
    return values


def delta(exp, base):
    if base in (None, 0) or exp is None:
        return float("nan")
    return 100.0 * (exp / base - 1.0)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--results-root", type=Path, default=Path("results/prefetch_reproduction"))
    parser.add_argument(
        "--fec-btb-dir", type=Path, default=Path("fec-btb-call-uncond-quick"),
        help="FEC-BTB result directory relative to --results-root.",
    )
    parser.add_argument(
        "--output-dir", type=Path,
        default=Path("results/prefetch_reproduction/fec-btb-call-uncond-analysis"),
    )
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    ROOTS["FEC-BTB"] = args.fec_btb_dir.name

    rows = []
    raw = {}
    for workload in WORKLOADS:
        raw[workload] = {}
        for name in ROOTS:
            path = stats_path(args.results_root, name, workload)
            raw[workload][name] = read_stats(path)
        base = raw[workload]["PDIP"]
        exp = raw[workload]["FEC-BTB"]
        row = {"workload": workload}
        for key in KEYS:
            row[f"pdip_{key}"] = base[key]
            row[f"fec_btb_{key}"] = exp[key]
            row[f"delta_pct_{key}"] = delta(exp[key], base[key])
        row["speedup_pct"] = delta(base["cycles"], exp["cycles"])
        row["fecbtb_hit_ratio_pct"] = (
            100.0 * exp["fecbtb_hits"] / exp["fecbtb_lookups"]
            if exp["fecbtb_lookups"] else float("nan")
        )
        for branch in BRANCH_KEYS:
            for suffix in BRANCH_KEYS[branch]:
                short = suffix.split("::")[0]
                key = f"bpu_{branch}_{short}"
                row[f"pdip_{key}"] = base[key]
                row[f"fec_btb_{key}"] = exp[key]
                row[f"delta_pct_{key}"] = delta(exp[key], base[key])
        rows.append(row)

    fieldnames = list(rows[0])
    csv_path = args.output_dir / "fec-btb-penalty.csv"
    with csv_path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    labels = [w.replace("benchbase-", "").replace(".dacapo-new", "") for w in WORKLOADS]
    x = np.arange(len(WORKLOADS))
    width = 0.38

    fig, axes = plt.subplots(5, 1, figsize=(14, 16), sharex=True)
    metrics = [
        ("delta_pct_ipc", "IPC change versus PDIP (%)", "#2a9d8f"),
        ("delta_pct_l1i_misses", "L1I demand misses delta (%)", "#e76f51"),
        ("delta_pct_l1i_mshr_misses", "L1I MSHR misses delta (%)", "#f4a261"),
        ("delta_pct_bpu_btb_misp", "BPU BTB-miss mispredict delta (%)", "#457b9d"),
        ("delta_pct_bpu_DirectUncond_squashes_0", "DirectUncond squash delta (%)", "#b23a48"),
    ]
    for ax, (key, title, color) in zip(axes, metrics):
        vals = np.array([row[key] for row in rows])
        ax.bar(x, vals, color=[color if value >= 0 else "#b23a48" for value in vals])
        ax.axhline(0, color="black", linewidth=0.8)
        ax.set_ylabel("%")
        ax.set_title(title, loc="left", fontsize=11)
        ax.grid(axis="y", alpha=0.25)
        for i, value in enumerate(vals):
            ax.text(i, value + (0.2 if value >= 0 else -0.6), f"{value:.2f}", ha="center", va="bottom" if value >= 0 else "top", fontsize=8)
    axes[-1].set_xticks(x, labels, rotation=35, ha="right")
    fig.suptitle("FEC-BTB versus PDIP: performance-decline attribution", fontsize=14)
    fig.tight_layout()
    fig.savefig(args.output_dir / "fec-btb-penalty-overview.png", dpi=180)
    fig.savefig(args.output_dir / "fec-btb-penalty-overview.pdf")
    plt.close(fig)

    # Compact bar-chart view for direct comparison of IPC and its likely
    # front-end causes. Every value is normalized to the matching PDIP run.
    bar_metrics = [
        ("delta_pct_ipc", "IPC", "#2a9d8f"),
        ("delta_pct_l1i_misses", "L1I miss", "#e76f51"),
        ("delta_pct_l1i_mshr_misses", "L1I MSHR miss", "#f4a261"),
        ("delta_pct_bpu_btb_misp", "BTB-miss mispred", "#457b9d"),
        ("delta_pct_bpu_DirectUncond_squashes_0", "DirectUncond squash", "#b23a48"),
    ]
    fig, ax = plt.subplots(figsize=(16, 8))
    offsets = np.linspace(-0.32, 0.32, len(bar_metrics))
    width = 0.15
    for offset, (key, label, color) in zip(offsets, bar_metrics):
        values = np.array([row[key] for row in rows])
        bars = ax.bar(x + offset, values, width=width, label=label, color=color)
        for bar, value in zip(bars, values):
            if not np.isfinite(value):
                continue
            ax.text(bar.get_x() + bar.get_width() / 2,
                    value + (0.25 if value >= 0 else -0.45),
                    f"{value:.1f}", ha="center",
                    va="bottom" if value >= 0 else "top", fontsize=7,
                    rotation=90)
    ax.axhline(0, color="black", linewidth=0.9)
    ax.set_ylabel("Change relative to PDIP (%)")
    ax.set_title("FEC-BTB versus PDIP: IPC change and front-end pressure")
    ax.set_xticks(x, labels, rotation=35, ha="right")
    ax.grid(axis="y", alpha=0.25)
    ax.legend(ncol=5, loc="upper center", bbox_to_anchor=(0.5, 1.12), frameon=False)
    fig.tight_layout()
    fig.savefig(args.output_dir / "ipc-and-causes-bar.png", dpi=180)
    fig.savefig(args.output_dir / "ipc-and-causes-bar.pdf")
    plt.close(fig)

    # Five independent bar-chart panels, with IPC kept separate from each
    # diagnostic so differences in scale do not hide small IPC changes.
    fig, axes = plt.subplots(3, 2, figsize=(16, 12), sharex=True)
    for ax, (key, label, color) in zip(axes.flat, bar_metrics):
        values = np.array([row[key] for row in rows])
        bars = ax.bar(x, values, color=[color if value >= 0 else "#b23a48"
                                        for value in values])
        ax.axhline(0, color="black", linewidth=0.8)
        ax.set_title(label, loc="left", fontsize=11)
        ax.set_ylabel("relative change (%)")
        ax.grid(axis="y", alpha=0.25)
        for bar, value in zip(bars, values):
            if not np.isfinite(value):
                continue
            ax.text(bar.get_x() + bar.get_width() / 2,
                    value + (0.25 if value >= 0 else -0.45),
                    f"{value:.1f}", ha="center",
                    va="bottom" if value >= 0 else "top", fontsize=7,
                    rotation=90)
        ax.set_xticks(x, labels, rotation=35, ha="right")
    axes.flat[-1].axis("off")
    fig.suptitle("FEC-BTB versus PDIP: five-panel IPC and cause breakdown",
                 fontsize=14)
    fig.tight_layout()
    fig.savefig(args.output_dir / "ipc-and-causes-five-subplots.png", dpi=180)
    fig.savefig(args.output_dir / "ipc-and-causes-five-subplots.pdf")
    plt.close(fig)

    fig, axes = plt.subplots(2, 2, figsize=(15, 10), sharex=True)
    branch_metrics = [
        ("squashes_0", "BPU squashed branches"),
        ("earlyResteers_0", "BPU early resteers"),
        ("mispredictDueToBTBMiss_0", "BTB-miss mispredicts"),
        ("targetWrong_0", "Wrong/unavailable targets"),
    ]
    branch_colors = {"CallDirect": "#d95f02", "DirectUncond": "#1b9e77", "DirectCond": "#7570b3", "Return": "#e7298a"}
    for ax, (metric, title) in zip(axes.flat, branch_metrics):
        for branch in BRANCH_KEYS:
            key = f"delta_pct_bpu_{branch}_{metric}"
            vals = [row[key] for row in rows]
            ax.plot(x, vals, marker="o", linewidth=1.8, label=branch, color=branch_colors[branch])
        ax.axhline(0, color="black", linewidth=0.8)
        ax.set_title(title, loc="left", fontsize=11)
        ax.set_ylabel("delta (%)")
        ax.grid(alpha=0.25)
    axes[1, 0].set_xticks(x, labels, rotation=35, ha="right")
    axes[1, 1].set_xticks(x, labels, rotation=35, ha="right")
    axes[0, 0].legend(ncol=2, fontsize=9)
    fig.suptitle("BPU branch-type changes: FEC-BTB versus PDIP", fontsize=14)
    fig.tight_layout()
    fig.savefig(args.output_dir / "fec-btb-bpu-branch-types.png", dpi=180)
    fig.savefig(args.output_dir / "fec-btb-bpu-branch-types.pdf")
    plt.close(fig)

    geo = math.prod(row["fec_btb_ipc"] / row["pdip_ipc"] for row in rows) ** (1.0 / len(rows)) - 1.0
    print(f"CSV: {csv_path}")
    print(f"Overview: {args.output_dir / 'fec-btb-penalty-overview.png'}")
    print(f"BPU detail: {args.output_dir / 'fec-btb-bpu-branch-types.png'}")
    print(f"IPC geomean delta: {100.0 * geo:.3f}%")


if __name__ == "__main__":
    main()
