#!/usr/bin/env python3
"""Summarize exact lifetime singleton suppression by PDIP's Bloom path."""

import csv
import re
from pathlib import Path


ROOT = Path("results/prefetch_reproduction/02_final_pdip_bloom/pdip-tiered-bloom-singleton-2048-v2")
PREFIX = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."
FIELDS = (
    "bloomCorrelationOneEvent",
    "bloomSuppressedSingletons",
    "bloomAdmittedSingletons",
    "fecFilterAllocations",
    "fecFilterConfirmations",
    "bloomVictimConfirmations",
)


def stat(path, field):
    pattern = re.compile(r"^" + re.escape(PREFIX + field) + r"\s+([0-9]+)", re.M)
    values = pattern.findall(path.read_text(errors="ignore"))
    if not values:
        raise ValueError(f"missing {field}: {path}")
    return int(values[-1])


rows = []
for log in sorted(ROOT.glob("*/pdip/simpoint-*/gem5.log")):
    if "end of SimPoint interval" not in log.read_text(errors="ignore"):
        continue
    stats = log.with_name("stats.txt")
    row = {"workload": log.parents[2].name, "simpoint": log.parent.name}
    row.update({field: stat(stats, field) for field in FIELDS})
    singleton_total = row["bloomCorrelationOneEvent"]
    row["suppressed_singleton_pct"] = (
        100 * row["bloomSuppressedSingletons"] / singleton_total
        if singleton_total else 0.0
    )
    row["admitted_singleton_pct"] = (
        100 * row["bloomAdmittedSingletons"] / singleton_total
        if singleton_total else 0.0
    )
    rows.append(row)

if not rows:
    raise SystemExit(f"no completed SimPoint interval below {ROOT}")

total = {field: sum(row[field] for row in rows) for field in FIELDS}
total["workload"] = "TOTAL"
total["simpoint"] = "-"
singleton_total = total["bloomCorrelationOneEvent"]
total["suppressed_singleton_pct"] = (
    100 * total["bloomSuppressedSingletons"] / singleton_total if singleton_total else 0.0
)
total["admitted_singleton_pct"] = (
    100 * total["bloomAdmittedSingletons"] / singleton_total if singleton_total else 0.0
)
rows.append(total)

output = ROOT / "bloom-singleton-suppression.csv"
columns = tuple(rows[0])
with output.open("w", newline="") as stream:
    writer = csv.DictWriter(stream, fieldnames=columns)
    writer.writeheader()
    writer.writerows(rows)

print(output)
print(
    "completed=%d singleton=%d suppressed=%d (%.4f%%) admitted=%d (%.4f%%)"
    % (
        len(rows) - 1,
        total["bloomCorrelationOneEvent"],
        total["bloomSuppressedSingletons"],
        total["suppressed_singleton_pct"],
        total["bloomAdmittedSingletons"],
        total["admitted_singleton_pct"],
    )
)
