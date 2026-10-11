#!/usr/bin/env python3
"""Plot PDIP metrics and hist-buffer IPC speedup with labels and GeoMean."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def geometric_mean(values: list[float]) -> float:
    require(all(value > 0 for value in values), "GeoMean requires positive values")
    return math.exp(sum(math.log(value) for value in values) / len(values))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--analysis", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    source = args.analysis.resolve()
    summary = json.loads((source / "summary.json").read_text())
    require(summary["valid_historical_comparison"] and
            not summary["controlled_buffer_comparison"],
            "analysis is not an accepted historical comparison")
    with (source / "per-workload.csv").open(newline="") as handle:
        samples = list(csv.DictReader(handle))
    require(len(samples) == 11 and len({row["workload"] for row in samples}) == 11,
            "expected 11 distinct workloads")

    rows: list[dict[str, object]] = []
    for sample in samples:
        row: dict[str, object] = {
            "workload": sample["workload"], "simpoint": sample["simpoint"]
        }
        for arm in ("original", "buffered"):
            accepted = int(sample[arm + "_v2_accepted"])
            timely = int(sample[arm + "_v2_timelyUseful"])
            late = int(sample[arm + "_v2_lateUseful"])
            useful = timely + late
            accuracy = useful / accepted
            timely_rate = timely / useful
            require(math.isclose(accuracy, float(sample[arm + "_v2_accuracy"]),
                                 abs_tol=1e-12), f"{sample['workload']}: accuracy mismatch")
            require(math.isclose(timely_rate, float(sample[arm + "_v2_timelyRate"]),
                                 abs_tol=1e-12), f"{sample['workload']}: timelyRate mismatch")
            instructions = int(sample[arm + "_instructions"])
            cycles = int(sample[arm + "_cycles"])
            ipc = instructions / cycles
            require(math.isclose(ipc, float(sample[arm + "_ipc"]), abs_tol=1e-12),
                    f"{sample['workload']}: IPC mismatch")
            row[arm + "_accuracy_pct"] = accuracy * 100
            row[arm + "_timelyRate_pct"] = timely_rate * 100
            row[arm + "_ipc"] = ipc
        original_ipc = int(sample["original_instructions"]) / int(sample["original_cycles"])
        row["buffered_ipc_speedup_pct"] = 100 * (row["buffered_ipc"] / original_ipc - 1)
        rows.append(row)

    geo = {
        "workload": "GeoMean", "simpoint": "-",
        "original_accuracy_pct": geometric_mean(
            [float(row["original_accuracy_pct"]) for row in rows]),
        "buffered_accuracy_pct": geometric_mean(
            [float(row["buffered_accuracy_pct"]) for row in rows]),
        "original_timelyRate_pct": geometric_mean(
            [float(row["original_timelyRate_pct"]) for row in rows]),
        "buffered_timelyRate_pct": geometric_mean(
            [float(row["buffered_timelyRate_pct"]) for row in rows]),
        "buffered_ipc_speedup_pct": 100 * (
            geometric_mean([1 + float(row["buffered_ipc_speedup_pct"]) / 100
                            for row in rows]) - 1),
    }
    plot_rows = rows + [geo]

    names = ("metric-bars-speedup-geomean.csv", "metric-bars-speedup-geomean.png",
             "metric-bars-speedup-geomean.pdf", "metric-bars-speedup-geomean-provenance.json")
    args.out.mkdir(parents=True, exist_ok=True)
    require(not any((args.out / name).exists() for name in names),
            "output exists; choose a new --out directory")
    with (args.out / names[0]).open("w", newline="") as handle:
        fields = list(plot_rows[0])
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(plot_rows)

    font_path = Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")
    require(font_path.is_file(), f"missing Chinese font: {font_path}")
    font_manager.fontManager.addfont(str(font_path))
    font_name = font_manager.FontProperties(fname=str(font_path)).get_name()
    plt.rcParams.update({"font.family": font_name, "axes.unicode_minus": False,
                         "font.size": 10, "pdf.fonttype": 42})

    labels = [row["workload"].replace("benchbase-", "").replace(
        ".no_security_features", "") for row in plot_rows]
    positions = list(range(len(plot_rows)))
    width = 0.36
    colors = {"original": "#718096", "buffered": "#178b83"}
    fig, axes = plt.subplots(3, 1, figsize=(16, 12), sharex=True)
    panels = (
        ("accuracy_pct", "准确率 (%)", "V2 accuracy = (及时有用 + 迟到有用) / 接收",
         lambda arm, row: row[arm + "_accuracy_pct"], ".2f", (0, 100)),
        ("timelyRate_pct", "及时率 (%)", "V2 timelyRate = 及时有用 / (及时有用 + 迟到有用)",
         lambda arm, row: row[arm + "_timelyRate_pct"], ".2f", (0, 100)),
        ("ipc_speedup_pct", "IPC speedup (%)", "hist buf speedup = (IPC(hist buf) / IPC(original) − 1) × 100%",
         lambda arm, row: row["buffered_ipc_speedup_pct"], ".3f", None),
    )
    for axis, (_, ylabel, subtitle, value_fn, precision, ylim) in zip(axes, panels):
        if ylim is None:
            speedup_values = [float(value_fn("buffered", row)) for row in plot_rows]
            span = max(max(abs(value) for value in speedup_values) * 1.35, 0.5)
            axis.set_ylim(-span, span)
            axis.bar(positions, speedup_values, width * 1.35,
                     color=colors["buffered"], label="hist buf speedup", zorder=3)
            axis.axhline(0, color="#596573", linewidth=0.9, alpha=0.8)
            for p, value in zip(positions, speedup_values):
                offset = span * 0.035 if value >= 0 else -span * 0.035
                axis.text(p, value + offset, f"{value:+.{precision[1:-1]}f}%",
                          ha="center", va="bottom" if value >= 0 else "top",
                          fontsize=8.5, rotation=90)
            axis.legend(loc="upper left", frameon=False)
            original_values = buffered_values = []
        else:
            original_values = [float(value_fn("original", row)) for row in plot_rows]
            buffered_values = [float(value_fn("buffered", row)) for row in plot_rows]
            axis.bar([p - width / 2 for p in positions], original_values, width,
                     color=colors["original"], label="原版 PDIP", zorder=3)
            axis.bar([p + width / 2 for p in positions], buffered_values, width,
                     color=colors["buffered"], label="hist buf PDIP", zorder=3)
            axis.set_ylim(*ylim)
            for p, value in zip(positions, original_values):
                axis.text(p - width / 2, value + 1.1, f"{value:{precision}}",
                          ha="center", va="bottom", fontsize=8.5, rotation=90)
            for p, value in zip(positions, buffered_values):
                axis.text(p + width / 2, value + 1.1, f"{value:{precision}}",
                          ha="center", va="bottom", fontsize=8.5, rotation=90)
        axis.set_ylabel(ylabel)
        axis.set_title(subtitle, loc="left", fontsize=11, color="#596573", pad=8)
        axis.grid(axis="y", color="#e2e6eb", linewidth=0.8, zorder=0)
        axis.spines["top"].set_visible(False)
        axis.spines["right"].set_visible(False)
    axes[-1].set_xticks(positions, labels, rotation=28, ha="right")
    axes[0].legend(ncol=2, loc="upper left", frameon=False)
    fig.suptitle("PDIP hist buf 与原版 PDIP：逐 workload 数值与 GeoMean",
                 fontsize=18, y=0.985)
    fig.text(0.5, 0.955,
             "11 个固定 SimPoint · 10M warmup / 100M measurement · 两轮 binary 不同，属于历史比较",
             ha="center", fontsize=10.5, color="#596573")
    fig.text(0.5, 0.015,
             "GeoMean 为 11 个 workload 数值的几何均值；IPC GeoMean 是 hist buf speedup ratio 的几何均值。",
             ha="center", fontsize=9, color="#596573")
    fig.subplots_adjust(left=0.09, right=0.985, top=0.91, bottom=0.105, hspace=0.42)
    for extension in ("png", "pdf"):
        fig.savefig(args.out / ("metric-bars-speedup-geomean." + extension), dpi=220,
                    facecolor="white")
    plt.close(fig)

    provenance = {
        "source_csv": str(source / "per-workload.csv"),
        "source_csv_sha256": sha256(source / "per-workload.csv"),
        "summary_sha256": sha256(source / "summary.json"),
        "plot_script_sha256": sha256(Path(__file__)),
        "workload_count": len(rows), "scope": summary["scope"],
        "same_binary": False,
        "geomean": "geometric mean of per-workload percentages; IPC is geometric mean of (buffered/original - 1) speedup ratios",
        "values_verified_from_raw_v2_counts_and_instructions_cycles": True,
    }
    (args.out / names[3]).write_text(json.dumps(provenance, indent=2) + "\n")
    print(f"Validated and plotted {len(rows)} workloads plus GeoMean: "
          f"{args.out / 'metric-bars-speedup-geomean.png'}")


if __name__ == "__main__":
    main()
