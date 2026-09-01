#!/usr/bin/env python3
"""Summarize Figure 12 FEC and prefetch diagnostics from completed runs.

The monitor-only PDIP instance is the source of FEC stall cycles.  The
measurement core is core 1 in the paper server configuration; other cores
are service/OS activity and are deliberately excluded.
"""

from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path


METRICS = (
    "decodeStallEvents", "finalizedFECs", "retiredMisses",
    "missesMatchedFTQ", "missesMatchedRecentFTQ", "missesUnmatchedFTQ",
    "filteredNoDecodeStall", "filteredLowCost", "filteredNoBackendStall",
    "criticalBlocks", "trainingEvents", "predictorHits", "predictorMisses",
    "candidates", "issued", "droppedCacheSnoop", "droppedMSHR",
    "droppedQueue", "prefetchCandidates", "prefetchIssued",
    "timelyPrefetches", "latePrefetches", "wrongPrefetches",
    "fillTrainingEvents", "trainingWithoutHistory", "tableHits",
    "tableLookups", "historyInsertions", "historyMerges", "pfIssued",
    "pfUseful", "pfUnused",
)

# These counters describe the shared monitor-only PDIP object.  Predictor
# training and prefetch traffic must instead come from the active policy.
MONITOR_METRICS = {
    "decodeStallEvents", "finalizedFECs", "retiredMisses",
    "missesMatchedFTQ", "missesMatchedRecentFTQ", "missesUnmatchedFTQ",
    "filteredNoDecodeStall", "filteredLowCost", "filteredNoBackendStall",
}


def final_stats(path: Path) -> dict[str, float]:
    blocks: list[dict[str, float]] = []
    current: dict[str, float] = {}
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("---------- Begin Simulation Statistics"):
            current = {}
        elif line.startswith("---------- End Simulation Statistics"):
            if current:
                blocks.append(current)
        else:
            fields = line.split()
            if len(fields) >= 2:
                try:
                    current[fields[0]] = float(fields[1])
                except ValueError:
                    pass
    return blocks[-1] if blocks else {}


def section_indices(config: Path) -> dict[str, list[int]]:
    result = {"monitor": [], "pdip": [], "eip": []}
    section: int | None = None
    for line in config.read_text(errors="replace").splitlines():
        match = re.match(r"\[board\.cache_hierarchy\.l1icaches1\.prefetcher\.prefetchers(\d+)\]", line)
        if match:
            section = int(match.group(1))
            continue
        if line.startswith("["):
            section = None
            continue
        if section is None:
            continue
        if line == "type=EntanglingPrefetcher":
            result["eip"].append(section)
        elif line == "type=PriorityDirectedPrefetcher":
            result["pdip"].append(section)
            # The monitor-only instance is also a PDIP object.
            # It is separated below by its explicit parameter.
        elif line == "monitor_only=true":
            result["monitor"].append(section)
    result["pdip"] = [i for i in result["pdip"] if i not in result["monitor"]]
    return result


def value(stats: dict[str, float], index: int, metric: str) -> float:
    suffix = f"l1icaches1.prefetcher.prefetchers{index}.{metric}"
    return sum(v for k, v in stats.items() if k.endswith(suffix))


def run_row(run: Path, workload: str, config_name: str) -> dict[str, object] | None:
    stats_path, config_path = run / "stats.txt", run / "config.ini"
    if not stats_path.is_file() or not config_path.is_file():
        return None
    stats = final_stats(stats_path)
    indices = section_indices(config_path)
    monitor = indices["monitor"]
    if not monitor:
        return None
    row: dict[str, object] = {"workload": workload, "config": config_name}
    for metric in METRICS:
        groups = (["monitor"] if metric in MONITOR_METRICS else
                  (["eip"] if config_name == "eip" else ["pdip"]))
        row[metric] = sum(value(stats, i, metric) for group in groups for i in indices[group])
    insts = sum(v for k, v in stats.items() if k.endswith("cores1.core.thread_0.numInsts"))
    row["numInsts"] = insts
    issued = float(row["pfIssued"] or row["prefetchIssued"] or row["issued"] or 0)
    timely = float(row["timelyPrefetches"])
    late = float(row["latePrefetches"])
    wrong = float(row["wrongPrefetches"])
    row["ppki"] = 1000.0 * issued / insts if insts else 0.0
    row["accuracy_pct"] = 100.0 * float(row["pfUseful"]) / issued if issued else 0.0
    row["useful_rate_pct"] = 100.0 * (timely + late) / (timely + late + wrong) if timely + late + wrong else 0.0
    row["timely_rate_pct"] = 100.0 * timely / issued if issued else 0.0
    return row


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    rows: list[dict[str, object]] = []
    for workload_dir in sorted(args.root.iterdir()):
        if not workload_dir.is_dir():
            continue
        for config_dir in sorted(workload_dir.iterdir()):
            if config_dir.is_dir():
                for simpoint in sorted(config_dir.glob("simpoint-*")):
                    row = run_row(simpoint, workload_dir.name, config_dir.name)
                    if row:
                        row["simpoint"] = simpoint.name.removeprefix("simpoint-")
                        rows.append(row)
    if not rows:
        raise SystemExit("no completed runs found")
    fields = ["workload", "config", "simpoint", "numInsts", "decodeStallEvents",
              "finalizedFECs", "missesUnmatchedFTQ", "criticalBlocks", "issued",
              "candidates", "prefetchIssued", "prefetchCandidates", "timelyPrefetches",
              "latePrefetches", "wrongPrefetches", "fillTrainingEvents",
              "trainingWithoutHistory", "pfIssued", "pfUseful", "pfUnused", "ppki",
              "accuracy_pct", "useful_rate_pct", "timely_rate_pct"]
    output = args.out or args.root / "fec-diagnostics.csv"
    with output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {len(rows)} rows to {output}")


if __name__ == "__main__":
    main()
