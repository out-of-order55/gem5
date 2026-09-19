#!/usr/bin/env python3
"""Summarize BTB-miss-to-next-FTQ-insert recovery latency by PDIP cohort."""
import argparse, csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

COHORTS = ("Other", "PdipIcacheHit", "PdipPrefetchFill")

def final_stats(path):
    blocks, block = [], {}
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("---------- Begin Simulation Statistics"):
            block = {}
        elif line.startswith("---------- End Simulation Statistics"):
            if block: blocks.append(block)
        else:
            fields = line.split()
            if len(fields) >= 2:
                try: block[fields[0]] = float(fields[1])
                except ValueError: pass
    if not blocks: raise RuntimeError(f"no stats block in {path}")
    return blocks[-1]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    prefix = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."
    rows = []
    for path in sorted(args.root.glob("*/pdip/simpoint-*/stats.txt")):
        stats = final_stats(path)
        row = {"workload": path.parts[-4].removeprefix("benchbase-")}
        for cohort in COHORTS:
            samples = stats[prefix + "btbRecoverySamples" + cohort]
            cycles = stats[prefix + "btbRecoveryCycles" + cohort]
            row["samples" + cohort] = samples
            row["cycles" + cohort] = cycles
            row["averageCycles" + cohort] = cycles / samples if samples else 0
        row["maxPending"] = stats[prefix + "btbRecoveryMaxPending"]
        row["strictBtbMisses"] = (stats[prefix + "btbMissesOnKnownLines"] +
                                  stats[prefix + "btbMissesOnUnknownLines"])
        row["sampleCoveragePct"] = 100 * sum(row["samples" + c] for c in COHORTS) / row["strictBtbMisses"] if row["strictBtbMisses"] else 0
        rows.append(row)
    fields = ["workload"]
    for cohort in COHORTS:
        fields += ["samples" + cohort, "cycles" + cohort,
                   "averageCycles" + cohort]
    fields += ["strictBtbMisses", "sampleCoveragePct", "maxPending"]
    total = {"workload": "raw_total"}
    for cohort in COHORTS:
        total["samples" + cohort] = sum(r["samples" + cohort] for r in rows)
        total["cycles" + cohort] = sum(r["cycles" + cohort] for r in rows)
        total["averageCycles" + cohort] = total["cycles" + cohort] / total["samples" + cohort]
    total["strictBtbMisses"] = sum(r["strictBtbMisses"] for r in rows)
    total["sampleCoveragePct"] = 100 * sum(total["samples" + c] for c in COHORTS) / total["strictBtbMisses"]
    total["maxPending"] = max(r["maxPending"] for r in rows)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader(); writer.writerows(rows); writer.writerow(total)
    labels = [r["workload"] for r in rows] + ["raw total"]
    x = list(range(len(labels))); width = 0.25
    fig, ax = plt.subplots(figsize=(13, 5.6))
    styles = (("Other", "Other BTB misses", "#9d9d9d"),
              ("PdipIcacheHit", "PDIP candidate already in L1I", "#4c78a8"),
              ("PdipPrefetchFill", "PDIP prefetch filled L1I", "#e45756"))
    for offset, (cohort, label, color) in zip((-width, 0, width), styles):
        values = [r["averageCycles" + cohort] for r in rows] + [total["averageCycles" + cohort]]
        ax.bar([v + offset for v in x], values, width, label=label, color=color)
    ax.set_ylabel("Cycles from detected BTB miss to next FTQ insert")
    ax.set_title("Frontend redirect recovery after taken BTB target misses")
    ax.set_xticks(x, labels, rotation=35, ha="right")
    ax.grid(axis="y", color="#cccccc", linewidth=0.5); ax.set_axisbelow(True)
    ax.spines[["top", "right"]].set_visible(False); ax.legend(frameon=False, ncol=3)
    fig.tight_layout()
    plot = args.out.with_suffix("")
    fig.savefig(plot.with_suffix(".png"), dpi=220)
    fig.savefig(plot.with_suffix(".pdf"))
    print("raw averages other=%.4f icache-hit=%.4f fill=%.4f cycles; coverage=%.6f%%" %
          (total["averageCyclesOther"], total["averageCyclesPdipIcacheHit"],
           total["averageCyclesPdipPrefetchFill"], total["sampleCoveragePct"]))

if __name__ == "__main__": main()
