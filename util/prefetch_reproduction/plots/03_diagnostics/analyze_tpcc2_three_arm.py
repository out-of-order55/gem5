#!/usr/bin/env python3
"""Gate all three TPCC2 arms before emitting performance tables or figures."""

from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pdip_baseline import BASELINE_KEY, BASELINE_PARAMS, BASELINE_VERSION, sha256_file


ARMS = ("fdip", "pdip", "crft")
LABELS = {"fdip": "FDIP", "pdip": "FDIP+PDIP T0", "crft": "FDIP+CRFT"}
WORKLOAD = "benchbase-tpcc2.no_security_features"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def stats_from(path, smoke):
    blocks = path.read_text(errors="replace").split("---------- Begin Simulation Statistics ----------")[1:]
    require(len(blocks) >= (1 if smoke else 2), f"{path}: missing stats/reset block")
    require(re.search(r"^-+\s+End Simulation Statistics\s+-+$", blocks[-1], re.M),
            f"{path}: truncated final stats block")
    values = {}
    for line in blocks[-1].splitlines():
        fields = line.split()
        if len(fields) > 1:
            try:
                values[fields[0]] = float(fields[1])
            except ValueError:
                pass
    return values


def normalize(value):
    if isinstance(value, dict):
        return {key: normalize(item) for key, item in value.items() if key not in ("name", "path")}
    if isinstance(value, list):
        return [normalize(item) for item in value]
    return value


