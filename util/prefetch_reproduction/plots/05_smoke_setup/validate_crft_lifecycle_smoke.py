#!/usr/bin/env python3
"""Validate bounded FS CRFT lifecycle tests without performance normalization."""

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from common import stats_blocks


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate(run, expected_insts, binary_hash, history=False):
    for name in ("gem5.log", "stats.txt", "config.json", "config.ini",
                 "command.json", "time.txt", "exit-status.json"):
        require((run / name).is_file() and (run / name).stat().st_size > 0,
                f"{run}: missing or empty {name}")
    argv = json.loads((run / "command.json").read_text())
    require(int(argv[argv.index("--test-insts") + 1]) == expected_insts,
            f"{run}: wrong instruction limit")
    require(hashlib.sha256(Path(argv[0]).read_bytes()).hexdigest() == binary_hash,
            f"{run}: binary hash changed")
    status = json.loads((run / "exit-status.json").read_text())
    require(status["complete"] and status["exit_code"] == 0
            and not status["timed_out"] and not status["cancelled"],
            f"{run}: failed process {status}")
    log = (run / "gem5.log").read_text(errors="replace")
    require(log.count("end of short instruction test") == 1,
            f"{run}: missing or duplicate marker")
    require(not re.search(r"fatal:|panic:|Assertion .*failed|Traceback", log),
            f"{run}: error in log")
    board = json.loads((run / "config.json").read_text())["board"]
    core = board["processor"]["cores"][1]["core"]
    cache = board["cache_hierarchy"]["l1icaches"][1]
    wrapper = cache["prefetcher"]
    require(wrapper["type"] == "MultiPrefetcher", f"{run}: wrong wrapper")
    require([p["type"] for p in wrapper["prefetchers"]] ==
            ["FetchDirectedPrefetcher", "CallRegionPrefetcher"],
            f"{run}: wrong prefetcher configuration")
    fdip, crft = wrapper["prefetchers"]
    require(fdip["cpu"] == crft["cpu"] == core["path"],
            f"{run}: wrong configured core")
    require(crft["crft_sets"] == 512 and crft["crft_assoc"] == 8
            and crft["pfq_size"] == 40 and crft["tq_size"] == 40,
            f"{run}: wrong CRFT parameters")
    require(not core["branchPred"]["enableFecBtb"], f"{run}: FEC-BTB enabled")
    require(board["cache_line_size"] == 64, f"{run}: wrong line size")
    blocks = stats_blocks(run / "stats.txt")
    require(len(blocks) >= 1, f"{run}: missing complete stats block")
    # Explicit SIGUSR1 progress dumps do not reset counters.
    for block in blocks:
        current = block[crft["path"] + ".pendingCalls"]
        peak = block[crft["path"] + ".pendingCallsPeak"]
        require(0 <= current <= peak <= 4096, f"{run}: pending state grew out of bounds")
    stats = blocks[-1]

    def get(key):
        require(key in stats and math.isfinite(stats[key]), f"{run}: missing {key}")
        return stats[key]

    row = {"test": run.parents[2].name, "workload": run.parents[1].name,
           "sid": int(run.name.removeprefix("simpoint-")),
           "instructions": get(core["path"] + ".thread_0.numInsts"),
           "core0_instructions": get(board["processor"]["cores"][0]["core"]["path"] + ".thread_0.numInsts"),
           "system_instructions": get("simInsts"),
           "host_seconds": get("hostSeconds"),
           "wall_seconds": status["wall_seconds"]}
    names = (
        "pendingCalls", "pendingCallsPeak", "pendingCallsPruned", "pendingCallsSquashed",
        "lookups", "hits", "misses", "trainEvents", "trainAccepted",
        "callTrainAccepted", "condTrainAccepted", "translationRequests",
        "translationSuccess", "translationFailures", "dataPrefetches", "targetPrefetches",
        "unusefulFeedback", "confidencePenalties", "staleFeedback",
        "icacheMissesObserved", "btbUpdates", "pfIssued", "pfUseful",
    )
    if history:
        names += ("pendingCallsObserved", "pendingCallsCommitted",
                  "pendingCallsCorrected", "pendingCallsReset")
    row.update({name: get(crft["path"] + "." + name) for name in names})
    requestor = crft["path"].removeprefix("board.")
    accepted_prefix = cache["path"] + ".HardPFReq.mshrMisses::"
    accepted_key = accepted_prefix + requestor
    if accepted_key not in stats and history and row["pfIssued"] == 0:
        # gem5 omits unused requestor rows; prove zero from the emitted vector.
        other_requests = sum(value for key, value in stats.items()
                             if key.startswith(accepted_prefix)
                             and key != accepted_prefix + "total")
        require(get(accepted_prefix + "total") == other_requests,
                f"{run}: omitted requestor has unexplained accepted requests")
        row["accepted"] = 0
    else:
        row["accepted"] = get(accepted_key)
    row["demand_misses"] = get(cache["path"] + ".demandMisses::processor.cores1.core.inst")
    row["translation_residual"] = row["translationRequests"] - (
        row["translationSuccess"] + row["translationFailures"])
    checks = {
        "instruction_limit": expected_insts <= row["instructions"] <= expected_insts + 12,
        "pending_bound": 0 <= row["pendingCalls"] <= row["pendingCallsPeak"] <= 4096,
        "pending_activity": row["pendingCallsPeak"] > 0,
        "lookup": row["lookups"] == row["hits"] + row["misses"],
        "training": row["trainAccepted"] == (
            row["callTrainAccepted"] + row["condTrainAccepted"]) <= row["trainEvents"],
        "request": row["translationRequests"] == row["dataPrefetches"] + row["targetPrefetches"],
        "translation": 0 <= row["translation_residual"] <= crft["tq_size"],
        "feedback": row["unusefulFeedback"] == row["confidencePenalties"] + row["staleFeedback"],
        "demand": row["icacheMissesObserved"] == row["demand_misses"],
        "accepted": row["pfIssued"] == row["accepted"],
        "btb": row["btbUpdates"] == 0,
        "active": all(row[name] > 0 for name in (
            "host_seconds", "wall_seconds", "lookups", "trainAccepted",
            "translationRequests", "pfIssued")),
    }
    if history:
        checks["call_lifecycle"] = row["pendingCallsObserved"] == sum(row[name] for name in (
            "pendingCallsCommitted", "pendingCallsSquashed", "pendingCallsCorrected",
            "pendingCallsPruned", "pendingCallsReset", "pendingCalls"))
        checks["no_unexplained_discard"] = row["pendingCallsPruned"] == 0
        checks["active"] = all(row[name] > 0 for name in (
            "host_seconds", "wall_seconds", "lookups", "trainAccepted", "translationRequests"))
    require(all(checks.values()), f"{run}: failed closures {checks}; {row}")
    for database in run.rglob("*.sqlite"):
        with sqlite3.connect(f"file:{database.resolve()}?mode=ro", uri=True) as connection:
            require(connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)],
                    f"{database}: integrity failure")
    return row, {"instance": crft["path"], "stats_blocks": len(blocks), "checks": checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--history", action="store_true",
                        help="Validate history-owned call lifecycle counters")
    parser.add_argument("--case", action="append", nargs=4,
                        metavar=("GROUP", "WORKLOAD", "SID", "INSTS"),
                        help="Explicit bounded smoke case; repeat for each run")
    args = parser.parse_args()
    binary_hash = hashlib.sha256((args.root / "binary/gem5.fast").read_bytes()).hexdigest()
    scope = (
        ("fs-100k-retry", "benchbase-tpcc2.no_security_features", 2, 100000),
        ("fs-5m", "benchbase-tpcc2.no_security_features", 2, 5000000),
        ("fs-5m", "tomcat.dacapo-new", 1, 5000000),
    )
    if args.case:
        scope = [(group, workload, int(sid), int(insts))
                 for group, workload, sid, insts in args.case]
    rows, checks = [], {}
    for group, workload, sid, instructions in scope:
        run = args.root / group / workload / "crft" / f"simpoint-{sid}"
        row, validation = validate(run, instructions, binary_hash, args.history)
        rows.append(row)
        checks[f"{group}/{workload}"] = validation
    if not args.history:
        require(any(r["pendingCallsPruned"] > 0 for r in rows), "Pruning counter stayed zero")
    require(any(r["pendingCallsSquashed"] > 0 for r in rows), "Squash counter stayed zero")
    require(any(r["pfIssued"] > 0 for r in rows), "No smoke case issued CRFT requests")
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "lifecycle-smoke.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    validation = {"status": "passed", "completed": f"{len(rows)}/{len(scope)}", "binary_sha256": binary_hash,
                  "runs": checks, "limits": "Bounded smoke tests only. No formal performance claim."}
    (args.out / "validation.json").write_text(json.dumps(validation, indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.8), constrained_layout=True)
    labels = [f"{r['workload'].split('.')[0]}\n{int(r['instructions']) // 1000}K inst" for r in rows]
    axes[0].bar(labels, [r["pendingCallsPeak"] for r in rows], color="#287e74")
    axes[0].set_ylabel("Lifetime pending-call peak")
    axes[1].bar(labels, [r["host_seconds"] for r in rows], color="#c47841")
    axes[1].set_ylabel("Host simulation seconds")
    fig.suptitle("CRFT lifecycle smoke validation")
    for suffix in ("png", "pdf"):
        fig.savefig(args.out / f"lifecycle-smoke.{suffix}", dpi=180)
    plt.close(fig)
    print(json.dumps({"status": "passed", "rows": rows}, indent=2))


if __name__ == "__main__":
    main()
