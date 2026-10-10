"""Check CRFT's configured instance and complete SE smoke stats block."""

import argparse
import csv
import json
import math
from pathlib import Path
import re


def validate(run, history=False):
    config = json.loads((run / "config.json").read_text())
    cpu = config["system"]["cpu"]
    cache = cpu["icache"]
    crft = cache["prefetcher"]
    assert crft["type"] == "CallRegionPrefetcher"
    assert crft["cpu"] == cpu["path"] and cpu["decoupledFrontEnd"]
    assert config["system"]["cache_line_size"] == 64
    assert crft["crft_sets"] == 16 and crft["crft_assoc"] == 4
    assert crft["use_virtual_addresses"] and crft["estimated_service_latency"] == 40
    physical = crft.get("physical_requests", False)
    log = (run / "gem5.log").read_text()
    assert "CRFT smoke exit: exiting with last active thread context (code 0)" in log
    assert not re.search(r"fatal:|panic:|Assertion .*failed", log)
    text = (run / "stats.txt").read_text()
    blocks = re.findall(
        r"Begin Simulation Statistics -+\s*(.*?)\s*-+ End Simulation Statistics",
        text, re.S,
    )
    assert len(blocks) == 1, "Smoke must have exactly one complete stats block"
    stats = {}
    for line in blocks[0].splitlines():
        fields = line.split()
        if len(fields) > 1:
            try:
                stats[fields[0]] = float(fields[1])
            except ValueError:
                pass

    def get(name):
        assert name in stats, f"Missing intended-instance statistic: {name}"
        assert math.isfinite(stats[name]), name
        return stats[name]

    names = (
        "lookups", "hits", "misses", "trainEvents", "trainAccepted",
        "callTrainAccepted", "condTrainAccepted", "unusefulFeedback",
        "confidencePenalties", "staleFeedback", "dataPrefetches",
        "targetPrefetches", "btbUpdates", "budgetDrops", "translationRequests",
        "translationSuccess", "translationFailures", "icacheMissesObserved",
        "decodeStallEvents", "backendStallEvents", "commitMatches",
        "contextMisses", "highCostCandidates", "pfIssued", "pfUseful",
        "pendingCalls", "pendingCallsPeak", "pendingCallsPruned", "pendingCallsSquashed",
    )
    if history:
        names += ("pendingCallsObserved", "pendingCallsCommitted",
                  "pendingCallsCorrected", "pendingCallsReset")
    if "physical_requests" in crft:
        names += ("physicalMapHits", "physicalMapMisses", "physicalRequests")
    row = {"test": run.name, **{name: get(crft["path"] + "." + name)
                               for name in names}}
    requestor = crft["path"].removeprefix("system.")
    row["demandMisses"] = get(cache["path"] + ".demandMisses::cpu.inst")
    row["accepted"] = get(cache["path"] + ".HardPFReq.mshrMisses::" + requestor)
    row["translationResidual"] = row["translationRequests"] - (
        row["translationSuccess"] + row["translationFailures"])
    checks = {
        "lookup": row["lookups"] == row["hits"] + row["misses"],
        "training": row["trainAccepted"] == (
            row["callTrainAccepted"] + row["condTrainAccepted"]) <= row["trainEvents"],
        "request": row["translationRequests"] + row.get("physicalRequests", 0) == (
            row["dataPrefetches"] + row["targetPrefetches"]),
        "translation": 0 <= row["translationResidual"] <= crft["tq_size"],
        "miss_observation": row["icacheMissesObserved"] == row["demandMisses"],
        "acceptance": row["pfIssued"] == row["accepted"],
        "feedback": row["unusefulFeedback"] == (
            row["confidencePenalties"] + row["staleFeedback"]),
        "commit": row["commitMatches"] <= row["icacheMissesObserved"],
        "owner": row["contextMisses"] + row["highCostCandidates"] <= row["commitMatches"],
        "btb": row["btbUpdates"] > 0 if cpu["branchPred"]["enableFecBtb"] else
               row["btbUpdates"] == 0,
        "nonzero": all(row[name] > 0 for name in (
            "lookups", "hits", "misses", "callTrainAccepted", "condTrainAccepted",
            "dataPrefetches", "targetPrefetches", "decodeStallEvents", "highCostCandidates",
            "pfIssued", "pfUseful", "unusefulFeedback", "confidencePenalties")),
        "no_translation_fault": row["translationFailures"] == 0,
        "pending_bound": 0 <= row["pendingCalls"] <= row["pendingCallsPeak"] <= 4096,
        "pending_activity": row["pendingCallsPeak"] > 0,
    }
    if physical:
        checks["physical_activity"] = row["physicalMapHits"] >= row["physicalRequests"] > 0
        checks["translation_bypass"] = all(row[name] == 0 for name in (
            "translationRequests", "translationSuccess", "translationFailures"))
    else:
        checks["translation_activity"] = row["translationRequests"] > 0 and row["translationSuccess"] > 0
        checks["physical_disabled"] = all(row.get(name, 0) == 0 for name in (
            "physicalMapHits", "physicalMapMisses", "physicalRequests"))
    if history:
        checks["call_lifecycle"] = row["pendingCallsObserved"] == sum(row[name] for name in (
            "pendingCallsCommitted", "pendingCallsSquashed", "pendingCallsCorrected",
            "pendingCallsPruned", "pendingCallsReset", "pendingCalls"))
        checks["no_unexplained_discard"] = row["pendingCallsPruned"] == 0
        checks["history_squash"] = row["pendingCallsSquashed"] > 0
    assert all(checks.values()), f"CRFT smoke closure failed: {checks}; values={row}"
    return row, {"checks": checks, "instance": crft["path"], "stats_blocks": 1}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, action="append", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--history", action="store_true")
    args = parser.parse_args()
    validated = [validate(run, args.history) for run in args.run_dir]
    rows, checks = zip(*validated)
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "smoke.csv").open("w", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    (args.out / "closure.json").write_text(json.dumps(
        {"status": "passed", "tests": dict(zip((r["test"] for r in rows), checks)),
         "limits": "SE integration tests only; no performance or causal claim. "
                   "pfUnused is excluded; table generation and multi-owner cases "
                   "are checked by C++ unit tests."}, indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(7, 3.5))
    for index, row in enumerate(rows):
        ax.bar(index, sum(checks[index]["checks"].values()), color="#167b62")
    ax.set_xticks(range(len(rows)), [r["test"] for r in rows])
    ax.set_ylabel("Passed smoke checks")
    ax.set_title("CRFT integration validation")
    ax.set_ylim(0, len(checks[0]["checks"]) + 1)
    fig.tight_layout()
    for extension in ("png", "pdf"):
        fig.savefig(args.out / f"smoke.{extension}")
    print(json.dumps({"status": "passed", "rows": rows}, indent=2))


if __name__ == "__main__":
    main()
