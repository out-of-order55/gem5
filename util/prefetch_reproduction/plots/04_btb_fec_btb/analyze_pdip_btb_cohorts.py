#!/usr/bin/env python3
"""Summarize PDIP I-cache-hit and PDIP-filled BTB-miss cohorts."""
import argparse, csv, math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

METRICS = {
    "pdipIcacheHitLines": "pdipIcacheHitLines",
    "pdipIcacheHitLinesWithBtbMiss": "pdipIcacheHitLinesWithBtbMiss",
    "btbMissesOnPdipIcacheHitLines": "btbMissesOnPdipIcacheHitLines",
    "pdipPrefetchFilledLines": "pdipPrefetchFilledLines",
    "pdipPrefetchFilledLinesWithBtbMiss": "pdipPrefetchFilledLinesWithBtbMiss",
    "btbMissesOnPrefetchedLines": "btbMissesOnPrefetchedLines",
    "btbMissesOnKnownLines": "btbMissesOnKnownLines",
    "btbMissesOnUnknownLines": "btbMissesOnUnknownLines",
}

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
    return blocks[-1]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    rows = []
    for stats_path in sorted(args.root.glob("*/pdip/simpoint-*/stats.txt")):
        stats = final_stats(stats_path)
        prefix = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."
        row = {"workload": stats_path.parts[-4].removeprefix("benchbase-")}
        for out_name, suffix in METRICS.items():
            row[out_name] = sum(v for k, v in stats.items()
                                if k == prefix + suffix)
        row["totalTakenBtbTargetMisses"] = (
            row["btbMissesOnKnownLines"] + row["btbMissesOnUnknownLines"])
        row["icache_hit_btb_miss_pct"] = 100 * row["pdipIcacheHitLinesWithBtbMiss"] / row["pdipIcacheHitLines"] if row["pdipIcacheHitLines"] else 0
        row["prefetch_fill_btb_miss_pct"] = 100 * row["pdipPrefetchFilledLinesWithBtbMiss"] / row["pdipPrefetchFilledLines"] if row["pdipPrefetchFilledLines"] else 0
        combined_lines = row["pdipIcacheHitLines"] + row["pdipPrefetchFilledLines"]
        combined_miss_lines = row["pdipIcacheHitLinesWithBtbMiss"] + row["pdipPrefetchFilledLinesWithBtbMiss"]
        row["combined_btb_miss_pct"] = 100 * combined_miss_lines / combined_lines if combined_lines else 0
        row["icache_hit_event_per_line"] = row["btbMissesOnPdipIcacheHitLines"] / row["pdipIcacheHitLinesWithBtbMiss"] if row["pdipIcacheHitLinesWithBtbMiss"] else 0
        row["prefetch_fill_event_per_line"] = row["btbMissesOnPrefetchedLines"] / row["pdipPrefetchFilledLinesWithBtbMiss"] if row["pdipPrefetchFilledLinesWithBtbMiss"] else 0
        row["icache_hit_share_of_total_btb_misses_pct"] = 100 * row["btbMissesOnPdipIcacheHitLines"] / row["totalTakenBtbTargetMisses"] if row["totalTakenBtbTargetMisses"] else 0
        row["prefetch_fill_share_of_total_btb_misses_pct"] = 100 * row["btbMissesOnPrefetchedLines"] / row["totalTakenBtbTargetMisses"] if row["totalTakenBtbTargetMisses"] else 0
        row["combined_share_of_total_btb_misses_pct"] = 100 * (row["btbMissesOnPdipIcacheHitLines"] + row["btbMissesOnPrefetchedLines"]) / row["totalTakenBtbTargetMisses"] if row["totalTakenBtbTargetMisses"] else 0
        rows.append(row)
    fields = ["workload", *METRICS, "totalTakenBtbTargetMisses", "icache_hit_btb_miss_pct", "prefetch_fill_btb_miss_pct", "combined_btb_miss_pct", "icache_hit_event_per_line", "prefetch_fill_event_per_line", "icache_hit_share_of_total_btb_misses_pct", "prefetch_fill_share_of_total_btb_misses_pct", "combined_share_of_total_btb_misses_pct"]
    totals = {f: sum(float(r[f]) for r in rows) for f in (*METRICS, "totalTakenBtbTargetMisses")}
    totals["workload"] = "raw_total"
    totals["icache_hit_btb_miss_pct"] = 100 * totals["pdipIcacheHitLinesWithBtbMiss"] / totals["pdipIcacheHitLines"]
    totals["prefetch_fill_btb_miss_pct"] = 100 * totals["pdipPrefetchFilledLinesWithBtbMiss"] / totals["pdipPrefetchFilledLines"]
    totals["combined_btb_miss_pct"] = 100 * (totals["pdipIcacheHitLinesWithBtbMiss"] + totals["pdipPrefetchFilledLinesWithBtbMiss"]) / (totals["pdipIcacheHitLines"] + totals["pdipPrefetchFilledLines"])
    totals["icache_hit_event_per_line"] = totals["btbMissesOnPdipIcacheHitLines"] / totals["pdipIcacheHitLinesWithBtbMiss"]
    totals["prefetch_fill_event_per_line"] = totals["btbMissesOnPrefetchedLines"] / totals["pdipPrefetchFilledLinesWithBtbMiss"]
    totals["icache_hit_share_of_total_btb_misses_pct"] = 100 * totals["btbMissesOnPdipIcacheHitLines"] / totals["totalTakenBtbTargetMisses"]
    totals["prefetch_fill_share_of_total_btb_misses_pct"] = 100 * totals["btbMissesOnPrefetchedLines"] / totals["totalTakenBtbTargetMisses"]
    totals["combined_share_of_total_btb_misses_pct"] = 100 * (totals["btbMissesOnPdipIcacheHitLines"] + totals["btbMissesOnPrefetchedLines"]) / totals["totalTakenBtbTargetMisses"]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows(rows); w.writerow(totals)
    labels = [str(row["workload"]) for row in rows] + ["raw total"]
    hit = [row["icache_hit_btb_miss_pct"] for row in rows] + [totals["icache_hit_btb_miss_pct"]]
    fill = [row["prefetch_fill_btb_miss_pct"] for row in rows] + [totals["prefetch_fill_btb_miss_pct"]]
    combined = [row["combined_btb_miss_pct"] for row in rows] + [totals["combined_btb_miss_pct"]]
    x = list(range(len(labels))); width = 0.26
    fig, ax = plt.subplots(figsize=(13, 5.6))
    ax.bar([v-width for v in x], hit, width, label="PDIP candidate already in L1I", color="#4c78a8")
    ax.bar(x, fill, width, label="PDIP prefetch filled L1I", color="#e45756")
    ax.bar([v+width for v in x], combined, width, label="Combined", color="#72b7b2")
    ax.set_ylabel("Line residencies with later BTB miss (%)")
    ax.set_title("BTB misses on lines selected by PDIP, split by L1I provenance")
    ax.set_xticks(x, labels, rotation=35, ha="right")
    ax.grid(axis="y", color="#cccccc", linewidth=0.5); ax.set_axisbelow(True)
    ax.spines[["top", "right"]].set_visible(False); ax.legend(frameon=False, ncol=3)
    fig.tight_layout()
    plot = args.out.with_suffix("")
    fig.savefig(plot.with_suffix(".png"), dpi=220)
    fig.savefig(plot.with_suffix(".pdf"))
    hit_share = [row["icache_hit_share_of_total_btb_misses_pct"] for row in rows] + [totals["icache_hit_share_of_total_btb_misses_pct"]]
    fill_share = [row["prefetch_fill_share_of_total_btb_misses_pct"] for row in rows] + [totals["prefetch_fill_share_of_total_btb_misses_pct"]]
    fig, ax = plt.subplots(figsize=(13, 5.6))
    ax.bar(x, hit_share, width=0.64, label="PDIP candidate already in L1I", color="#4c78a8")
    ax.bar(x, fill_share, width=0.64, bottom=hit_share, label="PDIP prefetch filled L1I", color="#e45756")
    ax.set_ylabel("Share of taken BTB target misses (%)")
    ax.set_title("Taken BTB target misses on PDIP-selected lines")
    ax.set_xticks(x, labels, rotation=35, ha="right")
    ax.grid(axis="y", color="#cccccc", linewidth=0.5); ax.set_axisbelow(True)
    ax.spines[["top", "right"]].set_visible(False); ax.legend(frameon=False)
    fig.tight_layout()
    coverage_plot = args.out.with_name(args.out.stem + "-event-coverage")
    fig.savefig(coverage_plot.with_suffix(".png"), dpi=220)
    fig.savefig(coverage_plot.with_suffix(".pdf"))
    print(f"workloads={len(rows)} wrote {args.out}")
    print("raw_total icache_hit=%.4f%% prefetch_fill=%.4f%% combined=%.4f%%" % (totals["icache_hit_btb_miss_pct"], totals["prefetch_fill_btb_miss_pct"], totals["combined_btb_miss_pct"]))
    print("total BTB miss coverage icache_hit=%.4f%% prefetch_fill=%.4f%% combined=%.4f%%" % (totals["icache_hit_share_of_total_btb_misses_pct"], totals["prefetch_fill_share_of_total_btb_misses_pct"], totals["combined_share_of_total_btb_misses_pct"]))

if __name__ == "__main__": main()
