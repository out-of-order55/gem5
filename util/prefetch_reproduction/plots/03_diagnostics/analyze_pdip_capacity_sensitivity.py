#!/usr/bin/env python3
"""Explain an accepted reservation control using existing final ROI statistics."""

import argparse
import csv
import json
import math
from pathlib import Path
import re

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from analyze_pdip_l2_capacity import ARMS, validate_config


L2 = "board.cache_hierarchy.l2caches1."
CPU = "board.processor.cores1.core."
REQUESTORS = {
    "inst": "processor.cores1.core.inst",
    "data": "processor.cores1.core.data",
    "fdip": "cache_hierarchy.l1icaches1.prefetcher.prefetchers0",
}


def read_roi(directory, arm):
    validate_config(directory / "config.json", arm)
    if (directory / "gem5.log").read_text().count("end of SimPoint interval") != 1:
        raise ValueError(f"missing unique completion marker: {directory}")
    exit_record = json.loads((directory / "exit.json").read_text())
    if exit_record["exit_code"] != 0 or not exit_record["complete"] or exit_record["timed_out"]:
        raise ValueError(f"failed run: {directory}")
    blocks = re.split(r"^-+ Begin Simulation Statistics -+\s*$",
                      (directory / "stats.txt").read_text(), flags=re.MULTILINE)
    if len(blocks) < 2 or not re.search(
        r"^-+ End Simulation Statistics\s+-+\s*$", blocks[-1], re.MULTILINE
    ):
        raise ValueError(f"missing complete final block: {directory}")
    stats = {}
    for line in blocks[-1].splitlines():
        fields = line.split()
        if len(fields) > 1 and not line.startswith("-"):
            stats[fields[0]] = float(fields[1])
    result = {
        "ipc": stats[CPU + "ipc"],
        "cycles": stats[CPU + "numCycles"],
        "icache_stall_cycles": stats[CPU + "fetchStats0.icacheStallCycles"],
        "l2_no_mshr_cycles": stats[L2 + "blockedCycles::no_mshrs"],
        "resize_writebacks": stats[L2 + "pdipMetadata.resizeWritebacks"],
    }
    expected = 0 if arm == ARMS[0] else 40960
    if stats[L2 + "pdipMetadata.reservedBytes"] != expected:
        raise ValueError(f"wrong reservation: {directory}")
    for name in ("reads", "writes"):
        if stats[L2 + "pdipMetadata." + name] != 0:
            raise ValueError(f"metadata traffic: {directory}")
    accepted = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.prefetchMetricsV2.accepted"
    if stats[accepted] != 0:
        raise ValueError(f"PDIP issue in monitor-only control: {directory}")
    for kind, requestor in REQUESTORS.items():
        for metric, stat in (("accesses", "demandAccesses"),
                             ("misses", "demandMisses"),
                             ("mshr_misses", "demandMshrMisses"),
                             ("avg_miss_latency_ticks", "demandAvgMissLatency")):
            result[kind + "_" + metric] = stats[L2 + stat + "::" + requestor]
        rate = result[kind + "_misses"] / result[kind + "_accesses"]
        reported = stats[L2 + "demandMissRate::" + requestor]
        if abs(rate - reported) > 0.000001:
            raise ValueError(f"miss-rate closure failed: {directory}/{kind}")
        result[kind + "_miss_rate_pct"] = 100 * rate
    if not all(math.isfinite(value) for value in result.values()):
        raise ValueError(f"nonfinite metric: {directory}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    accepted = json.loads((root / "analysis/validation.json").read_text())
    manifest = json.loads((root / "manifest.json").read_text())
    if not accepted["passed"] or accepted["completed"] != len(manifest["runs"]):
        raise ValueError("original capacity experiment must pass acceptance first")
    runs = {(run["workload"], str(run["sid"]), run["arm"]):
            read_roi(Path(run["run_output"]), run["arm"])
            for run in manifest["runs"]}
    rows = []
    for point in manifest["workloads"]:
        workload, sid = point["workload"], str(point["sid"])
        off, on = [runs[(workload, sid, arm)] for arm in ARMS]
        row = {"workload": workload, "sid": sid}
        for name in off:
            row[name + "_off"] = off[name]
            row[name + "_reserved"] = on[name]
        row["ipc_ratio"] = on["ipc"] / off["ipc"]
        row["ipc_change_pct"] = 100 * (row["ipc_ratio"] - 1)
        rows.append(row)
    if len(runs) != 2 * len(rows):
        raise ValueError("pair count mismatch")
    output = root / "analysis"
    with (output / "capacity-sensitivity.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    names = [row["workload"].replace("benchbase-", "") for row in rows]
    positions = list(range(len(rows)))
    figure, axes = plt.subplots(3, 1, figsize=(13, 10))
    for axis, kind, title in ((axes[0], "inst", "CPU instruction L2 miss rate"),
                              (axes[1], "fdip", "FDIP requestor L2 miss rate")):
        axis.bar([x - .19 for x in positions],
                 [row[kind + "_miss_rate_pct_off"] for row in rows],
                 .38, label="No reservation")
        axis.bar([x + .19 for x in positions],
                 [row[kind + "_miss_rate_pct_reserved"] for row in rows],
                 .38, label="40 KiB reserved")
        axis.set_ylabel("Miss rate (%)")
        axis.set_title(title)
        axis.set_xticks(positions, names, rotation=35, ha="right")
        axis.legend(frameon=False)
    geomean = math.exp(sum(math.log(row["ipc_ratio"]) for row in rows) / len(rows))
    axes[2].bar(list(range(len(rows) + 1)),
                [row["ipc_change_pct"] for row in rows] + [100 * (geomean - 1)])
    axes[2].set_xticks(list(range(len(rows) + 1)), names + ["GeoMean"],
                      rotation=35, ha="right")
    axes[2].set_ylabel("IPC change (%)")
    axes[2].set_title("40 KiB reserved / no reservation; monitor-only PDIP")
    for axis in axes:
        axis.grid(axis="y", alpha=.25)
    figure.tight_layout()
    for extension in ("png", "pdf"):
        figure.savefig(output / ("capacity-sensitivity." + extension), dpi=160)
    plt.close(figure)
    print(json.dumps({"pairs": len(rows), "ipc_ratio_geomean": geomean,
                      "csv": str(output / "capacity-sensitivity.csv")}, indent=2))


if __name__ == "__main__":
    main()
