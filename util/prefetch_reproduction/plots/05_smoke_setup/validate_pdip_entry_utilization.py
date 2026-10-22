#!/usr/bin/env python3
"""Validate PDIP table-entry utilization counters from a bounded smoke run."""

import argparse
import json
import math
from pathlib import Path
import re


PDIP_PREFIX = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."
PDIP_PATH = PDIP_PREFIX[:-1]
MARKER = "end of short instruction test"
FIELDS = (
    "tableEntryGenerationsUsed",
    "tableEntryGenerationsDemandUsedGt3",
    "tableEntryGenerationsTimelyUsefulGt3",
    "tableEntryCapacityAtDump",
    "tableEntriesResidentAtDump",
    "tableEntriesUsedAtDump",
    "tableEntriesDemandUsedGt3AtDump",
    "tableEntriesTimelyUsefulGt3AtDump",
)


def objects(value):
    if isinstance(value, dict):
        if "type" in value and "path" in value:
            yield value
        for child in value.values():
            yield from objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from objects(child)


def read_stats(path: Path) -> dict[str, float]:
    blocks = []
    current = None
    for line in path.read_text(errors="replace").splitlines():
        if "Begin Simulation Statistics" in line:
            current = {}
        elif "End Simulation Statistics" in line:
            if current is not None:
                blocks.append(current)
            current = None
        elif current is not None:
            fields = line.split()
            if len(fields) >= 2:
                try:
                    current[fields[0]] = float(fields[1])
                except ValueError:
                    pass
    if len(blocks) != 1 or current is not None:
        raise ValueError(f"expected one complete stats block, got {len(blocks)}")
    return blocks[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    run = args.run.resolve()
    for name in ("gem5.log", "stats.txt", "config.json", "exit-status.json"):
        if not (run / name).is_file() or not (run / name).stat().st_size:
            raise ValueError(f"missing or empty {run / name}")
    log = (run / "gem5.log").read_text(errors="replace")
    if log.count(MARKER) != 1 or re.search(
            r"\b(?:fatal|panic)\s*:|Assertion .*failed|Traceback", log, re.I):
        raise ValueError("completion marker/error check failed")
    status = json.loads((run / "exit-status.json").read_text())
    if status.get("exit_code") != 0 or status.get("timed_out"):
        raise ValueError("smoke process did not exit successfully")

    config = json.loads((run / "config.json").read_text())
    pdips = [obj for obj in objects(config) if obj.get("path") == PDIP_PATH]
    if len(pdips) != 1:
        raise ValueError("expected one configured PDIP instance at stats path")
    pdip = pdips[0]
    if (pdip.get("type") != "PriorityDirectedPrefetcher" or
            pdip.get("monitor_only") or not pdip.get("enabled") or
            pdip.get("table_sets") != 512 or pdip.get("table_assoc") != 8 or
            pdip.get("training_probability") != 25):
        raise ValueError("configured PDIP instance does not match smoke parameters")

    raw = read_stats(run / "stats.txt")
    values = {}
    for field in FIELDS:
        key = PDIP_PREFIX + field
        if key not in raw or not math.isfinite(raw[key]) or not raw[key].is_integer():
            raise ValueError(f"missing or invalid PDIP statistic: {key}")
        values[field] = int(raw[key])
    for field in ("predictorHits", "tableInsertions",
                  "admissionTimelyUsefulPrefetches", "admissionLatePrefetches"):
        key = PDIP_PREFIX + field
        if key not in raw:
            raise ValueError(f"missing closure statistic: {key}")
        values[field] = int(raw[key])

    if not (values["tableEntryCapacityAtDump"] == 4096 and
            values["tableEntriesResidentAtDump"] <=
            values["tableEntryCapacityAtDump"]):
        raise ValueError("resident-entry/capacity closure failed")
    if not (values["tableEntriesUsedAtDump"] <=
            values["tableEntriesResidentAtDump"] and
            values["tableEntriesDemandUsedGt3AtDump"] <=
            values["tableEntriesUsedAtDump"] and
            values["tableEntriesTimelyUsefulGt3AtDump"] <=
            values["tableEntriesDemandUsedGt3AtDump"]):
        raise ValueError("resident-entry utilization closure failed")
    if not (values["tableEntryGenerationsTimelyUsefulGt3"] <=
            values["tableEntryGenerationsDemandUsedGt3"] <=
            values["tableEntryGenerationsUsed"]):
        raise ValueError("entry-generation threshold closure failed")
    if values["tableEntryGenerationsUsed"] > values["predictorHits"]:
        raise ValueError("used entry generations exceed predictor hits")
    if (values["predictorHits"] <= 0 or
            values["tableEntryGenerationsUsed"] <= 0 or
            values["tableEntriesUsedAtDump"] <= 0 or
            values["tableEntryGenerationsDemandUsedGt3"] <= 0):
        raise ValueError("smoke did not exercise lookup and >3 demand-use paths")
    if (values["tableEntryGenerationsDemandUsedGt3"] >
            values["admissionTimelyUsefulPrefetches"] +
            values["admissionLatePrefetches"]):
        raise ValueError("entry threshold count exceeds demand-use outcomes")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({
        "passed": True,
        "configured_instance": PDIP_PATH,
        "configured_table_sets": pdip["table_sets"],
        "configured_table_assoc": pdip["table_assoc"],
        "stats_block": "single/final short-test block",
        "completion_marker": MARKER,
        "values": values,
        "derived": {
            "resident_used_fraction_of_capacity": round(
                values["tableEntriesUsedAtDump"] /
                values["tableEntryCapacityAtDump"], 6),
            "resident_entry_use_fraction": round(
                values["tableEntriesUsedAtDump"] /
                values["tableEntriesResidentAtDump"], 6),
        },
    }, indent=2) + "\n")
    print(json.dumps(values, sort_keys=True))


if __name__ == "__main__":
    main()
