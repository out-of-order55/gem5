#!/usr/bin/env python3
"""Compare complete PDIP runs as historical observations across binaries."""

from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path
import re
import subprocess

from analyze_pdip_buffered_trigger_formal import collect, CORE, PDIP, stats_blocks
from validate_prefetch_metrics_v2 import validate
from pdip_baseline import sha256_file


METRICS = ("accuracy", "timelyRate", "timelyCoverage")
COUNTS = ("dequeued", "accepted", "duplicateDropped", "timelyUseful",
          "lateUseful", "unused", "otherClosed", "unknown", "pending",
          "timelyEpisodes", "demandEpisodes")
BUFFER_PARAMS = {"buffered_trigger_training", "buffered_trigger_entries",
                 "buffered_trigger_service_latency"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_csv(path):
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def without_buffer(argv):
    result = []
    index = 3  # binary, outdir, configuration script differ across versions
    while index < len(argv):
        if argv[index] == "--pdip-buffered-trigger-training":
            index += 1
        elif argv[index] in ("--pdip-buffered-trigger-entries",
                             "--pdip-buffered-trigger-service-latency"):
            index += 2
        else:
            result.append(argv[index])
            index += 1
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original-root", type=Path, required=True)
    parser.add_argument("--buffered-root", type=Path, required=True)
    parser.add_argument("--baseline-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    original, buffered, baseline = (p.resolve() for p in
        (args.original_root, args.buffered_root, args.baseline_root))
    new_rows, errors = collect(buffered / "formal")
    require(not errors and len(new_rows) == 11, f"buffered acceptance: {errors}")
    scope = {(r["workload"], int(r["simpoint"])) for r in new_rows}
    old_points = read_csv(original / "inputs/quick-points.csv")
    require(len(old_points) == 11 and scope ==
            {(r["workload"], int(r["sid"])) for r in old_points},
            "original and buffered workload/SimPoint scopes differ")
    for root in (original, baseline):
        status = json.loads((root / "run-status.json").read_text())
        require(status["state"] == "complete" and status["exit_code"] == 0
                and status["expected_runs"] == 22
                and status["progress"]["complete"] == 22
                and status["progress"]["failed"] == 0,
                f"{root}: incomplete historical matrix")
    expected_original = {original / "formal" / w / a / f"simpoint-{s}"
                         for w, s in scope for a in ("pdip", "crft")}
    require({p.parent for p in (original / "formal").rglob("gem5.log")} ==
            expected_original, "original matrix has an unexpected run scope")
    performance = {(r["workload"], int(r["sid"])): r for r in
                   read_csv(original / "analysis/performance.csv")}
    baseline_rows = {(r["workload"], int(r["simpoint"])): r for r in
                     read_csv(baseline / "formal/analysis/per-workload.csv")}
    require(set(performance) == set(baseline_rows) == scope,
            "historical CSV scopes differ")
    processes = subprocess.check_output(["ps", "-eo", "args="], text=True).splitlines()
    roots = (str(original), str(buffered), str(baseline),
             str(buffered).replace("/03_diagnostics/", "/06_running/"))
    require(not any(any(root in p for root in roots) and
                    any(name in p for name in
                        ("gem5.fast", "run_prefetchers.py", "run_experiment.sh run"))
                    for p in processes), "owned simulation process remains")
    require(not list((original / "formal").rglob("*.sqlite*")),
            "unexpected original SQL artifacts")
    original_hash = sha256_file(original / "binary/gem5.fast")
    require(original_hash in (original / "EXPERIMENT.md").read_text(),
            "original frozen binary differs from preflight")
    match = re.search(r"Binary SHA256: `([0-9a-f]{64})`",
                      (buffered / "EXPERIMENT.md").read_text())
    require(match is not None, "buffered preflight hash missing")
    buffered_hash = match.group(1)
    require(original_hash != buffered_hash,
            "this analyzer is for historical comparisons across binaries")

    rows, evidence = [], {}
    raw_fingerprints = {}
    for new in new_rows:
        key = (new["workload"], new["simpoint"])
        old_run = original / "formal" / key[0] / "pdip" / f"simpoint-{key[1]}"
        new_run = buffered / "formal" / key[0] / "pdip" / f"simpoint-{key[1]}"
        old_metrics, checks = validate(old_run, "formal")
        old = next(r for r in old_metrics if
                   r["prefetcher"] == "PriorityDirectedPrefetcher")
        old_config = json.loads((old_run / "config.json").read_text())
        new_config = json.loads((new_run / "config.json").read_text())
        for config in (old_config, new_config):
            core = config["board"]["processor"]["cores"][1]["core"]
            pred = core["branchPred"]
            require(core["path"] == CORE[:-1] and pred["btb"]["numEntries"] == 8192
                    and pred["btb"]["victimBtb"] is None
                    and not any(pred.get(k) for k in
                                ("enableFecBtb", "enableIdealFecBtb", "enableIdealFecBim")),
                    f"{key}: wrong measurement CPU or BTB")
        old_children, new_children = (
            c["board"]["cache_hierarchy"]["l1icaches"][1]["prefetcher"]["prefetchers"]
            for c in (old_config, new_config))
        require([c["type"] for c in old_children] ==
                ["FetchDirectedPrefetcher", "PriorityDirectedPrefetcher"],
                f"{key}: wrong original topology")
        require(old_children[0] == new_children[0], f"{key}: FDIP parameters differ")
        require(not old_children[1].get("buffered_trigger_training", False),
                f"{key}: original buffer enabled")
        require({k: v for k, v in old_children[1].items() if k not in BUFFER_PARAMS} ==
                {k: v for k, v in new_children[1].items() if k not in BUFFER_PARAMS},
                f"{key}: non-buffer PDIP parameters differ")
        old_argv, new_argv = (json.loads((r / "command.json").read_text())
                              for r in (old_run, new_run))
        require(Path(old_argv[0]).resolve() == original / "binary/gem5.fast",
                f"{key}: original frozen binary path differs")
        require(without_buffer(old_argv) == without_buffer(new_argv),
                f"{key}: command workload/input/ROI/configuration flags differ")
        blocks = stats_blocks(old_run / "stats.txt")
        require(len(blocks) == 2, f"{key}: wrong original stats block count")
        final = blocks[-1]
        instructions = int(final[CORE + "commitStats0.numInsts"])
        cycles = int(final[CORE + "numCycles"])
        require(instructions == int(final[CORE + "thread_0.numInsts"])
                and math.isclose(instructions / cycles, final[CORE + "ipc"], abs_tol=1e-6),
                f"{key}: original IPC reconstruction failed")
        for reference in (performance[key], baseline_rows[key]):
            require(instructions == int(float(reference["pdip_instructions"]))
                    and cycles == int(float(reference["pdip_cycles"])),
                    f"{key}: original raw instructions/cycles differ from baseline CSV")
        row = {"workload": key[0], "simpoint": key[1],
               "original_instructions": instructions, "buffered_instructions": int(new["instructions"]),
               "original_cycles": cycles, "buffered_cycles": int(new["cycles"]),
               "original_ipc": instructions / cycles, "buffered_ipc": new["ipc"]}
        row["historical_ipc_change_pct"] = 100 * (new["ipc"] / row["original_ipc"] - 1)
        for field in COUNTS + METRICS:
            row["original_v2_" + field] = old[field]
            row["buffered_v2_" + field] = new["v2_" + field]
        for field in METRICS:
            row[field + "_change_pp"] = 100 * (new["v2_" + field] - old[field])
        for field, stat in (("training_events", "trainingEvents"),
                            ("demand_misses", "demandMshrMisses")):
            row["original_" + field] = int(final[PDIP + stat])
            row["buffered_" + field] = int(new[field])
        rows.append(row)
        evidence[key[0]] = checks
        for run in (old_run, new_run):
            for name in ("stats.txt", "config.json", "command.json", "gem5.log", "exit-status.json"):
                path = run / name
                raw_fingerprints[str(path)] = sha256_file(path)

    totals = {}
    for arm in ("original", "buffered"):
        c = {field: sum(r[arm + "_v2_" + field] for r in rows) for field in COUNTS}
        c.update({"accuracy": (c["timelyUseful"] + c["lateUseful"]) / c["accepted"],
                  "timelyRate": c["timelyUseful"] / (c["timelyUseful"] + c["lateUseful"]),
                  "timelyCoverage": c["timelyEpisodes"] / c["demandEpisodes"]})
        totals[arm] = c
    summary = {"valid_historical_comparison": True, "controlled_buffer_comparison": False,
               "scope": "11 fixed representative SimPoints; 10M warmup / 100M measurement",
               "original_binary_sha256": original_hash,
               "buffered_binary_sha256_preflight_only": buffered_hash,
               "historical_ipc_increases": sum(r["historical_ipc_change_pct"] > 0 for r in rows),
               "historical_ipc_decreases": sum(r["historical_ipc_change_pct"] < 0 for r in rows),
               "pooled_v2": totals,
               "pooled_v2_change_pp": {f: 100 * (totals["buffered"][f] - totals["original"][f])
                                        for f in METRICS},
               "limits": ["Different binaries; no causal buffer speedup or reusable normalization baseline.",
                          "Input paths and selection match; buffered inputs were not frozen before launch.",
                          "Original V2 raw instructions/cycles match the registered baseline on every workload.",
                          "V2 ratios pool raw counts; they are not arithmetic means or legacy useful/issued."]}
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "per-workload.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (args.out / "validation.json").write_text(json.dumps({
        "buffered_acceptance": "collect(): 11/11 and V2/buffer closures passed",
        "original_v2_closures": evidence, "raw_sha256": raw_fingerprints,
        "source_roots": {"original": str(original), "buffered": str(buffered), "baseline": str(baseline)},
        "analysis_script_sha256": sha256_file(Path(__file__)),
        "residual_process_check": "none", "same_binary": False}, indent=2) + "\n")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    labels = [r["workload"].replace("benchbase-", "").replace(".no_security_features", "")
              for r in rows]
    x = list(range(len(rows)))
    fig, ax = plt.subplots(figsize=(11, 4.5))
    for arm, offset, color, label in (("original", -0.2, "#727d8b", "Original PDIP T0"),
                                     ("buffered", 0.2, "#328f8a", "PDIP with history buffer")):
        ax.bar([i + offset for i in x], [r[arm + "_ipc"] for r in rows],
               width=0.38, color=color, label=label)
    ax.set_ylabel("core1 committed instructions / cycles")
    ax.set_title("Historical comparison across different binaries")
    ax.set_xticks(x, labels, rotation=35, ha="right")
    ax.legend()
    ax.grid(axis="y", alpha=0.2)
    fig.tight_layout()
    for suffix in ("png", "pdf"):
        fig.savefig(args.out / ("ipc-comparison." + suffix), dpi=180)
    plt.close(fig)
    fig, axes = plt.subplots(3, 1, figsize=(11, 8), sharex=True)
    for ax, field in zip(axes, METRICS):
        for arm, color, label in (("original", "#727d8b", "Original PDIP T0"),
                                  ("buffered", "#328f8a", "PDIP with history buffer")):
            ax.plot(x, [100 * r[arm + "_v2_" + field] for r in rows],
                    marker="o", markersize=3, color=color, label=label)
        ax.set_ylabel(field + " (%)")
        ax.grid(axis="y", alpha=0.2)
    axes[0].set_title("V2 request outcomes; historical comparison across binaries")
    axes[0].legend()
    axes[-1].set_xticks(x, labels, rotation=35, ha="right")
    fig.tight_layout()
    for suffix in ("png", "pdf"):
        fig.savefig(args.out / ("v2-comparison." + suffix), dpi=180)
    plt.close(fig)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
