#!/usr/bin/env python3
"""Summarize the completed compact Bloom shadow experiment and plot it."""
from pathlib import Path
import csv, math
import matplotlib.pyplot as plt
import numpy as np

BASE = Path("results/prefetch_reproduction")
ROOTS = [
    BASE / "eval-pdip-compact-bloom-8hash-shadow",
    BASE / "eval-pdip-compact-bloom-8hash-shadow-rerun",
    BASE / "eval-pdip-compact-bloom-8hash-shadow-bounded",
    BASE / "eval-pdip-compact-bloom-8hash-shadow-tatp",
    BASE / "eval-pdip-compact-bloom-8hash-shadow-sibench",
]
ORDER = ["verilator", "kafka.final", "benchbase-tpcc2.no_security_features",
         "tomcat.dacapo-new", "benchbase-ycsb", "benchbase-twitter",
         "benchbase-voter", "benchbase-smallbank", "benchbase-tatp",
         "benchbase-sibench", "benchbase-noop"]
PFX = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."
METRICS = ["bloomVictimQueries", "bloomShadowTruePositives",
           "bloomShadowFalsePositives", "bloomHashPositionCollisions",
           "bloomHashVectorCollisions", "fecFilterAllocations",
           "fecFilterConfirmations"]

def stat_value(lines, key):
    vals = [line.split()[1] for line in lines
            if key in line and len(line.split()) > 1]
    return float(vals[-1]) if vals else float("nan")

def find_stats(workload):
    for root in ROOTS:
        for log in root.glob(f"{workload}/pdip/simpoint-*/gem5.log"):
            if b"end of SimPoint interval" in log.read_bytes():
                return log.with_name("stats.txt")
    raise FileNotFoundError(workload)

def load_baseline():
    out = {}
    with (BASE / "eval-pdip-summary-bloom/per-workload.csv").open() as f:
        for row in csv.DictReader(f):
            if row["profile"] == "baseline":
                out[row["workload"]] = float(row["ipc"])
    return out

rows = []
baseline = load_baseline()
for workload in ORDER:
    path = find_stats(workload)
    lines = path.read_text(errors="ignore").splitlines()
    row = {"workload": workload, "stats": str(path)}
    row["shadow_mode"] = (
        "bounded-65536" if any("bounded exact shadow" in line for line in lines)
        else "lifetime")
    for metric in METRICS:
        row[metric] = stat_value(lines, PFX + metric)
    row["cycles"] = stat_value(lines, "board.processor.cores1.core.numCycles")
    row["insts"] = stat_value(lines, "board.processor.cores1.core.thread_0.numInsts")
    row["tableInsertions"] = stat_value(lines, PFX + "tableInsertions")
    row["tableReplacements"] = stat_value(lines, PFX + "tableReplacements")
    row["ipc"] = row["insts"] / row["cycles"]
    row["ipc_vs_baseline"] = row["ipc"] / baseline[workload]
    row["fp_rate_queries"] = row["bloomShadowFalsePositives"] / row["bloomVictimQueries"]
    row["fp_rate_hits"] = row["bloomShadowFalsePositives"] / max(1, row["bloomShadowTruePositives"] + row["bloomShadowFalsePositives"])
    row["replacement_rate"] = row["tableReplacements"] / max(1, row["tableInsertions"])
    rows.append(row)

