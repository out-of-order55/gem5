#!/usr/bin/env python3
"""Compare PDIP V1 target dictionary against the 4K PDIP baseline."""

from __future__ import annotations

import argparse
import csv
import math
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


ACTIVE_PREFIX = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."
IPC_NAME = "board.processor.cores1.core.ipc"
BASE_COUNTERS = (
    "decodeStallEvents",
    "trainingEvents",
    "predictorHits",
    "issued",
)
DICTIONARY_COUNTERS = (
    "targetDictionaryLookups",
    "targetDictionaryHits",
    "targetDictionaryMisses",
    "targetDictionaryAllocations",
    "targetDictionarySetFull",
    "targetDictionaryRebases",
    "targetDictionaryLiveEntries",
    "targetDictionaryValidEntries",
    "targetDictionaryPeakEntries",
    "admissionUniqueLiveTargets",
    "admissionLiveTargetsWithMultipleTriggers",
    "admissionLiveDuplicateTargetReferences",
    "admissionMaxTriggersPerLiveTarget",
)
DICTIONARY_CAPACITY = 2048


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-root", type=Path, required=True)
    parser.add_argument("--candidate-root", type=Path, required=True)
    parser.add_argument("--expected-workloads", type=int, default=11)
    return parser.parse_args()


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


def active_pdip_config(run: Path) -> dict[str, str]:
    path = run / "config.ini"
    text = path.read_text(errors="replace")
    section = re.search(
        r"\[board\.cache_hierarchy\.l1icaches1\.prefetcher\.prefetchers1\]\n"
        r"(.*?)(?=\n\[|\Z)",
        text,
        flags=re.DOTALL,
    )
    if section is None:
        raise ValueError(f"active PDIP section missing: {path}")
    return dict(
        line.split("=", 1) for line in section.group(1).splitlines() if "=" in line
    )


def validate_configs(base_run: Path, candidate_run: Path) -> None:
    baseline = active_pdip_config(base_run)
    candidate = active_pdip_config(candidate_run)
    common = {
        "type": "PriorityDirectedPrefetcher",
        "monitor_only": "false",
        "table_sets": "512",
        "table_assoc": "8",
        "training_probability": "25",
        "targets_per_entry": "2",
    }
    for name, config in (("baseline", baseline), ("candidate", candidate)):
        mismatches = {
            key: (config.get(key), value)
            for key, value in common.items()
            if config.get(key) != value
        }
        if mismatches:
            raise ValueError(f"unexpected {name} config: {mismatches}")
    expected_candidate = {
        "target_dictionary": "true",
        "target_dictionary_entries": str(DICTIONARY_CAPACITY),
        "target_dictionary_assoc": "4",
    }
    mismatches = {
        key: (candidate.get(key), value)
        for key, value in expected_candidate.items()
        if candidate.get(key) != value
    }
    if mismatches:
        raise ValueError(f"unexpected candidate dictionary config: {mismatches}")
    if baseline.get("target_dictionary", "false") != "false":
        raise ValueError("baseline unexpectedly enables target dictionary")


def geomean(values: list[float]) -> float:
    if not values or any(value <= 0 for value in values):
        return math.nan
    return math.exp(sum(math.log(value) for value in values) / len(values))


def display_name(workload: str) -> str:
    return workload.removeprefix("benchbase-").replace(
        ".no_security_features", ""
    ).replace(".dacapo-new", "").replace(".final", "")


