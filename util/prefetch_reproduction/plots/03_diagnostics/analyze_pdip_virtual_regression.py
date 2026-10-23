#!/usr/bin/env python3
"""Read an accepted matched matrix; diagnose virtualization without rerunning gem5."""

import argparse
import csv
import json
from pathlib import Path

from analyze_pdip_virtual_pair import require, stats_blocks


CPU = "board.processor.cores1.core."
IC = "board.cache_hierarchy.l1icaches1."
L2 = "board.cache_hierarchy.l2caches1."
ALL = IC + "prefetcher.prefetchMetricsV2."
PD = IC + "prefetcher.prefetchers1."
MD = PD + "virtualMetadata."
METRICS = {
    "cycles": CPU + "numCycles",
    "icache_stall_cycles": CPU + "fetchStats0.icacheStallCycles",
    "branch_mispredicted": CPU + "branchPred.mispredicted_0::total",
    "local_capacity": PD + "tableEntryCapacityAtDump",
    "predictor_hits": PD + "predictorHits",
    "pdip_dequeued": PD + "prefetchMetricsV2.dequeued",
    "pdip_accepted": PD + "prefetchMetricsV2.accepted",
    "pdip_timely": PD + "prefetchMetricsV2.timelyUseful",
    "pdip_late": PD + "prefetchMetricsV2.lateUseful",
    "pdip_unused": PD + "prefetchMetricsV2.unused",
    "pdip_accuracy": PD + "prefetchMetricsV2.accuracy",
    "all_timely": ALL + "timelyUseful",
    "all_late": ALL + "lateUseful",
    "all_demand_miss_episodes": ALL + "demandMissEpisodes",
    "all_timely_coverage": ALL + "timelyCoverage",
    "l1i_demand_misses": IC + "demandMisses::total",
    "l1i_new_demand_mshrs": IC + "demandMshrMisses::total",
    "l1i_avg_miss_ticks": IC + "demandAvgMissLatency::total",
    "l2_misses_all_requestors": L2 + "demandMisses::total",
    "l2_inst_misses": L2 + "demandMisses::processor.cores1.core.inst",
    "l2_data_misses": L2 + "demandMisses::processor.cores1.core.data",
    "l2_fdip_misses": L2 + "demandMisses::cache_hierarchy.l1icaches1.prefetcher.prefetchers0",
    "l2_pdip_misses": L2 + "demandMisses::cache_hierarchy.l1icaches1.prefetcher.prefetchers1",
    "metadata_reads": L2 + "pdipMetadata.reads",
    "metadata_hits": L2 + "pdipMetadata.hits",
    "metadata_misses": L2 + "pdipMetadata.misses",
    "metadata_evictions": L2 + "pdipMetadata.evictions",
    "metadata_priority_waits": L2 + "pdipMetadata.normalPriorityWaits",
    "metadata_fallbacks": MD + "fallbacks",
    "metadata_fill_requests": MD + "fillRequests",
    "metadata_early_hits": MD + "earlyHits",
    "metadata_local_replacements": MD + "localReplacements",
    "metadata_request_full": MD + "requestFull",
    "metadata_stale_feedback": MD + "staleFeedback",
    "metadata_restore_ticks": MD + "restoreTicks",
    "metadata_restore_hits": MD + "restores",
    "metadata_restore_misses": MD + "restoreMisses",
    "confidence_increments": PD + "targetEncodingConfidenceIncrements",
    "confidence_decrements": PD + "targetEncodingConfidenceDecrements",
}


