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
from matplotlib.ticker import PercentFormatter

from active_seven_key_common import LABELS, WORKLOADS


def grouped_speedup(gains, exclude_t0=False):
    """Compact original grouped layout with short field definitions."""
    names = ("Verilator", "Kafka", "TPCC", "Tomcat", "YCSB", "Twitter",
             "Voter", "Smallbank", "TATP", "Sibench", "Noop", "GeoMean")
    definitions = ("T0: trigger", "T0C: trigger + cause", "T1a: trigger + type",
                   "T1b: trigger + successor", "T1: trigger + type + successor",
                   "T2: T1 + previous CFI 1", "T3: T2 + previous CFI 2")
    colors = ("#f28e2b", "#59a14f", "#e15759", "#b07aa1",
              "#9c755f", "#edc948", "#4e79a7")
    series = list(zip(LABELS[1:], definitions, colors, gains[1:]))
    if exclude_t0:
        series = [item for item in series if item[0] != "T0"]
    positions = [*range(11), 11.35]
    fig, axis = plt.subplots(figsize=(16.5, 6.4))
    width = 0.77 / len(series)
    for index, (_, definition, color, row) in enumerate(series):
        locations = [position + (index - (len(series) - 1) / 2) * width
                     for position in positions]
        axis.bar(locations, row, width=width, color=color, label=definition)
        axis.annotate(f"{row[-1]:+.4f}%", (locations[-1], row[-1]),
                      xytext=(0, 4), textcoords="offset points", rotation=90,
                      ha="center", va="bottom", fontsize=8, color="#374151")
    axis.axhline(0, color="#111827", linewidth=1)
    axis.axvspan(10.8, 11.9, color="#e5e7eb", alpha=0.35, zorder=0)
    axis.set_xticks(positions, names, rotation=30, ha="right", fontsize=10)
    axis.get_xticklabels()[-1].set_weight("bold")
    axis.set_xlim(-0.65, 12)
    low = min(value for _, _, _, row in series for value in row)
    high = max(value for _, _, _, row in series for value in row)
    lower = min(-2, 2 * math.floor((low - 0.5) / 2))
    upper = max(6, 2 * math.ceil((high + 0.5) / 2))
    axis.set_ylim(lower, upper)
    axis.set_yticks(range(lower, upper + 1, 2))
    axis.yaxis.set_major_formatter(PercentFormatter(xmax=100, decimals=0))
    axis.set_ylabel("IPC speedup vs baseline (%)", fontsize=11)
    axis.grid(axis="y", alpha=0.22)
    axis.set_axisbelow(True)
    axis.spines[["top", "right"]].set_visible(False)
    fig.suptitle("PDIP IPC speedup per workload", fontsize=15, y=0.99)
    fig.legend(*axis.get_legend_handles_labels(), loc="upper center",
               bbox_to_anchor=(0.5, 0.945), ncol=3 if exclude_t0 else 4,
               frameon=False, fontsize=9.5)
    fig.subplots_adjust(left=0.065, right=0.995, bottom=0.16, top=0.82)
    return fig


