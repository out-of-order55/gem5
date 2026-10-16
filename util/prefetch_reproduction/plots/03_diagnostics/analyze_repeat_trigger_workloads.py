#!/usr/bin/env python3
"""Per-workload evidence for a fully accepted, PDIP-normalized repeat study."""
import argparse
import csv
import importlib.util
import json
import math
from pathlib import Path
import sys


ARMS = ("pdip-base", "buf", "encode", "buf-encode")


def analyze(root, baseline, out):
    spec = importlib.util.spec_from_file_location("frozen_repeat", root / "code/run_repeat_trigger_matrix.py")
    repeat = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(repeat)
    common = repeat.setup(root)
    manifest = repeat.verify(root)
    old = repeat.verify(baseline)
    assert manifest["inputs"] == old["inputs"], "workload input fingerprints differ"
    assert manifest["warmup"] == old["warmup"] == 1_000_000
    assert manifest["measurement"] == old["measurement"] == 10_000_000
    sys.path.insert(0, str(baseline / "code"))
    spec = importlib.util.spec_from_file_location("frozen_old_validator", baseline / "code/analyze_pdip_buffered_return_matrix.py")
    base = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(base)
    rows, hashes = [], {}
    for job in manifest["jobs"]:
        repeat.read_run(root, common, job, False, {})
    baseline_jobs = [j for j in old["jobs"] if j["arm"] == "pdip"]
    assert len(baseline_jobs) == 11 and len(manifest["jobs"]) == 33
    core = repeat.CORE
    extras = {
        "decode_blocked": core + ".decode.status::Blocked",
        "rename_blocked": core + ".rename.status::Blocked",
        "rename_serialize": core + ".rename.status::SerializeStall",
        "rob_full_events": core + ".rename.ROBFullEvents",
        "sq_full_events": core + ".rename.SQFullEvents",
        "memdep_conflicting_loads": core + ".MemDepUnit__0.conflictingLoads",
        "memdep_conflicting_stores": core + ".MemDepUnit__0.conflictingStores",
        "memory_order_violations": core + ".lsq0.memOrderViolation",
        "commit_branch_mispredicts": core + ".commit.branchMispredicts",
        "l1d_misses": "board.cache_hierarchy.l1dcaches1.demandMisses::total",
    }
    from validate_prefetch_metrics_v2 import read_counts
    for source, job in [(baseline, j) for j in baseline_jobs] + [(root, j) for j in manifest["jobs"]]:
        run = source / "formal" / job["workload"] / job["arm"] / f"simpoint-{job['sid']}"
        if source == baseline:
            base.read_run(run, "pdip", common, expected_command=job["command"])
            cfg = {o["path"]: o for o in repeat.objects(json.loads((run / "config.json").read_text()))}
            assert not cfg[repeat.PDIP].get("repeat_trigger_filter", False)
            assert not cfg[repeat.FDIP].get("repeat_trigger_filter", False)
            assert not cfg[repeat.PDIP].get("target_encoding_issue_all", False)
        for name in ("stats.txt", "config.json", "command.json", "gem5.log", "exit-status.json", "process.json", "time.txt"):
            hashes[str(run / name)] = repeat.sha(run / name)
        s = common.stats_blocks(run / "stats.txt")[-1]
        row = dict(workload=job["workload"], simpoint=job["sid"], arm="pdip-base" if source == baseline else job["arm"],
                   instructions=int(s[core + ".commitStats0.numInsts"]), cycles=int(s[core + ".numCycles"]))
        row["ipc"] = row["instructions"] / row["cycles"]
        for owner, prefix in (("fdip", repeat.FDIP), ("pdip", repeat.PDIP), ("combined", repeat.WRAPPER)):
            counts = read_counts(s, prefix)
            for k in ("accepted", "timelyUseful", "lateUseful", "unused", "pending", "unknown", "timelyEpisodes", "demandEpisodes", "demandMissEpisodes", "demandUnknownEpisodes"):
                row[owner + "_" + k] = counts[k]
            row[owner + "_accuracy_pct"] = 100 * (counts["timelyUseful"] + counts["lateUseful"]) / counts["accepted"] if counts["accepted"] else 0
            row[owner + "_coverage_pct"] = 100 * counts["timelyEpisodes"] / counts["demandEpisodes"] if counts["demandEpisodes"] else 0
        for k in ("trainingEvents", "criticalBlocks", "targetTranslationRequests", "droppedCacheSnoop", "droppedMSHR", "droppedQueue", "targetAddressOverflows", "targetEncodingVictimEvictions"):
            row[k] = int(s[repeat.PDIP + "." + k])
        for k, stat in (("icache_wait", core + ".fetchStats0.icacheStallCycles"), ("itlb_wait", core + ".fetch.status::itlbWait"),
                        ("decode_idle", core + ".decode.status::Idle"), ("l1i_misses", "board.cache_hierarchy.l1icaches1.demandMisses::total")):
            row[k] = int(s[stat])
        for k, stat in extras.items():
            assert stat in s, "missing " + stat
            row[k] = int(s[stat])
        rows.append(row)
    assert len(rows) == 44
    out.mkdir(parents=True, exist_ok=True)
    names = list(dict.fromkeys(r["workload"] for r in rows))
    groups = {w: {r["arm"]: r for r in rows if r["workload"] == w} for w in names}
    assert len(names) == 11 and all(set(g) == set(ARMS) for g in groups.values())
    metrics = ("pdip_accepted", "pdip_timelyUseful", "pdip_unused", "pdip_lateUseful", "targetTranslationRequests",
               "l1i_misses", "icache_wait", "itlb_wait", "decode_idle", "decode_blocked", "rename_blocked",
               "rename_serialize", "rob_full_events", "sq_full_events", "memdep_conflicting_loads",
               "memdep_conflicting_stores", "memory_order_violations", "commit_branch_mispredicts", "l1d_misses")
    for row in rows:
        b = groups[row["workload"]]["pdip-base"]
        row["ipc_vs_pdip_pct"] = 100 * (row["ipc"] / b["ipc"] - 1)
        row["coverage_vs_pdip_pp"] = row["combined_coverage_pct"] - b["combined_coverage_pct"]
        row["accuracy_vs_pdip_pp"] = row["pdip_accuracy_pct"] - b["pdip_accuracy_pct"]
        row["cycles_delta"] = row["cycles"] - b["cycles"]
        for k in metrics:
            row[k + "_delta"] = row[k] - b[k]
            row[k + "_vs_pdip_pct"] = 100 * (row[k] / b[k] - 1) if b[k] else None
    with (out / "workload-diagnostics.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader(); writer.writerows(rows)
    pooled = {}
    for arm in ARMS:
        data = [g[arm] for g in groups.values()]
        counters = {k: sum(r[k] for r in data) for k in data[0]
                    if k not in ("workload", "arm", "simpoint", "ipc") and not k.endswith(("_pct", "_pp"))}
        pooled[arm] = dict(counters=counters,
            ipc_geomean_vs_pdip_pct=100 * (math.exp(sum(math.log(r["ipc"] / groups[r["workload"]]["pdip-base"]["ipc"]) for r in data) / 11) - 1),
            pdip_accuracy_pct=100 * (counters["pdip_timelyUseful"] + counters["pdip_lateUseful"]) / counters["pdip_accepted"],
            combined_coverage_pct=100 * counters["combined_timelyEpisodes"] / counters["combined_demandEpisodes"])
    (out / "pooled-pdip.json").write_text(json.dumps(pooled, indent=2) + "\n")
    speed = ["| Workload/SP | PDIP IPC | buf/PDIP | encode/PDIP | buf+encode/PDIP |",
             "| --- | ---: | ---: | ---: | ---: |"]
    quality = ["| Workload/SP | 准确率 PDIP/buf/encode/组合 % | 共同及时覆盖 PDIP/buf/encode/组合 % |",
               "| --- | ---: | ---: |"]
    details = ["| Workload/SP/arm | 覆盖变化pp | PDIP及时预取变化 | 无用预取变化 | L1I miss变化 | I-cache等待变化 | ITLB等待变化 |",
               "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for w, g in groups.items():
        label = w.removeprefix("benchbase-").removesuffix(".no_security_features") + "/" + str(g["pdip-base"]["simpoint"])
        speed.append(f'| {label} | {g["pdip-base"]["ipc"]:.6f} | ' + " | ".join(f'{g[a]["ipc_vs_pdip_pct"]:+.3f}%' for a in ARMS[1:]) + " |")
        quality.append("| " + label + " | " + " | ".join(" / ".join(f'{g[a][k]:.3f}' for a in ARMS)
                       for k in ("pdip_accuracy_pct", "combined_coverage_pct")) + " |")
        for arm in ARMS[1:]:
            r = g[arm]
            details.append(f'| {label}/{arm} | {r["coverage_vs_pdip_pp"]:+.3f} | ' + " | ".join(f'{r[k+"_vs_pdip_pct"]:+.2f}%' for k in ("pdip_timelyUseful", "pdip_unused", "l1i_misses", "icache_wait", "itlb_wait")) + " |")
    speed.append("| GeoMean | 1x参照 | " + " | ".join(f'{pooled[a]["ipc_geomean_vs_pdip_pct"]:+.6f}%' for a in ARMS[1:]) + " |")
    (out / "tables-pdip.md").write_text("\n".join(speed) + "\n\n" + "\n".join(quality) + "\n\n" + "\n".join(details) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(3, 1, figsize=(13, 11))
    labels = [w.removeprefix("benchbase-").removesuffix(".no_security_features") for w in names]
    for i, arm in enumerate(ARMS):
        axes[0].bar([x + (i - 1.5) * .2 for x in range(12)],
                    [groups[w][arm]["ipc_vs_pdip_pct"] for w in names] + [pooled[arm]["ipc_geomean_vs_pdip_pct"]], .2, label=arm)
        for ax, metric in zip(axes[1:], ("pdip_accuracy_pct", "combined_coverage_pct")):
            ax.bar([x + (i - 1.5) * .2 for x in range(11)], [groups[w][arm][metric] for w in names], .2, label=arm)
    for i, (ax, ylabel) in enumerate(zip(axes, ("IPC vs existing PDIP (%)", "PDIP accuracy (%)", "Combined timely coverage (%)"))):
        lab = labels + (["GeoMean"] if i == 0 else [])
        ax.set_xticks(range(len(lab)), lab, rotation=30, ha="right", fontsize=8)
        ax.set_ylabel(ylabel); ax.legend(fontsize=8)
    fig.suptitle("Existing PDIP reference | base ignores Return | binary versions differ | 1M + 10M")
    fig.tight_layout()
    for ext in ("png", "pdf"):
        fig.savefig(out / ("comparison-pdip." + ext), dpi=180)
    plt.close(fig)
    receipt = dict(passed=True, completed=44, source_stats=extras,
                   stats_hashes_rechecked=44, aggregation="sum counts, geometric mean IPC ratios, pooled raw numerators/denominators",
                   evidence_sha256=hashes, candidate_root=str(root), baseline_root=str(baseline),
                   baseline_binary_sha256=repeat.sha(baseline / "binary/gem5.fast"),
                   candidate_binary_sha256=repeat.sha(root / "binary/gem5.fast"),
                   input_fingerprints_match=True,
                   authorization="User explicitly requests direct comparison against existing PDIP base, despite binary version difference; no new measurements used.",
                   limits="Cross-version descriptive comparison. Base ignores Return and filters are absent; candidates include Return and both filters. Pipeline states overlap; no isolated causal attribution.")
    (out / "workload-diagnostics-validation.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps({a:{k:v for k,v in p.items() if k != "counters"} for a,p in pooled.items()}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-root", type=Path, required=True)
    parser.add_argument("--baseline-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    analyze(args.candidate_root.resolve(), args.baseline_root.resolve(), args.out.resolve())
