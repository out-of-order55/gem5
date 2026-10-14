#!/usr/bin/env python3
"""Validate finished buf/VA runs and compare raw values with historical T0.

This is a progress snapshot: missing runs remain blank, and no aggregate,
normalized performance, or GeoMean is produced even when all runs have ended.
"""

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import subprocess

from analyze_pdip_buf_va_walk import check_run, verify, owned_processes
from analyze_pdip_buf_regressions import STATS, CPU, MMUC, PDIP
from analyze_pdip_trigger_traffic import reconstruct_source
from compare_pdip_redirect_margin_ipc import (
    WORKLOAD_ALIASES, measurement, require, sha256_file, stats_blocks,
)
from validate_prefetch_metrics_v2 import validate as validate_v2, COUNTERS


def write_csv(path, rows):
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def values(run):
    stats = stats_blocks(run / "stats.txt")[-1]
    result = {name: int(stats[key]) for name, key in STATS.items()}
    result.update({"pdip_" + name: int(stats[PDIP + "prefetchMetricsV2." + name])
                   for name in COUNTERS})
    result.update({"mmu_" + name: int(stats[MMUC + "overall" + name + "::total"])
                   for name in ("Accesses", "Hits", "Misses")})
    result["active_tick_cycles"] = result["cycles"] - result["idle"]
    result["ipc"] = result["instructions"] / result["cycles"]
    useful = result["pdip_timelyUseful"] + result["pdip_lateUseful"]
    result["accuracy_pct"] = 100 * useful / result["pdip_accepted"]
    result["timely_rate_pct"] = 100 * result["pdip_timelyUseful"] / useful
    config = json.loads((run / "config.json").read_text())
    clock, = config["board"]["clk_domain"]["clock"]
    for arm in ("fdip", "pdip"):
        finished = result[arm + "_translationSuccess"] + result[arm + "_translationFailed"]
        result[arm + "_mean_translation_cycles"] = (
            result[arm + "_translationTicks"] / finished / clock if finished else 0)
    result["mmu_hit_pct"] = 100 * result["mmu_Hits"] / result["mmu_Accesses"]
    return result


