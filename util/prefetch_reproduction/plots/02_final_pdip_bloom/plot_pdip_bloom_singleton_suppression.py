#!/usr/bin/env python3
"""Plot exact singleton suppression for the tiered PDIP Bloom filter."""

import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


ROOT = Path("results/prefetch_reproduction/02_final_pdip_bloom/pdip-tiered-bloom-singleton-2048-v2")
INPUT = ROOT / "bloom-singleton-suppression.csv"
OUTPUT = ROOT / "bloom-singleton-suppression"


def label(workload):
    return workload.replace("benchbase-", "").replace(".no_security_features", "")


with INPUT.open(newline="") as stream:
    rows = list(csv.DictReader(stream))

total = next(row for row in rows if row["workload"] == "TOTAL")
rows = [row for row in rows if row["workload"] != "TOTAL"]
labels = [label(row["workload"]) for row in rows] + ["total"]
rates = [float(row["suppressed_singleton_pct"]) for row in rows]
rates.append(float(total["suppressed_singleton_pct"]))
suppressed = [int(row["bloomSuppressedSingletons"]) for row in rows]
suppressed.append(int(total["bloomSuppressedSingletons"]))
singleton = [int(row["bloomCorrelationOneEvent"]) for row in rows]
singleton.append(int(total["bloomCorrelationOneEvent"]))
admitted = [all_events - dropped for all_events, dropped in zip(singleton, suppressed)]
x = np.arange(len(labels))

fig, (rate_ax, count_ax) = plt.subplots(2, 1, figsize=(16, 10), constrained_layout=True)
colors = ["#4e79a7"] * len(rows) + ["#e15759"]
bars = rate_ax.bar(x, rates, color=colors, width=0.72)
rate_ax.set_ylim(94, 100.25)
rate_ax.set_ylabel("Suppressed singleton correlations (%)")
rate_ax.set_title("PDIP tiered Bloom: singleton FEC correlation suppression")
rate_ax.set_xticks(x, labels, rotation=35, ha="right")
rate_ax.grid(axis="y", alpha=0.25)
for bar, rate in zip(bars, rates):
    rate_ax.text(bar.get_x() + bar.get_width() / 2, rate + 0.06, f"{rate:.2f}%",
                 ha="center", va="bottom", fontsize=8, rotation=90)

count_ax.bar(x, suppressed, color="#59a14f", label="suppressed")
count_ax.bar(x, admitted, bottom=suppressed, color="#bab0ac", label="not suppressed")
count_ax.set_ylabel("Singleton FEC correlations")
count_ax.set_xticks(x, labels, rotation=35, ha="right")
count_ax.grid(axis="y", alpha=0.25)
count_ax.legend(frameon=False, ncol=2)
for index, (drop, all_events) in enumerate(zip(suppressed, singleton)):
    count_ax.text(index, all_events, f"{drop:,}/{all_events:,}", ha="center",
                  va="bottom", fontsize=7, rotation=90)

fig.savefig(OUTPUT.with_suffix(".png"), dpi=220)
fig.savefig(OUTPUT.with_suffix(".pdf"))
print(OUTPUT.with_suffix(".png"))
