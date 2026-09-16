#!/usr/bin/env python3
import csv
import re
from pathlib import Path

import matplotlib.pyplot as plt

ROOT = Path("results/prefetch_reproduction/03_diagnostics/fdip-quick-candidate-breakdown")
OUT = ROOT / "fdip-candidate-breakdown"
FIELDS = ("oneShotCandidates", "balancedCandidates", "biasedCandidates")

def read_last_core1(stats):
    values = {}
    pattern = re.compile(r"l1icaches1\.prefetcher\.prefetchers\.(\w+)\s+(\d+)")
    for line in stats.read_text(errors="replace").splitlines():
        m = pattern.search(line)
        if m and m.group(1) in FIELDS:
            values[m.group(1)] = int(m.group(2))
    return values

rows = []
for stats in sorted(ROOT.glob("*/fdip/simpoint-*/stats.txt")):
    if "End Simulation Statistics" not in stats.read_text(errors="replace"):
        continue
    vals = read_last_core1(stats)
    if len(vals) == len(FIELDS):
        rows.append({"workload": stats.parts[-4], **vals})

rows.sort(key=lambda r: r["workload"])
total = {f: sum(r[f] for r in rows) for f in FIELDS}
csv_path = OUT.with_suffix(".csv")
with csv_path.open("w", newline="") as fp:
    writer = csv.DictWriter(fp, fieldnames=("workload", *FIELDS))
    writer.writeheader()
    writer.writerows(rows)
    writer.writerow({"workload": "Overall", **total})

labels = [r["workload"] for r in rows] + ["Overall"]
x = range(len(labels))
bottom = [0] * len(labels)
fig, ax = plt.subplots(figsize=(12, 5.5))
colors = ("#4c78a8", "#f58518", "#54a24b")
names = ("One-shot candidate", "Second observation", "Repeated candidate")
for field, color, name in zip(FIELDS, colors, names):
    vals = [r[field] for r in rows] + [total[field]]
    ax.bar(x, vals, bottom=bottom, color=color, label=name)
    bottom = [a + b for a, b in zip(bottom, vals)]
ax.set_xticks(list(x), labels, rotation=35, ha="right")
ax.set_ylabel("FTQ candidate observations")
ax.set_title("FDIP candidate-line observation breakdown (core1)")
ax.legend(frameon=False, ncol=3)
fig.tight_layout()
fig.savefig(OUT.with_suffix(".png"), dpi=220)
fig.savefig(OUT.with_suffix(".pdf"))
print(f"wrote {csv_path}, {len(rows)} workloads")
