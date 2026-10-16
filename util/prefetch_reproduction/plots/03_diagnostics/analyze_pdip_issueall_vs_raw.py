#!/usr/bin/env python3
"""Measure capacity use and shared timely coverage in accepted issue-all/raw pairs."""
import argparse
import csv
import json
import math
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    sys.path.insert(0, str(root / "code"))
    from run_pdip_buffered_return_matrix import setup, verify, sha256
    from analyze_pdip_buffered_return_matrix import PDIP, objects
    common = setup(root)
    manifest = verify(root)
    provenance = json.loads((root / "provenance.json").read_text())
    raw = Path(provenance["raw_buffered_root"])
    if not provenance["candidate_issue_all"]:
        raise ValueError("requires ungated encoded candidate")
    for source in (raw, root):
        gate = json.loads((source / "analysis/validation.json").read_text())
        if not gate["passed"] or gate["completed"] != 22:
            raise ValueError("both matrices must pass full acceptance")
    rows, hashes = [], {}
    for job in manifest["jobs"]:
        row = dict(workload=job["workload"], simpoint=job["sid"])
        for label, source in (("raw", raw), ("issueall", root)):
            run = source / "formal" / job["workload"] / "pdip-buffered" / f"simpoint-{job['sid']}"
            blocks = common.stats_blocks(run / "stats.txt")
            if len(blocks) != 2:
                raise ValueError("requires final of two complete blocks")
            s = blocks[-1]
            hashes[str(run / "stats.txt")] = sha256(run / "stats.txt")
            config = {o["path"]: o for o in objects(json.loads((run / "config.json").read_text()))}[PDIP]
            if config["table_sets"] != 512 or config["table_assoc"] != 8 or config["target_mask_bits"] != 4:
                raise ValueError("unexpected table or mask dimensions")
            for name in ("trainingEvents", "criticalBlocks", "targetAddressOverflows", "candidates",
                         "droppedCacheSnoop", "droppedMSHR", "droppedQueue", "targetTranslationRequests"):
                row[label + "_" + name] = int(s[PDIP + "." + name])
            row[label + "_live_unique_targets"] = int(s[PDIP + ".admissionUniqueLiveTargets"])
            row[label + "_live_target_references"] = int(s[PDIP + ".admissionLiveDuplicateTargetReferences"]) + row[label + "_live_unique_targets"]
            for owner, prefix in (("pdip", PDIP), ("fdip", PDIP.replace("prefetchers1", "prefetchers0")),
                                  ("combined", PDIP.rsplit(".", 1)[0])):
                for name in ("accepted", "timelyUseful", "lateUseful", "unused", "timelyEpisodes",
                             "demandEpisodes", "demandMissEpisodes", "demandUnknownEpisodes"):
                    row[f"{label}_{owner}_{name}"] = int(s[prefix + ".prefetchMetricsV2." + name])
            if row[label + "_combined_timelyEpisodes"] != row[label + "_pdip_timelyEpisodes"] + row[label + "_fdip_timelyEpisodes"]:
                raise ValueError("shared timely attribution closure failed")
            for name, stat in (("cycles", "board.processor.cores1.core.numCycles"),
                               ("instructions", "board.processor.cores1.core.commitStats0.numInsts"),
                               ("icacheWait", "board.processor.cores1.core.fetchStats0.icacheStallCycles"),
                               ("itlbWait", "board.processor.cores1.core.fetch.status::itlbWait"),
                               ("itlbWalks", "board.processor.cores1.core.mmu.itb.walks"),
                               ("l1iMisses", "board.cache_hierarchy.l1icaches1.demandMisses::total")):
                row[label + "_" + name] = int(s[stat])
            if label == "issueall":
                for n, mode in enumerate(("Mode1Target", "Mode2Targets", "Mode3Targets", "Mode4Targets"), 1):
                    row[f"capacity{n}_rows"] = int(s[PDIP + ".targetEncodingModeEntries::" + mode])
                    targets = sum(int(s[PDIP + f".targetEncodingConfidenceByTargetCount::Targets{n}_Confidence{c}"]) for c in range(4))
                    if targets % n:
                        raise ValueError("actual row/target closure failed")
                    row[f"actual{n}_rows"] = targets // n
                if sum(row[f"capacity{n}_rows"] for n in range(1, 5)) != sum(row[f"actual{n}_rows"] for n in range(1, 5)):
                    raise ValueError("capacity/actual row count closure failed")
                if sum(n * row[f"actual{n}_rows"] for n in range(1, 5)) != row["issueall_live_target_references"]:
                    raise ValueError("actual target count/live reference closure failed")
        for label in ("raw", "issueall"):
            row[label + "_ipc"] = row[label + "_instructions"] / row[label + "_cycles"]
            row[label + "_coverage_pct"] = 100 * row[label + "_combined_timelyEpisodes"] / row[label + "_combined_demandEpisodes"]
        row["ipc_change_pct"] = 100 * (row["issueall_ipc"] / row["raw_ipc"] - 1)
        row["coverage_change_pp"] = row["issueall_coverage_pct"] - row["raw_coverage_pct"]
        row["actual_3plus_row_pct"] = 100 * (row["actual3_rows"] + row["actual4_rows"]) / sum(row[f"actual{n}_rows"] for n in range(1, 5))
        rows.append(row)
    if len(rows) != 11:
        raise ValueError("eleven points required")
    out = root / "analysis"
    with (out / "issueall-vs-raw-diagnostics.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    summed = {k: sum(r[k] for r in rows) for k in rows[0] if k.startswith(("raw_", "issueall_", "capacity", "actual"))
              and not k.endswith(("ipc", "pct"))}
    for label in ("raw", "issueall"):
        summed[label + "_coverage_pct"] = 100 * summed[label + "_combined_timelyEpisodes"] / summed[label + "_combined_demandEpisodes"]
    geo = 100 * (math.exp(sum(math.log(1 + r["ipc_change_pct"] / 100) for r in rows) / 11) - 1)
    summary = dict(passed=True, points=11, geomean_ipc_pct=geo, counter_sums=summed, stats_sha256=hashes,
                   limits=["Final snapshots and training mutations are not lookup weighted.",
                           "Cross-run attribution changes do not identify the same demand events.",
                           "No direct causal split of capacity, replacement, range and training behavior.",
                           "One run per point; no significance test."])
    (out / "issueall-vs-raw-validation.json").write_text(json.dumps(summary, indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(3, 1, figsize=(12, 9))
    names = [r["workload"].replace("benchbase-", "").replace(".no_security_features", "") for r in rows]
    axes[0].bar(range(12), [r["ipc_change_pct"] for r in rows] + [geo], color="#548a78")
    axes[0].set_xticks(range(12), names + ["GeoMean"], rotation=35, ha="right", fontsize=7)
    axes[0].set_ylabel("IPC vs raw (%)")
    axes[1].bar(range(11), [r["coverage_change_pp"] for r in rows], color="#588da8")
    axes[1].set_xticks(range(11), names, rotation=35, ha="right", fontsize=7)
    axes[1].set_ylabel("Combined timely coverage (pp)")
    axes[2].bar(range(11), [r["actual_3plus_row_pct"] for r in rows], color="#bd8c59")
    axes[2].set_xticks(range(11), names, rotation=35, ha="right", fontsize=7)
    axes[2].set_ylabel("Final rows storing >2 targets (%)")
    for ax in axes:
        ax.axhline(0, linewidth=.6, color="black")
    fig.suptitle("Encoded issue-all vs raw buffered | 11 fixed points | 1M + 10M")
    fig.tight_layout()
    for ext in ("png", "pdf"):
        fig.savefig(out / f"issueall-vs-raw-diagnostics.{ext}", dpi=180)
    plt.close(fig)
    print(json.dumps(dict(passed=True, points=11, geomean_ipc_pct=geo, counter_sums=summed), indent=2))


if __name__ == "__main__":
    main()
