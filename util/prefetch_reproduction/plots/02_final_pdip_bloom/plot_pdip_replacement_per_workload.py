#!/usr/bin/env python3
"""Plot full-cycle PDIP replacement outcomes for each quick-point workload."""

from pathlib import Path
import csv
import re

import matplotlib.pyplot as plt


ROOT = Path("results/prefetch_reproduction/02_final_pdip_bloom")
QUICK = Path("results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv")
CONFIGS = {
    "Bare PDIP 1024": ROOT / "pdip-replacement-1024-v1",
    "Bloom + PDIP 1024": ROOT / "pdip-replacement-bloom-1024-v1",
}
COUNTERS = (
    "tableInsertions", "replacementVictimsTotal",
    "replacementVictimsOneToFourEvents", "replacementVictimsReused",
    "replacementVictimsReusedWithin1Epoch",
    "replacementVictimsReusedWithin4Epochs", "replacementVictimsReinserted",
    "replacementDeadInsertions", "replacementUsefulInsertions",
)


def read_counter(path: Path, name: str) -> int:
    pattern = (r"board\.cache_hierarchy\.l1icaches1\.prefetcher\."
               r"prefetchers1\." + re.escape(name) + r"\s+([0-9.eE+-]+)")
    matches = re.findall(pattern, path.read_text(errors="replace"))
    return int(float(matches[-1])) if matches else 0


def main() -> None:
    workloads = [(row["workload"], int(row["sid"]))
                 for row in csv.DictReader(QUICK.open())]
    rows = []
    for workload, sid in workloads:
        for label, root in CONFIGS.items():
            run = root / workload / "pdip" / f"simpoint-{sid}"
            stats = run / "stats.txt"
            log = run / "gem5.log"
            if not stats.exists() or "end of SimPoint interval" not in log.read_text(errors="replace"):
                raise RuntimeError(f"incomplete result: {run}")
            values = {name: read_counter(stats, name) for name in COUNTERS}
            victims = values["replacementVictimsTotal"]
            insertions = values["tableInsertions"]
            rows.append({
                "workload": workload,
                "sid": sid,
                "config": label,
                **values,
                "low_event_pct": 100 * values["replacementVictimsOneToFourEvents"] / victims if victims else 0,
                "victim_reuse_pct": 100 * values["replacementVictimsReused"] / victims if victims else 0,
                "reuse_1epoch_pct": 100 * values["replacementVictimsReusedWithin1Epoch"] / victims if victims else 0,
                "reuse_4epoch_pct": 100 * values["replacementVictimsReusedWithin4Epochs"] / victims if victims else 0,
                "reinsert_pct": 100 * values["replacementVictimsReinserted"] / victims if victims else 0,
                "dead_insertion_pct": 100 * values["replacementDeadInsertions"] / insertions if insertions else 0,
                "useful_insertion_pct": 100 * values["replacementUsefulInsertions"] / insertions if insertions else 0,
            })

    out_csv = ROOT / "pdip-replacement-1024-per-workload.csv"
    with out_csv.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)

    metrics = [
        ("low_event_pct", "1-4 event victims (%)"),
        ("victim_reuse_pct", "victim reuse rate (%)"),
        ("dead_insertion_pct", "dead insertion rate (%)"),
    ]
    fig, axes = plt.subplots(3, 1, figsize=(13, 11), sharex=True)
    positions = list(range(len(workloads)))
    width = 0.38
    for ax, (metric, ylabel) in zip(axes, metrics):
        for offset, (label, color) in zip((-width / 2, width / 2),
                                           (("Bare PDIP 1024", "#2878b5"),
                                            ("Bloom + PDIP 1024", "#d95f02"))):
            values = [next(row[metric] for row in rows
                           if row["workload"] == workload and row["config"] == label)
                      for workload, _ in workloads]
            ax.bar([p + offset for p in positions], values, width=width,
                   label=label, color=color)
        ax.set_ylabel(ylabel)
        ax.set_ylim(0, 105)
        ax.grid(axis="y", alpha=0.25)
        ax.legend(frameon=False, ncol=2)
    axes[-1].set_xticks(positions, [workload.replace("benchbase-", "")
                                    for workload, _ in workloads], rotation=35,
                        ha="right")
    fig.suptitle("PDIP 1024 replacement outcomes by workload (full cycle)")
    fig.tight_layout()
    fig.savefig(ROOT / "pdip-replacement-1024-per-workload.png", dpi=220)
    fig.savefig(ROOT / "pdip-replacement-1024-per-workload.pdf")
    print(out_csv)


if __name__ == "__main__":
    main()