def collect(baseline_root: Path, candidate_root: Path,
            expected: int) -> list[dict[str, object]]:
    baseline = completed_runs(baseline_root, expected)
    candidate = completed_runs(candidate_root, expected)
    if baseline.keys() != candidate.keys():
        raise ValueError(
            f"workload mismatch: baseline-only={sorted(baseline.keys() - candidate.keys())}, "
            f"candidate-only={sorted(candidate.keys() - baseline.keys())}"
        )

    rows: list[dict[str, object]] = []
    for workload in sorted(candidate):
        base_run = baseline[workload]
        cand_run = candidate[workload]
        if base_run.name != cand_run.name:
            raise ValueError(
                f"SimPoint mismatch for {workload}: {base_run.name} vs {cand_run.name}"
            )
        validate_configs(base_run, cand_run)
        base_path = base_run / "stats.txt"
        cand_path = cand_run / "stats.txt"
        base_stats = last_stats_block(base_path)
        cand_stats = last_stats_block(cand_path)
        base = {
            name: require(base_stats, ACTIVE_PREFIX + name, base_path)
            for name in BASE_COUNTERS
        }
        cand = {
            name: require(cand_stats, ACTIVE_PREFIX + name, cand_path)
            for name in (*BASE_COUNTERS, *DICTIONARY_COUNTERS)
        }
        base_ipc = require(base_stats, IPC_NAME, base_path)
        candidate_ipc = require(cand_stats, IPC_NAME, cand_path)
        lookups = cand["targetDictionaryLookups"]
        rows.append({
            "workload": workload,
            "simpoint": cand_run.name.removeprefix("simpoint-"),
            "baseline_ipc": base_ipc,
            "candidate_ipc": candidate_ipc,
            "ipc_ratio": candidate_ipc / base_ipc,
            "ipc_change_pct": 100.0 * (candidate_ipc / base_ipc - 1.0),
            "baseline_fec_stall": int(base["decodeStallEvents"]),
            "candidate_fec_stall": int(cand["decodeStallEvents"]),
            "fec_stall_ratio": (
                cand["decodeStallEvents"] / base["decodeStallEvents"]
                if base["decodeStallEvents"] else math.nan
            ),
            "dictionary_lookups": int(lookups),
            "dictionary_hits": int(cand["targetDictionaryHits"]),
            "dictionary_misses": int(cand["targetDictionaryMisses"]),
            "dictionary_allocations": int(cand["targetDictionaryAllocations"]),
            "dictionary_set_full": int(cand["targetDictionarySetFull"]),
            "dictionary_rebases": int(cand["targetDictionaryRebases"]),
            "dictionary_hit_rate_pct": (
                100.0 * cand["targetDictionaryHits"] / lookups if lookups else 0.0
            ),
            "dictionary_set_full_rate_pct": (
                100.0 * cand["targetDictionarySetFull"] / lookups
                if lookups else 0.0
            ),
            "dictionary_live_entries": int(cand["targetDictionaryLiveEntries"]),
            "dictionary_valid_entries": int(cand["targetDictionaryValidEntries"]),
            "dictionary_peak_entries": int(cand["targetDictionaryPeakEntries"]),
            "dictionary_peak_occupancy_pct": (
                100.0 * cand["targetDictionaryPeakEntries"] / DICTIONARY_CAPACITY
            ),
            "live_targets_with_multiple_triggers": int(
                cand["admissionLiveTargetsWithMultipleTriggers"]
            ),
            "live_duplicate_target_references": int(
                cand["admissionLiveDuplicateTargetReferences"]
            ),
            "max_triggers_per_live_target": int(
                cand["admissionMaxTriggersPerLiveTarget"]
            ),
            "baseline_training_events": int(base["trainingEvents"]),
            "candidate_training_events": int(cand["trainingEvents"]),
            "baseline_predictor_hits": int(base["predictorHits"]),
            "candidate_predictor_hits": int(cand["predictorHits"]),
            "baseline_issued": int(base["issued"]),
            "candidate_issued": int(cand["issued"]),
        })
    return rows


