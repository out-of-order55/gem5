#!/usr/bin/env python3
"""Diagnose a fully validated four-arm PHR matrix using core1 ROI metrics."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from analyze_pdip_phr_trigger_matrix import ARMS, CORE, PDIP_INSTANCE, stats_blocks


PDIP_STATS = (
    "tableLookups predictorHits predictorMisses tableInsertions tableReplacements "
    "criticalBlocks trainingEvents finalizedFECs fecDecodeStallCycles instCacheMisses "
    "candidates droppedCacheSnoop droppedMSHR droppedQueue "
    "bufferedTriggerSelected bufferedTriggerTimelySelected bufferedTriggerFallback "
    "bufferedTriggerNoEligibleHistory bufferedTriggerNoSourceTraining "
    "admissionUniqueCorrelations admissionUniqueTargets admissionEvictedBeforeFirstLookup"
).split()
METRICS = (
    "accepted timelyUseful lateUseful unused otherClosed unknown pending dequeued "
    "duplicateDropped timelyEpisodes demandEpisodes demandMissEpisodes "
    "candidates candidateMerged candidateFiltered translationStarted physicalCandidates "
    "translationSuccess translationFailed translationPending pfqEnqueued pfqDequeued "
    "pfqCanceled pfqPending preQueueDropped"
).split()
CPU_STATS = ("commit.branchMispredicts commitStats0.numOps commitStats0.numUserInsts "
             "commitStats0.numMemRefs commitStats0.numCallsReturns").split()
ADDITIVE = (
    "accepted timelyUseful lateUseful unused otherClosed unknown pending dequeued "
    "duplicateDropped timelyEpisodes candidates candidateMerged "
    "candidateFiltered translationStarted physicalCandidates translationSuccess "
    "translationFailed translationPending pfqEnqueued pfqDequeued pfqCanceled "
    "pfqPending preQueueDropped"
).split()
PARENT = PDIP_INSTANCE.rsplit(".prefetchers1", 1)[0]
OWNERS = {"all": PARENT, "fdip": PARENT + ".prefetchers0", "pdip": PDIP_INSTANCE}


def ratio(n, d):
    return n / d if d else 0.0


def derived(row):
    row["hit_rate"] = ratio(row["predictorHits"], row["tableLookups"])
    for owner in OWNERS:
        def m(name):
            return row[f"{owner}_{name}"]
        row[f"{owner}_accuracy"] = ratio(m("timelyUseful") + m("lateUseful"), m("accepted"))
        row[f"{owner}_unused_rate"] = ratio(m("unused"), m("accepted"))
        row[f"{owner}_timely_coverage"] = ratio(m("timelyEpisodes"), m("demandEpisodes"))
    row["buffer_timely_fraction"] = ratio(row["bufferedTriggerTimelySelected"], row["bufferedTriggerSelected"])
    row["buffer_missing_fraction"] = ratio(row["bufferedTriggerNoEligibleHistory"],
        row["bufferedTriggerSelected"] + row["bufferedTriggerNoEligibleHistory"])


def write_csv(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    out = root / "analysis"
    acceptance = json.loads((out / "validation.json").read_text())
    assert acceptance["passed"] and acceptance["checked_runs"] == 44
    manifest = json.loads((root / "manifest.json").read_text())
    performance = json.loads((out / "summary.json").read_text())
    perf = {(r["arm"], r["workload"]): r for r in performance["rows"]}
    rows = []
    for run in manifest["runs"]:
        stats = stats_blocks(Path(run["directory"]) / "stats.txt")[-1]
        p = perf[run["arm"], run["workload"]]
        row = {k: p[k] for k in ("arm", "workload", "sid", "ipc", "cycles", "instructions", "ipc_ratio_vs_base")}
        row.update({name: int(stats[f"{PDIP_INSTANCE}.{name}"]) for name in PDIP_STATS})
        row.update({"cpu_" + name: int(stats[f"{CORE}.{name}"]) for name in CPU_STATS})
        for owner, prefix in OWNERS.items():
            values = {name: int(stats[f"{prefix}.prefetchMetricsV2.{name}"]) for name in METRICS}
            assert values["accepted"] == sum(values[k] for k in (
                "timelyUseful", "lateUseful", "unused", "otherClosed", "unknown", "pending")), (run, owner)
            assert values["dequeued"] == values["accepted"] + values["duplicateDropped"], (run, owner)
            assert values["pfqEnqueued"] == sum(values[k] for k in ("pfqDequeued", "pfqCanceled", "pfqPending")), (run, owner)
            assert values["translationStarted"] == sum(values[k] for k in ("translationSuccess", "translationFailed", "translationPending")), (run, owner)
            row.update({f"{owner}_{name}": value for name, value in values.items()})
        for name in ADDITIVE:
            assert row[f"all_{name}"] == row[f"fdip_{name}"] + row[f"pdip_{name}"], (run, name)
        assert row["all_demandEpisodes"] == row["fdip_demandEpisodes"] == row["pdip_demandEpisodes"]
        assert row["all_demandMissEpisodes"] == row["fdip_demandMissEpisodes"] == row["pdip_demandMissEpisodes"]
        assert row["bufferedTriggerSelected"] == row["bufferedTriggerTimelySelected"] + row["bufferedTriggerFallback"]
        derived(row)
        rows.append(row)
    assert len(rows) == 44
    by_key = {(row["arm"], row["workload"]): row for row in rows}
    for row in rows:
        base = by_key["base", row["workload"]]
        for name in ("fecDecodeStallCycles", "all_timelyUseful", "pdip_timelyUseful", "all_demandMissEpisodes"):
            row[name + "_ratio_vs_base"] = ratio(row[name], base[name])
    write_csv(out / "detailed-per-workload.csv", rows)

    additive = ["cycles", "instructions", *PDIP_STATS, *("cpu_" + name for name in CPU_STATS),
                *(f"{owner}_{name}" for owner in OWNERS for name in METRICS)]
    pooled = []
    for arm in ARMS:
        r = {"arm": arm}
        r.update({name: sum(row[name] for row in rows if row["arm"] == arm) for name in additive})
        derived(r)
        pooled.append(r)
    write_csv(out / "detailed-pooled.csv", pooled)
    (out / "detailed-validation.json").write_text(json.dumps({
        "passed": True, "runs": len(rows), "owner_rows": len(rows) * len(OWNERS),
        "checks": ["accepted outcome closure", "dequeued acceptance closure", "queue closure",
                   "translation closure", "Multi equals FDIP plus PDIP for additive counts",
                   "shared demand denominator", "buffer selected equals timely plus fallback"],
        "note": "Pooled rates divide summed counters; no unweighted average of rates."
    }, indent=2) + "\n")

    workloads = list(dict.fromkeys(row["workload"] for row in rows))
    labels = [w.removeprefix("benchbase-").replace(".no_security_features", "") for w in workloads]
    fig, axes = plt.subplots(2, 1, figsize=(14, 9), sharex=True)
    for i, arm in enumerate(ARMS[1:]):
        xs = [j + (i - 1) * .24 for j in range(len(workloads))]
        for ax, metric in zip(axes, ("fecDecodeStallCycles", "all_timelyUseful")):
            ax.bar(xs, [100 * (by_key[arm, w][metric + "_ratio_vs_base"] - 1) for w in workloads], .24, label=arm)
    axes[0].set_ylabel("FEC decode stall change (%)")
    axes[1].set_ylabel("All timely useful change (%)")
    for ax in axes:
        ax.axhline(0, color="black", linewidth=.7)
        ax.grid(axis="y", alpha=.2)
    axes[0].legend(ncols=3, frameon=False)
    axes[1].set_xticks(range(len(labels)), labels, rotation=30, ha="right")
    fig.tight_layout()
    fig.savefig(out / "usefulness-stalls.png", dpi=180)
    fig.savefig(out / "usefulness-stalls.pdf")
    plt.close(fig)
    print(f"PASS: {len(rows)} runs, {len(rows) * 3} owner rows; {out}")


if __name__ == "__main__":
    main()
