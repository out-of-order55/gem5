#!/usr/bin/env python3
"""Explain an accepted PDIP pair using existing raw counters, without reruns."""

import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys


PDIP = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."
FDIP = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers0.prefetchMetricsV2."
CORE = "board.processor.cores1.core."
FIELDS = ("refillProbeMatchedMisses tableReplacements droppedMSHR droppedQueue "
          "droppedCacheSnoop criticalBlocks trainingEvents finalizedFECs "
          "fecDecodeStallCycles decodeStallEvents admissionUniqueTargets "
          "admissionUniqueCorrelations admissionUniqueLiveTargets "
          "admissionLiveDuplicateTargetReferences admissionMaxTriggersPerLiveTarget "
          "admissionConfirmedNewTriggerAllocations "
          "admissionConfirmedExistingTriggerUpdates").split()
EVENTS = ("accepted timelyUseful lateUseful lateMshr lateReady unused candidates "
          "pfqEnqueued pfqDequeued pfqCanceled fillSamples acceptToFillTicks "
          "pfqWaitTicks lateWaitTicks firstDemandSamples readyLeadTicks "
          "tableLookups predictorHits bufferedTriggerSelected "
          "bufferedTriggerTimelySelected bufferedTriggerFallback "
          "bufferedTriggerNoEligibleHistory").split()


