#!/usr/bin/env python3
"""Tabulate restore pressure from an accepted matched PDIP measurement.

requestFull combines several operations. It must not be interpreted as a
training-drop count. Metadata misses are logical metadata reads, not DRAM
requests. No performance causality or cross-workload aggregate is computed.
"""
import argparse
import csv
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    root, out = args.root.resolve(), args.out.resolve()
    validation = json.loads((root / "analysis/validation.json").read_text())
    if not (validation["accepted"] == validation["total"] > 0):
        raise ValueError("measurement has not passed its full acceptance gate")
    with (root / "analysis/regression/counters.csv").open() as handle:
        source = list(csv.DictReader(handle))
    pairs = {}
    for row in source:
        key = (row["workload"], row["sid"])
        if row["arm"] in pairs.setdefault(key, {}):
            raise ValueError("duplicate arm")
        pairs[key][row["arm"]] = row
    if len(source) != validation["total"]:
        raise ValueError("analysis scope differs from accepted measurement")
    rows = []
    for (workload, sid), pair in sorted(pairs.items()):
        if set(pair) != {"pdip", "virtual-pdip"}:
            raise ValueError("incomplete pair")
        base, virtual = pair["pdip"], pair["virtual-pdip"]
        value = lambda name: float(virtual[name])
        if value("metadata_reads") != value("metadata_hits") + value("metadata_misses"):
            raise ValueError("metadata read closure failed")
        rows.append({"workload": workload, "sid": sid,
                     "metadata_reads": int(value("metadata_reads")),
                     "metadata_hits": int(value("metadata_hits")),
                     "metadata_misses": int(value("metadata_misses")),
                     "metadata_miss_percent": 100*value("metadata_misses")/value("metadata_reads"),
                     "mixed_request_full": int(value("metadata_request_full")),
                     "restore_mean_cycles": value("metadata_restore_mean_cycles"),
                     "base_pdip_timely": int(float(base["pdip_timely"])),
                     "virtual_pdip_timely": int(value("pdip_timely")),
                     "pdip_timely_change_percent": 100*(value("pdip_timely")/float(base["pdip_timely"])-1)})
    out.mkdir(parents=True, exist_ok=False)
    with (out / "pressure.csv").open("w") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    (out / "definitions.json").write_text(json.dumps({
        "measurement": str(root), "source": "analysis/regression/counters.csv",
        "stats_block": "last complete ROI block selected by original analyzer",
        "metadata_instance": "board.cache_hierarchy.l2caches1.pdipMetadata",
        "request_full_instance": "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.virtualMetadata.requestFull",
        "limitations": ["requestFull is not a training-drop count",
                        "metadata reads are not DRAM requests",
                        "no IPC causality quantified", "no cross-workload aggregation"]
    }, indent=2)+"\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 2, figsize=(10, 4))
    labels = [r["workload"].removeprefix("benchbase-") for r in rows]
    for ax, field, title in zip(axes,
        ["metadata_miss_percent", "mixed_request_full"],
        ["Logical metadata read miss (%)", "Queue-limit events (mixed operations)"]):
        bars = ax.bar(labels, [r[field] for r in rows])
        ax.set_title(title)
        ax.bar_label(bars, fmt="%.2f" if field.endswith("percent") else "%.0f")
        ax.set_ylim(0, max(r[field] for r in rows)*1.18)
    fig.suptitle("Restore pressure: observations, not a causal attribution")
    fig.tight_layout()
    for suffix in ["png", "pdf"]:
        fig.savefig(out/f"pressure.{suffix}", dpi=160)
    plt.close(fig)
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
