#!/usr/bin/env python3
"""Validate and summarize the completed PDIP entry-utilization matrix.

The analyzer deliberately reports resident entries and entry generations as
separate populations.  A generation is a measurement object attached to one
physical slot until replacement; it is not a unique physical slot or key.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[4]
import sys
sys.path.insert(0, str(ROOT / "util" / "prefetch_reproduction"))
from common import stats_blocks
from pdip_baseline import EVENT_TRIGGER_BASELINE_PARAMS

PDIP = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."
CORE = "board.processor.cores1.core."
EXPECTED_BINARY_SHA256 = (
    "b05ed43514798c60868c8040a5fa65abba34c499390f18d292737b845f3e673e"
)
EXPECTED_INPUT_SHA256 = (
    "790b2da62e72df5e53ae3cbd6918915e8d213541d72f733b11c98d5300a69672"
)
EXPECTED = [
    ("verilator", 0), ("kafka.final", 2),
    ("benchbase-tpcc2.no_security_features", 2),
    ("tomcat.dacapo-new", 1), ("benchbase-ycsb", 3),
    ("benchbase-twitter", 3), ("benchbase-voter", 3),
    ("benchbase-smallbank", 1), ("benchbase-tatp", 0),
    ("benchbase-sibench", 0), ("benchbase-noop", 0),
]
FIELDS = [
    "tableEntryCapacityAtDump", "tableEntriesResidentAtDump",
    "tableEntriesUsedAtDump", "tableEntriesDemandUsedGt3AtDump",
    "tableEntriesTimelyUsefulGt3AtDump", "tableEntryGenerationsUsed",
    "tableEntryGenerationsDemandUsedGt3", "tableEntryGenerationsTimelyUsefulGt3",
    "tableInsertions", "tableReplacements", "predictorHits", "tableLookups",
    "predictorMisses", "admissionTimelyUsefulPrefetches",
    "admissionLatePrefetches", "admissionUnusedPrefetches",
    "pdipAccepted", "pdipOutstandingInflight", "pdipResidentUnconsumed",
    "pdipOtherClosedInvalidated", "pdipOtherClosedNoAllocation",
    "pdipAcceptedRefills", "pdipDropped", "pdipQueueIssued",
]


def objects(value):
    if isinstance(value, dict):
        if "path" in value:
            yield value
        for child in value.values():
            yield from objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from objects(child)


def number(stats, key, required=True):
    value = stats.get(key)
    if value is None:
        if required:
            raise ValueError(f"missing statistic {key}")
        return 0
    if not math.isfinite(value):
        raise ValueError(f"non-finite statistic {key}")
    return int(value) if value.is_integer() else value


def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def process_is_absent(path):
    try:
        pid = int(json.loads(path.read_text()).get("pid", 0))
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    return False


def find_config(config):
    pdip = [x for x in objects(config) if x.get("path") == PDIP[:-1]]
    cores = [x for x in objects(config) if x.get("path") == CORE[:-1]]
    if len(pdip) != 1 or len(cores) != 1:
        raise ValueError(f"expected one PDIP/core config object, got {len(pdip)}/{len(cores)}")
    p, c = pdip[0], cores[0]
    btb = c.get("branchPred", {}).get("btb", {})
    checks = {
        "type": p.get("type") == "PriorityDirectedPrefetcher",
        "enabled": p.get("enabled") is True and p.get("monitor_only") is False,
        "table_sets": p.get("table_sets") == 512,
        "table_assoc": p.get("table_assoc") == 8,
        "tag_bits": p.get("tag_bits") == 10,
        "training_probability": p.get("training_probability") == 25,
        "event_trigger_training": p.get("event_trigger_training") is True,
        "pdip_key_mode": p.get("pdip_key_mode") == "unified-trigger",
        "virtual_targets": p.get("virtual_targets") is True,
        "ignore_returns": p.get("ignore_returns") is True,
        "buffered_trigger_training": p.get("buffered_trigger_training") is False,
        "source_relative_target_encoding": p.get("source_relative_target_encoding") is False,
        "target_encoding_usefulness_feedback": p.get("target_encoding_usefulness_feedback") is False,
        "btb_entries": btb.get("numEntries") == 8192,
    }
    checks.update({f"baseline_{key}": p.get(key) == expected
                   for key, expected in EVENT_TRIGGER_BASELINE_PARAMS.items()})
    checks["repeat_trigger_filter"] = p.get("repeat_trigger_filter") is False
    mmu_caches = [x for x in objects(config) if re.fullmatch(r"board\.cache_hierarchy\.mmucaches\d+", x.get("path", ""))]
    checks["ptw_cache_32kib"] = len(mmu_caches) == 3 and all(x.get("size") == 32768 for x in mmu_caches)
    bad = [k for k, ok in checks.items() if not ok]
    if bad:
        raise ValueError("configuration mismatch: " + ", ".join(bad))
    return {"passed": True, "checks": checks, "pdip": p, "btb": btb,
            "ptw_cache_instances": len(mmu_caches)}


def validate_job(run, workload, sid):
    errors = []
    for name in ("gem5.log", "stats.txt", "config.json", "exit-status.json"):
        if not (run / name).is_file() or not (run / name).stat().st_size:
            errors.append(f"missing_or_empty:{name}")
    if errors:
        raise ValueError(f"{workload}/{sid}: " + ",".join(errors))
    log = (run / "gem5.log").read_text(errors="replace")
    if log.count("end of SimPoint interval") != 1:
        errors.append("completion_marker_count")
    if re.search(r"\b(?:fatal|panic)\s*:|Assertion .*failed|Traceback", log, re.I):
        errors.append("error_text")
    status = json.loads((run / "exit-status.json").read_text())
    if status.get("exit_code") != 0 or status.get("timed_out"):
        errors.append("exit_status")
    config = find_config(json.loads((run / "config.json").read_text()))
    blocks = stats_blocks(run / "stats.txt")
    if len(blocks) != 2:
        errors.append(f"stats_blocks={len(blocks)}")
    if errors:
        raise ValueError(f"{workload}/{sid}: " + ",".join(errors))
    warm, roi = blocks
    inst_key = CORE + "commitStats0.numInsts"
    cyc_key = CORE + "numCycles"
    warm_i, roi_i = number(warm, inst_key), number(roi, inst_key)
    if not (9_900_000 <= warm_i <= 10_100_000 and 99_900_000 <= roi_i <= 100_100_000):
        raise ValueError(f"{workload}/{sid}: instruction interval {warm_i}/{roi_i}")
    values = {f: number(roi, PDIP + f) for f in FIELDS}
    warm_values = {f: number(warm, PDIP + f) for f in FIELDS}
    cap = values["tableEntryCapacityAtDump"]
    checks = {
        "nonnegative_integer_counts": all(v >= 0 and int(v) == v for v in values.values()),
        "capacity": cap == 4096,
        "resident_le_capacity": values["tableEntriesResidentAtDump"] <= cap,
        "resident_used_nested": values["tableEntriesUsedAtDump"] <= values["tableEntriesResidentAtDump"],
        "resident_demand_nested": values["tableEntriesDemandUsedGt3AtDump"] <= values["tableEntriesUsedAtDump"],
        "resident_timely_nested": values["tableEntriesTimelyUsefulGt3AtDump"] <= values["tableEntriesDemandUsedGt3AtDump"],
        "generation_nested": values["tableEntryGenerationsTimelyUsefulGt3"] <= values["tableEntryGenerationsDemandUsedGt3"] <= values["tableEntryGenerationsUsed"],
        "generations_le_hits": values["tableEntryGenerationsUsed"] <= values["predictorHits"],
        "resident_generation_subsets": all(values[resident] <= values[generation]
            for resident, generation in (
                ("tableEntriesUsedAtDump", "tableEntryGenerationsUsed"),
                ("tableEntriesDemandUsedGt3AtDump", "tableEntryGenerationsDemandUsedGt3"),
                ("tableEntriesTimelyUsefulGt3AtDump", "tableEntryGenerationsTimelyUsefulGt3"))),
        "threshold_minimum_outcomes": 4 * values["tableEntryGenerationsDemandUsedGt3"] <= values["admissionTimelyUsefulPrefetches"] + values["admissionLatePrefetches"],
        "timely_threshold_minimum_outcomes": 4 * values["tableEntryGenerationsTimelyUsefulGt3"] <= values["admissionTimelyUsefulPrefetches"],
        "lookup_hit_miss": values["tableLookups"] == values["predictorHits"] + values["predictorMisses"],
        "occupancy_rollforward": values["tableEntriesResidentAtDump"] == warm_values["tableEntriesResidentAtDump"] + values["tableInsertions"] - values["tableReplacements"],
        "accepted_closure": values["pdipAccepted"] == values["admissionTimelyUsefulPrefetches"] + values["admissionLatePrefetches"] + values["admissionUnusedPrefetches"] + values["pdipOutstandingInflight"] + values["pdipResidentUnconsumed"] + values["pdipOtherClosedInvalidated"] + values["pdipOtherClosedNoAllocation"],
        "refill_closure": values["pdipAcceptedRefills"] == values["pdipAccepted"] - values["pdipOutstandingInflight"],
    }
    if not all(checks.values()):
        raise ValueError(f"{workload}/{sid}: closure failure " + ",".join(k for k,v in checks.items() if not v))
    v = values
    cap = v["tableEntryCapacityAtDump"]
    resident = v["tableEntriesResidentAtDump"]
    used = v["tableEntriesUsedAtDump"]
    gen_used = v["tableEntryGenerationsUsed"]
    row = {
        "workload": workload, "simpoint": sid, "warmup_insts": warm_i,
        "roi_insts": roi_i, "roi_cycles": number(roi, cyc_key),
        **v,
        "empty_resident": cap - resident,
        "resident_unused": resident - used,
        "resident_used_lt4_demand": used - v["tableEntriesDemandUsedGt3AtDump"],
        "resident_demand_gt3": v["tableEntriesDemandUsedGt3AtDump"],
        "resident_timely_gt3": v["tableEntriesTimelyUsefulGt3AtDump"],
        "displaced_used_generations": gen_used - used,
        "displaced_demand_gt3_generations": v["tableEntryGenerationsDemandUsedGt3"] - v["tableEntriesDemandUsedGt3AtDump"],
        "displaced_timely_gt3_generations": v["tableEntryGenerationsTimelyUsefulGt3"] - v["tableEntriesTimelyUsefulGt3AtDump"],
        "resident_fraction": resident / cap,
        "resident_used_fraction": used / cap,
        "resident_demand_gt3_fraction": v["tableEntriesDemandUsedGt3AtDump"] / cap,
        "resident_timely_gt3_fraction": v["tableEntriesTimelyUsefulGt3AtDump"] / cap,
        "used_qualifying_demand_fraction": (v["tableEntriesDemandUsedGt3AtDump"] / used) if used else 0.0,
        "used_qualifying_timely_fraction": (v["tableEntriesTimelyUsefulGt3AtDump"] / used) if used else 0.0,
        "generation_demand_gt3_fraction": (v["tableEntryGenerationsDemandUsedGt3"] / gen_used) if gen_used else 0.0,
        "generation_timely_gt3_fraction": (v["tableEntryGenerationsTimelyUsefulGt3"] / gen_used) if gen_used else 0.0,
        "lifecycle_total_demand_used": v["admissionTimelyUsefulPrefetches"] + v["admissionLatePrefetches"],
    }
    return row, {"workload": workload, "simpoint": sid, "passed": True,
                 "checks": checks, "stats_blocks": 2,
                 "config": config, "warmup": {"resident": warm_values["tableEntriesResidentAtDump"]},
                 "roi": {"instructions": roi_i, "values": v}}


def write_plot(rows, out):
    labels = [r["workload"].replace("benchbase-", "") for r in rows]
    x = list(range(len(rows)))
    fig, axes = plt.subplots(2, 1, figsize=(14, 8), sharex=True)
    bottom = [0] * len(rows)
    for key, label, color in [
        ("empty_resident", "empty", "#bdbdbd"),
        ("resident_unused", "valid unused", "#f0ad4e"),
        ("resident_used_lt4_demand", "used, <=3 demand uses", "#5bc0de"),
        ("resident_demand_gt3", ">3 demand uses", "#337ab7"),
    ]:
        values = [r[key] for r in rows]
        axes[0].bar(x, values, 0.72, bottom=bottom, label=label, color=color)
        bottom = [a + b for a, b in zip(bottom, values)]
    axes[0].set_ylabel("resident table entries")
    axes[0].set_title("PDIP resident-slot partition at ROI dump (capacity 4096)")
    axes[0].legend(ncol=4, fontsize=8)
    width = 0.25
    for j, (key, label, color) in enumerate([
        ("tableEntryGenerationsUsed", "used generations", "#4c78a8"),
        ("tableEntryGenerationsDemandUsedGt3", ">3 demand generations", "#f58518"),
        ("tableEntryGenerationsTimelyUsefulGt3", ">3 lifecycle timely generations", "#e45756"),
    ]):
        axes[1].bar([i + (j - 1) * width for i in x], [r[key] for r in rows], width, label=label, color=color)
    axes[1].set_ylabel("ROI entry generations")
    axes[1].set_xticks(x, labels, rotation=35, ha="right")
    axes[1].legend(ncol=3, fontsize=8)
    fig.tight_layout()
    fig.savefig(out / "entry-utilization.png", dpi=180)
    fig.savefig(out / "entry-utilization.pdf")
    plt.close(fig)


def geometric_mean(values):
    return math.exp(sum(math.log(value) for value in values) / len(values))


def write_focused_plot(rows, out):
    """Plot only final resident occupancy and resident Demand>3 occupancy."""
    labels = [r["workload"].replace("benchbase-", "") for r in rows]
    resident = [r["resident_fraction"] * 100 for r in rows]
    demand_gt3 = [r["resident_demand_gt3_fraction"] * 100 for r in rows]
    resident_gm = geometric_mean(resident)
    demand_gt3_gm = geometric_mean(demand_gt3)
    labels.append("GeoMean")
    resident.append(resident_gm)
    demand_gt3.append(demand_gt3_gm)
    x = list(range(len(labels)))
    width = 0.36
    fig, ax = plt.subplots(figsize=(15, 7.5))
    bars_resident = ax.bar(
        [i - width / 2 for i in x], resident, width,
        label="final resident occupancy", color="#4c78a8",
    )
    bars_demand = ax.bar(
        [i + width / 2 for i in x], demand_gt3, width,
        label="final Demand>=4 occupancy", color="#f58518",
    )
    for i, (bar, value, row) in enumerate(zip(bars_resident, resident, rows + [None])):
        count = round(value * 4096 / 100) if row is None else row["tableEntriesResidentAtDump"]
        ax.text(bar.get_x() + bar.get_width() / 2, value + 1.2,
                f"{count}\n{value:.1f}%", ha="center", va="bottom", fontsize=7)
    for i, (bar, value, row) in enumerate(zip(bars_demand, demand_gt3, rows + [None])):
        count = round(value * 4096 / 100) if row is None else row["tableEntriesDemandUsedGt3AtDump"]
        ax.text(bar.get_x() + bar.get_width() / 2, value + 1.2,
                f"{count}\n{value:.1f}%", ha="center", va="bottom", fontsize=7)
    ax.set_ylabel("share of PDIP 4096-entry capacity (%)")
    ax.set_title("PDIP ROI final resident and Demand>=4 entry utilization")
    ax.set_ylim(0, max(resident + demand_gt3) + 13)
    ax.set_xticks(x, labels, rotation=35, ha="right")
    ax.grid(axis="y", alpha=0.25)
    ax.set_axisbelow(True)
    ax.legend(ncol=2)
    ax.text(0.01, 0.99,
            "labels: entry count / capacity share; GeoMean: geometric mean across 11 workloads",
            transform=ax.transAxes, ha="left", va="top", fontsize=9)
    fig.tight_layout()
    fig.savefig(out / "entry-utilization-geomean.png", dpi=180)
    fig.savefig(out / "entry-utilization-geomean.pdf")
    plt.close(fig)
    return {
        "resident_fraction_geomean": resident_gm / 100,
        "resident_demand_gt3_fraction_geomean": demand_gt3_gm / 100,
        "resident_count_geomean": geometric_mean(
            [r["tableEntriesResidentAtDump"] for r in rows]
        ),
        "resident_demand_gt3_count_geomean": geometric_mean(
            [r["tableEntriesDemandUsedGt3AtDump"] for r in rows]
        ),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    root = args.root.resolve()
    out = (args.out or root / "analysis").resolve()
    out.mkdir(parents=True, exist_ok=True)
    rows, validations, failures = [], [], []
    for workload, sid in EXPECTED:
        run = root / "formal" / workload / "pdip" / f"simpoint-{sid}"
        try:
            row, validation = validate_job(run, workload, sid)
            rows.append(row); validations.append(validation)
        except Exception as exc:
            failures.append({"workload": workload, "simpoint": sid, "error": str(exc)})
    if failures or len(rows) != len(EXPECTED):
        raise SystemExit(json.dumps({"passed": False, "failures": failures}, ensure_ascii=False, indent=2))
    status = json.loads((root / "run-status.json").read_text())
    progress = status.get("progress", {})
    expected_progress = {
        "expected": len(EXPECTED),
        "discovered": len(EXPECTED),
        "complete": len(EXPECTED),
        "incomplete": 0,
        "failed": 0,
        "pending": 0,
    }
    if (
        status.get("state") != "complete"
        or status.get("exit_code") != 0
        or any(progress.get(key) != value for key, value in expected_progress.items())
    ):
        raise SystemExit(json.dumps({"passed": False, "error": "wrapper_not_complete", "status": status}, ensure_ascii=False, indent=2))
    process_files = sorted((root / "formal").glob("*/*/simpoint-*/process.json"))
    process_absent = all(process_is_absent(p) for p in process_files)
    if len(process_files) != len(EXPECTED) or not process_absent:
        raise SystemExit(json.dumps({"passed": False, "error": "residual_process_or_process_record_missing", "records": len(process_files), "process_absent": process_absent}, ensure_ascii=False, indent=2))
    binary_path = None
    launch = root / "launch-command.sh"
    if launch.is_file():
        match = re.search(r"PDIP_GEM5_BIN=([^\s\\]+)", launch.read_text(errors="replace"))
        if match:
            binary_path = Path(match.group(1))
    input_path = root / "inputs" / "quick-points.csv"
    binary_digest = sha256(binary_path) if binary_path and binary_path.is_file() else None
    input_digest = sha256(input_path) if input_path.is_file() else None
    if binary_digest != EXPECTED_BINARY_SHA256 or input_digest != EXPECTED_INPUT_SHA256:
        raise SystemExit(json.dumps({
            "passed": False,
            "error": "provenance_hash_mismatch",
            "binary": {"path": str(binary_path) if binary_path else None,
                       "actual": binary_digest, "expected": EXPECTED_BINARY_SHA256},
            "input": {"path": str(input_path), "actual": input_digest,
                      "expected": EXPECTED_INPUT_SHA256},
        }, ensure_ascii=False, indent=2))
    rows.sort(key=lambda r: [x[0] for x in EXPECTED].index(r["workload"]))
    fields = list(rows[0])
    with (out / "per-workload.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    (out / "validation.json").write_text(json.dumps({
        "passed": True, "expected_runs": len(EXPECTED), "completed_runs": len(rows),
        "wrapper": {"state": status.get("state"), "exit_code": status.get("exit_code"), "progress": {k: progress.get(k) for k in expected_progress}},
        "process_records": len(process_files), "process_absent": process_absent,
        "binary": {"path": str(binary_path), "sha256": binary_digest,
                   "expected_sha256": EXPECTED_BINARY_SHA256, "matches": True},
        "input": {"path": str(input_path), "sha256": input_digest,
                  "expected_sha256": EXPECTED_INPUT_SHA256, "matches": True},
        "jobs": validations,
    }, ensure_ascii=False, indent=2) + "\n")
    summary = {
        "passed": True, "expected_runs": len(EXPECTED), "completed_runs": len(rows),
        "capacity": 4096,
        "totals": {k: sum(r[k] for r in rows) for k in ("tableEntryGenerationsUsed", "tableEntryGenerationsDemandUsedGt3", "tableEntryGenerationsTimelyUsefulGt3", "tableInsertions", "tableReplacements", "admissionTimelyUsefulPrefetches", "admissionLatePrefetches")},
        "max_resident_fraction": max(r["resident_fraction"] for r in rows),
        "min_resident_fraction": min(r["resident_fraction"] for r in rows),
        "max_workload_resident": max(rows, key=lambda r: r["tableEntriesResidentAtDump"])["workload"],
        "max_workload_replacements": max(rows, key=lambda r: r["tableReplacements"])["workload"],
        "limitations": [
            "generation counters include replaced entries and are not unique physical slots",
            "resident counters are an end-of-ROI snapshot, not time-average occupancy",
            "TimelyUsefulGt3 follows the request-lifecycle resident-hit definition; strict readiness-aware V2 timing is reported separately where available",
            "no per-set history was recorded, so global occupancy cannot justify a capacity reduction",
        ],
    }
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    write_plot(rows, out)
    summary["focused_plot_geomean"] = write_focused_plot(rows, out)
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"passed": True, "out": str(out), "rows": len(rows)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