def summarize(rows: list[dict[str, object]]) -> dict[str, object]:
    total_lookups = sum(int(row["dictionary_lookups"]) for row in rows)
    total_hits = sum(int(row["dictionary_hits"]) for row in rows)
    total_set_full = sum(int(row["dictionary_set_full"]) for row in rows)
    total_base_fec = sum(int(row["baseline_fec_stall"]) for row in rows)
    total_candidate_fec = sum(int(row["candidate_fec_stall"]) for row in rows)
    ipc_ratio = geomean([float(row["ipc_ratio"]) for row in rows])
    fec_ratios = [
        float(row["fec_stall_ratio"]) for row in rows
        if not math.isnan(float(row["fec_stall_ratio"]))
    ]
    return {
        "workloads": len(rows),
        "ipc_geomean_ratio": ipc_ratio,
        "ipc_geomean_change_pct": 100.0 * (ipc_ratio - 1.0),
        "fec_stall_geomean_ratio": geomean(fec_ratios),
        "fec_stall_overall_ratio": total_candidate_fec / total_base_fec,
        "baseline_fec_stall_total": total_base_fec,
        "candidate_fec_stall_total": total_candidate_fec,
        "dictionary_lookups_total": total_lookups,
        "dictionary_hits_total": total_hits,
        "dictionary_hit_rate_pct": 100.0 * total_hits / total_lookups,
        "dictionary_set_full_total": total_set_full,
        "dictionary_set_full_rate_pct": 100.0 * total_set_full / total_lookups,
        "dictionary_max_peak_entries": max(
            int(row["dictionary_peak_entries"]) for row in rows
        ),
        "dictionary_max_peak_occupancy_pct": max(
            float(row["dictionary_peak_occupancy_pct"]) for row in rows
        ),
        "live_duplicate_target_references_sum": sum(
            int(row["live_duplicate_target_references"]) for row in rows
        ),
        "max_triggers_per_live_target": max(
            int(row["max_triggers_per_live_target"]) for row in rows
        ),
        "logical_storage_min_kib": 30.5,
        "logical_storage_with_optional_metadata_kib": 33.5,
    }


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def write_summary(path: Path, summary: dict[str, object]) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(("metric", "value"))
        writer.writerows(summary.items())


def write_markdown_table(path: Path, rows: list[dict[str, object]],
                         summary: dict[str, object]) -> None:
    columns = (
        ("Workload", "workload"),
        ("SimPoint", "simpoint"),
        ("IPC baseline", "baseline_ipc"),
        ("IPC V1", "candidate_ipc"),
        ("IPC change (%)", "ipc_change_pct"),
        ("FEC stall ratio", "fec_stall_ratio"),
        ("Dictionary hit (%)", "dictionary_hit_rate_pct"),
        ("Set-full (%)", "dictionary_set_full_rate_pct"),
        ("Peak occupancy (%)", "dictionary_peak_occupancy_pct"),
        ("Extra live refs", "live_duplicate_target_references"),
    )
    with path.open("w", encoding="utf-8") as stream:
        stream.write("| " + " | ".join(label for label, _ in columns) + " |\n")
        stream.write("|" + "|".join("---" for _ in columns) + "|\n")
        for row in rows:
            values = []
            for _, key in columns:
                value = row[key]
                if isinstance(value, float):
                    values.append(f"{value:.4f}")
                else:
                    values.append(display_name(str(value)) if key == "workload" else str(value))
            stream.write("| " + " | ".join(values) + " |\n")
        stream.write(
            "| **GeoMean / aggregate** | - | - | - | "
            f"**{float(summary['ipc_geomean_change_pct']):.4f}** | "
            f"**{float(summary['fec_stall_geomean_ratio']):.4f}** | "
            f"**{float(summary['dictionary_hit_rate_pct']):.4f}** | "
            f"**{float(summary['dictionary_set_full_rate_pct']):.4f}** | "
            f"**{float(summary['dictionary_max_peak_occupancy_pct']):.4f}** | "
            f"**{int(summary['live_duplicate_target_references_sum'])}** |\n"
        )


def save(fig: plt.Figure, stem: Path) -> None:
    fig.tight_layout()
    fig.savefig(stem.with_suffix(".png"), dpi=200)
    fig.savefig(stem.with_suffix(".pdf"))
    plt.close(fig)


def plot_performance(rows: list[dict[str, object]], summary: dict[str, object],
                     root: Path) -> None:
    labels = [display_name(str(row["workload"])) for row in rows] + ["GeoMean"]
    ipc = [float(row["ipc_ratio"]) for row in rows] + [
        float(summary["ipc_geomean_ratio"])
    ]
    fec = [float(row["fec_stall_ratio"]) for row in rows] + [
        float(summary["fec_stall_geomean_ratio"])
    ]
    fig, axes = plt.subplots(2, 1, figsize=(12.5, 8.0))
    axes[0].bar(labels, ipc, color="#3973a5")
    axes[0].axhline(1.0, color="black", linewidth=0.8)
    axes[0].set_ylabel("V1 / baseline")
    axes[0].set_title("IPC")
    axes[0].tick_params(axis="x", rotation=35)
    axes[0].grid(axis="y", alpha=0.25)
    axes[1].bar(labels, fec, color="#c85d3c")
    axes[1].axhline(1.0, color="black", linewidth=0.8)
    axes[1].set_ylabel("V1 / baseline")
    axes[1].set_title("FEC decode-stall cycles (lower is better)")
    axes[1].tick_params(axis="x", rotation=35)
    axes[1].grid(axis="y", alpha=0.25)
    save(fig, root / "pdip-target-dictionary-performance")