def check_run(root, runs, arm, smoke):
    run = runs / arm / WORKLOAD / "simpoint-2"
    for name in ("gem5.log", "stats.txt", "config.json", "config.ini", "time.txt", "exit-status.json"):
        require((run / name).is_file() and (run / name).stat().st_size, f"{arm}: missing {name}")
    exit_status = json.loads((run / "exit-status.json").read_text())
    require(exit_status["exit_code"] == 0 and exit_status["complete"], f"{arm}: failed runner status")
    log = (run / "gem5.log").read_text(errors="replace")
    marker = "end of short instruction test" if smoke else "end of SimPoint interval"
    require(log.count(marker) == 1, f"{arm}: completion marker count != 1")
    require(not re.search(r"fatal:|panic:|Assertion .*failed|Traceback", log), f"{arm}: fatal log")
    if not smoke:
        require(log.count("end of warmup, starting to simulate SimPoint") == 1 and
                "warmup=1000000, measurement=1000000" in log, f"{arm}: wrong measurement scope")
    config = json.loads((run / "config.json").read_text())["board"]
    cores = config["processor"]["cores"]
    core = cores[1]["core"]
    cache = config["cache_hierarchy"]["l1icaches"][1]
    wrapper = cache["prefetcher"]
    require(config["cache_line_size"] == 64 and core["decoupledFrontEnd"], f"{arm}: frontend mismatch")
    require(wrapper["type"] == "MultiPrefetcher", f"{arm}: wrong prefetch wrapper")
    children = wrapper["prefetchers"]
    expected = ["FetchDirectedPrefetcher"] + {
        "fdip": [], "pdip": ["PriorityDirectedPrefetcher"], "crft": ["CallRegionPrefetcher"]}[arm]
    require([child["type"] for child in children] == expected, f"{arm}: wrong child ordering")
    for cpu in cores:
        bpu = cpu["core"]["branchPred"]
        require(bpu["btb"]["numEntries"] == 8192 and not bpu["enableFecBtb"] and
                not bpu["enableIdealFecBtb"] and not bpu["enableIdealFecBim"] and
                bpu.get("victimBtb") is None,
                f"{arm}: noncanonical BTB configuration")
    for child in children:
        require(child["cpu"] == core["path"], f"{arm}: incorrect child core")
    fdip = children[0]
    require(fdip["pfq_size"] == 40 and fdip["tq_size"] == 64, f"{arm}: FDIP queue mismatch")
    if arm == "pdip":
        pdip = children[1]
        for key, value in BASELINE_PARAMS.items():
            require(pdip[key] == value, f"PDIP T0 mismatch {key}: {pdip[key]}")
        require(pdip["pdip_key_mode"] == BASELINE_KEY and not pdip["target_dictionary"] and
                not pdip["use_trigger_position"] and not pdip["fec_filter_confirmation"] and
                not pdip["fec_bloom_filter"], "PDIP T0 mechanism mismatch")
    if arm == "crft":
        crft = children[1]
        require(crft["crft_enable"] and crft["crft_sets"] == 512 and crft["crft_assoc"] == 8 and
                crft["request_budget"] == 4 and crft["estimated_service_latency"] == 40 and
                crft["fec_btb_decoder"] is None and crft["on_inst"] and
                not crft["on_data"] and crft["on_miss"], "CRFT footprint/probe configuration mismatch")
    values = stats_from(run / "stats.txt", smoke)

    def get(key):
        require(key in values and math.isfinite(values[key]), f"{arm}: missing/nonfinite {key}")
        return values[key]

    instructions = get(core["path"] + ".thread_0.numInsts")
    cycles = get(core["path"] + ".numCycles")
    expected_insts = 100000 if smoke else 1000000
    require(expected_insts <= instructions <= expected_insts + 12 and cycles > 0,
            f"{arm}: wrong instruction count {instructions}")
    require(abs(instructions / cycles - get(core["path"] + ".ipc")) <= 1e-6, f"{arm}: IPC closure")
    row = {"arm": arm, "workload": WORKLOAD, "sid": 2,
           "instructions": instructions, "cycles": cycles, "ipc": instructions / cycles,
           "l1i_demand_misses": get(cache["path"] + ".demandMisses::processor.cores1.core.inst"),
           "branch_mispredicts": get(core["path"] + ".commit.branchMispredicts"),
           "fetch_icache_stall_cycles": get(core["path"] + ".fetchStats0.icacheStallCycles"),
           "decode_idle_cycles": get(core["path"] + ".decode.status::Idle"),
           "decode_blocked_cycles": get(core["path"] + ".decode.status::Blocked")}
    row["l1i_mpki"] = row["l1i_demand_misses"] * 1000 / instructions
    row["branch_mpki"] = row["branch_mispredicts"] * 1000 / instructions
    checks = {}
    accepted_total = get(cache["path"] + ".HardPFReq.mshrMisses::total")
    accepted_sum = 0
    for child in children:
        label = {"FetchDirectedPrefetcher": "fdip", "PriorityDirectedPrefetcher": "pdip",
                 "CallRegionPrefetcher": "crft"}[child["type"]]
        prefix = child["path"]
        row[label + "_accepted"] = get(cache["path"] + ".HardPFReq.mshrMisses::" +
                                        prefix.removeprefix("board."))
        for name in ("pfIssued", "pfUseful"):
            row[label + "_" + name] = get(prefix + "." + name)
        accepted_sum += row[label + "_accepted"]
    row["accepted_total"] = accepted_total
    row["wrapper_dequeued"] = get(wrapper["path"] + ".pfIssued")
    row["wrapper_duplicate_drops"] = get(wrapper["path"] + ".pfLate")
    checks["accepted_requestors"] = accepted_total == accepted_sum
    checks["wrapper_dequeue"] = row["wrapper_dequeued"] == accepted_total + row["wrapper_duplicate_drops"]
    checks["wrapper_drops"] = row["wrapper_duplicate_drops"] == sum(
        get(wrapper["path"] + "." + name) for name in ("pfHitInCache", "pfHitInMSHR", "pfHitInWB"))
    checks["fdip_active"] = row["fdip_accepted"] > 0
    if arm == "pdip":
        prefix = children[1]["path"]
        for name in ("pdipQueueIssued", "pdipAccepted", "pdipDropped", "instCacheMisses",
                     "trainingEvents", "ftqInsertions", "tableLookups", "pdipPrefetchFills"):
            row["pdip_" + name] = get(prefix + "." + name)
        checks["pdip_issue"] = row["pdip_pdipQueueIssued"] == row["pdip_pdipAccepted"] + row["pdip_pdipDropped"]
        checks["pdip_acceptance"] = row["pdip_pdipAccepted"] == row["pdip_accepted"]
        checks["pdip_miss_probe"] = row["pdip_instCacheMisses"] == row["l1i_demand_misses"]
        checks["pdip_lookup"] = row["pdip_tableLookups"] == row["pdip_ftqInsertions"] == get(core["path"] + ".ftq.inserts")
        checks["pdip_active"] = row["pdip_trainingEvents"] > 0 and row["pdip_accepted"] > 0
    if arm == "crft":
        prefix = children[1]["path"]
        for name in ("lookups", "hits", "misses", "trainEvents", "trainAccepted", "callTrainAccepted",
                     "condTrainAccepted", "unusefulFeedback", "confidencePenalties", "staleFeedback",
                     "translationRequests", "translationSuccess", "translationFailures", "dataPrefetches",
                     "targetPrefetches", "icacheMissesObserved", "btbUpdates"):
            row["crft_" + name] = get(prefix + "." + name)
        def cr(name):
            return row["crft_" + name]
        checks["crft_lookup"] = cr("lookups") == cr("hits") + cr("misses")
        checks["crft_training"] = cr("trainAccepted") == cr("callTrainAccepted") + cr("condTrainAccepted") <= cr("trainEvents")
        checks["crft_requests"] = cr("translationRequests") == cr("dataPrefetches") + cr("targetPrefetches")
        residual = cr("translationRequests") - cr("translationSuccess") - cr("translationFailures")
        row["crft_translation_boundary_residual"] = residual
        checks["crft_translation_boundary"] = abs(residual) <= children[1]["tq_size"]
        checks["crft_feedback"] = cr("unusefulFeedback") == cr("confidencePenalties") + cr("staleFeedback")
        checks["crft_miss_probe"] = cr("icacheMissesObserved") == row["l1i_demand_misses"]
        checks["crft_acceptance"] = row["crft_pfIssued"] == row["crft_accepted"]
        checks["crft_btb_off"] = cr("btbUpdates") == 0
        checks["crft_active"] = cr("lookups") > 0 and cr("trainAccepted") > 0 and row["crft_accepted"] > 0
    for database in run.glob("*.sqlite"):
        with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
            require(connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)],
                    f"{database}: integrity failure")
    require(all(checks.values()), f"{arm}: failed closures {checks}")
    return row, {"checks": checks, "core": core["path"], "cache": cache["path"],
                 "prefetchers": {child["type"]: child["path"] for child in children}}, normalize(fdip), normalize(core)


