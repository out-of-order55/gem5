#!/usr/bin/env python3
"""Compare explicit-position/one-target PDIP against the 4K PDIP baseline."""

from __future__ import annotations

import argparse
import csv
import math
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


ACTIVE_PREFIX = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."
IPC_NAME = "board.processor.cores1.core.ipc"
COUNTERS = (
    "decodeStallEvents",
    "trainingEvents",
    "tableLookups",
    "predictorHits",
    "predictorMisses",
    "issued",
)


def last_stats_block(path: Path) -> dict[str, float]:
    blocks: list[dict[str, float]] = []
    current: dict[str, float] | None = None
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
    if not blocks:
        raise ValueError(f"no complete statistics block: {path}")
    return blocks[-1]


def require(stats: dict[str, float], name: str, path: Path) -> float:
    if name not in stats:
        raise ValueError(f"missing {name}: {path}")
    return stats[name]


def display_name(workload: str) -> str:
    return workload.removeprefix("benchbase-").replace(
        ".no_security_features", ""
    ).replace(".dacapo-new", "").replace(".final", "")


def geomean(values: list[float]) -> float:
    if not values or any(value <= 0 for value in values):
        return math.nan
    return math.exp(sum(math.log(value) for value in values) / len(values))


def completed_runs(root: Path, expected: int) -> dict[str, Path]:
    runs: dict[str, Path] = {}
    for stats in sorted(root.glob("*/pdip/simpoint-*/stats.txt")):
        log = stats.with_name("gem5.log")
        if not log.is_file() or "end of SimPoint interval" not in log.read_text(
                errors="replace"):
            continue
        workload = stats.parents[2].name
        if workload in runs:
            raise ValueError(f"multiple completed runs for {workload}: {root}")
        runs[workload] = stats.parent
    if len(runs) != expected:
        raise SystemExit(f"completed {len(runs)}/{expected} runs below {root}")
    return runs


def validate_candidate_config(run: Path) -> None:
    text = (run / "config.ini").read_text(errors="replace")
    section = re.search(
        r"\[board\.cache_hierarchy\.l1icaches1\.prefetcher\.prefetchers1\]\n"
        r"(.*?)(?=\n\[|\Z)",
        text,
        flags=re.DOTALL,
    )
    if section is None:
        raise ValueError(f"active PDIP section missing: {run / 'config.ini'}")
    values = dict(
        line.split("=", 1) for line in section.group(1).splitlines() if "=" in line
    )
    expected = {
        "type": "PriorityDirectedPrefetcher",
        "monitor_only": "false",
        "table_sets": "512",
        "table_assoc": "8",
        "training_probability": "25",
        "use_trigger_position": "true",
        "targets_per_entry": "1",
    }
    mismatches = {
        key: (values.get(key), value)
        for key, value in expected.items()
        if values.get(key) != value
    }
    if mismatches:
        raise ValueError(f"unexpected candidate config in {run}: {mismatches}")


