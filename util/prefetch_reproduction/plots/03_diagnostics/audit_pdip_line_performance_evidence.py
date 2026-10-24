#!/usr/bin/env python3
"""Audit demand-wait observations and missing address-level capacity evidence."""

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import re

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from analyze_pdip_l2_capacity import ARMS, find_config_object, validate_config


FDIP = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers0.prefetchMetricsV2."
CPU = "board.processor.cores1.core."
METRICS = {
    "fdip_late_mshr": FDIP + "lateMshr",
    "fdip_late_ready": FDIP + "lateReady",
    "fdip_late_useful": FDIP + "lateUseful",
    "fdip_timely_useful": FDIP + "timelyUseful",
    "fdip_first_demand_samples": FDIP + "firstDemandSamples",
    "fdip_late_wait_ticks": FDIP + "lateWaitTicks",
    "fetch_icache_wait_cycles": CPU + "fetchStats0.icacheStallCycles",
    "cpu_cycles": CPU + "numCycles",
}


def read_run(run):
    directory = Path(run["run_output"])
    validate_config(directory / "config.json", run["arm"])
    if (directory / "gem5.log").read_text().count("end of SimPoint interval") != 1:
        raise ValueError(f"missing unique completion marker: {directory}")
    exit_record = json.loads((directory / "exit.json").read_text())
    if exit_record["exit_code"] != 0 or not exit_record["complete"] or exit_record["timed_out"]:
        raise ValueError(f"failed run: {directory}")
    config = json.loads((directory / "config.json").read_text())
    l1 = find_config_object(config, "board.cache_hierarchy.l1icaches1")
    l2 = find_config_object(config, "board.cache_hierarchy.l2caches1")
    monitor = find_config_object(config,
                                "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1")
    domain = find_config_object(config, "board.clk_domain")
    clock = domain["clock"]
    if len(clock) != 1 or clock[0] <= 0:
        raise ValueError("expected a single fixed source clock")
    raw = (directory / "stats.txt").read_bytes()
    lines = raw.decode().splitlines()
    starts = [i for i, line in enumerate(lines)
              if re.match(r"^-+ Begin Simulation Statistics -+\s*$", line)]
    if not starts or not any(re.match(r"^-+ End Simulation Statistics\s+-+\s*$", line)
                             for line in lines[starts[-1] + 1:]):
        raise ValueError(f"missing final complete stats block: {directory}")
    lookup = {line.split()[0]: (float(line.split()[1]), i + 1)
              for i, line in enumerate(lines[starts[-1] + 1:], starts[-1] + 1)
              if len(line.split()) > 1 and not line.startswith("-")}
    values = {name: lookup[stat][0] for name, stat in METRICS.items()}
    if not all(math.isfinite(value) and value >= 0 for value in values.values()):
        raise ValueError(f"invalid demand-wait metric: {directory}")
    if values["fdip_late_useful"] != values["fdip_late_mshr"] + values["fdip_late_ready"]:
        raise ValueError(f"late classification closure: {directory}")
    if values["fdip_first_demand_samples"] != values["fdip_late_useful"] + values["fdip_timely_useful"]:
        raise ValueError(f"first-demand closure: {directory}")
    values["fdip_late_wait_cycle_equivalents"] = values["fdip_late_wait_ticks"] / clock[0]
    evidence = [dict(workload=run["workload"], sid=run["sid"], arm=run["arm"],
                     file=str(directory / "stats.txt"), line=lookup[stat][1],
                     stat=stat, value=lookup[stat][0],
                     stats_sha256=hashlib.sha256(raw).hexdigest())
                for stat in METRICS.values()]
    trace = dict(workload=run["workload"], arm=run["arm"],
                 l1_mshr_trace_db=l1["mshr_trace_db"],
                 l2_mshr_trace_db=l2["mshr_trace_db"],
                 pdip_debug_db=monitor["pdip_debug_db"], clock_ticks=clock[0])
    return values, evidence, trace


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    manifest = json.loads((root / "manifest.json").read_text())
    acceptance = json.loads((root / "analysis/validation.json").read_text())
    if not acceptance["passed"] or acceptance["completed"] != len(manifest["runs"]):
        raise ValueError("source measurement has not passed acceptance")
    runs, evidence, traces = {}, [], []
    for run in manifest["runs"]:
        key = (run["workload"], str(run["sid"]), run["arm"])
        if key in runs:
            raise ValueError(f"duplicate run: {key}")
        values, source_rows, trace = read_run(run)
        runs[key] = values
        evidence.extend(source_rows)
        traces.append(trace)
    rows = []
    for point in manifest["workloads"]:
        row = dict(workload=point["workload"], sid=point["sid"])
        off, on = [runs[(point["workload"], str(point["sid"]), arm)] for arm in ARMS]
        for metric in off:
            row[metric + "_off"] = off[metric]
            row[metric + "_reserved"] = on[metric]
            row[metric + "_delta"] = on[metric] - off[metric]
        rows.append(row)
    if len(runs) != 2 * len(rows):
        raise ValueError("pair count mismatch")
    args.out.mkdir(parents=True, exist_ok=True)
    for name, records in (("demand-wait.csv", rows), ("raw-evidence.csv", evidence)):
        with (args.out / name).open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(records[0]))
            writer.writeheader()
            writer.writerows(records)
    audit = dict(
        observation_checks_passed=True, pairs=len(rows),
        address_level_capacity_to_stall_proven=False,
        missing_evidence=[
            "L2 eviction record with line, security domain, set and prior fill origin",
            "Reaccess tied to the same line lifetime and L2 miss request",
            "Demand request ID linked to the prefetch/MSHR owner and CPU wait interval",
            "Counterfactual or intervention isolating the lost-capacity miss",
        ],
        interpretations=[
            "lateWaitTicks sums first-demand-to-ready intervals for FDIP-owned ROI cohorts",
            "cycle equivalents are a unit conversion, not disjoint CPU stall cycles",
            "Do not add first-demand waits to fetch waits or claim an IPC causal share",
            "Aggregate changes do not identify the same lines or requests across arms",
        ], configured_trace_outputs=traces,
    )
    (args.out / "audit.json").write_text(json.dumps(audit, indent=2) + "\n")
    figure, axes = plt.subplots(2, 1, figsize=(13, 8), sharex=True)
    positions = list(range(len(rows)))
    for axis, metric, title in (
        (axes[0], "fdip_late_mshr", "FDIP first demand serviced by prefetch MSHR response"),
        (axes[1], "fdip_late_wait_cycle_equivalents", "Summed first-demand wait: cycle equivalents, not CPU stall cycles"),
    ):
        for shift, suffix, label in ((-.19, "off", "No reservation"),
                                     (.19, "reserved", "40 KiB reserved")):
            axis.bar([x + shift for x in positions],
                     [row[metric + "_" + suffix] for row in rows], .38, label=label)
        axis.set_title(title)
        axis.legend(frameon=False)
        axis.grid(axis="y", alpha=.25)
    axes[-1].set_xticks(positions, [row["workload"].replace("benchbase-", "")
                                    for row in rows], rotation=35, ha="right")
    figure.tight_layout()
    for extension in ("png", "pdf"):
        figure.savefig(args.out / ("demand-wait." + extension), dpi=160)
    plt.close(figure)
    print(json.dumps({"pairs": len(rows), "evidence_rows": len(evidence),
                      "address_level_capacity_to_stall_proven": False,
                      "out": str(args.out.resolve())}, indent=2))


if __name__ == "__main__":
    main()
