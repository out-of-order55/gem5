#!/usr/bin/env python3
"""Compare fully accepted repaired and pre-repair PDIP pairs without simulation."""

import argparse
import csv
import json
from pathlib import Path

from analyze_pdip_virtual_pair import comparable, require, stats_blocks


CPU = "board.processor.cores1.core."
IC = "board.cache_hierarchy.l1icaches1."
PD = IC + "prefetcher.prefetchers1."
FD = IC + "prefetcher.prefetchers0."
L2 = "board.cache_hierarchy.l2caches1."
METRICS = {
    "instructions": CPU + "thread_0.numInsts",
    "cycles": CPU + "numCycles",
    "icache_stall": CPU + "fetchStats0.icacheStallCycles",
    "l1i_misses": IC + "demandMisses::total",
    "pdip_timely": PD + "prefetchMetricsV2.timelyUseful",
    "fdip_timely": FD + "prefetchMetricsV2.timelyUseful",
    "all_timely": IC + "prefetcher.prefetchMetricsV2.timelyUseful",
    "pdip_late": PD + "prefetchMetricsV2.lateUseful",
    "pdip_unused": PD + "prefetchMetricsV2.unused",
    "pdip_training_events": PD + "trainingEvents",
    "local_replacements": PD + "virtualMetadata.localReplacements",
    "dirty_evictions": PD + "virtualMetadata.dirtyEvictions",
    "restore_hits": PD + "virtualMetadata.restores",
    "restore_misses": PD + "virtualMetadata.restoreMisses",
    "restore_ticks": PD + "virtualMetadata.restoreTicks",
    "request_full": PD + "virtualMetadata.requestFull",
    "metadata_reads": L2 + "pdipMetadata.reads",
    "metadata_hits": L2 + "pdipMetadata.hits",
    "metadata_writes": L2 + "pdipMetadata.writes",
    "l2_inst_accesses": L2 + "demandAccesses::processor.cores1.core.inst",
    "l2_inst_misses": L2 + "demandMisses::processor.cores1.core.inst",
    "l2_data_misses": L2 + "demandMisses::processor.cores1.core.data",
    "l2_fdip_misses": L2 + "demandMisses::cache_hierarchy.l1icaches1.prefetcher.prefetchers0",
    "l2_total_misses": L2 + "demandMisses::total",
}


def write_csv(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    rows, data, configs, manifests = [], {}, {}, {}
    for version, root in (("before", args.reference.resolve()), ("repaired", args.root.resolve())):
        manifest = json.loads((root / "manifest.json").read_text())
        accepted = json.loads((root / "analysis/validation.json").read_text())
        require(accepted["accepted"] == accepted["total"] == 2 * len(manifest["workloads"]),
                "both matrices must be fully accepted")
        manifests[version] = manifest
        data[version], configs[version] = {}, {}
        for entry in manifest["runs"]:
            run = Path(entry["run_output"])
            stats = stats_blocks(run / "stats.txt")[-1]
            board = json.loads((run / "config.json").read_text())["board"]
            core = board["processor"]["cores"][1]["core"]
            hierarchy = board["cache_hierarchy"]
            workload, arm = entry["workload"], entry["arm"]
            config = dict(prefetcher=hierarchy["l1icaches"][1]["prefetcher"],
                          mmu=core["mmu"], branchPred=core["branchPred"],
                          l2=hierarchy["l2caches"][1], clock=board["clk_domain"])
            configs[version].setdefault(workload, {})[arm] = comparable(config)
            row = dict(version=version, workload=workload, arm=arm,
                       **{name: stats[key] for name, key in METRICS.items()})
            row["ipc"] = row["instructions"] / row["cycles"]
            row["l1i_avg_miss_cycles"] = stats[IC + "demandAvgMissLatency::total"] / board["clk_domain"]["clock"][0]
            row["l2_inst_miss_rate_percent"] = 100 * row["l2_inst_misses"] / row["l2_inst_accesses"]
            completions = row["restore_hits"] + row["restore_misses"]
            row["restore_mean_cycles"] = row["restore_ticks"] / board["clk_domain"]["clock"][0] / completions if completions else 0
            rows.append(row)
            data[version].setdefault(workload, {})[arm] = row
    require(manifests["before"]["workloads"] == manifests["repaired"]["workloads"], "scope changed")
    require(configs["before"] == configs["repaired"], "configured controls changed")
    comparisons = []
    for workload in sorted(data["repaired"]):
        before, repaired = data["before"][workload], data["repaired"][workload]
        row = dict(workload=workload,
                   ordinary_instructions_identical=before["pdip"]["instructions"] == repaired["pdip"]["instructions"],
                   ordinary_cycles_identical=before["pdip"]["cycles"] == repaired["pdip"]["cycles"],
                   old_virtual_vs_ordinary_percent=100 * (before["virtual-pdip"]["ipc"] / before["pdip"]["ipc"] - 1),
                   repaired_virtual_vs_ordinary_percent=100 * (repaired["virtual-pdip"]["ipc"] / repaired["pdip"]["ipc"] - 1))
        for metric in list(METRICS) + ["ipc", "l1i_avg_miss_cycles", "restore_mean_cycles"]:
            old, new = before["virtual-pdip"][metric], repaired["virtual-pdip"][metric]
            row[metric + "_before"] = old
            row[metric + "_repaired"] = new
            row[metric + "_delta"] = new - old
            row[metric + "_change_percent"] = 100 * (new / old - 1) if old else ""
        comparisons.append(row)
    out = args.out or args.root / "analysis/repair-comparison"
    out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "counters.csv", rows)
    write_csv(out / "changes.csv", comparisons)
    (out / "definitions.json").write_text(json.dumps(dict(
        source_stats=METRICS, gates="both complete accepted matrices; identical scope and compared configured controls",
        limits="Different frozen binary hashes; two repairs combined. Ordinary repeat checked explicitly. No independent NRU/dirty causal shares. No historical raw-VA normalization. Event counters not exclusive CPU stall attribution."
    ), indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    labels = [r["workload"].replace("benchbase-", "") for r in comparisons]
    fig, axes = plt.subplots(2, 2, figsize=(10, 7))
    for ax, metric, title in zip(axes.flat,
            ("local_replacements", "dirty_evictions", "metadata_reads", "l2_total_misses"),
            ("Local metadata replacements", "Dirty evictions", "Metadata logical reads", "L2 misses (all requestors)")):
        for offset, version, label in ((-0.19, "before", "Before repair"), (0.19, "repaired", "Repaired")):
            ax.bar([i + offset for i in range(len(labels))],
                   [r[metric + "_" + version] for r in comparisons], width=0.38, label=label)
        ax.set_xticks(range(len(labels)), labels)
        ax.set_title(title)
        ax.set_ylabel("Count")
        ax.legend(fontsize=8)
    fig.suptitle("Virtual PDIP before/after two repairs: matched 1M + 10M scope")
    fig.tight_layout()
    for suffix in ("png", "pdf"):
        fig.savefig(out / ("repair-comparison." + suffix), dpi=160)
    plt.close(fig)
    print(json.dumps(dict(gates="passed", workloads=len(comparisons), output=str(out))))


if __name__ == "__main__":
    main()