def collect(baseline_root: Path, candidate_root: Path,
            expected: int) -> list[dict[str, object]]:
    baseline = completed_runs(baseline_root, expected)
    candidate = completed_runs(candidate_root, expected)
    if baseline.keys() != candidate.keys():
        raise ValueError(
            f"workload mismatch: baseline-only={sorted(baseline.keys() - candidate.keys())}, "
            f"candidate-only={sorted(candidate.keys() - baseline.keys())}"
        )

    records: list[dict[str, object]] = []
    for workload in sorted(candidate):
        base_run = baseline[workload]
        cand_run = candidate[workload]
        if base_run.name != cand_run.name:
            raise ValueError(
                f"SimPoint mismatch for {workload}: {base_run.name} vs {cand_run.name}"
            )
        validate_candidate_config(cand_run)
        base_path = base_run / "stats.txt"
        cand_path = cand_run / "stats.txt"
        base = last_stats_block(base_path)
        cand = last_stats_block(cand_path)
        base_values = {
            name: require(base, ACTIVE_PREFIX + name, base_path) for name in COUNTERS
        }
        cand_values = {
            name: require(cand, ACTIVE_PREFIX + name, cand_path) for name in COUNTERS
        }
        position_unavailable = require(
            cand, ACTIVE_PREFIX + "positionUnavailableLookups", cand_path
        )
        base_ipc = require(base, IPC_NAME, base_path)
        candidate_ipc = require(cand, IPC_NAME, cand_path)
        base_hit_rate = (
            base_values["predictorHits"] / base_values["tableLookups"]
            if base_values["tableLookups"] else math.nan
        )
        candidate_hit_rate = (
            cand_values["predictorHits"] / cand_values["tableLookups"]
            if cand_values["tableLookups"] else math.nan
        )
        position_attempts = cand_values["tableLookups"] + position_unavailable
        records.append({
            "workload": workload,
            "simpoint": cand_run.name.removeprefix("simpoint-"),
            "baseline_ipc": base_ipc,
            "candidate_ipc": candidate_ipc,
            "ipc_ratio": candidate_ipc / base_ipc,
            "ipc_change_pct": 100.0 * (candidate_ipc / base_ipc - 1.0),
            "baseline_fec_stall": int(base_values["decodeStallEvents"]),
            "candidate_fec_stall": int(cand_values["decodeStallEvents"]),
            "fec_stall_ratio": (
                cand_values["decodeStallEvents"] / base_values["decodeStallEvents"]
                if base_values["decodeStallEvents"] else math.nan
            ),
            "fec_stall_change_pct": (
                100.0 * (cand_values["decodeStallEvents"] /
                         base_values["decodeStallEvents"] - 1.0)
                if base_values["decodeStallEvents"] else math.nan
            ),
            "baseline_table_lookups": int(base_values["tableLookups"]),
            "candidate_table_lookups": int(cand_values["tableLookups"]),
            "position_unavailable_lookups": int(position_unavailable),
            "position_available_pct": (
                100.0 * cand_values["tableLookups"] / position_attempts
                if position_attempts else math.nan
            ),
            "baseline_predictor_hits": int(base_values["predictorHits"]),
            "candidate_predictor_hits": int(cand_values["predictorHits"]),
            "baseline_hit_rate_pct": 100.0 * base_hit_rate,
            "candidate_hit_rate_pct": 100.0 * candidate_hit_rate,
            "baseline_training_events": int(base_values["trainingEvents"]),
            "candidate_training_events": int(cand_values["trainingEvents"]),
            "baseline_issued": int(base_values["issued"]),
            "candidate_issued": int(cand_values["issued"]),
            "issued_ratio": (
                cand_values["issued"] / base_values["issued"]
                if base_values["issued"] else math.nan
            ),
        })
    return records


