#!/usr/bin/env python3
"""Plot BTB-miss-triggered PDIP fills and repeated BTB misses."""

from __future__ import annotations

import argparse
import csv
import math
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


OFFSETS = ("BaseFec", "Successor1", "Successor2", "Successor3",
           "Successor4Plus")
BRANCH_TYPES = ("NoBranch", "Return", "CallDirect", "CallIndirect",
                "DirectCond", "DirectUncond", "IndirectCond",
                "IndirectUncond")
COLORS = ("#e45756", "#f2cf5b", "#72b7b2", "#4c78a8", "#9d755d")


def final_stats(path: Path) -> dict[str, float]:
    blocks: list[dict[str, float]] = []
    current: dict[str, float] = {}
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("---------- Begin Simulation Statistics"):
            current = {}
        elif line.startswith("---------- End Simulation Statistics"):
            if current:
                blocks.append(current)
        else:
            fields = line.split()
            if len(fields) >= 2:
                try:
                    current[fields[0]] = float(fields[1])
                except ValueError:
                    pass
    if not blocks:
        raise RuntimeError(f"no statistics block in {path}")
    return blocks[-1]


def active_index(config: Path) -> int:
    section: int | None = None
    pattern = re.compile(
        r"\[board\.cache_hierarchy\.l1icaches1\.prefetcher\.prefetchers(\d+)\]$"
    )
    for line in config.read_text(errors="replace").splitlines():
        match = pattern.match(line)
        if match:
            section = int(match.group(1))
        elif line.startswith("["):
            section = None
        elif section is not None and line.strip() == "monitor_only=false":
            return section
    raise RuntimeError(f"active PDIP instance not found in {config}")


def get(stats: dict[str, float], suffix: str) -> float:
    return sum(value for name, value in stats.items() if name.endswith(suffix))


def read_rows(root: Path) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for workload in sorted(root.iterdir()):
        paths = sorted((workload / "pdip").glob("simpoint-*/stats.txt"))
        if not paths:
            continue
        values: dict[str, float] = {}
        for stats_path in paths:
            stats = final_stats(stats_path)
            index = active_index(stats_path.with_name("config.ini"))
            prefix = f"l1icaches1.prefetcher.prefetchers{index}."
            for offset in OFFSETS:
                for metric in ("fills", "remiss_offset"):
                    name = ("btbMissTriggeredPdipFillsByOffset" if metric == "fills"
                            else "btbMissesOnBtbMissTriggeredPdipLinesByOffset")
                    key = f"{metric}__{offset}"
                    values[key] = values.get(key, 0.0) + get(
                        stats, f"{prefix}{name}::{offset}")
            for branch_type in BRANCH_TYPES:
                key = f"remiss_type__{branch_type}"
                values[key] = values.get(key, 0.0) + get(
                    stats, f"{prefix}btbMissesOnBtbMissTriggeredPdipLinesByBranchType::{branch_type}")
        divisor = float(len(paths))
        row: dict[str, object] = {"workload": workload.name.removeprefix("benchbase-")}
        row.update({key: value / divisor for key, value in values.items()})
        rows.append(row)
    return rows


def share(row: dict[str, object], fields: list[str]) -> list[float]:
    total = sum(float(row[field]) for field in fields)
    return [100.0 * float(row[field]) / total if total else 0.0 for field in fields]


def rate_row(workload: str, row: dict[str, object]) -> dict[str, object]:
    fills = sum(float(row[f"fills__{offset}"]) for offset in OFFSETS)
    remisses = sum(float(row[f"remiss_offset__{offset}"]) for offset in OFFSETS)
    return {
        "workload": workload,
        "btb_miss_triggered_pdip_fills": fills,
        "repeated_btb_misses": remisses,
        "repeated_btb_misses_per_fill_pct": 100.0 * remisses / fills
        if fills else 0.0,
    }