def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def write_csv(path, rows):
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--accepted-analysis", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--analysis-id", required=True)
    args = parser.parse_args()
    root, source = args.root.resolve(), args.accepted_analysis.resolve()
    accepted = json.loads((source / "validation.json").read_text())
    if not accepted["valid"] or not (accepted["completed_runs"] == accepted["expected_runs"] == 22):
        raise ValueError("requires a complete accepted 22-run measurement")
    for relative, expected in accepted["input_hashes"].items():
        if sha256(root / relative) != expected:
            raise ValueError("raw evidence changed: " + relative)
    sys.path.insert(0, str(root / "runner"))
    from common import stats_blocks
    measured = list(csv.DictReader((source / "raw-counts.csv").open()))
    comparisons = [r for r in csv.DictReader((source / "per-workload.csv").open())
                   if r["workload"] != "GeoMean"]
    raw, rows = [], []
    for comparison in comparisons:
        pair = {}
        for arm in ("t0", "buffer-on"):
            run = root / arm / "formal" / comparison["workload"] / "pdip" / (
                "simpoint-" + comparison["sid"])
            blocks = stats_blocks(run / "stats.txt")
            if len(blocks) != 2:
                raise ValueError("wrong stats block selection")
            stats = blocks[-1]
            counts = next(r for r in measured if r["workload"] == comparison["workload"]
                          and r["arm"] == arm)
            config = json.loads((run / "config.json").read_text())
            ticks_per_cycle = config["board"]["clk_domain"]["clock"][0]
            if config["board"]["processor"]["cores"][1]["core"]["clk_domain"] != "board.clk_domain":
                raise ValueError("wrong clock domain")
            row = {"workload": comparison["workload"], "label": comparison["label"],
                   "sid": comparison["sid"], "arm": arm, "ticks_per_cycle": ticks_per_cycle}
            for name in EVENTS:
                row[name] = int(counts[name])
            row.update({n: int(stats[PDIP + n]) for n in FIELDS})
            row["ipc"] = float(counts["ipc"])
            for name, numerator, denominator in (
                    ("fill_cycles", "acceptToFillTicks", "fillSamples"),
                    ("queue_cycles", "pfqWaitTicks", "pfqDequeued"),
                    ("late_wait_cycles", "lateWaitTicks", "lateUseful"),
                    ("timely_lead_cycles", "readyLeadTicks", "timelyUseful")):
                row[name] = row[numerator] / row[denominator] / ticks_per_cycle
            row["lookup_hit_pct"] = row["predictorHits"] / row["tableLookups"] * 100
            row["icache_stall_cycles"] = int(stats[CORE + "fetchStats0.icacheStallCycles"])
            row["branch_mispredicts"] = int(stats[CORE + "commit.branchMispredicts"])
            row["l1i_replacements"] = int(stats["board.cache_hierarchy.l1icaches1.replacements"])
            for name in ("accepted", "timelyUseful", "lateUseful", "unused"):
                row["fdip_" + name] = int(stats[FDIP + name])
            selected, timely, fallback, no_history = (row[n] for n in
                ("bufferedTriggerSelected", "bufferedTriggerTimelySelected",
                 "bufferedTriggerFallback", "bufferedTriggerNoEligibleHistory"))
            if arm == "buffer-on" and not (selected == timely + fallback and
                    selected + no_history == row["refillProbeMatchedMisses"]):
                raise ValueError("matched-refill selection partition does not close")
            hist = {int(k.rsplit("::", 1)[1]): v for k, v in stats.items()
                    if k.startswith(PDIP + "bufferedTriggerLeadCycles::") and
                    k.rsplit("::", 1)[1].isdecimal()}
            if sum(hist.values()) != selected:
                raise ValueError("selection histogram does not close")
            def quantile(q):
                acc = 0
                for value, count in sorted(hist.items()):
                    acc += count
                    if acc >= selected * q:
                        return value
                return None
            row["selected_lead_p50_cycles"] = quantile(.5)
            row["selected_lead_p90_cycles"] = quantile(.9)
            row["timely_selection_per_matched_pct"] = timely / row["refillProbeMatchedMisses"] * 100
            pair[arm] = row
            raw.append(row)
        row = dict(comparison)
        for name in ("accepted", "timelyUseful", "lateUseful", "unused", "lateMshr", "lateReady",
                     "icache_stall_cycles", "branch_mispredicts", "l1i_replacements", "trainingEvents"):
            for arm, prefix in (("t0", "t0_"), ("buffer-on", "on_")):
                row[prefix + name] = pair[arm][name]
            row[name + "_change_pct"] = (pair["buffer-on"][name] / pair["t0"][name] - 1) * 100
        for name in ("fill_cycles", "queue_cycles", "late_wait_cycles", "lookup_hit_pct",
                     "tableReplacements", "droppedMSHR", "droppedQueue", "criticalBlocks",
                     "admissionUniqueTargets", "admissionUniqueCorrelations"):
            row["t0_" + name], row["on_" + name] = pair["t0"][name], pair["buffer-on"][name]
        row["timely_selection_per_matched_pct"] = pair["buffer-on"]["timely_selection_per_matched_pct"]
        row["selected_lead_p50_cycles"] = pair["buffer-on"]["selected_lead_p50_cycles"]
        rows.append(row)

    totals = {}
    for arm in ("t0", "buffer-on"):
        current = [r for r in raw if r["arm"] == arm]
        total = {n: sum(r[n] for r in current) for n in EVENTS + FIELDS}
        total["fill_cycles"] = sum(r["acceptToFillTicks"] / r["ticks_per_cycle"] for r in current) / total["fillSamples"]
        total["queue_cycles"] = sum(r["pfqWaitTicks"] / r["ticks_per_cycle"] for r in current) / total["pfqDequeued"]
        totals[arm] = total
    args.out.mkdir(parents=True, exist_ok=False)
    write_csv(args.out / "diagnostic-raw.csv", raw)
    write_csv(args.out / "diagnostic-comparison.csv", rows)
    summary = {"analysis_id": args.analysis_id, "accepted_analysis_id": accepted["analysis_id"],
               "validated_runs": len(raw), "pdip_totals": totals,
               "selection_partition": "buffer-on matched refills = timely + fallback + no eligible",
               "limits": "No final-training split by buffer choice, identity migration, per-trigger context precision, or causal cache/MSHR ownership is available. Selection lead and prefetch latency have different cohorts; no cross-cohort causal claim.",
               "source_definitions": {"queue_cycles": "pfqWaitTicks/pfqDequeued/core period",
                                      "fill_cycles": "acceptToFillTicks/fillSamples/core period",
                                      "lateMshr": "demand serviced by prefetch MSHR response",
                                      "lateReady": "resident demand before whenReady"},
               "script_sha256": sha256(Path(__file__))}
    (args.out / "diagnostic-validation.json").write_text(json.dumps(summary, indent=2) + "\n")
    (args.out / Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(3, 1, figsize=(13, 10))
    names = [r["label"] for r in rows]
    for axis, fields, ylabel in (
            (axes[0], ("timelyUseful_change_pct", "lateUseful_change_pct"), "Request count change (%)"),
            (axes[1], ("accepted_change_pct", "unused_change_pct"), "Request count change (%)")):
        for offset, field, color in ((-.2, fields[0], "#3e86b9"), (.2, fields[1], "#ce7a4d")):
            axis.bar([i + offset for i in range(len(rows))], [r[field] for r in rows],
                     width=.4, label=field.replace("_change_pct", ""), color=color)
        axis.axhline(0, color="black", linewidth=.6)
        axis.set_xticks(range(len(rows)))
        axis.set_xticklabels(names, rotation=25, ha="right")
        axis.set_ylabel(ylabel)
        axis.legend()
    for offset, prefix, label in ((-.2, "t0_", "T0"), (.2, "on_", "Buffer on")):
        axes[2].bar([i + offset for i in range(len(rows))],
                    [r[prefix + "queue_cycles"] for r in rows], width=.4, label=label)
    axes[2].set_xticks(range(len(rows)))
    axes[2].set_xticklabels(names, rotation=25, ha="right")
    axes[2].set_ylabel("Mean PDIP PFQ wait (cycles)")
    axes[2].legend()
    fig.suptitle("Buffered trigger: request outcomes and issue queue delay")
    fig.tight_layout()
    for extension in ("png", "pdf"):
        fig.savefig(args.out / ("diagnostic-outcomes." + extension), dpi=180)
    print(json.dumps({"validated_runs": len(raw), "output": str(args.out)}, indent=2))


if __name__ == "__main__":
    main()
