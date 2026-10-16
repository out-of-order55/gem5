#!/usr/bin/env python3
"""Inspect accepted raw/encoded buffered ROI counters without rerunning gem5."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys


def load_csv(path):
    with path.open() as handle:
        return list(csv.DictReader(handle))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    issue_all = json.loads((root / "provenance.json").read_text()).get("candidate_issue_all", False)
    sys.path.insert(0, str(root / "code"))
    from run_pdip_buffered_return_matrix import setup, verify
    from analyze_pdip_buffered_return_matrix import PDIP
    common = setup(root)
    manifest = verify(root)
    old = Path(manifest["reused_baseline"]["root"])
    for source in (old, root):
        validation = json.loads((source / "analysis/validation.json").read_text())
        if not validation["passed"] or validation["completed"] != 22:
            raise ValueError("both matrices must be fully accepted")
    comparison = json.loads((root / "analysis/encoding-comparison-validation.json").read_text())
    if not comparison["passed"] or comparison["points"] != 11:
        raise ValueError("run compare_pdip_encoded_buffered.py first")

    # The captured patch identifies the exact post-build pdip.cc Git blob.
    patch = root / "provenance-evidence/binary-build-source-pdip.patch"
    built_blob = re.search(r"^index [0-9a-f]+\.\.([0-9a-f]+)", patch.read_text(), re.M)[1]
    repo = Path(json.loads((root / "provenance.json").read_text())["repository"])
    current_blob = subprocess.check_output(
        ["git", "hash-object", "src/mem/cache/prefetch/pdip.cc"], cwd=repo, text=True).strip()
    source_matches = current_blob.startswith(built_blob)

    families = {}
    for label, source in (("raw", old), ("encoded", root)):
        families[label] = {r["workload"]: r for r in load_csv(source / "analysis/diagnostic-per-arm.csv")
                           if r["arm"] == "pdip-buffered"}
    perf = load_csv(root / "analysis/encoding-comparison.csv")
    rows = []
    fingerprints = {}
    for point in perf:
        row = dict(workload=point["workload"], simpoint=point["simpoint"],
                   ipc_change_pct=float(point["encoded_vs_raw_buffered_pct"]))
        for label, source in (("raw", old), ("encoded", root)):
            run = source / "formal" / point["workload"] / "pdip-buffered" / f"simpoint-{point['simpoint']}"
            blocks = common.stats_blocks(run / "stats.txt")
            if len(blocks) != 2:
                raise ValueError(f"wrong stats block count: {run}")
            s = blocks[-1]
            fingerprints[str(run / "stats.txt")] = hashlib.sha256((run / "stats.txt").read_bytes()).hexdigest()

            def stat(name):
                return int(s[PDIP + "." + name])

            for name in ("targetAddressOverflows", "trainingEvents", "predictorHits", "predictorMisses",
                         "candidates", "ftqInsertions", "targetEncodingVictimEvictions",
                         "droppedCacheSnoop", "droppedMSHR", "droppedQueue"):
                row[f"{label}_{name}"] = stat(name)
            for name in ("accepted", "timelyUseful", "lateUseful", "unused", "criticalBlocks",
                         "l1iDemandMisses", "fetchIcacheWaitCycles", "fetchItlbWaitCycles",
                         "combined_timelyEpisodes", "combined_demandEpisodes", "combined_demandMissEpisodes"):
                row[f"{label}_{name}"] = int(families[label][point["workload"]][name])
            row[f"{label}_timelyCoveragePct"] = float(families[label][point["workload"]]["combined_timelyCoveragePct"])
            row[f"{label}_live_target_references"] = (stat("admissionUniqueLiveTargets") +
                                                        stat("admissionLiveDuplicateTargetReferences"))
            counts = [stat("targetEncodingGlobalTargetCount::" + k)
                      for k in ("Count0", "Count1", "Count2", "Count3", "Count4Plus")]
            hist = [[stat(f"targetEncodingGlobalConfidenceByTargetCount::{k}_Confidence{c}")
                     for c in range(4)] for k in ("Count1", "Count2", "Count3", "Count4Plus")]
            if sum(counts) != stat("trainingEvents"):
                raise ValueError("mutation samples must close to training events with feedback disabled")
            if any(sum(hist[n - 1]) != n * counts[n] for n in range(1, 5)):
                raise ValueError("mutation target count/confidence closure failed")
            row[f"{label}_mutation_target_samples"] = sum(map(sum, hist))
            row[f"{label}_mutation_confidence0_samples"] = sum(h[0] for h in hist)
            row[f"{label}_mutation_rows3plus"] = counts[3] + counts[4]
            row[f"{label}_mutation_mean_targets"] = sum(n * counts[n] for n in range(5)) / sum(counts)
            if label == "encoded":
                modes = [stat("targetEncodingModeEntries::" + k)
                         for k in ("Mode1Target", "Mode2Targets", "Mode3Targets", "Mode4Targets")]
                live = [[stat(f"targetEncodingConfidenceByTargetCount::Targets{n}_Confidence{c}")
                         for c in range(4)] for n in range(1, 5)]
                live_rows = sum(sum(live[n - 1]) / n for n in range(1, 5))
                if live_rows != sum(modes) or any(sum(live[n - 1]) % n for n in range(1, 5)):
                    raise ValueError("live row/target confidence closure failed")
                for n, value in enumerate(modes, 1):
                    row[f"mode{n}_rows"] = value
                for c in range(4):
                    row[f"live_confidence{c}_targets"] = sum(h[c] for h in live)
                row["live_rows"] = int(live_rows)
                row["live_targets"] = sum(map(sum, live))
                if row["live_targets"] != row["encoded_live_target_references"]:
                    raise ValueError("live references must close to final confidence histogram")
                row["live_issue_eligible_upper_bound"] = (row["live_targets"] if issue_all else
                                                         row["live_targets"] - row["live_confidence0_targets"])
                row["live_confidence0_pct"] = 100 * row["live_confidence0_targets"] / row["live_targets"]
                row["mode1_pct"] = 100 * modes[0] / live_rows
                row["live_actual_rows3plus"] = int(sum(live[2]) / 3 + sum(live[3]) / 4)
        for name in ("accepted", "timelyUseful", "lateUseful", "unused", "candidates", "predictorHits",
                     "l1iDemandMisses", "fetchIcacheWaitCycles", "fetchItlbWaitCycles"):
            row[name + "_change_pct"] = 100 * (row["encoded_" + name] / row["raw_" + name] - 1)
        rows.append(row)
    if len(rows) != 11:
        raise ValueError("all eleven points required")
    out = root / "analysis"
    with (out / "encoding-mechanisms.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    additive = [k for k in rows[0] if k.startswith(("raw_", "encoded_", "mode", "live_")) and
                not k.endswith(("Pct", "pct", "mean_targets"))]
    totals = {k: sum(r[k] for r in rows) for k in additive}
    limitations = [
        "Live histograms are final snapshots; sums across points are not one physical table.",
        "Global histograms sample training mutations, not lookups or cycles; warmup samples reset.",
        "No direct confidence-suppressed lookup/candidate counter; no causal contribution split.",
        "Overflow is counted before training-sample selection; not successful training attempts lost.",
        "High canonical/low canonical cross-half XOR necessarily overflows, but event addresses are not logged here.",
        "One run per selected point; no statistical significance test."]
    summary = dict(passed=True, points=11, issue_all=issue_all, pdip_instance=PDIP, stats_block="last of two complete blocks",
                   current_pdip_cc_blob=current_blob, captured_build_pdip_cc_blob_prefix=built_blob,
                   current_pdip_cc_matches_captured_build=source_matches, totals=totals,
                   source_stats_sha256=fingerprints, limitations=limitations)
    (out / "encoding-mechanisms-validation.json").write_text(json.dumps(summary, indent=2) + "\n")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    names = [r["workload"].replace("benchbase-", "").replace(".no_security_features", "") for r in rows]
    fig, axes = plt.subplots(3, 1, figsize=(12, 10), sharex=True)
    bottom = [0.] * 11
    for n, color in zip(range(1, 5), ("#b94b4b", "#dca45c", "#69a8ba", "#4b8874")):
        values = [100 * r[f"mode{n}_rows"] / r["live_rows"] for r in rows]
        axes[0].bar(range(11), values, bottom=bottom, color=color, label=f"Capacity {n}")
        bottom = [a + b for a, b in zip(bottom, values)]
    axes[0].set_ylabel("Final encoded rows (%)")
    axes[0].legend(ncol=4, fontsize=8)
    axes[1].bar(range(11), [r["live_confidence0_pct"] for r in rows], color="#c67955")
    axes[1].set_ylabel("Final confidence-0 targets (%)")
    axes[2].bar([i - .18 for i in range(11)], [r["accepted_change_pct"] for r in rows],
                width=.36, label="PDIP accepted", color="#69a8ba")
    axes[2].bar([i + .18 for i in range(11)], [r["timelyUseful_change_pct"] for r in rows],
                width=.36, label="PDIP timely useful", color="#4b8874")
    axes[2].axhline(0, color="black", linewidth=.7)
    axes[2].set_ylabel("Encoded / raw change (%)")
    axes[2].legend(fontsize=8)
    axes[2].set_xticks(range(11), names, rotation=40, ha="right", fontsize=8)
    fig.suptitle("Encoding mechanisms | 11 accepted buffered + Return points | 1M + 10M\n" +
                 ("Confidence issue gate disabled; zero-confidence targets are eligible" if issue_all else
                  "Snapshots and measured traffic; no lookup-weighted confidence suppression counter"))
    fig.tight_layout()
    for suffix in ("png", "pdf"):
        fig.savefig(out / f"encoding-mechanisms.{suffix}", dpi=180)
    plt.close(fig)
    print(json.dumps(dict(passed=True, points=11, totals=totals), indent=2))


if __name__ == "__main__":
    main()
