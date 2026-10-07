#!/usr/bin/env python3
"""Validate and summarize a TPCC2 CRFT+FDIP smoke or measurement run."""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
from pathlib import Path


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def read_stats(path: Path, smoke: bool) -> dict[str, float]:
    blocks = path.read_text().split(
        "---------- Begin Simulation Statistics ----------"
    )[1:]
    require(len(blocks) >= (1 if smoke else 2), "missing measurement stats block")
    require(re.search(r"^-+\s+End Simulation Statistics\s+-+$",
                      blocks[-1], re.MULTILINE) is not None,
            "truncated final stats block")
    values = {}
    for line in blocks[-1].splitlines():
        fields = line.split()
        if len(fields) >= 2 and not fields[0].startswith(("#", "-")):
            try:
                values[fields[0]] = float(fields[1])
            except ValueError:
                pass
    return values


def validate(run: Path, smoke: bool, expected: int) -> tuple[dict, dict]:
    log = (run / "gem5.log").read_text()
    marker = "end of short instruction test" if smoke else "end of SimPoint interval"
    require(marker in log, f"missing completion marker: {marker}")
    require(not any(token in log for token in ("fatal:", "panic:", "Assertion", "Traceback")),
            "fatal/panic/assertion/traceback in log")
    if not smoke:
        require("warmup=1000000, measurement=1000000" in log,
                "unexpected instruction scope")
        require("end of warmup, starting to simulate SimPoint" in log,
                "missing warmup reset marker")
    board = json.loads((run / "config.json").read_text())["board"]
    caches = board["cache_hierarchy"]["l1icaches"]
    wrapper = caches[1]["prefetcher"]
    require(wrapper["type"] == "MultiPrefetcher", "wrong core-1 wrapper")
    children = wrapper["prefetchers"]
    require([child["type"] for child in children] ==
            ["CallRegionPrefetcher", "FetchDirectedPrefetcher"],
            "expected exactly CRFT and FDIP on core 1")
    crft, fdip = children
    for index in (0, 2):
        require([child["type"] for child in caches[index]["prefetcher"]["prefetchers"]]
                == ["FetchDirectedPrefetcher"], f"wrong children on core {index}")
    parameters = {"crft_sets": 512, "crft_assoc": 8, "data_slots": 4,
                  "conditional_positions": 2, "data_prefetch_limit": 2,
                  "target_prefetch_limit": 2, "request_budget": 4,
                  "high_cost_cycles": 10, "crft_enable": True,
                  "pfq_size": 40, "tq_size": 40, "block_size": 64,
                  "use_virtual_addresses": True}
    require(crft.get("use_phr_context") is True,
            "PHR-context CRFT arm is not enabled in config")
    for key, value in parameters.items():
        require(crft[key] == value, f"unexpected CRFT {key}")
    core = board["processor"]["cores"][1]["core"]
    require(core["decoupledFrontEnd"], "decoupled frontend disabled")
    require(core["branchPred"]["enableFecBtb"], "CRFT FEC-BTB disabled")
    require(core["branchPred"]["btb"]["numEntries"] == 8192, "wrong primary BTB")
    for child in children:
        require(child["cpu"] == core["path"], "wrong prefetcher CPU owner")

    stats = read_stats(run / "stats.txt", smoke)

    def get(path: str) -> float:
        require(path in stats, f"missing required stat: {path}")
        require(math.isfinite(stats[path]), f"non-finite required stat: {path}")
        return stats[path]

    row = {"workload": "benchbase-tpcc2.no_security_features", "simpoint": 2,
           "mode": "smoke" if smoke else "1M+1M", "arm": "CRFT+FDIP"}
    for stat, name in (("thread_0.numInsts", "instructions"),
                       ("numCycles", "cycles"), ("ipc", "reported_ipc")):
        row[name] = get(core["path"] + "." + stat)
    require(expected <= row["instructions"] <= expected + 12,
            "wrong measured instruction count")
    row["ipc"] = row["instructions"] / row["cycles"]
    require(abs(row["ipc"] - row["reported_ipc"]) < 1e-6, "IPC closure failed")
    cache_path = caches[1]["path"]
    row["l1i_demand_misses"] = get(cache_path +
        ".demandMisses::processor.cores1.core.inst")
    row["l1i_mpki"] = row["l1i_demand_misses"] * 1000 / row["instructions"]
    for stat in ("lookups", "hits", "misses", "trainEvents", "trainAccepted",
                 "dataPrefetches", "targetPrefetches", "btbUpdates", "budgetDrops",
                 "translationRequests", "translationSuccess", "translationFailures",
                 "icacheMissesObserved", "decodeStallEvents", "backendStallEvents",
                 "commitMatches", "contextMisses", "phrSnapshots", "phrMissing",
                 "phrLookupMisses", "phrTraining", "highCostCandidates"):
        row["crft_" + stat] = get(crft["path"] + "." + stat)
    row["crft_translation_boundary_residual"] = (
        row["crft_translationSuccess"] + row["crft_translationFailures"] -
        row["crft_translationRequests"])
    for label, child in (("crft", crft), ("fdip", fdip)):
        requestor = child["path"].removeprefix("board.")
        row[label + "_accepted"] = get(cache_path + ".HardPFReq.mshrMisses::" + requestor)
        row[label + "_pfUseful"] = get(child["path"] + ".pfUseful")
        row[label + "_pfIssued"] = get(child["path"] + ".pfIssued")
        require(row[label + "_accepted"] > 0, f"no accepted {label} requests")
        require(row[label + "_pfUseful"] > 0, f"no observed useful {label} hits")
        row[label + "_useful_per_accepted_pct"] = (
            100 * row[label + "_pfUseful"] / row[label + "_accepted"])
    row["accepted_total"] = get(cache_path + ".HardPFReq.mshrMisses::total")
    row["wrapper_dequeued"] = get(wrapper["path"] + ".pfIssued")
    row["wrapper_duplicate_drops"] = get(wrapper["path"] + ".pfLate")
    drop_parts = sum(get(wrapper["path"] + "." + key)
                     for key in ("pfHitInCache", "pfHitInMSHR", "pfHitInWB"))
    checks = {
        "lookup_closure": row["crft_lookups"] == row["crft_hits"] + row["crft_misses"],
        "phr_snapshot_activity": row["crft_phrSnapshots"] > 0,
        "request_closure": row["crft_translationRequests"] ==
            row["crft_dataPrefetches"] + row["crft_targetPrefetches"],
        # Stats reset at the warmup boundary, while translations already in
        # flight may complete in the measurement window.  Bound that
        # boundary residual by the configured translation queue capacity.
        "translation_bound": row["crft_translation_boundary_residual"] <=
            crft["tq_size"],
        "single_miss_observation": row["crft_icacheMissesObserved"] == row["l1i_demand_misses"],
        "crft_accepted_closure": row["crft_pfIssued"] == row["crft_accepted"],
        "accepted_requestor_closure": row["accepted_total"] ==
            row["crft_accepted"] + row["fdip_accepted"],
        "wrapper_request_closure": row["wrapper_dequeued"] ==
            row["accepted_total"] + row["wrapper_duplicate_drops"],
        "wrapper_drop_closure": row["wrapper_duplicate_drops"] == drop_parts,
    }
    require(all(checks.values()), f"failed closure checks: {checks}")
    return row, {"status": "passed", "checks": checks,
                 "configured_paths": {"crft": crft["path"], "fdip": fdip["path"],
                                      "core": core["path"], "cache": cache_path},
                 "limitations": [
                     "pfUseful/accepted is a window-local auxiliary ratio, not strict accuracy.",
                     "Warmup-origin fills and ROI-boundary outstanding requests are not reconciled.",
                     "Child pfUnused is broadcast across requestors and is excluded.",
                     "Generic pfLate counts duplicate drops, not demand-before-fill timeliness.",
                     "The PHR arm is not a same-binary no-context baseline; no normalized performance claim."]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--expected-insts", type=int, default=1000000)
    args = parser.parse_args()
    row, validation = validate(args.run_dir, args.smoke, args.expected_insts)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "validation.json").write_text(json.dumps(validation, indent=2) + "\n")
    with (args.out / "crft-fdip.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(row))
        writer.writeheader()
        writer.writerow(row)

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 3, figsize=(10, 3.3))
    axes[0].bar(["CRFT+FDIP"], [row["ipc"]], color="#327254")
    axes[0].set_ylabel("IPC")
    axes[0].set_title("TPCC2 sid 2")
    axes[1].bar(["CRFT+FDIP"], [row["l1i_mpki"]], color="#b65f39")
    axes[1].set_ylabel("L1I demand MPKI")
    axes[1].set_title(row["mode"])
    labels = ["CRFT", "FDIP"]
    axes[2].bar([0, 1], [row[name + "_accepted"] for name in ("crft", "fdip")],
                width=0.38, label="Accepted", color="#3876a3")
    axes[2].bar([0.4, 1.4], [row[name + "_pfUseful"] for name in ("crft", "fdip")],
                width=0.38, label="Useful hits", color="#327254")
    axes[2].set_xticks([0.2, 1.2], labels)
    axes[2].set_ylabel("Requests / observed useful hits")
    axes[2].legend()
    fig.tight_layout()
    for suffix in ("png", "pdf"):
        fig.savefig(args.out / f"crft-fdip.{suffix}", dpi=180)
    plt.close(fig)
    print(json.dumps({"metrics": row, "validation": validation}, indent=2))


if __name__ == "__main__":
    main()
