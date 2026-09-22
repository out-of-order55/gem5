#!/usr/bin/env python3
"""Extract final live target-count and confidence histograms for PDIP."""
from __future__ import annotations
import argparse, csv, math, re
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ACTIVE = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."
MODES = ("Mode1Target", "Mode2Targets", "Mode3Targets", "Mode4Targets")
CONF = tuple(f"Targets{n}_Confidence{c}" for n in range(1, 5) for c in range(4))

def final_stats(path: Path) -> dict[str, int]:
    text = path.read_text(errors="replace")
    block = text.rsplit("---------- Begin Simulation Statistics ----------", 1)[-1]
    out = {}
    for line in block.splitlines():
        fields = line.split()
        if len(fields) >= 2:
            try:
                value = float(fields[1])
                if math.isfinite(value): out[fields[0]] = int(value)
            except ValueError: pass
    return out

def main() -> int:
    ap = argparse.ArgumentParser(); ap.add_argument("--root", type=Path, required=True); ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(); rows = []
    for stats in sorted(a.root.glob("*/pdip/simpoint-*/stats.txt")):
        log = stats.with_name("gem5.log")
        if not log.is_file() or "end of SimPoint interval" not in log.read_text(errors="replace"): continue
        s = final_stats(stats); row = {"workload": stats.parents[2].name}
        for name in MODES + CONF:
            row[name] = s.get(ACTIVE + ("targetEncodingModeEntries::" if name in MODES else "targetEncodingConfidenceByTargetCount::") + name, 0)
        row["rows_total"] = sum(row[x] for x in MODES)
        row["targets_total"] = sum(row[x] for x in CONF)
        rows.append(row)
    if not rows: raise SystemExit("no completed runs")
    a.out.parent.mkdir(parents=True, exist_ok=True)
    with a.out.with_suffix(".csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys()); w.writeheader(); w.writerows(rows)
    totals = {k: sum(r[k] for r in rows) for k in MODES + CONF}
    totals["workload"] = "TOTAL"; totals["rows_total"] = sum(r["rows_total"] for r in rows); totals["targets_total"] = sum(r["targets_total"] for r in rows)
    with a.out.with_name(a.out.name + "-summary.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=totals.keys()); w.writeheader(); w.writerow(totals)
    labels = ["1 target", "2 targets", "3 targets", "4 targets"]
    x = range(4)
    bottom = [0, 0, 0, 0]
    colors = {1: "#e45756", 2: "#f2cf5b", 3: "#54a24b"}
    plt.figure(figsize=(8, 5))
    for confidence in (1, 2, 3):
        values = [totals[f"Targets{n}_Confidence{confidence}"] for n in range(1, 5)]
        plt.bar(x, values, bottom=bottom, label=f"Confidence {confidence}", color=colors[confidence])
        bottom = [b + v for b, v in zip(bottom, values)]
    plt.xticks(list(x), labels)
    plt.ylabel("Live target count")
    plt.xlabel("Targets stored in one row")
    plt.title("PDIP target confidence distribution by row target count")
    plt.grid(axis="y", alpha=.25)
    plt.legend(frameon=False)
    plt.tight_layout()
    plt.savefig(a.out.with_name(a.out.name + "-distribution.png"), dpi=220)
    plt.savefig(a.out.with_name(a.out.name + "-distribution.pdf") )
    plt.close()
    print(totals)
    return 0
if __name__ == "__main__": raise SystemExit(main())
