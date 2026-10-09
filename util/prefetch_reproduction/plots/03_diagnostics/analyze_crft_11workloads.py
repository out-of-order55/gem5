#!/usr/bin/env python3
"""Validate and summarize the CRFT-only 11-workload matrix."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
from pathlib import Path


WORKLOADS = (
    "verilator", "kafka.final", "benchbase-tpcc2.no_security_features",
    "tomcat.dacapo-new", "benchbase-ycsb", "benchbase-twitter",
    "benchbase-voter", "benchbase-smallbank", "benchbase-tatp",
    "benchbase-sibench", "benchbase-noop",
)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def stats_from(path: Path, block_index: int = -1) -> dict[str, float]:
    marker = "---------- Begin Simulation Statistics ----------"
    blocks = path.read_text(errors="replace").split(marker)[1:]
    require(len(blocks) >= 2, f"{path}: fewer than two stats blocks")
    block = blocks[block_index]
    require(re.search(r"^-+\s+End Simulation Statistics\s+-+$", block,
                      re.MULTILINE) is not None,
            f"{path}: truncated final stats block")
    values: dict[str, float] = {}
    for line in block.splitlines():
        fields = line.split()
        if len(fields) < 2 or fields[0].startswith(("#", "-")):
            continue
        try:
            value = float(fields[1])
        except ValueError:
            continue
        if math.isfinite(value):
            values[fields[0]] = value
    return values


def get(values: dict[str, float], key: str, path: Path) -> float:
    require(key in values, f"{path}: missing stat {key}")
    value = values[key]
    require(math.isfinite(value), f"{path}: non-finite stat {key}")
    return value


def translation_outstanding(warmup, measurement, prefix, path):
    def residual(values):
        return get(values, prefix + "translationRequests", path) - (
            get(values, prefix + "translationSuccess", path) +
            get(values, prefix + "translationFailures", path))
    start = residual(warmup)
    return start, start + residual(measurement)


def check_run(root: Path, workload: str, history: bool = False) -> dict[str, object]:
    arm_root = root / "formal" / workload / "crft"
    runs = sorted(arm_root.glob("simpoint-*/"))
    require(len(runs) == 1, f"{workload}: expected one SimPoint run, found {len(runs)}")
    run = runs[0]
    for name in ("gem5.log", "stats.txt", "config.json", "config.ini", "time.txt",
                 "command.json", "exit-status.json"):
        require((run / name).is_file() and (run / name).stat().st_size,
                f"{workload}: missing or empty {name}")
    log = (run / "gem5.log").read_text(errors="replace")
    require(log.count("end of SimPoint interval") == 1,
            f"{workload}: completion marker count != 1")
    require(log.count("end of warmup, starting to simulate SimPoint") == 1,
            f"{workload}: warmup marker count != 1")
    require(not re.search(r"(?:fatal:|panic:|Assertion|Traceback|TIMEOUT)", log),
            f"{workload}: fatal/assertion/traceback/timeout in log")
    status = json.loads((run / "exit-status.json").read_text())
    require(status["complete"] and status["exit_code"] == 0
            and not status["timed_out"] and not status["cancelled"],
            f"{workload}: invalid exit status {status}")
    command = json.loads((run / "command.json").read_text())
    require(Path(command[0]).resolve() == (root / "binary/gem5.fast").resolve(),
            f"{workload}: wrong binary path")
    require(command[command.index("--warmup-insts") + 1] == "10000000"
            and command[command.index("--measurement-insts") + 1] == "100000000",
            f"{workload}: wrong measurement scope")
    board = json.loads((run / "config.json").read_text())["board"]
    core = board["processor"]["cores"][1]["core"]
    cache = board["cache_hierarchy"]["l1icaches"][1]
    wrapper = cache["prefetcher"]
    require(wrapper["type"] == "MultiPrefetcher", f"{workload}: wrong wrapper")
    children = wrapper["prefetchers"]
    require([child["type"] for child in children] ==
            ["FetchDirectedPrefetcher", "CallRegionPrefetcher"],
            f"{workload}: expected FDIP+CRFT children")
    fdip, crft = children
    require(fdip["cpu"] == core["path"] and crft["cpu"] == core["path"],
            f"{workload}: prefetcher attached to wrong core")
    require(fdip["pfq_size"] == 40 and fdip["tq_size"] == 64,
            f"{workload}: unexpected FDIP queue parameters")
    require(crft["crft_sets"] == 512 and crft["crft_assoc"] == 8
            and crft["pfq_size"] == crft["tq_size"] == 40
            and crft["request_budget"] == 4,
            f"{workload}: unexpected CRFT parameters")
    require(not core["branchPred"]["enableFecBtb"], f"{workload}: FEC-BTB enabled")
    values = stats_from(run / "stats.txt")
    warmup = stats_from(run / "stats.txt", 0)
    core_path, cache_path = core["path"], cache["path"]
    instructions = get(values, core_path + ".thread_0.numInsts", run / "stats.txt")
    cycles = get(values, core_path + ".numCycles", run / "stats.txt")
    ipc = get(values, core_path + ".ipc", run / "stats.txt")
    require(100_000_000 <= instructions <= 100_000_012,
            f"{workload}: wrong instruction count {instructions}")
    require(cycles > 0 and abs(instructions / cycles - ipc) < 1e-6,
            f"{workload}: IPC closure failed")
    demand_misses = get(values,
        cache_path + ".demandMisses::processor.cores1.core.inst", run / "stats.txt")
    rows: dict[str, object] = {
        "workload": workload,
        "simpoint": int(runs[0].name.removeprefix("simpoint-")),
        "instructions": instructions,
        "cycles": cycles,
        "ipc": instructions / cycles,
        "reported_ipc": ipc,
        "l1i_demand_misses": demand_misses,
        "l1i_mpki": demand_misses * 1000 / instructions,
        "host_seconds": get(values, "hostSeconds", run / "stats.txt"),
        "wall_seconds": status["wall_seconds"],
    }
    accepted_total = get(values, cache_path + ".HardPFReq.mshrMisses::total",
                         run / "stats.txt")
    accepted = {}
    for label, child in (("fdip", fdip), ("crft", crft)):
        child_path = child["path"]
        requestor = child_path.removeprefix("board.")
        accepted_key = cache_path + ".HardPFReq.mshrMisses::" + requestor
        issued = get(values, child_path + ".pfIssued", run / "stats.txt")
        if history and accepted_key not in values and issued == 0:
            accepted[label] = 0
        else:
            accepted[label] = get(values, accepted_key, run / "stats.txt")
        rows[label + "_accepted"] = accepted[label]
        rows[label + "_pfIssued"] = get(values, child_path + ".pfIssued",
                                         run / "stats.txt")
        rows[label + "_pfUseful"] = get(values, child_path + ".pfUseful",
                                         run / "stats.txt")
    rows["accepted_total"] = accepted_total
    rows["wrapper_pfIssued"] = get(values, wrapper["path"] + ".pfIssued",
                                    run / "stats.txt")
    rows["wrapper_pfLate"] = get(values, wrapper["path"] + ".pfLate",
                                  run / "stats.txt")
    checks = {
        "accepted_requestor_sum": accepted_total == accepted["fdip"] + accepted["crft"],
        "wrapper_request_closure": rows["wrapper_pfIssued"] ==
        accepted_total + rows["wrapper_pfLate"],
        "wrapper_drop_closure": rows["wrapper_pfLate"] == sum(
            get(values, wrapper["path"] + "." + name, run / "stats.txt")
            for name in ("pfHitInCache", "pfHitInMSHR", "pfHitInWB")),
    }
    require(accepted["fdip"] > 0, f"{workload}: no accepted FDIP requests")
    for name in ("lookups", "hits", "misses", "trainEvents", "trainAccepted",
                 "callTrainAccepted", "condTrainAccepted", "translationRequests",
                 "translationSuccess", "translationFailures", "dataPrefetches",
                 "targetPrefetches", "unusefulFeedback", "confidencePenalties",
                 "staleFeedback", "icacheMissesObserved", "btbUpdates", "pfIssued",
                 "pendingCalls", "pendingCallsPeak", "pendingCallsPruned", "pendingCallsSquashed"):
        rows["crft_" + name] = get(values, crft["path"] + "." + name,
                                    run / "stats.txt")
    prefix = crft["path"] + "."
    start, end = translation_outstanding(warmup, values, prefix, run / "stats.txt")
    rows["crft_translation_at_measurement_start"] = start
    rows["crft_translation_at_measurement_end"] = end
    checks.update({
        "crft_lookup_closure": rows["crft_lookups"] == rows["crft_hits"] + rows["crft_misses"],
        "crft_train_closure": rows["crft_trainAccepted"] ==
        rows["crft_callTrainAccepted"] + rows["crft_condTrainAccepted"],
        "crft_request_closure": rows["crft_translationRequests"] ==
        rows["crft_dataPrefetches"] + rows["crft_targetPrefetches"],
        "crft_feedback_closure": rows["crft_unusefulFeedback"] ==
        rows["crft_confidencePenalties"] + rows["crft_staleFeedback"],
        "crft_miss_closure": rows["crft_icacheMissesObserved"] == demand_misses,
        "crft_acceptance": rows["crft_pfIssued"] == rows["crft_accepted"],
        "crft_btb_disabled": rows["crft_btbUpdates"] == 0,
        "crft_translation_closure": all(0 <= rows[name] <= crft["tq_size"] for name in (
            "crft_translation_at_measurement_start", "crft_translation_at_measurement_end")),
        "crft_pending_bound": 0 <= rows["crft_pendingCalls"] <= rows["crft_pendingCallsPeak"] <= 4096,
    })
    if history:
        lifecycle_names = ("pendingCallsObserved", "pendingCallsCommitted",
                           "pendingCallsCorrected", "pendingCallsReset")
        for name in lifecycle_names:
            rows["crft_" + name] = get(values, prefix + name, run / "stats.txt")
        for label, block in (("warmup", warmup), ("final", values)):
            checks["crft_" + label + "_call_lifecycle"] = get(
                block, prefix + "pendingCallsObserved", run / "stats.txt") == sum(
                    get(block, prefix + name, run / "stats.txt") for name in (
                        "pendingCallsCommitted", "pendingCallsSquashed",
                        "pendingCallsCorrected", "pendingCallsPruned",
                        "pendingCallsReset", "pendingCalls"))
            checks["crft_" + label + "_no_unexplained_discard"] = get(
                block, prefix + "pendingCallsPruned", run / "stats.txt") == 0
    require(all(checks.values()), f"{workload}: failed checks {checks}")
    rows["checks_passed"] = True
    return rows


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    fields = sorted({field for row in rows for field in row})
    preferred = ["workload", "simpoint", "instructions", "cycles", "ipc",
                 "reported_ipc", "l1i_demand_misses", "l1i_mpki"]
    fields = [field for field in preferred if field in fields] + [
        field for field in fields if field not in preferred]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--history", action="store_true",
                        help="Require lifetime BPU-owned call lifecycle closure")
    args = parser.parse_args()
    root, out = args.root.resolve(), args.out.resolve()
    binary = root / "binary/gem5.fast"
    checksum = hashlib.sha256(binary.read_bytes()).hexdigest()
    require(checksum == (root / "binary/SHA256SUMS").read_text().split()[0],
            "Frozen binary SHA256 mismatch")
    import sqlite3
    for database in (root / "formal").rglob("*.sqlite"):
        with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
            require(connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)],
                    f"{database}: SQLite integrity failure")
    rows = [check_run(root, workload, args.history) for workload in WORKLOADS]
    out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "crft-per-workload.csv", rows)
    validation = {
        "status": "passed", "completed": "11/11", "workloads": WORKLOADS,
        "binary_sha256": checksum,
        "checks": "all completion, configuration and CRFT closure checks passed",
        "comparison_data": "FDIP/PDIP historical data are intentionally not mixed because their binary provenance differs",
    }
    (out / "validation.json").write_text(json.dumps(validation, indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    labels = [row["workload"] for row in rows]
    x = list(range(len(rows)))
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.2), constrained_layout=True)
    axes[0].bar(x, [row["ipc"] for row in rows], color="#54a24b")
    axes[0].set_ylabel("IPC")
    axes[0].set_title("FDIP+CRFT IPC")
    axes[1].bar(x, [row["l1i_mpki"] for row in rows], color="#4c78a8")
    axes[1].set_ylabel("L1I demand MPKI")
    axes[1].set_title("FDIP+CRFT L1I demand MPKI")
    for axis in axes:
        axis.set_xticks(x, labels, rotation=35, ha="right")
    for suffix in ("png", "pdf"):
        fig.savefig(out / f"crft-summary.{suffix}", dpi=180)
    plt.close(fig)
    print(json.dumps(validation, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
