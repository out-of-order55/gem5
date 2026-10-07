#!/usr/bin/env python3
"""Validate and compare the repaired TPCC2 CRFT/PDIP formal arms."""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pdip_baseline import BASELINE_KEY, BASELINE_PARAMS


CORE = "board.processor.cores1.core"
CACHE = "board.cache_hierarchy.l1icaches1"
def final_stats(path: Path) -> dict[str, float]:
    marker = "---------- Begin Simulation Statistics ----------"
    blocks = path.read_text(errors="replace").split(marker)
    if len(blocks) < 3:
        raise ValueError(f"{path}: missing post-warmup statistics block")
    block = blocks[-1]
    if "---------- End Simulation Statistics" not in block:
        raise ValueError(f"{path}: truncated final statistics block")
    values: dict[str, float] = {}
    for line in block.splitlines():
        fields = line.split()
        if len(fields) >= 2:
            try:
                values[fields[0]] = float(fields[1])
            except ValueError:
                pass
    return values


def get(values: dict[str, float], key: str, path: Path) -> float:
    if key not in values:
        raise ValueError(f"{path}: missing {key}")
    value = values[key]
    if not math.isfinite(value):
        raise ValueError(f"{path}: non-finite {key}={value}")
    return value


def check_formal(run: Path, arm: str, smoke: bool = False
                 ) -> tuple[dict[str, float], dict[str, bool]]:
    log_path = run / "gem5.log"
    stats_path = run / "stats.txt"
    config_path = run / "config.json"
    for path in (log_path, stats_path, config_path, run / "config.ini", run / "time.txt"):
        if not path.is_file() or not path.stat().st_size:
            raise ValueError(f"{run}: missing or empty {path.name}")
    log = log_path.read_text(errors="replace")
    if not smoke and log.count("end of warmup, starting to simulate SimPoint") != 1:
        raise ValueError(f"{run}: warmup completion marker count is not one")
    marker = "end of short instruction test" if smoke else "end of SimPoint interval"
    if log.count(marker) != 1:
        raise ValueError(f"{run}: SimPoint completion marker count is not one")
    if re.search(r"(?:fatal:|panic:|Assertion|Traceback)", log):
        raise ValueError(f"{run}: fatal/assertion/traceback in gem5.log")

    config = json.loads(config_path.read_text())
    board = config["board"]
    children = board["cache_hierarchy"]["l1icaches"][1]["prefetcher"]["prefetchers"]
    types = [child["type"] for child in children]
    expected = (["CallRegionPrefetcher", "FetchDirectedPrefetcher"]
                if arm == "crft" else
                ["FetchDirectedPrefetcher", "PriorityDirectedPrefetcher"])
    if sorted(types) != sorted(expected):
        raise ValueError(f"{run}: configured child types {types}, expected {expected}")
    by_type = {child["type"]: child for child in children}
    fdip = by_type["FetchDirectedPrefetcher"]["path"]
    predictor = board["processor"]["cores"][1]["core"]["branchPred"]
    if predictor["btb"]["numEntries"] != 8192:
        raise ValueError(f"{run}: unexpected primary BTB geometry")
    if predictor["enableIdealFecBtb"] or predictor["enableIdealFecBim"]:
        raise ValueError(f"{run}: unexpected ideal FEC configuration")
    if arm == "crft":
        crft = by_type["CallRegionPrefetcher"]["path"]
        if not board["processor"]["cores"][1]["core"]["branchPred"]["enableFecBtb"]:
            raise ValueError(f"{run}: CRFT FEC-BTB is disabled")
    else:
        pdip_config = by_type["PriorityDirectedPrefetcher"]
        pdip = pdip_config["path"]
        if pdip_config.get("pdip_key_mode") != BASELINE_KEY:
            raise ValueError(f"{run}: wrong PDIP key mode")
        if pdip_config.get("tag_bits") != 10:
            raise ValueError(f"{run}: wrong PDIP tag width")
        for key, expected_value in BASELINE_PARAMS.items():
            if pdip_config.get(key) != expected_value:
                raise ValueError(f"{run}: wrong canonical PDIP {key}")
        if board["processor"]["cores"][1]["core"]["branchPred"]["enableFecBtb"]:
            raise ValueError(f"{run}: canonical PDIP FEC-BTB unexpectedly enabled")

    if smoke:
        from analyze_crft_fdip import read_stats
        values = read_stats(stats_path, True)
    else:
        values = final_stats(stats_path)
    instructions = get(values, CORE + ".thread_0.numInsts", stats_path)
    cycles = get(values, CORE + ".numCycles", stats_path)
    ipc = get(values, CORE + ".ipc", stats_path)
    l1i_misses = get(values, CACHE + ".demandMisses::processor.cores1.core.inst", stats_path)
    row: dict[str, float] = {
        "instructions": instructions,
        "cycles": cycles,
        "ipc": ipc,
        "l1i_demand_misses": l1i_misses,
        "l1i_mpki": l1i_misses * 1000 / instructions,
    }
    expected_instructions = 100000 if smoke else 1000000
    if not expected_instructions <= instructions <= expected_instructions + 12:
        raise ValueError(f"{run}: wrong instruction scope")
    checks = {
        "ipc_closure": abs(instructions / cycles - ipc) < 1e-6,
    }
    if arm == "crft":
        for name in ("pfIssued", "pfUseful", "lookups", "hits", "misses",
                     "trainEvents", "trainAccepted", "dataPrefetches",
                     "targetPrefetches", "translationRequests",
                     "translationSuccess", "translationFailures",
                     "icacheMissesObserved", "decodeStallEvents",
                     "backendStallEvents", "commitMatches", "contextMisses"):
            row["crft_" + name] = get(values, crft + "." + name, stats_path)
        requestor = crft.removeprefix("board.")
        row["crft_accepted"] = get(values, CACHE + ".HardPFReq.mshrMisses::" + requestor, stats_path)
        fdip_requestor = fdip.removeprefix("board.")
        row["fdip_accepted"] = get(values, CACHE + ".HardPFReq.mshrMisses::" + fdip_requestor, stats_path)
        row["fdip_pfIssued"] = get(values, fdip + ".pfIssued", stats_path)
        row["fdip_pfUseful"] = get(values, fdip + ".pfUseful", stats_path)
        checks.update({
            "crft_miss_observation": row["crft_icacheMissesObserved"] == l1i_misses,
            "crft_lookup_closure": row["crft_lookups"] == row["crft_hits"] + row["crft_misses"],
            "crft_request_closure": row["crft_translationRequests"] == row["crft_dataPrefetches"] + row["crft_targetPrefetches"],
            "crft_translation_boundary": (
                row["crft_translationSuccess"] + row["crft_translationFailures"] - row["crft_translationRequests"]
                <= by_type["CallRegionPrefetcher"]["tq_size"]),
            "crft_requestor_closure": row["crft_pfIssued"] == row["crft_accepted"],
        })
    else:
        for name in ("pfIssued", "pfUseful", "ftqInsertions", "tableLookups",
                     "trainingEvents", "predictorHits", "predictorMisses",
                     "issued", "pdipQueueIssued", "pdipAccepted", "pdipDropped",
                     "pdipPrefetchFills", "pdipPrefetchFilledLines",
                     "instCacheMisses", "missesMatchedFTQ", "missesMatchedRecentFTQ",
                     "admissionTimelyUsefulPrefetches", "admissionLatePrefetches",
                     "admissionUnusedPrefetches", "refillProbeDemandTargets",
                     "refillProbeUnmatchedTargets"):
            row["pdip_" + name] = get(values, pdip + "." + name, stats_path)
        ftq = get(values, CORE + ".ftq.inserts", stats_path)
        row["core_ftq_inserts"] = ftq
        checks.update({
            "pdip_miss_observation": row["pdip_instCacheMisses"] == l1i_misses,
            "pdip_ftq_lookup_closure": ftq == row["pdip_ftqInsertions"] == row["pdip_tableLookups"],
            "pdip_lifecycle_closure": row["pdip_pdipQueueIssued"] == row["pdip_pdipAccepted"] + row["pdip_pdipDropped"],
            "pdip_issue_closure": row["pdip_issued"] == row["pdip_pdipQueueIssued"],
            "pdip_fill_closure": row["pdip_pdipPrefetchFills"] <= row["pdip_pdipAccepted"],
        })
    if not all(checks.values()):
        raise ValueError(f"{run}: failed checks {checks}")
    return row, checks


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    rows = []
    for arm in ("crft", "pdip"):
        run = args.root / "formal" / arm / "benchbase-tpcc2.no_security_features" / "simpoint-2"
        row, checks = check_formal(run, arm)
        rows.append({"arm": arm, **row})
    crft, pdip = rows
    pdip["ipc_gain_vs_crft_pct"] = 100 * (pdip["ipc"] / crft["ipc"] - 1)
    pdip["cycle_reduction_vs_crft_pct"] = 100 * (crft["cycles"] - pdip["cycles"]) / crft["cycles"]
    pdip["l1i_miss_reduction_vs_crft_pct"] = 100 * (crft["l1i_demand_misses"] - pdip["l1i_demand_misses"]) / crft["l1i_demand_misses"]
    out = args.root / "analysis"
    out.mkdir(parents=True, exist_ok=True)
    fields = sorted({key for row in rows for key in row})
    with (out / "crft-vs-pdip.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader(); writer.writerows(rows)
    with (out / "crft-vs-pdip.md").open("w") as handle:
        handle.write("| arm | IPC | cycles | committed instructions | L1I demand misses |\n")
        handle.write("|---|---:|---:|---:|---:|\n")
        for row in rows:
            handle.write(f"| {row['arm']} | {row['ipc']:.6f} | {row['cycles']:.0f} | {row['instructions']:.0f} | {row['l1i_demand_misses']:.0f} |\n")
        handle.write(f"\nPDIP IPC gain vs CRFT: {pdip['ipc_gain_vs_crft_pct']:+.3f}%; cycle reduction: {pdip['cycle_reduction_vs_crft_pct']:+.3f}%; L1I miss reduction: {pdip['l1i_miss_reduction_vs_crft_pct']:+.3f}%.\n")
    labels = ["CRFT+FDIP", "FDIP+PDIP"]
    fig, axes = plt.subplots(1, 3, figsize=(10.5, 3.3), constrained_layout=True)
    axes[0].bar(labels, [crft["ipc"], pdip["ipc"]], color=("#327254", "#3568a8"))
    axes[0].set_ylabel("IPC"); axes[0].set_title("TPCC2 sid 2, 1M+1M")
    axes[1].bar(labels, [crft["cycles"], pdip["cycles"]], color=("#327254", "#3568a8"))
    axes[1].set_ylabel("Cycles"); axes[1].set_title("Post-reset cycles")
    axes[2].bar(["CRFT", "FDIP", "PDIP"], [crft["crft_accepted"], crft["fdip_accepted"], pdip["pdip_pdipAccepted"]], color=("#327254", "#7a9e9f", "#3568a8"))
    axes[2].set_ylabel("Accepted requests"); axes[2].set_title("Prefetch request activity")
    for ax in axes: ax.tick_params(axis="x", rotation=18)
    fig.savefig(out / "crft-vs-pdip.png", dpi=180)
    fig.savefig(out / "crft-vs-pdip.pdf")
    plt.close(fig)
    print(json.dumps({"crft": crft, "pdip": pdip}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
