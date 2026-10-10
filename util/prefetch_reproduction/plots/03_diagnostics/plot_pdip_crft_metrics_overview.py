#!/usr/bin/env python3
"""Plot validated per-workload PDIP/CRFT IPC and child-level metrics."""

import argparse
import csv
import math
from pathlib import Path


ARMS = {
    "pdip": "PriorityDirectedPrefetcher",
    "crft": "CallRegionPrefetcher",
}
METRICS = (
    ("accuracy", "Accuracy (%)"),
    ("timelyRate", "Strict timely rate (%)"),
    ("timelyCoverage", "Timely coverage (%)"),
    ("duplicateDropRate", "Admission duplicate drop rate (%)"),
)


def geomean(values):
    if any(value <= 0 or not math.isfinite(value) for value in values):
        return 0.0
    return math.exp(sum(math.log(value) for value in values) / len(values))


def workload_name(value):
    return (value.replace("benchbase-", "")
                 .replace(".no_security_features", ""))


def read_csv(path):
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--analysis", type=Path, required=True,
                        help="Validated analysis directory")
    parser.add_argument("--out", type=Path, required=True,
                        help="Output directory for CSV/PNG/PDF")
    args = parser.parse_args()

    analysis = args.analysis.resolve()
    performance = read_csv(analysis / "performance.csv")
    metrics = read_csv(analysis / "metrics-v2.csv")
    if len(performance) != 11:
        raise ValueError(f"expected 11 performance rows, got {len(performance)}")

    children = {}
    for row in metrics:
        test = Path(row["test"])
        workload = test.parents[1].name
        arm = test.parent.name
        prefetcher = row["prefetcher"]
        if arm in ARMS and prefetcher == ARMS[arm]:
            key = (workload, arm)
            if key in children:
                raise ValueError(f"duplicate child row: {key}")
            if (int(row["dequeued"]) != int(row["accepted"]) +
                    int(row["duplicateDropped"])):
                raise ValueError(f"dequeue closure failed: {key}")
            if (int(row["duplicateDropped"]) !=
                    int(row["duplicateCache"]) +
                    int(row["duplicateMshr"]) + int(row["duplicateWB"])):
                raise ValueError(f"duplicate closure failed: {key}")
            children[key] = row

    workloads = [row["workload"] for row in performance]
    expected = {(workload, arm) for workload in workloads for arm in ARMS}
    if set(children) != expected:
        missing = sorted(expected - set(children))
        extra = sorted(set(children) - expected)
        raise ValueError(f"child scope mismatch: missing={missing}, extra={extra}")

    values = {}
    for row in performance:
        workload = row["workload"]
        values[workload] = {
            "pdip_ipc": float(row["pdip_ipc"]),
            "crft_ipc": float(row["crft_ipc"]),
            "speedup": float(row["crft_speedup_over_pdip"]),
        }
        for arm in ARMS:
            child = children[(workload, arm)]
            for field, _ in METRICS:
                values[workload][f"{arm}_{field}"] = float(child[field])

    geo = {}
    for field in ("pdip_ipc", "crft_ipc", "speedup"):
        geo[field] = geomean([values[w][field] for w in workloads])
    for field, _ in METRICS:
        for arm in ARMS:
            key = f"{arm}_{field}"
            geo[key] = geomean([values[w][key] for w in workloads])

    args.out.mkdir(parents=True, exist_ok=True)
    csv_fields = ["workload", *values[workloads[0]].keys()]
    with (args.out / "metrics-overview.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=csv_fields, lineterminator="\n")
        writer.writeheader()
        for workload in workloads:
            writer.writerow({"workload": workload, **values[workload]})
        writer.writerow({"workload": "GeoMean", **geo})

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    labels = [workload_name(w) for w in workloads] + ["GeoMean"]
    x = np.arange(len(labels))
    width = 0.36
    colors = {"pdip": "#b76232", "crft": "#278654"}

    fig, axes = plt.subplots(2, 3, figsize=(18, 10), constrained_layout=True)

    ax = axes[0, 0]
    pdip_ipc = [values[w]["pdip_ipc"] for w in workloads] + [geo["pdip_ipc"]]
    crft_ipc = [values[w]["crft_ipc"] for w in workloads] + [geo["crft_ipc"]]
    ax.bar(x - width / 2, pdip_ipc, width, label="PDIP", color=colors["pdip"])
    ax.bar(x + width / 2, crft_ipc, width, label="CRFT", color=colors["crft"])
    ax.set_title("Absolute IPC")
    ax.set_ylabel("IPC")
    ax.legend(frameon=False)

    ax = axes[0, 1]
    speedup = [values[w]["speedup"] for w in workloads] + [geo["speedup"]]
    ax.plot(x, speedup, color="#278654", marker="o", linewidth=1.8)
    ax.axhline(1.0, color="#555555", linewidth=1, linestyle="--")
    ax.set_title("CRFT / PDIP IPC speedup")
    ax.set_ylabel("IPC ratio")
    ax.set_ylim(min(0.96, min(speedup) - 0.005),
                max(1.04, max(speedup) + 0.005))

    for axis, (field, title) in zip(axes.flat[2:], METRICS):
        pdip = [100 * values[w][f"pdip_{field}"] for w in workloads]
        crft = [100 * values[w][f"crft_{field}"] for w in workloads]
        pdip.append(100 * geo[f"pdip_{field}"])
        crft.append(100 * geo[f"crft_{field}"])
        axis.bar(x - width / 2, pdip, width, label="PDIP", color=colors["pdip"])
        axis.bar(x + width / 2, crft, width, label="CRFT", color=colors["crft"])
        axis.set_title(title)
        axis.set_ylabel("Percent")
        upper = max(max(pdip), max(crft))
        axis.set_ylim(0, min(100, max(1, upper * 1.18)))

    for axis in axes.flat:
        axis.set_xticks(x, labels, rotation=38, ha="right", fontsize=8)
        axis.grid(axis="y", alpha=0.2)
        axis.spines["top"].set_visible(False)
        axis.spines["right"].set_visible(False)
    axes[0, 2].legend(frameon=False, fontsize=8)
    fig.suptitle("PDIP vs CRFT: 11-workload metrics", fontsize=16, weight="bold")
    fig.text(0.5, 0.01,
             "GeoMean is the geometric mean across the 11 fixed representatives; "
             "child ratios are descriptive and the report also keeps arithmetic means.",
             ha="center", fontsize=9, color="#444444")
    for suffix in ("png", "pdf"):
        fig.savefig(args.out / f"metrics-overview.{suffix}", dpi=180)
    plt.close(fig)
    print(f"wrote {args.out / 'metrics-overview.png'} and PDF; validated {len(workloads)} workloads")


if __name__ == "__main__":
    main()