def write_csv(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    out = args.out or root / "analysis/regression"
    accepted = json.loads((root / "analysis/validation.json").read_text())
    manifest = json.loads((root / "manifest.json").read_text())
    expected_pairs = len(manifest["workloads"])
    expected_runs = 2 * expected_pairs
    require(accepted["accepted"] == accepted["total"] == expected_runs, "matrix not accepted")
    speedups = {row["workload"]: row for row in accepted["performance"]}
    rows, pairs = [], {}
    for entry in manifest["runs"]:
        run = Path(entry["run_output"])
        exit_record = json.loads((run / "exit.json").read_text())
        require(exit_record["exit_code"] == 0 and exit_record["complete"], "incomplete run")
        require((run / "gem5.log").read_text().count("end of SimPoint interval") == 1, "bad marker")
        config = json.loads((run / "config.json").read_text())["board"]
        clock = config["clk_domain"]["clock"][0]
        require(config["cache_hierarchy"]["l2caches"][1]["clk_domain"] == "board.clk_domain", "L2 clock differs")
        require(config["processor"]["cores"][1]["core"]["clk_domain"] == "board.clk_domain", "CPU clock differs")
        stats = stats_blocks(run / "stats.txt")[-1]
        row = dict(workload=entry["workload"], sid=entry["sid"], arm=entry["arm"])
        for name, key in METRICS.items():
            # gem5 omits zero/unobserved requestor vector subnames.
            row[name] = stats.get(key, 0) if "demandMisses::" in key and not key.endswith("::total") else stats[key]
        requestor_misses = sum(value for key, value in stats.items()
                               if key.startswith(L2 + "demandMisses::") and not key.endswith("::total"))
        require(requestor_misses == row["l2_misses_all_requestors"], "L2 requestor closure")
        require(row["metadata_reads"] == row["metadata_hits"] + row["metadata_misses"], "read closure")
        for prefix in (IC + "prefetcher.", PD):
            metric = prefix + "prefetchMetricsV2."
            require(stats[metric + "accepted"] == sum(stats[metric + key] for key in
                    ("timelyUseful", "lateUseful", "unused", "otherClosed", "unknown", "pending")), "outcome closure")
        row["l1i_avg_miss_cycles"] = row["l1i_avg_miss_ticks"] / clock
        reads = row["metadata_reads"]
        completions = row["metadata_restore_hits"] + row["metadata_restore_misses"]
        row["metadata_hit_percent"] = 100 * row["metadata_hits"] / reads if reads else 0
        row["metadata_restore_mean_cycles"] = row["metadata_restore_ticks"] / clock / completions if completions else 0
        rows.append(row)
        pairs.setdefault(row["workload"], {})[row["arm"]] = row
    require(len(rows) == expected_runs and len(pairs) == expected_pairs, "wrong scope")
    changes = []
    for workload, pair in pairs.items():
        require(set(pair) == {"pdip", "virtual-pdip"}, "unpaired workload")
        base, virtual = pair["pdip"], pair["virtual-pdip"]
        change = dict(workload=workload, ipc_change_percent=speedups[workload]["change_percent"])
        for key in METRICS:
            change[key + "_delta"] = virtual[key] - base[key]
            change[key + "_change_percent"] = 100 * (virtual[key] / base[key] - 1) if base[key] else ""
        changes.append(change)
    out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "counters.csv", rows)
    write_csv(out / "changes.csv", changes)
    (out / "definitions.json").write_text(json.dumps(dict(
        stats_block="last complete block; target core1; 1M warmup + 10M ROI",
        source_stats=METRICS, gates=f"{expected_runs} accepted runs; markers; read closure; L2 requestor closure; Multi/PDIP outcome closure",
        limits=["Association and source-path diagnosis, not causal attribution by ablation.",
                "L2 demandMisses includes FDIP/PDIP requests; requestors are listed separately.",
                "Absent L2 requestor vector subnames are zero; sum checked against vector total.",
                "Metadata restore mean includes hits/misses, queue/service; intervals can straddle reset.",
                "requestFull counts operations at multiple limits, not unique lost prefetches.",
                "staleFeedback is generation rejection, not proof all rejected feedback should apply.",
                "Virtual predictor misses return before tableLookups/predictorMisses; hit rates are incomparable.",
                "Metadata read counts and bytes are not physical line traffic or CPU stall cycles."]), indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    labels = [w.replace("benchbase-", "").replace(".no_security_features", "").replace(".dacapo-new", "").replace(".final", "") for w in pairs]
    fig, axes = plt.subplots(3, 1, figsize=(11, 8), sharex=True)
    for ax, key, ylabel in zip(axes, ("pdip_timely_change_percent", "l2_misses_all_requestors_change_percent", "icache_stall_cycles_change_percent"),
                               ("PDIP timely useful change (%)", "L2 misses, all requestors change (%)", "I-cache stall cycles change (%)")):
        ax.bar(labels, [row[key] for row in changes], color="#386cb0")
        ax.axhline(0, color="black", linewidth=0.7)
        ax.set_ylabel(ylabel)
    axes[-1].tick_params(axis="x", labelrotation=35)
    fig.suptitle("Virtual PDIP vs matched PDIP: observed changes, 1M + 10M")
    fig.tight_layout()
    for suffix in ("png", "pdf"):
        fig.savefig(out / ("diagnosis." + suffix), dpi=160)
    plt.close(fig)
    print(json.dumps(dict(runs=len(rows), workloads=len(pairs), gates="passed", output=str(out))))


if __name__ == "__main__":
    main()