def geomean_row(rows: list[dict[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {"workload": "geomean"}
    for metric, names in (("fills", OFFSETS), ("remiss_offset", OFFSETS),
                          ("remiss_type", BRANCH_TYPES)):
        fields = [f"{metric}__{name}" for name in names]
        fractions = []
        for index in range(len(fields)):
            values = [share(row, fields)[index] / 100.0 for row in rows]
            fractions.append(math.prod(values) ** (1.0 / len(values))
                             if values and all(value > 0 for value in values) else 0.0)
        total = sum(fractions)
        for field, value in zip(fields, fractions):
            result[field] = 100.0 * value / total if total else 0.0
    return result


def stacked(axis, rows, geo, metric: str, names: tuple[str, ...], title: str,
            ylabel: str, colors: tuple[str, ...]) -> None:
    plot_rows = rows + [geo]
    labels = [str(row["workload"]) for row in plot_rows]
    fields = [f"{metric}__{name}" for name in names]
    bottom = [0.0] * len(plot_rows)
    for name, color, index in zip(names, colors, range(len(names))):
        values = [share(row, fields)[index] for row in rows]
        values.append(float(geo[fields[index]]))
        axis.bar(range(len(labels)), values, bottom=bottom, label=name,
                 color=color, edgecolor="white", linewidth=0.3)
        bottom = [a + b for a, b in zip(bottom, values)]
    axis.set_title(title)
    axis.set_ylabel(ylabel)
    axis.set_ylim(0, 100)
    axis.set_xticks(range(len(labels)), labels, rotation=35, ha="right")
    axis.grid(axis="y", color="#c8c8c8", linewidth=0.55)
    axis.set_axisbelow(True)
    axis.spines["top"].set_visible(False)
    axis.spines["right"].set_visible(False)


def rate_plot(rates: list[dict[str, object]], raw_total: dict[str, object],
              out: Path) -> None:
    labels = [str(row["workload"]) for row in rates]
    values = [float(row["repeated_btb_misses_per_fill_pct"]) for row in rates]
    fig, axis = plt.subplots(figsize=(13, 5.5))
    bars = axis.bar(range(len(labels)), values, color="#e45756", width=0.72)
    axis.set_title("Repeated BTB misses on BTB-miss-triggered PDIP lines")
    axis.set_ylabel("Repeated BTB misses / PDIP fills (%)")
    axis.set_ylim(0, max(values + [float(raw_total["repeated_btb_misses_per_fill_pct"])]) * 1.30)
    axis.set_xticks(range(len(labels)), labels, rotation=35, ha="right")
    axis.grid(axis="y", color="#c8c8c8", linewidth=0.55)
    axis.set_axisbelow(True)
    axis.spines["top"].set_visible(False)
    axis.spines["right"].set_visible(False)
    for bar, row in zip(bars, rates):
        count_label = ""
        if row["repeated_btb_misses"] is not None:
            count_label = (
                f"{float(row['repeated_btb_misses']):,.0f} / "
                f"{float(row['btb_miss_triggered_pdip_fills']):,.0f}"
            )
        axis.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height() + axis.get_ylim()[1] * 0.018,
            f"{float(row['repeated_btb_misses_per_fill_pct']):.1f}%"
            + (f"\n{count_label}" if count_label else ""),
            ha="center", va="bottom", fontsize=7,
        )
    fig.suptitle(
        f"Raw total: {float(raw_total['repeated_btb_misses']):,.0f} / "
        f"{float(raw_total['btb_miss_triggered_pdip_fills']):,.0f} = "
        f"{float(raw_total['repeated_btb_misses_per_fill_pct']):.2f}%",
        y=0.995,
    )
    fig.subplots_adjust(left=0.07, right=0.99, bottom=0.28, top=0.82)
    fig.savefig(out.with_suffix(".png"), dpi=220)
    fig.savefig(out.with_suffix(".pdf"))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    rows = read_rows(args.root)
    if not rows:
        raise SystemExit("no completed PDIP runs found")
    geo = geomean_row(rows)
    fields = ["workload"]
    fields += [f"fills__{name}" for name in OFFSETS]
    fields += [f"remiss_offset__{name}" for name in OFFSETS]
    fields += [f"remiss_type__{name}" for name in BRANCH_TYPES]
    out = args.root / "btb-triggered-pdip"
    with out.with_suffix(".csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
        writer.writerow(geo)

    rate_fields = ["workload", "btb_miss_triggered_pdip_fills",
                   "repeated_btb_misses", "repeated_btb_misses_per_fill_pct"]
    rates = [rate_row(str(row["workload"]), row) for row in rows]
    rate_geomean = {
        "workload": "geomean",
        "btb_miss_triggered_pdip_fills": None,
        "repeated_btb_misses": None,
        "repeated_btb_misses_per_fill_pct": 100.0 * math.prod(
            float(row["repeated_btb_misses_per_fill_pct"]) / 100.0
            for row in rates
        ) ** (1.0 / len(rates)),
    }
    raw_total = {
        "workload": "raw_total",
        "btb_miss_triggered_pdip_fills": sum(
            float(row["btb_miss_triggered_pdip_fills"]) for row in rates),
        "repeated_btb_misses": sum(
            float(row["repeated_btb_misses"]) for row in rates),
    }
    raw_total["repeated_btb_misses_per_fill_pct"] = (
        100.0 * float(raw_total["repeated_btb_misses"])
        / float(raw_total["btb_miss_triggered_pdip_fills"])
    )
    rate_out = args.root / "btb-triggered-pdip-rate.csv"
    with rate_out.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=rate_fields)
        writer.writeheader()
        writer.writerows(rates)
        writer.writerow(rate_geomean)
        writer.writerow(raw_total)
    rate_plot(rates + [rate_geomean], raw_total,
              args.root / "btb-triggered-pdip-rate")

    fig, axes = plt.subplots(1, 3, figsize=(18, 5), sharey=True)
    stacked(axes[0], rows, geo, "fills", OFFSETS,
            "BTB-miss-triggered PDIP fills", "Share (%)", COLORS)
    stacked(axes[1], rows, geo, "remiss_offset", OFFSETS,
            "Repeated BTB misses by target-line offset", "Share (%)", COLORS)
    type_colors = ("#bab0ac", "#9d755d", "#f2cf5b", "#4c78a8",
                   "#e45756", "#72b7b2", "#59a14f", "#b07aa1")
    stacked(axes[2], rows, geo, "remiss_type", BRANCH_TYPES,
            "Repeated BTB misses by branch type", "Share (%)", type_colors)
    axes[0].legend(loc="upper left", bbox_to_anchor=(0, 1.25), ncol=5,
                   frameon=False, fontsize=8)
    axes[2].legend(loc="upper right", bbox_to_anchor=(1, 1.38), ncol=4,
                   frameon=False, fontsize=8)
    fig.suptitle(
        "BTB-miss-triggered PDIP prefetch: fills and repeated BTB misses\n"
        f"Raw total: {raw_total['repeated_btb_misses']:,.0f} repeated BTB misses / "
        f"{raw_total['btb_miss_triggered_pdip_fills']:,.0f} PDIP fills = "
        f"{raw_total['repeated_btb_misses_per_fill_pct']:.2f}% event rate",
        y=0.99,
    )
    fig.subplots_adjust(left=0.05, right=0.99, bottom=0.30, top=0.72, wspace=0.18)
    fig.savefig(out.with_suffix(".png"), dpi=220)
    fig.savefig(out.with_suffix(".pdf"))
    print(f"workloads={len(rows)} wrote {out.with_suffix('.csv')}")
    print(f"wrote {rate_out}")
    print(f"wrote {args.root / 'btb-triggered-pdip-rate.png'} and "
          f"{args.root / 'btb-triggered-pdip-rate.pdf'}")
    print(f"wrote {out.with_suffix('.png')} and {out.with_suffix('.pdf')}")


if __name__ == "__main__":
    main()
