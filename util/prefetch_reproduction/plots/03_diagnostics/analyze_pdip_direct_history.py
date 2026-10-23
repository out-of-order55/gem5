#!/usr/bin/env python3
"""Compare accepted direct512 results with the earlier virtual64 observations.

Fresh ordinary PDIP is the denominator. Old results are historical context,
not an ablation of direct issue versus local capacity.
"""
import argparse
import csv
import json
import math
from pathlib import Path

from analyze_pdip_virtual_pair import require, stats_blocks

CORE = "board.processor.cores1.core."
IC = "board.cache_hierarchy.l1icaches1."
PD = IC + "prefetcher.prefetchers1."
FD = IC + "prefetcher.prefetchers0."
ALL = IC + "prefetcher."
L2 = "board.cache_hierarchy.l2caches1."
DIRECT = ("directResponses", "directHits", "directMisses", "directIssued",
          "directSquashed", "directContextChanged", "directWithoutFtq", "directPackets", "directFills")


def write_csv(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def load(root, scope):
    accepted = json.loads((root / "analysis/validation.json").read_text())
    manifest = json.loads((root / "manifest.json").read_text())
    require(accepted["accepted"] == accepted["total"] == len(manifest["runs"]), "not accepted")
    rows = {}
    for entry in manifest["runs"]:
        if entry["workload"] not in scope:
            continue
        run = Path(entry["run_output"])
        stats = stats_blocks(run / "stats.txt")[-1]
        config = json.loads((run / "config.json").read_text())["board"]
        require(config["processor"]["cores"][1]["core"]["path"] == CORE[:-1], "wrong core")
        clock = config["clk_domain"]["clock"][0]
        row = dict(workload=entry["workload"], arm=entry["arm"],
                   instructions=stats[CORE + "thread_0.numInsts"], cycles=stats[CORE + "numCycles"])
        row["ipc"] = row["instructions"] / row["cycles"]
        row["icache_stall_cycles"] = stats[CORE + "fetchStats0.icacheStallCycles"]
        row["l1i_avg_miss_cycles"] = stats[IC + "demandAvgMissLatency::total"] / clock
        row["l1i_misses"] = stats[IC + "demandMisses::total"]
        for owner, prefix in (("pdip", PD), ("fdip", FD), ("all", ALL)):
            for key in ("accepted", "timelyUseful", "lateUseful", "unused", "accuracy", "timelyCoverage"):
                row[owner + "_" + key] = stats[prefix + "prefetchMetricsV2." + key]
        row["local_replacements"] = stats[PD + "virtualMetadata.localReplacements"]
        row["stale_feedback"] = stats[PD + "virtualMetadata.staleFeedback"]
        row["request_full"] = stats[PD + "virtualMetadata.requestFull"]
        for key in ("reads", "hits", "misses", "evictions"):
            row["metadata_" + key] = stats[L2 + "pdipMetadata." + key]
        completed = stats[PD + "virtualMetadata.restores"] + stats[PD + "virtualMetadata.restoreMisses"]
        row["restore_mean_cycles"] = stats[PD + "virtualMetadata.restoreTicks"] / clock / completed if completed else 0
        row["metadata_hit_percent"] = 100 * row["metadata_hits"] / row["metadata_reads"] if row["metadata_reads"] else 0
        for owner, key in (("all", "total"), ("inst", "processor.cores1.core.inst"),
                           ("data", "processor.cores1.core.data"),
                           ("fdip", "cache_hierarchy.l1icaches1.prefetcher.prefetchers0"),
                           ("pdip", "cache_hierarchy.l1icaches1.prefetcher.prefetchers1")):
            row["l2_misses_" + owner] = stats.get(L2 + "demandMisses::" + key, 0)
        rows[(entry["workload"], entry["arm"])] = (row, stats)
    return accepted, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--reference", required=True, type=Path)
    args = parser.parse_args()
    root, reference = args.root.resolve(), args.reference.resolve()
    manifest = json.loads((root / "manifest.json").read_text())
    scope = [entry["workload"] for entry in manifest["workloads"]]
    accepted, current = load(root, scope)
    old_accepted, old = load(reference, scope)
    history, comparisons, direct = [], [], []
    for workload in scope:
        base, _ = current[(workload, "pdip")]
        old_base, _ = old[(workload, "pdip")]
        prior, _ = old[(workload, "virtual-pdip")]
        feature, stats = current[(workload, "virtual-pdip")]
        require((base["instructions"], base["cycles"]) == (old_base["instructions"], old_base["cycles"]),
                "historical ordinary PDIP differs; reassess historical normalization")
        for label, row in (("fresh-pdip", base), ("historical-virtual64", prior), ("direct512", feature)):
            ratio = row["ipc"] / base["ipc"]
            history.append(dict(variant=label, **row, ipc_vs_fresh_pdip=ratio, ipc_change_percent=100 * (ratio - 1)))
        delta = dict(workload=workload, ipc_vs_old_virtual_percent=100 * (feature["ipc"] / prior["ipc"] - 1))
        for key in base:
            if key in {"workload", "arm"}:
                continue
            delta[key + "_delta_vs_old_virtual"] = feature[key] - prior[key]
        comparisons.append(delta)
        d = {key: stats[PD + "virtualMetadata." + key] for key in DIRECT}
        require(d["directResponses"] == d["directHits"] + d["directMisses"], "direct closure")
        require(d["directHits"] == d["directIssued"] + d["directSquashed"] + d["directContextChanged"], "direct outcome closure")
        direct.append(dict(workload=workload, **d,
                           squashed_hit_percent=100 * d["directSquashed"] / d["directHits"],
                           miss_response_percent=100 * d["directMisses"] / d["directResponses"]))
    out = root / "analysis/history"
    out.mkdir(exist_ok=True)
    write_csv(out / "three-variant-counters.csv", history)
    write_csv(out / "changes-vs-old-virtual.csv", comparisons)
    write_csv(out / "direct-path.csv", direct)
    ratios = []
    for variant in ("historical-virtual64", "direct512"):
        selected = [row for row in history if row["variant"] == variant]
        ratios.append(dict(variant=variant, geomean=math.exp(sum(math.log(row["ipc_vs_fresh_pdip"]) for row in selected) / len(selected))))
    (out / "definitions.json").write_text(json.dumps(dict(
        current_binary=accepted["binary_sha256"], historical_binary=old_accepted["binary_sha256"],
        current_root=str(root), historical_root=str(reference), geomeans=ratios,
        limits=["Fresh same-binary ordinary PDIP is the primary denominator.",
                "Old virtual64 differs in binary, local capacity and direct-issue path; historical comparison is not an ablation.",
                "Ordinary instructions/cycles match exactly across old/new measurements; this does not prove all internal behavior identical.",
                "Owner attribution can shift between FDIP and PDIP; only total outcomes establish aggregate counts.",
                "No direct-path useful/late outcome counter exists; directFills is not useful prefetch count.",
                "FTQ cancellation after squash differs from normal consumption; directWithoutFtq counts the latter path only."]), indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    labels = [w.replace("benchbase-", "") for w in scope] + ["GeoMean"]
    fig, ax = plt.subplots(figsize=(8, 4))
    for i, variant in enumerate(("historical-virtual64", "direct512")):
        values = [100 * (row["ipc_vs_fresh_pdip"] - 1) for row in history if row["variant"] == variant]
        values.append(100 * (ratios[i]["geomean"] - 1))
        ax.bar([x + (i - .5) * .36 for x in range(len(labels))], values, width=.36, label=variant)
    ax.set_xticks(range(len(labels)), labels)
    ax.axhline(0, color="black", linewidth=.7)
    ax.set_ylabel("IPC change vs fresh ordinary PDIP (%)")
    ax.set_title("1M + 10M; old configuration shown as historical context")
    ax.legend()
    fig.tight_layout()
    for suffix in ("png", "pdf"):
        fig.savefig(out / ("history." + suffix), dpi=160)
    print(json.dumps(dict(passed=True, workloads=scope, output=str(out))))


if __name__ == "__main__":
    main()