def plot(out, rows, completed):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(2, 2, figsize=(16, 9), layout="constrained")
    x = list(range(len(rows)))
    labels = [r["label"] for r in rows]
    for ax, field, title, ylabel in (
        (axes[0, 0], "ipc", "Raw IPC", "Instructions / cycle"),
        (axes[0, 1], "accuracy_pct", "PDIP accuracy: useful / accepted", "Percent"),
        (axes[1, 0], "timely_rate_pct", "PDIP timeliness: timely / useful", "Percent"),
        (axes[1, 1], "pdip_accepted", "PDIP accepted requests", "L1I MSHR admissions"),
    ):
        for arm, offset, color, label in (
            ("baseline", -0.2, "#75869c", "Historical PDIP T0"),
            ("current", 0.2, "#268477", "Buf + VA + 32KiB MMUCache"),
        ):
            ys = [r[arm + "_" + field] if r[arm + "_" + field] != "" else math.nan
                  for r in rows]
            ax.bar([i + offset for i in x], ys, width=0.38, color=color, label=label)
        for i, row in enumerate(rows):
            if row["state"] != "validated":
                ax.text(i + 0.2, 0, row["state"], rotation=90, va="bottom", fontsize=8)
        ax.set_xticks(x, labels, rotation=30, ha="right")
        ax.set_title(title)
        ax.set_ylabel(ylabel)
        if field.endswith("_pct"):
            ax.set_ylim(0, 105)
        ax.set_axisbelow(True)
        ax.grid(axis="y", alpha=0.2)
        ax.legend(fontsize=8)
    fig.suptitle(f"Progress snapshot: {completed}/{len(rows)} current runs validated; different binaries\n"
                 "Raw per-workload evidence only; missing runs blank; no speedup or GeoMean")
    for suffix in ("png", "pdf"):
        fig.savefig(out / ("comparison." + suffix), dpi=180)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--baseline-v2-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    root, old = args.root.resolve(), args.baseline_v2_root.resolve()
    require(not args.out.exists(), "use a new snapshot output directory")
    provenance = verify(root)
    registry = json.loads(args.registry.read_text())
    baseline_root = Path(registry["experiment_root"])
    accepted_path = old / "analysis-v2-20261012-1600/validation.json"
    accepted = json.loads(accepted_path.read_text())
    require(registry["status"] == "validated" and registry["acceptance"]["pdip_completed"] == 11
            and accepted["valid"] and accepted["completed_runs"] == 22, "baseline not accepted")
    require(registry["warmup"] == 10000000 and registry["measurement"] == 100000000
            and registry["measurement_core"] == 1, "wrong baseline measurement scope")
    fingerprints = Counter(item["sha256"] for item in registry["inputs"])
    require(len(registry["inputs"]) == 70, "wrong baseline input scope")
    for manifest in (provenance, json.loads((old / "provenance.json").read_text())):
        require(len(manifest["external_inputs"]) == 70 and
                Counter(item["sha256"] for item in manifest["external_inputs"]) == fingerprints,
                "workload input fingerprints differ")
    hashes = {}

    def fingerprint(path, expected=None):
        actual = sha256_file(path)
        require(expected is None or actual == expected, "changed accepted evidence: " + str(path))
        hashes[str(path.resolve())] = actual
        return actual

    binaries = {
        "registered_T0": fingerprint(baseline_root / "binary/gem5.fast", registry["binary_sha256"]),
        "V2_T0": fingerprint(old / "binary/gem5.fast", accepted["binary_sha256"]),
        "current": fingerprint(root / "binary/gem5.fast", provenance["binary_sha256"]),
    }
    for path in (args.registry, accepted_path, root / "provenance.json", Path(__file__)):
        fingerprint(path)
    source_hashes = json.loads((root / "source/built-source-sha256.json").read_text())
    commit = (old / "source/commit.txt").read_text().strip()
    patch = (old / "source/working-source.patch").read_text()
    same_sources = {}
    for path in (
        "src/mem/cache/prefetch/metrics_v2.hh", "src/mem/cache/prefetch/metrics_v2_stats.hh",
        "src/mem/cache/prefetch/metrics_v2_stats.cc", "src/mem/cache/prefetch/base.cc",
        "src/mem/cache/base.cc", "src/mem/cache/cache.cc", "src/mem/cache/prefetch/fdp.cc",
        "src/arch/x86/tlb.cc", "src/arch/x86/pagetable_walker.cc",
        "src/cpu/o3/cpu.cc", "src/cpu/o3/rename.cc",
    ):
        data = (reconstruct_source(old, path)[0].encode()
                if f"diff --git a/{path} b/{path}\n" in patch
                else subprocess.check_output(["git", "show", commit + ":" + path]))
        digest = hashlib.sha256(data).hexdigest()
        require(digest == source_hashes[path], "changed statistic semantics: " + path)
        same_sources[path] = digest
    for path in ("src/mem/cache/prefetch/pdip.cc", "src/cpu/o3/fetch.cc"):
        fingerprint(Path(path), source_hashes[path])

    status_path = root / "formal/run-status.json"
    status = json.loads(status_path.read_text())
    status_hash = sha256_file(status_path)
    references = {r["workload"]: r for r in registry["runs"] if r["arm"] == "pdip"}
    points = list(csv.DictReader((root / "inputs/quick-points.csv").open()))
    require(len(points) == 11 and {WORKLOAD_ALIASES.get(p["workload"], p["workload"])
                                  for p in points} == set(references), "wrong workload selection")
    rows, evidence = [], []
    completed = 0
    baseline_checked = 0
    for point in points:
        name, sid = point["workload"], int(point["sid"])
        reference = references[WORKLOAD_ALIASES.get(name, name)]
        require(reference["sid"] == sid, "SimPoint mismatch")
        registered_run = baseline_root / reference["path"]
        for filename, digest in reference["files_sha256"].items():
            fingerprint(registered_run / filename, digest)
        registered_ipc = measurement(registered_run, False)
        baseline_run = old / "t0/formal" / name / "pdip" / f"simpoint-{sid}"
        for filename in ("stats.txt", "config.json", "gem5.log", "exit-status.json", "command.json"):
            key = str((baseline_run / filename).relative_to(old))
            fingerprint(baseline_run / filename, accepted["input_hashes"][key])
        require(measurement(baseline_run, False) == registered_ipc,
                "V2 T0 instructions/cycles differ from registered T0")
        validate_v2(baseline_run, "formal")
        require(json.loads((baseline_run / "config.json").read_text())["board"]
                ["cache_hierarchy"]["mmucaches"][1]["size"] == 8192, "wrong T0 MMUCache")
        baseline_checked += 1
        current_run = root / "formal/results" / name / "pdip" / f"simpoint-{sid}"
        current = None
        state = "running"
        if (current_run / "exit-status.json").exists():
            check_run(current_run, "formal", root / "binary/gem5.fast")
            for filename in ("stats.txt", "config.json", "gem5.log", "exit-status.json", "command.json"):
                fingerprint(current_run / filename)
            current = values(current_run)
            state = "validated"
            completed += 1
        baseline = values(baseline_run)
        row = {"workload": name, "label": name.replace("benchbase-", "").split(".")[0],
               "sid": sid, "state": state}
        for metric in baseline:
            row["baseline_" + metric] = baseline[metric]
            row["current_" + metric] = current[metric] if current is not None else ""
        for metric, key in STATS.items():
            evidence.append({"workload": name, "sid": sid, "state": state, "metric": metric,
                             "stat": key, "baseline": baseline[metric],
                             "current": current[metric] if current is not None else "",
                             "delta": current[metric] - baseline[metric] if current is not None else ""})
        rows.append(row)
    args.out.mkdir(parents=True)
    write_csv(args.out / "per-workload.csv", rows)
    write_csv(args.out / "counter-evidence.csv", evidence)
    result = {
        "snapshot": True, "created_at": datetime.now(timezone.utc).isoformat(),
        "root": str(root), "status_observed": status["state"],
        "status_updated_at": status["updated_at"], "status_sha256_at_read": status_hash,
        "progress_at_read": {k: v for k, v in status["progress"].items() if k != "runs"},
        "validated_current_runs": completed, "expected_current_runs": len(points),
        "baseline_V2_IPC_counts_identical_to_registered": baseline_checked,
        "same_binary": False, "binary_sha256": binaries, "matching_input_fingerprints": 70,
        "same_counter_source_sha256": same_sources, "raw_sha256": hashes,
        "owned_processes_at_end": owned_processes(root), "aggregate_published": False,
        "limits": ["Partial progress snapshot; raw per-workload evidence only.",
                   "Historical T0 has different binary and lookup/training implementation.",
                   "V2 accuracy=(timelyUseful+lateUseful)/accepted; timelyRate=timelyUseful/useful.",
                   "Accepted is L1I MSHR admission, not DRAM traffic; translationStarted is not page walks.",
                   "ITLB/MMUCache counters include demand and prefetch traffic; stage waits overlap.",
                   "One selected SimPoint per workload; no full-workload weighting.",
                   "External content hashes compared from provenance; large inputs not rehashed."],
    }
    plot(args.out, rows, completed)
    result["output_sha256"] = {p.name: sha256_file(p) for p in args.out.iterdir() if p.is_file()}
    (args.out / "validation.json").write_text(json.dumps(result, indent=2) + "\n")
    print(f"Snapshot: {completed}/{len(points)} validated; 11 T0 IPC count pairs match; no aggregates")
    for row in rows:
        print(row["label"], row["state"], row["baseline_ipc"], row["current_ipc"])


if __name__ == "__main__":
    main()
