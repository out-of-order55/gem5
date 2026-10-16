#!/usr/bin/env python3
"""Validate actual per-child metrics V2 instances and plot bounded smoke counts."""

import argparse
import csv
import json
import math
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from common import stats_blocks
from pdip_baseline import BASELINE_PARAMS

COUNTERS = (
    "dequeued accepted duplicateDropped duplicateCache duplicateMshr duplicateWB "
    "timelyUseful lateUseful lateMshr lateReady unused otherClosed otherInvalidated "
    "otherNoFill otherError unknown pending carryInTimely carryInLate carryInClosed "
    "timelyEpisodes demandEpisodes demandMissEpisodes demandUnknownEpisodes "
    "fillSamples acceptToFillTicks firstDemandSamples acceptToDemandTicks "
    "readyLeadTicks lateWaitTicks candidates candidateMerged candidateFiltered "
    "translationStarted physicalCandidates translationSuccess translationFailed "
    "translationPending translationTicks pfqEnqueued pfqDequeued pfqCanceled "
    "pfqPending preQueueDropped pfqWaitTicks"
).split()
SHARED = {"demandEpisodes", "demandMissEpisodes", "demandUnknownEpisodes"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_counts(stats, path):
    prefix = path + ".prefetchMetricsV2."
    values = {}
    for name in COUNTERS:
        require(prefix + name in stats, f"missing emitted {prefix + name}")
        value = stats[prefix + name]
        require(math.isfinite(value) and value >= 0 and value.is_integer(),
                f"invalid count {prefix + name}={value}")
        values[name] = int(value)
    return values


def check_counts(c, stats, path):
    checks = {
        "dequeue_closure": c["dequeued"] == c["accepted"] + c["duplicateDropped"],
        "duplicate_bins": c["duplicateDropped"] == sum(c[n] for n in
            ("duplicateCache", "duplicateMshr", "duplicateWB")),
        "accepted_closure": c["accepted"] == sum(c[n] for n in
            ("timelyUseful", "lateUseful", "unused", "otherClosed", "unknown", "pending")),
        "late_bins": c["lateUseful"] == c["lateMshr"] + c["lateReady"],
        "other_bins": c["otherClosed"] == sum(c[n] for n in
            ("otherInvalidated", "otherNoFill", "otherError")),
        "use_samples": c["firstDemandSamples"] == c["timelyUseful"] + c["lateUseful"],
        "candidate_closure": c["candidates"] == sum(c[n] for n in
            ("candidateMerged", "candidateFiltered", "translationStarted", "physicalCandidates")),
        "translation_closure": c["translationStarted"] == sum(c[n] for n in
            ("translationSuccess", "translationFailed", "translationPending")),
        "prequeue_closure": c["physicalCandidates"] + c["translationSuccess"] +
            c["translationFailed"] == c["pfqEnqueued"] + c["preQueueDropped"],
        "pfq_closure": c["pfqEnqueued"] == sum(c[n] for n in
            ("pfqDequeued", "pfqCanceled", "pfqPending")),
    }
    useful = c["timelyUseful"] + c["lateUseful"]
    fractions = {
        "accuracy": (useful, c["accepted"]),
        "dequeueEffectiveness": (useful, c["dequeued"]),
        "timelyRate": (c["timelyUseful"], useful),
        "timelyYield": (c["timelyUseful"], c["accepted"]),
        "duplicateDropRate": (c["duplicateDropped"], c["dequeued"]),
        "unresolvedRate": (c["unknown"] + c["pending"], c["accepted"]),
        "timelyCoverage": (c["timelyEpisodes"], c["demandEpisodes"]),
    }
    ratios = {}
    for name, (numerator, denominator) in fractions.items():
        key = path + ".prefetchMetricsV2." + name
        require(key in stats, f"missing emitted formula {key}")
        ratios[name] = numerator / denominator if denominator else None
        checks[name] = (math.isclose(stats[key], ratios[name], abs_tol=1e-6)
                        if denominator else math.isnan(stats[key]))
    require(all(checks.values()), f"{path}: failed {checks}; counts={c}")
    return checks, ratios


def validate(run, mode="smoke"):
    config = json.loads((run / "config.json").read_text())
    fs = "board" in config
    if fs:
        core = config["board"]["processor"]["cores"][1]["core"]
        cache = config["board"]["cache_hierarchy"]["l1icaches"][1]
        log = (run / "gem5.log").read_text()
        status = json.loads((run / "exit-status.json").read_text())
        require(status["complete"] and status["exit_code"] == 0,
                f"{run}: incomplete process")
        argv = json.loads((run / "command.json").read_text())
        if mode == "formal":
            require(log.count("end of SimPoint interval") == 1 and
                    log.count("end of warmup, starting to simulate SimPoint") == 1,
                    f"{run}: missing unique warmup/measurement markers")
            require("--test-insts" not in argv, f"{run}: smoke used as formal")
            limit = int(argv[argv.index("--measurement-insts") + 1])
            warmup = int(argv[argv.index("--warmup-insts") + 1])
        else:
            require(log.count("end of short instruction test") == 1,
                    f"{run}: missing test marker")
            limit = int(argv[argv.index("--test-insts") + 1])
    else:
        core = config["system"]["cpu"]
        cache = core["icache"]
        log = run.with_suffix(".log").read_text()
        require("Metrics V2 smoke exit: exiting with last active thread context (code 0)"
                in log, f"{run}: missing complete SE marker")
    require(not re.search(r"fatal:|panic:|Traceback|Assertion .*failed", log),
            f"{run}: simulation error")
    wrapper = cache["prefetcher"]
    children = (wrapper["prefetchers"] if wrapper["type"] == "MultiPrefetcher"
                else [wrapper])
    if isinstance(children, dict):
        children = [children]
    require(children[0]["type"] in ("FetchDirectedPrefetcher", "CallRegionPrefetcher"),
            f"{run}: unexpected topology")
    for child in children:
        require(child["cpu"] == core["path"], f"{run}: wrong child CPU")
        if child["type"] == "PriorityDirectedPrefetcher":
            require(child["pdip_key_mode"] == "unified-trigger" and
                    all(child[k] == v for k, v in BASELINE_PARAMS.items()),
                    f"{run}: wrong PDIP T0 params")
    require(not core["branchPred"]["enableFecBtb"], f"{run}: FEC-BTB enabled")
    blocks = stats_blocks(run / "stats.txt")
    require(blocks, f"{run}: no complete stats blocks")
    if fs and mode == "formal":
        require(len(blocks) >= 2, f"{run}: no warmup and measurement blocks")
        insts_key = core["path"] + ".thread_0.numInsts"
        require(warmup <= blocks[0][insts_key] <= warmup + 12,
                f"{run}: wrong warmup instructions")
    evidence = {"instances": [c["path"] for c in children], "blocks": []}
    rows = []
    for index, stats in enumerate(blocks):
        current = []
        block_checks = {}
        for child in children:
            path = child["path"]
            c = read_counts(stats, path)
            checks, ratios = check_counts(c, stats, path)
            if child["type"] == "PriorityDirectedPrefetcher":
                require(c["translationStarted"] == c["translationTicks"] == 0,
                        f"{run}: T0 unexpectedly translated")
            # Independent cache requestor accounting: gem5 can omit zero rows.
            key = cache["path"] + ".HardPFReq.mshrMisses::" + path.split(".", 1)[1]
            require(stats.get(key, 0) == c["accepted"],
                    f"{run}: wrong accepted requestor {key}")
            current.append(c)
            block_checks[path] = checks
            if index == len(blocks) - 1:
                rows.append({"test": str(run), "prefetcher": child["type"],
                             "instance": path, **c, **ratios})
        total = read_counts(stats, wrapper["path"])
        if wrapper["type"] == "MultiPrefetcher":
            check_counts(total, stats, wrapper["path"])
            require(all(total[k] == sum(c[k] for c in current)
                        for k in COUNTERS if k not in SHARED),
                    f"{run}: wrapper/child sum mismatch")
        require(all(c[k] == total[k] for c in current for k in SHARED),
                f"{run}: inconsistent shared denominator")
        require(total["demandEpisodes"] == sum(c["timelyEpisodes"] for c in current)
                + total["demandMissEpisodes"] + total["demandUnknownEpisodes"],
                f"{run}: coverage closure failure")
        if fs and (mode == "smoke" or index == len(blocks) - 1):
            insts = stats[core["path"] + ".thread_0.numInsts"]
            require(limit <= insts <= limit + 12, f"{run}: wrong ROI instructions")
        evidence["blocks"].append(block_checks)
    if "reset" in run.name:
        require(len(blocks) >= 2 and "explicit ROI reset" in log,
                f"{run}: reset not exercised")
        require(sum(r["carryInTimely"] + r["carryInLate"] + r["carryInClosed"]
                    for r in rows) > 0, f"{run}: carry-in not exercised")
    if "nosnoop" in run.name:
        require(sum(r["duplicateDropped"] for r in rows) > 0,
                f"{run}: duplicates not exercised")
    require(all(r["unknown"] == 0 for r in rows), f"{run}: unexplained request closures")
    return rows, evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("smoke", "formal"), default="smoke")
    parser.add_argument("--run-dir", action="append", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    rows, evidence = [], {}
    for run in args.run_dir:
        current, checks = validate(run, args.mode)
        rows.extend(current)
        evidence[str(run)] = checks
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "metrics-v2.csv").open("w") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    (args.out / "validation.json").write_text(json.dumps(evidence, indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(10, max(4, len(rows) * 0.35)))
    left = [0] * len(rows)
    for field, color in (("timelyUseful", "#278654"), ("lateUseful", "#287eb7"),
                         ("unused", "#bc7634"), ("otherClosed", "#9c565c"),
                         ("unknown", "#b93883"), ("pending", "#888888")):
        values = [r[field] for r in rows]
        ax.barh(range(len(rows)), values, left=left, label=field, color=color)
        left = [a + b for a, b in zip(left, values)]
    labels = []
    for r in rows:
        run = Path(r["test"])
        case = (run.parents[2].name + " / " + run.parent.name
                if run.name.startswith("simpoint-") else run.name)
        short = {"FetchDirectedPrefetcher": "FDIP",
                 "PriorityDirectedPrefetcher": "PDIP",
                 "CallRegionPrefetcher": "CRFT"}[r["prefetcher"]]
        labels.append(case + " / " + short)
    ax.set_yticks(range(len(rows)), labels)
    ax.invert_yaxis()
    ax.set_xlabel("Accepted request outcomes (formal ROI)" if args.mode == "formal"
                  else "Accepted request outcomes (bounded smoke only)")
    ax.legend(ncol=3, fontsize=8)
    fig.tight_layout()
    for suffix in ("png", "pdf"):
        fig.savefig(args.out / ("metrics-v2." + suffix), dpi=180)
    print(f"validated={len(args.run_dir)} cases, {len(rows)} child rows; closures passed")


if __name__ == "__main__":
    main()
