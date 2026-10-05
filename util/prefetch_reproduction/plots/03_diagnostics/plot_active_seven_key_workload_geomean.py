#!/usr/bin/env python3
"""Plot every active-key IPC ratio with an independently checked GeoMean."""

import argparse
import csv
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import TwoSlopeNorm

from active_seven_key_common import LABELS, WORKLOADS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--comparison", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True,
                        help="Output filename stem for PNG and PDF.")
    args = parser.parse_args()
    with args.comparison.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    workloads = (*WORKLOADS, "GeoMean")
    by_key = {(row["variant"], row["workload"]): row for row in rows}
    expected = {(label, workload) for label in LABELS for workload in workloads}
    if len(rows) != len(expected) or set(by_key) != expected:
        raise ValueError("Require all eight keys, eleven workloads and eight GeoMeans")
    gains = []
    for label in LABELS:
        ratios = []
        for workload in WORKLOADS:
            ratio = float(by_key[label, workload]["ipc_ratio_vs_A0"])
            measured = (float(by_key[label, workload]["ipc"]) /
                        float(by_key["baseline", workload]["ipc"]))
            if not math.isfinite(ratio) or ratio <= 0 or not math.isclose(
                    ratio, measured, rel_tol=1e-12):
                raise ValueError(f"Invalid IPC ratio for {label}/{workload}")
            ratios.append(ratio)
        geo = math.exp(sum(math.log(ratio) for ratio in ratios) / len(ratios))
        if not math.isclose(geo, float(by_key[label, "GeoMean"]["ipc_ratio_vs_A0"]),
                            rel_tol=1e-12):
            raise ValueError(f"Incorrect GeoMean for {label}")
        gains.append([100 * (ratio - 1) for ratio in (*ratios, geo)])

    fig, axis = plt.subplots(figsize=(16, 6.1))
    limit = max(1, max(abs(value) for row in gains for value in row))
    image = axis.imshow(gains, cmap="RdYlGn", aspect="auto",
                        norm=TwoSlopeNorm(vmin=-limit, vcenter=0, vmax=limit))
    names = ("Verilator", "Kafka", "TPCC", "Tomcat", "YCSB", "Twitter",
             "Voter", "Smallbank", "TATP", "Sibench", "Noop", "GeoMean")
    axis.set_xticks(range(len(names)), names, fontsize=11)
    axis.set_yticks(range(len(LABELS)), LABELS, fontsize=11)
    axis.tick_params(length=0, pad=10)
    axis.set_xticks([x - 0.5 for x in range(len(names) + 1)], minor=True)
    axis.set_yticks([y - 0.5 for y in range(len(LABELS) + 1)], minor=True)
    axis.grid(which="minor", color="white", linewidth=2)
    axis.tick_params(which="minor", length=0)
    axis.axvline(10.5, color="#374151", linewidth=2.4)
    axis.get_xticklabels()[-1].set_weight("bold")
    for y, row in enumerate(gains):
        for x, value in enumerate(row):
            axis.text(x, y, f"{value:+.2f}%", ha="center", va="center",
                      fontsize=11, color="white" if abs(value) > 0.65 * limit else "#111827",
                      fontweight="bold" if x == 11 else "normal")
    axis.set_title("PDIP active keys: IPC change per workload and GeoMean\n"
                   "Relative to legacy baseline | 11 quick SimPoints | 10M warmup + 100M measurement",
                   fontsize=14, pad=16)
    colorbar = fig.colorbar(image, ax=axis, pad=0.018, fraction=0.035)
    colorbar.set_label("IPC change vs baseline (%)", fontsize=10)
    fig.text(0.07, 0.018,
             "GeoMean = geometric mean of 11 IPC ratios; baseline = 1.0000x. "
             "Shown gains are 100 x (ratio - 1).", fontsize=10, color="#374151")
    fig.tight_layout(rect=(0, 0.045, 1, 1))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    for extension in ("png", "pdf"):
        fig.savefig(args.out.with_suffix("." + extension), dpi=200)
    plt.close(fig)
    print("Validated 88 workload ratios and 8 GeoMeans; wrote PNG/PDF")


if __name__ == "__main__":
    main()