def write_csv(path: Path, records: list[dict[str, object]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)


def summarize(records: list[dict[str, object]]) -> dict[str, object]:
    total_base_lookups = sum(int(row["baseline_table_lookups"]) for row in records)
    total_cand_lookups = sum(int(row["candidate_table_lookups"]) for row in records)
    total_unavailable = sum(int(row["position_unavailable_lookups"]) for row in records)
    total_base_hits = sum(int(row["baseline_predictor_hits"]) for row in records)
    total_cand_hits = sum(int(row["candidate_predictor_hits"]) for row in records)
    total_base_fec = sum(int(row["baseline_fec_stall"]) for row in records)
    total_cand_fec = sum(int(row["candidate_fec_stall"]) for row in records)
    total_base_issued = sum(int(row["baseline_issued"]) for row in records)
    total_cand_issued = sum(int(row["candidate_issued"]) for row in records)
    return {
        "workloads": len(records),
        "ipc_geomean_ratio": geomean([float(row["ipc_ratio"]) for row in records]),
        "ipc_geomean_change_pct": 100.0 * (
            geomean([float(row["ipc_ratio"]) for row in records]) - 1.0
        ),
        "fec_stall_geomean_ratio": geomean([
            float(row["fec_stall_ratio"]) for row in records
            if not math.isnan(float(row["fec_stall_ratio"]))
        ]),
        "fec_stall_overall_ratio": total_cand_fec / total_base_fec,
        "baseline_fec_stall_total": total_base_fec,
        "candidate_fec_stall_total": total_cand_fec,
        "position_available_overall_pct": (
            100.0 * total_cand_lookups / (total_cand_lookups + total_unavailable)
        ),
        "candidate_position_unavailable_total": total_unavailable,
        "baseline_hit_rate_pct": 100.0 * total_base_hits / total_base_lookups,
        "candidate_hit_rate_pct": 100.0 * total_cand_hits / total_cand_lookups,
        "baseline_table_lookups_total": total_base_lookups,
        "candidate_table_lookups_total": total_cand_lookups,
        "baseline_issued_total": total_base_issued,
        "candidate_issued_total": total_cand_issued,
        "issued_overall_ratio": total_cand_issued / total_base_issued,
    }


def plot(records: list[dict[str, object]], summary: dict[str, object],
         output: Path) -> None:
    labels = [display_name(str(row["workload"])) for row in records] + ["GeoMean"]
    ipc = [float(row["ipc_ratio"]) for row in records] + [
        float(summary["ipc_geomean_ratio"])
    ]
    fec = [float(row["fec_stall_ratio"]) for row in records] + [
        float(summary["fec_stall_geomean_ratio"])
    ]
    available = [float(row["position_available_pct"]) for row in records] + [
        float(summary["position_available_overall_pct"])
    ]
    base_hit = [float(row["baseline_hit_rate_pct"]) for row in records] + [
        float(summary["baseline_hit_rate_pct"])
    ]
    cand_hit = [float(row["candidate_hit_rate_pct"]) for row in records] + [
        float(summary["candidate_hit_rate_pct"])
    ]
    x = np.arange(len(labels))
    fig, axes = plt.subplots(3, 1, figsize=(12.5, 10.5), constrained_layout=True)

    axes[0].bar(x, ipc, color="#2f6f9f")
    axes[0].axhline(1.0, color="black", linewidth=0.8)
    axes[0].set_ylabel("Candidate / baseline")
    axes[0].set_title("IPC")
    axes[0].set_ylim(min(0.8, min(ipc) - 0.02), max(1.05, max(ipc) + 0.02))

    axes[1].bar(x, fec, color="#d56a35")
    axes[1].axhline(1.0, color="black", linewidth=0.8)
    axes[1].set_ylabel("Candidate / baseline")
    axes[1].set_title("FEC decode-stall cycles (lower is better)")
    axes[1].set_ylim(0, max(1.1, max(fec) + 0.08))

    width = 0.27
    axes[2].bar(x - width, available, width, label="Position available", color="#4f8f62")
    axes[2].bar(x, base_hit, width, label="Baseline table hit rate", color="#777777")
    axes[2].bar(x + width, cand_hit, width, label="Candidate table hit rate", color="#b64f59")
    axes[2].set_ylabel("Percent")
    axes[2].set_title("Position coverage and predictor hit rate")
    axes[2].set_ylim(0, 100)
    axes[2].legend(frameon=False, ncol=3)

    for axis in axes:
        axis.set_xticks(x, labels, rotation=32, ha="right")
        axis.axvline(len(labels) - 1.5, color="black", linestyle="--", linewidth=0.6)
        axis.grid(axis="y", color="#dddddd", linewidth=0.5)
    fig.suptitle("PDIP explicit branch position + one target (11 quick checkpoints)")
    fig.savefig(output.with_suffix(".png"), dpi=200)
    fig.savefig(output.with_suffix(".pdf"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-root", type=Path, required=True)
    parser.add_argument("--candidate-root", type=Path, required=True)
    parser.add_argument("--expected-workloads", type=int, default=11)
    parser.add_argument("--output-prefix", type=Path, required=True)
    args = parser.parse_args()
    records = collect(args.baseline_root, args.candidate_root, args.expected_workloads)
    args.output_prefix.parent.mkdir(parents=True, exist_ok=True)
    write_csv(args.output_prefix.with_name(args.output_prefix.name + "-per-workload.csv"), records)
    summary = summarize(records)
    write_csv(
        args.output_prefix.with_name(args.output_prefix.name + "-summary.csv"),
        [summary],
    )
    plot(records, summary, args.output_prefix)
    for key, value in summary.items():
        print(f"{key}={value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