out_csv = BASE / "eval-pdip-compact-bloom-8hash-shadow-analysis.csv"
fields = [k for k in rows[0] if k != "stats"]
with out_csv.open("w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows({k:r[k] for k in fields} for r in rows)

def geomean(key):
    vals = [r[key] for r in rows if r[key] > 0]
    return math.exp(sum(math.log(v) for v in vals) / len(vals))

tot_q = sum(r["bloomVictimQueries"] for r in rows)
tot_tp = sum(r["bloomShadowTruePositives"] for r in rows)
tot_fp = sum(r["bloomShadowFalsePositives"] for r in rows)
print(f"CSV: {out_csv}")
print(f"totals queries={tot_q:.0f} true_positive={tot_tp:.0f} false_positive={tot_fp:.0f} "
      f"fp/query={tot_fp/tot_q:.8%} fp/hit={tot_fp/(tot_tp+tot_fp):.8%}")
ipc_geo = geomean('ipc_vs_baseline')
print(f"geomean IPC/baseline={ipc_geo:.6f}")

labels = [r["workload"].replace("benchbase-", "") for r in rows] + ["geomean/total"]
x = np.arange(len(labels))
fig, axs = plt.subplots(2, 2, figsize=(19, 10), constrained_layout=True)
panels = [
    (axs[0,0], [("queries", "#4c78a8"), ("true positives", "#59a14f"), ("false positives", "#e15759")], "Bloom observations"),
    (axs[0,1], [("bloomHashPositionCollisions", "#f28e2b"), ("bloomHashVectorCollisions", "#b07aa1")], "Hash collisions"),
    (axs[1,0], [("ipc_vs_baseline", "#4c78a8")], "Core1 IPC / baseline"),
    (axs[1,1], [("fecFilterAllocations", "#76b7b2"), ("fecFilterConfirmations", "#59a14f")], "FEC confirmation activity"),
]
for ax, series, title in panels:
    width = .72 / len(series)
    for i, (key, color) in enumerate(series):
        if key == "queries": vals = [r["bloomVictimQueries"] for r in rows]
        elif key == "true positives": vals = [r["bloomShadowTruePositives"] for r in rows]
        elif key == "false positives": vals = [r["bloomShadowFalsePositives"] for r in rows]
        else: vals = [r[key] for r in rows]
        if key == "ipc_vs_baseline": vals = vals + [ipc_geo]
        elif key in ("bloomVictimQueries", "queries", "true positives", "false positives"):
            vals = vals + [sum(vals)]
        elif key in ("fecFilterAllocations", "fecFilterConfirmations", "bloomHashPositionCollisions", "bloomHashVectorCollisions"):
            vals = vals + [sum(vals)]
        pos = x + (i-(len(series)-1)/2)*width
        bars = ax.bar(pos, vals, width, label=key.replace("bloom", ""), color=color)
        for b,v in zip(bars, vals):
            text = f"{v:.3f}" if key == "ipc_vs_baseline" else f"{v:.0f}"
            ax.text(b.get_x()+b.get_width()/2, b.get_height(), text, ha="center", va="bottom", fontsize=6, rotation=90)
    ax.set_title(title); ax.set_xticks(x, labels, rotation=42, ha="right"); ax.grid(axis="y", alpha=.25)
    ax.legend(frameon=False, fontsize=8)
axs[1,0].axhline(1, color="black", lw=.8)
fig.suptitle("PDIP compact Bloom filter: 9 lifetime + 2 bounded-shadow measurements (11 quick checkpoints)")
out_png = BASE / "eval-pdip-compact-bloom-8hash-shadow-analysis.png"
fig.savefig(out_png, dpi=220); fig.savefig(out_png.with_suffix(".pdf"))
print(f"Figure: {out_png}")

# Query volume obscures the rare false-positive bars in the overview. Keep a
# dedicated magnified figure for the two error and capacity-pressure metrics.
fig2, axs2 = plt.subplots(1, 3, figsize=(18, 5.5), constrained_layout=True)
detail = [
    ("bloomShadowFalsePositives", "False positives (count)", "#e15759", lambda v: f"{v:.0f}"),
    ("fp_rate_hits", "False positives / Bloom hits (%)", "#e15759", lambda v: f"{100*v:.3f}"),
    ("replacement_rate", "Main-table replacements / insertions (%)", "#f28e2b", lambda v: f"{100*v:.1f}"),
]
for ax, (key, title, color, fmt) in zip(axs2, detail):
    vals = [r[key] * (100 if key in ("fp_rate_hits", "replacement_rate") else 1) for r in rows]
    bars = ax.bar(np.arange(len(rows)), vals, color=color)
    for bar, val in zip(bars, vals):
        ax.text(bar.get_x()+bar.get_width()/2, val, fmt(val / 100 if key in ("fp_rate_hits", "replacement_rate") else val),
                ha="center", va="bottom", fontsize=7, rotation=90)
    ax.set_title(title); ax.set_xticks(np.arange(len(rows)), labels[:-1], rotation=42, ha="right"); ax.grid(axis="y", alpha=.25)
fig2.suptitle("PDIP compact Bloom: false-positive detail and main-table pressure")
detail_png = BASE / "eval-pdip-compact-bloom-8hash-shadow-fp-detail.png"
fig2.savefig(detail_png, dpi=220); fig2.savefig(detail_png.with_suffix(".pdf"))
print(f"Detail figure: {detail_png}")