def plot_per_workload(rows: list[dict[str, object]], summary: dict[str, object],
                      root: Path) -> None:
    labels = [display_name(str(row["workload"])) for row in rows] + ["GeoMean"]
    ipc_change = [float(row["ipc_change_pct"]) for row in rows] + [
        float(summary["ipc_geomean_change_pct"])
    ]
    fec_change = [100.0 * (float(row["fec_stall_ratio"]) - 1.0) for row in rows] + [
        100.0 * (float(summary["fec_stall_geomean_ratio"]) - 1.0)
    ]
    fig, axes = plt.subplots(2, 1, figsize=(13.5, 8.5), sharex=True)
    x = range(len(labels))
    axes[0].bar(x, ipc_change, color="#3973a5")
    axes[0].axhline(0.0, color="black", linewidth=0.8)
    axes[0].set_ylabel("Change (%)")
    axes[0].set_title("IPC change versus baseline, per workload")
    axes[0].grid(axis="y", alpha=0.25)
    axes[1].bar(x, fec_change, color="#c85d3c")
    axes[1].axhline(0.0, color="black", linewidth=0.8)
    axes[1].set_ylabel("Change (%)")
    axes[1].set_title("FEC decode-stall change versus baseline, per workload")
    axes[1].set_xticks(list(x), labels, rotation=35, ha="right")
    axes[1].grid(axis="y", alpha=0.25)
    save(fig, root / "pdip-target-dictionary-per-workload")


def plot_dictionary(rows: list[dict[str, object]], root: Path) -> None:
    labels = [display_name(str(row["workload"])) for row in rows]
    hit_rate = [float(row["dictionary_hit_rate_pct"]) for row in rows]
    set_full = [float(row["dictionary_set_full_rate_pct"]) for row in rows]
    peak = [float(row["dictionary_peak_occupancy_pct"]) for row in rows]
    duplicates = [int(row["live_duplicate_target_references"]) for row in rows]
    fig, axes = plt.subplots(2, 1, figsize=(12.5, 8.0))
    x = range(len(labels))
    width = 0.28
    axes[0].bar([value - width for value in x], hit_rate, width,
                label="Dictionary hit", color="#4c956c")
    axes[0].bar(x, set_full, width, label="Set full", color="#c44e52")
    axes[0].bar([value + width for value in x], peak, width,
                label="Peak occupancy", color="#8172b2")
    axes[0].set_ylabel("Percent")
    axes[0].set_title("Target dictionary behavior")
    axes[0].set_xticks(list(x), labels, rotation=35)
    axes[0].legend()
    axes[0].grid(axis="y", alpha=0.25)
    axes[1].bar(labels, duplicates, color="#dd8452")
    axes[1].set_ylabel("Extra live references")
    axes[1].set_title("Cross-trigger sharing at final stats dump")
    axes[1].tick_params(axis="x", rotation=35)
    axes[1].grid(axis="y", alpha=0.25)
    save(fig, root / "pdip-target-dictionary-behavior")


def main() -> int:
    args = parse_args()
    rows = collect(args.baseline_root, args.candidate_root, args.expected_workloads)
    summary = summarize(rows)
    write_csv(args.candidate_root / "pdip-target-dictionary-per-workload.csv", rows)
    write_summary(args.candidate_root / "pdip-target-dictionary-summary.csv", summary)
    write_markdown_table(args.candidate_root / "pdip-target-dictionary-per-workload.md", rows, summary)
    plot_performance(rows, summary, args.candidate_root)
    plot_per_workload(rows, summary, args.candidate_root)
    plot_dictionary(rows, args.candidate_root)
    for key, value in summary.items():
        print(f"{key}={value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
