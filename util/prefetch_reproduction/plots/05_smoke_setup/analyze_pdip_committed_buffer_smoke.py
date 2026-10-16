#!/usr/bin/env python3
"""Validate and plot the matched single-workload committed-buffer smoke."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

PDIP = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."
CORE = "board.processor.cores1.core."
FIELDS = (
    "finalizedFECs", "retiredMisses", "filteredNoDecodeStall",
    "criticalBlocks", "trainingEvents", "predictorHits",
    "predictorMisses", "ftqInsertions", "pdipQueueIssued",
    "pdipAcceptedRefills", "pdipOutstandingInflight", "targetTranslationRequests",
    "targetTranslationSuccess", "targetTranslationFailures", "resteerTriggers",
    "lastTakenTriggers", "bufferedTriggerObserved", "bufferedTriggerSelected",
    "bufferedTriggerTimelySelected", "bufferedTriggerFallback",
    "bufferedTriggerSquashed", "bufferedTriggerLookups",
    "bufferedTriggerSourceLookupMissing", "bufferedTriggerSourceLookupMismatch",
    "bufferedTriggerNoEligibleHistory", "bufferedTriggerNoSourceTraining",
    "bufferedRedirectSeen", "bufferedRedirectIgnored", "bufferedRedirectRejected",
    "bufferedRedirectDuplicate",
    "droppedCacheSnoop", "droppedMSHR", "droppedQueue",
)
V2_FIELDS = (
    "accepted", "translationStarted", "translationSuccess", "translationFailed",
    "timelyUseful", "lateUseful", "unused", "pending", "candidates",
    "candidateMerged", "pfqEnqueued", "pfqDequeued", "pfqCanceled", "pfqPending",
    "preQueueDropped", "duplicateDropped", "demandEpisodes", "demandMissEpisodes",
)


def objects(value):
    if isinstance(value, dict):
        if "type" in value and "path" in value:
            yield value
        for child in value.values():
            yield from objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from objects(child)


def stats(path):
    blocks, block = [], None
    for line in path.read_text().splitlines():
        if "Begin Simulation Statistics" in line:
            block = {}
        elif "End Simulation Statistics" in line:
            assert block is not None
            blocks.append(block)
            block = None
        elif block is not None:
            fields = line.split()
            if len(fields) >= 2:
                try:
                    block[fields[0]] = float(fields[1])
                except ValueError:
                    pass
    assert len(blocks) == 1, (path, len(blocks))
    return blocks[0]


def analyze(root, include_returns=False):
    out = root / "analysis"
    out.mkdir(exist_ok=True)
    rows = []
    for arm in ("pdip", "pdip-buffered"):
        run = root / "smoke/benchbase-twitter" / arm / "simpoint-3"
        status = json.loads((run / "exit-status.json").read_text())
        assert status["exit_code"] == 0 and status["complete"]
        assert not status.get("timed_out") and not status.get("cancelled")
        assert (run / "gem5.log").read_text().count("end of short instruction test") == 1
        assert not list(run.glob("*.sqlite*")) and not list(run.glob("*.db"))
        config = {x["path"]: x for x in objects(json.loads((run / "config.json").read_text()))}
        pdip = config[PDIP[:-1]]
        enabled = arm == "pdip-buffered"
        for key, value in dict(enabled=True, monitor_only=False,
                               event_trigger_training=not enabled,
                               buffered_trigger_training=enabled,
                               ignore_returns=not include_returns,
                               virtual_targets=True, tag_bits=10,
                               training_probability=25,
                               pdip_key_mode="unified-trigger",
                               source_relative_target_encoding=False,
                               target_encoding_usefulness_feedback=False,
                               buffered_trigger_entries=6,
                               buffered_trigger_queue_margin=10).items():
            assert pdip[key] == value, (arm, key, pdip[key], value)
        assert pdip["table_sets"] == 512 and pdip["table_assoc"] == 8
        for x in config.values():
            assert x["type"] != "MMUCache", x["path"]
            if x["type"] == "X86TLB":
                assert x["size"] == (1536 if x["path"].endswith(".l2") else 64)
                if x["path"].endswith(".l2"):
                    assert x["lookup_latency"] == 8
            if x["path"] == CORE + "branchPred.btb":
                assert x["numEntries"] == 8192
        s = stats(run / "stats.txt")
        row = dict(workload="benchbase-twitter", simpoint=3, arm=arm)
        row.update({f: int(s[PDIP + f]) for f in FIELDS})
        row["returnContextFecs"] = int(
            s[PDIP + "fecEventsByTriggerBranchType::Return"])
        if include_returns:
            assert row["returnContextFecs"] > 0, (arm, "return context missing")
            assert row["bufferedRedirectIgnored"] == 0
        lead = {int(k.rsplit("::", 1)[1]): int(v) for k, v in s.items()
                if k.startswith(PDIP + "bufferedTriggerLeadCycles::")
                and k.rsplit("::", 1)[1].isdigit()}
        samples = sum(lead.values())
        assert samples == row["bufferedTriggerSelected"]
        row["bufferedLeadSamples"] = samples
        row["bufferedLeadMeanCycles"] = (
            sum(age * count for age, count in lead.items()) / samples
            if samples else 0)
        row["bufferedLeadOver1000"] = sum(
            count for age, count in lead.items() if age > 1000)
        cumulative = 0
        row["bufferedLeadMedianCycles"] = 0
        for age, count in sorted(lead.items()):
            cumulative += count
            if cumulative * 2 >= samples:
                row["bufferedLeadMedianCycles"] = age
                break
        for f in V2_FIELDS:
            row[f] = int(s[PDIP + "prefetchMetricsV2." + f])
        row["instructions"] = int(s[CORE + "commitStats0.numInsts"])
        row["cycles"] = int(s[CORE + "numCycles"])
        row["ipc"] = row["instructions"] / row["cycles"]
        assert 10_000_000 <= row["instructions"] < 10_000_100
        assert row["accepted"] > 0 and row["translationStarted"] > 0
        assert row["accepted"] == row["pdipAcceptedRefills"] + row["pdipOutstandingInflight"]
        assert row["accepted"] == sum(row[f] for f in ("timelyUseful", "lateUseful", "unused", "pending"))
        assert row["translationStarted"] == row["translationSuccess"] + row["translationFailed"]
        assert row["translationStarted"] == row["pfqEnqueued"] + row["preQueueDropped"]
        assert row["pfqEnqueued"] == sum(row[f] for f in ("pfqDequeued", "pfqCanceled", "pfqPending"))
        assert row["pfqDequeued"] == row["accepted"] + row["duplicateDropped"]
        assert row["criticalBlocks"] <= row["finalizedFECs"]
        assert row["retiredMisses"] == row["finalizedFECs"] + row["filteredNoDecodeStall"]
        assert row["predictorHits"] + row["predictorMisses"] == row["ftqInsertions"]
        assert row["bufferedTriggerSelected"] == row["bufferedTriggerTimelySelected"] + row["bufferedTriggerFallback"]
        assert row["bufferedTriggerObserved"] == sum(row[f] for f in (
            "bufferedTriggerLookups", "bufferedTriggerSourceLookupMissing",
            "bufferedTriggerSourceLookupMismatch"))
        assert row["bufferedRedirectSeen"] == sum(row[f] for f in (
            "bufferedTriggerObserved", "bufferedRedirectIgnored",
            "bufferedRedirectRejected", "bufferedRedirectDuplicate"))
        assert (row["bufferedTriggerSelected"] > 0) == enabled
        rows.append(row)
    with (out / "metrics.csv").open("w") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    provenance = json.loads((root / "provenance.json").read_text())
    assert hashlib.sha256((root / "binary/gem5.fast").read_bytes()).hexdigest() == provenance["sha256"]
    validation = dict(passed=True, completed=2, total=2, stats_blocks_per_run=1,
                      include_returns=include_returns,
                      configured_pdip=PDIP[:-1], configured_core=CORE[:-1],
                      binary_sha256=provenance["sha256"], arms=rows)
    (out / "validation.json").write_text(json.dumps(validation, indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.6))
    fields = ("finalizedFECs", "criticalBlocks", "trainingEvents", "accepted")
    for i, row in enumerate(rows):
        axes[0].bar([j + (i - .5) * .36 for j in range(len(fields))],
                    [row[f] for f in fields], width=.36, label=row["arm"])
    axes[0].set_xticks(range(len(fields)), ["FECs", "Critical", "Updates", "Accepted"])
    axes[0].set_yscale("log")
    axes[0].set_ylabel("Raw events (log scale)")
    axes[0].legend()
    bars = axes[1].bar([r["arm"] for r in rows], [r["ipc"] for r in rows])
    axes[1].bar_label(bars, fmt="%.6f")
    axes[1].set_ylim(0, max(r["ipc"] for r in rows) * 1.15)
    axes[1].set_ylabel("IPC")
    fig.suptitle("Twitter / SimPoint 3 / 10M smoke (no suite aggregate)")
    fig.tight_layout()
    for suffix in ("png", "pdf"):
        fig.savefig(out / ("comparison." + suffix), dpi=180)
    print(json.dumps(validation, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--include-returns", action="store_true",
                        help="Require return-inclusive configuration and activity.")
    args = parser.parse_args()
    analyze(args.root.resolve(), include_returns=args.include_returns)
