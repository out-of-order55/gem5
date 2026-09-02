#!/usr/bin/env python3
"""Plot EIP FEC stalls against the matching FDIP quick-point runs."""
from pathlib import Path
import csv
import math

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

EIP_ROOT = Path("results/eip-aligned-quick-fec-stall")
BASE_ROOT = Path("results/fig12-quick-fec-stall-commit-eip-new")
OUT = EIP_ROOT

def final_stats(path):
    blocks, current = [], {}
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("---------- Begin Simulation Statistics"):
            current = {}
        elif line.startswith("---------- End Simulation Statistics"):
            if current:
                blocks.append(current)
        else:
            fields = line.split()
            if len(fields) >= 2:
                try:
                    current[fields[0]] = float(fields[1])
                except ValueError:
                    pass
    return blocks[-1]

def metric(stats, suffix):
    return sum(value for key, value in stats.items() if key.endswith(suffix))

rows = []
pdip_rows = {}
pdip_csv = BASE_ROOT / "fec-stall-reduction.csv"
if pdip_csv.is_file():
    with pdip_csv.open(newline="") as handle:
        for row in csv.DictReader(handle):
            if row.get("workload") and row["workload"] != "geomean":
                pdip_rows[row["workload"]] = float(row["pdip44_fec_stalls"])
for path in sorted(EIP_ROOT.glob("*/eip/simpoint-*/stats.txt")):
    workload, simpoint = path.parts[-4], path.parts[-2]
    eip = metric(final_stats(path), "prefetchers2.decodeStallEvents")
    fdip_path = BASE_ROOT / workload / "fdip" / simpoint / "stats.txt"
    # The monitor-only PDIP object is prefetchers1 in the FDIP configuration.
    fdip = metric(final_stats(fdip_path), "prefetchers1.decodeStallEvents")
    pdip = pdip_rows.get(workload, float("nan"))
    rows.append((workload, eip, fdip, pdip, 100.0 * (fdip - eip) / fdip))

with (OUT / "latest-eip-fec-stall.csv").open("w", newline="") as handle:
    writer = csv.writer(handle)
    writer.writerow(("workload", "eip_fec_stalls", "pdip_fec_stalls",
                     "fdip_fec_stalls", "eip_reduction_pct", "pdip_reduction_pct"))
    writer.writerows((w, e, p, f, 100*(f-e)/f, 100*(f-p)/f)
                      for w, e, f, p, _ in rows)

with (OUT / "latest-eip-fec-stall-reduction.csv").open("w", newline="") as handle:
    writer = csv.writer(handle)
    writer.writerow(("workload", "pdip_reduced_stalls", "eip_reduced_stalls"))
    writer.writerows((w, f - p, f - e) for w, e, f, p, _ in rows)

labels = [row[0].replace("benchbase-", "") for row in rows]
x = list(range(len(rows)))
width = 0.25
fig, ax = plt.subplots(figsize=(9.2, 4.3))
ax.bar([i - width for i in x], [r[2] / 1e6 for r in rows], width,
       label="FDIP", color="#4c78a8")
ax.bar(x, [r[3] / 1e6 for r in rows], width,
       label="PDIP", color="#f58518")
ax.bar([i + width for i in x], [r[1] / 1e6 for r in rows], width,
       label="EIP (latest)", color="#e377c2")
ax.set_ylabel("FEC stalls (million cycles)")
ax.set_xticks(x, labels, rotation=35, ha="right")
ax.grid(axis="y", alpha=0.3)
ax.set_axisbelow(True)
ax.legend(frameon=False, ncol=2, loc="upper right")
fig.tight_layout()
fig.savefig(OUT / "latest-eip-fec-stall.png", dpi=220)
fig.savefig(OUT / "latest-eip-fec-stall.pdf")
plt.close(fig)

fig, ax = plt.subplots(figsize=(9.2, 4.3))
ax.bar([i - width / 2 for i in x], [(r[2] - r[3]) / 1e6 for r in rows],
       width, label="PDIP", color="#f58518")
ax.bar([i + width / 2 for i in x], [(r[2] - r[1]) / 1e6 for r in rows],
       width, label="EIP (latest)", color="#e377c2")
ax.set_ylabel("FEC stalls reduced (million cycles)")
ax.set_xticks(x, labels, rotation=35, ha="right")
ax.axhline(0, color="black", linewidth=0.7)
ax.grid(axis="y", alpha=0.3)
ax.set_axisbelow(True)
ax.legend(frameon=False, ncol=2, loc="upper right")
fig.tight_layout()
fig.savefig(OUT / "latest-eip-fec-stall-reduction.png", dpi=220)
fig.savefig(OUT / "latest-eip-fec-stall-reduction.pdf")
plt.close(fig)

# Plot current/original FEC-stall ratios and include the workload geometric mean.
geo_eip = 100.0 * (1.0 - math.prod(row[1] / row[2] for row in rows) **
                    (1.0 / len(rows)))
geo_pdip = 100.0 * (1.0 - math.prod(row[3] / row[2] for row in rows) **
                     (1.0 / len(rows)))
ratio_rows = [(w, 100.0 * p / f, 100.0 * e / f)
              for w, e, f, p, _ in rows]
geo_pdip_ratio = 100.0 - geo_pdip
geo_eip_ratio = 100.0 - geo_eip
ratio_rows.append(("geomean", geo_pdip_ratio, geo_eip_ratio))
with (OUT / "latest-eip-fec-stall-ratio.csv").open("w", newline="") as handle:
    writer = csv.writer(handle)
    writer.writerow(("workload", "pdip_current_over_original_pct",
                     "eip_current_over_original_pct"))
    writer.writerows(ratio_rows)

ratio_labels = [w.replace("benchbase-", "") for w, _, _ in ratio_rows]
rx = list(range(len(ratio_rows)))
fig, ax = plt.subplots(figsize=(9.2, 4.3))
ax.bar([i - width / 2 for i in rx], [p for _, p, _ in ratio_rows], width,
       label="PDIP", color="#f58518")
ax.bar([i + width / 2 for i in rx], [e for _, _, e in ratio_rows], width,
       label="EIP (latest)", color="#e377c2")
ax.set_ylabel("Current / original FEC stalls (%)")
ax.set_xticks(rx, ratio_labels, rotation=35, ha="right")
ax.axhline(0, color="black", linewidth=0.7)
ax.grid(axis="y", alpha=0.3)
ax.set_axisbelow(True)
ax.legend(frameon=False, ncol=2, loc="upper right")
fig.tight_layout()
fig.savefig(OUT / "latest-eip-fec-stall-ratio.png", dpi=220)
fig.savefig(OUT / "latest-eip-fec-stall-ratio.pdf")
plt.close(fig)

total_eip = sum(row[1] for row in rows)
total_fdip = sum(row[2] for row in rows)
total_pdip = sum(row[3] for row in rows)
geo_eip = 100.0 * (1.0 - math.prod(row[1] / row[2] for row in rows) ** (1.0 / len(rows)))
geo_pdip = 100.0 * (1.0 - math.prod(row[3] / row[2] for row in rows) ** (1.0 / len(rows)))
print(f"rows={len(rows)} fdip={total_fdip:.0f} pdip={total_pdip:.0f} eip={total_eip:.0f} "
      f"pdip_total_reduction={100*(total_fdip-total_pdip)/total_fdip:.4f}% "
      f"eip_total_reduction={100*(total_fdip-total_eip)/total_fdip:.4f}% "
      f"pdip_geomean={geo_pdip:.4f}% eip_geomean={geo_eip:.4f}%")