def speedup_bars(gains):
    """One figure with seven labeled panels; baseline is only a reference."""
    names = ("Verilator", "Kafka", "TPCC", "Tomcat", "YCSB", "Twitter",
             "Voter", "Smallbank", "TATP", "Sibench", "Noop", "GeoMean")
    definitions = ("trigger", "trigger + cause", "trigger + cfi_type",
                   "trigger + predicted successor",
                   "trigger + cfi_type + predicted successor",
                   "T1 + previous CFI 1", "T2 + previous CFI 2")
    colors = ("#f28e2b", "#59a14f", "#e15759", "#b07aa1",
              "#9c755f", "#edc948", "#4e79a7")
    active = gains[1:]
    low = min(value for row in active for value in row)
    high = max(value for row in active for value in row)
    lower = min(-2, 2 * math.floor((low - 0.7) / 2))
    upper = max(2, 2 * math.ceil((high + 1.0) / 2))
    fig, axes = plt.subplots(4, 2, figsize=(18, 14), sharey=True)
    for axis, label, definition, color, row in zip(
            axes.flat, LABELS[1:], definitions, colors, active):
        bars = axis.bar(range(len(names)), row, color=color, width=0.70)
        bars[-1].set_edgecolor("#111827")
        bars[-1].set_linewidth(1.6)
        bars[-1].set_hatch("//")
        axis.axvspan(10.5, 11.5, color="#e5e7eb", alpha=0.4, zorder=0)
        axis.axhline(0, color="#111827", linewidth=1.0)
        for index, value in enumerate(row):
            axis.annotate(f"{value:+.4f}%" if index == 11 else f"{value:+.2f}%",
                          (index, value), xytext=(0, 4 if value >= 0 else -4),
                          textcoords="offset points", ha="center",
                          va="bottom" if value >= 0 else "top", fontsize=8.5,
                          fontweight="bold" if index == 11 else "normal")
        axis.set_title(f"{label}: {definition}", loc="left", fontsize=11,
                       fontweight="bold", color="#243b53")
        axis.set_xticks(range(len(names)), names, rotation=35, ha="right", fontsize=8.5)
        axis.get_xticklabels()[-1].set_weight("bold")
        axis.set_ylim(lower, upper)
        axis.set_yticks(range(lower, upper + 1, 2))
        axis.yaxis.set_major_formatter(PercentFormatter(xmax=100, decimals=0))
        axis.set_ylabel("IPC speedup (%)", fontsize=9)
        axis.grid(axis="y", alpha=0.22)
        axis.set_axisbelow(True)
        axis.spines[["top", "right"]].set_visible(False)
    note = axes.flat[-1]
    note.set_axis_off()
    note.text(0.03, 0.95, "How to read this figure", transform=note.transAxes,
              fontsize=13, fontweight="bold", va="top")
    note.text(0.03, 0.80,
              "Speedup (%) = 100 x (IPC_key / IPC_baseline - 1)\n"
              "0%: equal IPC; positive: faster; negative: slower.\n\n"
              "GeoMean: geometric mean of 11 IPC ratios, then subtract 1.\n"
              "Hatched bars: GeoMean; baseline is the reference only.\n\n"
              "cause: trigger selection reason at FTQ insertion.\n"
              "cfi_type: 0 = no exit branch, 1 = predicted taken,\n"
              "                2 = predicted not taken.\n"
              "successor: predicted next instruction block.\n"
              "previous CFI 1/2: previous one/two CFI block addresses.",
              transform=note.transAxes, fontsize=10, linespacing=1.5, va="top")
    fig.suptitle("PDIP IPC speedup per workload and GeoMean\n"
                 "11 quick SimPoints | 10M warmup + 100M measurement",
                 fontsize=16, y=0.997)
    fig.tight_layout(rect=(0, 0, 1, 0.96), h_pad=2.3, w_pad=2.0)
    return fig


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--comparison", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True,
                        help="Output filename stem for PNG and PDF.")
    parser.add_argument("--style", choices=("heatmap", "speedup-bars", "grouped-speedup"),
                        default="heatmap")
    parser.add_argument("--exclude-t0", action="store_true",
                        help="Omit the T0 series from the grouped speedup presentation.")
    args = parser.parse_args()
    if args.exclude_t0 and args.style != "grouped-speedup":
        parser.error("--exclude-t0 requires --style grouped-speedup")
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

    if args.style in ("speedup-bars", "grouped-speedup"):
        fig = (speedup_bars(gains) if args.style == "speedup-bars" else
               grouped_speedup(gains, exclude_t0=args.exclude_t0))
        args.out.parent.mkdir(parents=True, exist_ok=True)
        for extension in ("png", "pdf"):
            fig.savefig(args.out.with_suffix("." + extension), dpi=200)
        plt.close(fig)
        print("Validated 88 workload ratios and 8 GeoMeans; wrote speedup PNG/PDF")
        return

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