def analyze(args):
    root, runs = args.root.resolve(), args.runs.resolve()
    smoke = args.mode == "smoke"
    manifest = json.loads((root / "frozen-manifest.json").read_text())
    require(sha256_file(root / "binary/gem5.fast") == manifest["binary_sha256"], "binary checksum changed")
    matrix = json.loads((runs / "matrix-status.json").read_text())
    require(matrix["completed"] == 3 and matrix["failed"] == 0 and matrix["frozen_inputs_rechecked"],
            "runner/checksum acceptance failed")
    require(matrix["mode"] == args.mode, "runner mode mismatch")
    processes = subprocess.check_output(["ps", "-eo", "pid,args"], text=True)
    residual = [line for line in processes.splitlines()
                if str(root / "binary/gem5.fast") in line and "--outdir=" + str(runs) in line]
    require(not residual, f"residual gem5 processes: {residual}")
    checked = [check_run(root, runs, arm, smoke) for arm in ARMS]
    rows = [item[0] for item in checked]
    require(checked[0][2] == checked[1][2] == checked[2][2], "FDIP parameters differ across arms")
    # Predictor and pipeline parameters must match, except attached prefetcher object paths.
    require(checked[0][3] == checked[1][3] == checked[2][3], "CPU/BPU parameters differ across arms")
    validation = {"status": "passed", "completed": 3, "total": 3, "mode": args.mode,
                  "binary_sha256": manifest["binary_sha256"], "baseline_version": BASELINE_VERSION,
                  "fdip_parameters_equal": True, "cpu_parameters_equal": True,
                  "ended_at": matrix["ended_at"], "residual_processes": residual,
                  "arms": {arm: item[1] for arm, item in zip(ARMS, checked)},
                  "limits": ["TPCC2 SID2 only; no whole-workload or multi-workload aggregate.",
                             "pfUseful is window-local; warmup/measurement in-flight ownership overlaps.",
                             "Translation residual is bounded by TQ capacity across reset.",
                             "Hardware table sizes and mechanisms differ; no causal claim from IPC alone."]}
    args.out.mkdir(parents=True, exist_ok=True)
    if not smoke:
        for row in rows:
            row["ipc_ratio_to_pdip_t0"] = row["ipc"] / rows[1]["ipc"]
            row["ipc_ratio_to_fdip"] = row["ipc"] / rows[0]["ipc"]
            row["cycle_ratio_to_pdip_t0"] = row["cycles"] / rows[1]["cycles"]
    fields = sorted({key for row in rows for key in row})
    with (args.out / "comparison.csv").open("w", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    (args.out / "validation.json").write_text(json.dumps(validation, indent=2) + "\n")
    if smoke:
        (root / "smoke-validation.json").write_text(json.dumps(validation, indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 3, figsize=(11, 3.5))
    colors = ["#4c78a8", "#f58518", "#54a24b"]
    plots = (("ipc", "IPC"), ("cycles", "Cycles"), ("l1i_mpki", "L1I demand MPKI"))
    if smoke:
        plots = (("instructions", "Committed instructions"), ("fdip_accepted", "Accepted FDIP requests"),
                 ("accepted_total", "Accepted total requests"))
    for ax, (metric, label) in zip(axes, plots):
        ax.bar([LABELS[arm] for arm in ARMS], [row[metric] for row in rows], color=colors)
        ax.set_ylabel(label)
        ax.tick_params(axis="x", labelrotation=15)
        ax.set_title("TPCC2 SID2 smoke" if smoke else "TPCC2 SID2, 1M + 1M")
    fig.tight_layout()
    for extension in ("png", "pdf"):
        fig.savefig(args.out / f"comparison.{extension}", dpi=180)
    plt.close(fig)
    print(json.dumps({"status": "passed", "completed": "3/3", "metrics": rows}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="Frozen experiment root")
    parser.add_argument("--runs", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--mode", choices=("smoke", "formal"), required=True)
    analyze(parser.parse_args())


if __name__ == "__main__":
    main()
