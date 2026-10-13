#!/usr/bin/env python3
"""Plot accepted latest buf accuracy, timeliness and historical IPC speedup."""

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        raise ValueError("use a new output directory")
    validation = json.loads((args.input / "validation.json").read_text())
    independent = json.loads((args.input / "independent-validation.json").read_text())
    summary = json.loads((args.input / "summary.json").read_text())
    if not (validation["valid_historical_comparison"]
            and validation["matched_workloads"] == 11
            and independent["independent_decimal_checks"]):
        raise ValueError("input comparison is not accepted")
    for path, expected in validation["raw_sha256"].items():
        if sha256(Path(path)) != expected:
            raise ValueError("changed accepted input: " + path)
    for filename, field in (("per-workload.csv", "csv_sha256"),
                            ("summary.json", "summary_sha256")):
        if sha256(args.input / filename) != independent[field]:
            raise ValueError("changed independently checked " + filename)
    with (args.input / "per-workload.csv").open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    if len(rows) != 11:
        raise ValueError("expected all 11 workload points")
    speedups = []
    for row in rows:
        ratio = float(row["buf_ipc"]) / float(row["baseline_ipc"])
        change = 100 * (ratio - 1)
        if not math.isclose(change, float(row["ipc_change_pct"]), abs_tol=1e-10):
            raise ValueError("IPC speedup differs from source values")
        speedups.append(change)
    gm = math.exp(math.fsum(math.log(1 + value / 100) for value in speedups) / 11)
    if not math.isclose(gm, summary["geomean"]["ipc_ratio"], abs_tol=1e-14):
        raise ValueError("IPC GeoMean differs from accepted result")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MultipleLocator

    plt.rcParams.update({"font.size": 11, "axes.titlesize": 13,
                         "pdf.fonttype": 42, "svg.fonttype": "none"})
    fig, axes = plt.subplots(3, 1, figsize=(16, 11.5))
    labels = [row["label"] for row in rows]
    x = list(range(12))
    colors = {"baseline": "#71859c", "buf": "#218c80"}
    for ax, field, title in (
        (axes[0], "accuracy_pct", "(a) PDIP accuracy"),
        (axes[1], "timely_rate_pct", "(b) PDIP timeliness"),
    ):
        for arm, offset, legend in (("baseline", -0.2, "PDIP baseline (T0)"),
                                    ("buf", 0.2, "Latest source-line buf")):
            values = [float(row[arm + "_" + field]) for row in rows]
            values.append(summary["arms"][arm][field])
            bars = ax.bar([i + offset for i in x], values, width=0.37,
                          color=colors[arm], label=legend)
            ax.bar_label(bars, labels=[f"{v:.1f}" for v in values],
                         padding=3, fontsize=9)
        ax.axvline(10.5, color="#acb3bb", linestyle="--", linewidth=0.8)
        ax.set_xticks(x, labels + ["Pooled"], rotation=15, ha="right")
        ax.set_ylim(0, 113)
        ax.set_ylabel("Percent (%)")
        ax.set_title(title, loc="left", fontweight="bold")
        ax.yaxis.set_major_locator(MultipleLocator(20))
    axes[0].legend(loc="upper right", ncol=2, frameon=False)
    speedups.append(100 * (gm - 1))
    ax = axes[2]
    bars = ax.bar(x, speedups, width=0.62,
                  color=["#218c80" if v >= 0 else "#bd6060" for v in speedups[:-1]]
                  + ["#d28b32"])
    for bar, value in zip(bars, speedups):
        ax.annotate(f"{value:+.3f}%",
                    (bar.get_x() + bar.get_width() / 2, value),
                    xytext=(0, 6 if value >= 0 else -6), textcoords="offset points",
                    ha="center", va="bottom" if value >= 0 else "top", fontsize=10)
    ax.axhline(0, color="#526070", linewidth=1)
    ax.axvline(10.5, color="#acb3bb", linestyle="--", linewidth=0.8)
    ax.set_xticks(x, labels + ["GeoMean"], rotation=15, ha="right")
    ax.set_ylim(-4.2, 8.2)
    ax.yaxis.set_major_locator(MultipleLocator(2))
    ax.set_ylabel("IPC speedup (%)")
    ax.set_title("(c) IPC speedup relative to historical PDIP baseline", loc="left",
                 fontweight="bold")
    for ax in axes:
        ax.set_axisbelow(True)
        ax.grid(axis="y", alpha=0.18)
        ax.spines[["top", "right"]].set_visible(False)
        ax.set_xlim(-0.7, 11.7)
        ax.get_xticklabels()[-1].set_fontweight("bold")
    fig.suptitle("Latest buf-trigger vs PDIP baseline", fontsize=19, fontweight="bold", y=0.984)
    fig.text(0.5, 0.952,
             "11 completed representative SimPoints | 10M warmup + 100M measurement | core1",
             ha="center", color="#4c5866", fontsize=11)
    fig.text(0.06, 0.044,
             "Accuracy = (timely + late useful) / accepted; timeliness = timely / (timely + late useful). "
             "Pooled = summed numerator / summed denominator.", fontsize=10)
    fig.text(0.06, 0.022,
             "Speedup = (IPC_buf / IPC_T0 - 1) x 100%; GeoMean gives each workload equal weight. "
             "Different binaries: historical comparison, no isolated buffer effect.",
             fontsize=10, color="#4c5866")
    fig.subplots_adjust(top=0.91, bottom=0.12, left=0.06, right=0.985, hspace=0.48)
    args.out.mkdir(parents=True)
    for extension in ("png", "pdf", "svg"):
        fig.savefig(args.out / ("accuracy-timeliness-ipc-speedup." + extension), dpi=220)
    plt.close(fig)
    record = {"valid": True, "generated_at": datetime.now(timezone.utc).isoformat(),
              "input": str(args.input.resolve()), "workloads": 11,
              "ipc_speedup_geomean_pct": speedups[-1],
              "source_files_sha256": {name: sha256(args.input / name) for name in
                  ("per-workload.csv", "summary.json", "validation.json", "independent-validation.json")},
              "plot_script_sha256": sha256(Path(__file__)),
              "limits": validation["limits"]}
    (args.out / "figure-provenance.json").write_text(json.dumps(record, indent=2) + "\n")
    print(json.dumps({"out": str(args.out), "workloads": 11,
                      "ipc_speedup_geomean_pct": speedups[-1]}, indent=2))


if __name__ == "__main__":
    main()
