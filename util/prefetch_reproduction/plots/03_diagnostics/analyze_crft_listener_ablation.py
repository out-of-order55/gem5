#!/usr/bin/env python3
"""Validate the FDIP registration ablation and compare complete TPCC2 runs."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from analyze_crft_fdip import read_stats, require, validate


def normalize_config(value):
    if isinstance(value, dict):
        return {key: normalize_config(item)
                for key, item in value.items()}
    if isinstance(value, list):
        return [normalize_config(item) for item in value]
    if isinstance(value, str):
        for arm in ("guard-on", "guard-off"):
            value = value.replace("/formal/" + arm + "/",
                                  "/formal/<arm>/")
        return value
    return value


def metrics(run: Path, label: str):
    row, certificate = validate(run, False, 1000000)
    row["arm"] = label
    stats = read_stats(run / "stats.txt", False)
    core = certificate["configured_paths"]["core"]
    fdip = certificate["configured_paths"]["fdip"]
    row["user_instructions"] = stats[core + ".commitStats0.numUserInsts"]
    require(0 <= row["user_instructions"] <= row["instructions"],
            "invalid user instruction count")
    row["user_instruction_pct"] = 100 * row["user_instructions"] / row["instructions"]
    row["ftq_inserts"] = stats[core + ".ftq.inserts"]
    for field in ("translationSuccess", "oneShotCandidates", "balancedCandidates",
                  "biasedCandidates", "pfInPFQ", "pfInTQ", "pfInCache"):
        row["fdip_" + field] = stats[fdip + "." + field]
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", type=Path, required=True)
    parser.add_argument("--historical-run", type=Path, required=True)
    parser.add_argument("--rollback-run", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    suffix = Path("benchbase-tpcc2.no_security_features/simpoint-2")
    arm_runs = [args.experiment / "formal" / arm / suffix
                for arm in ("guard-on", "guard-off")]
    configs = [normalize_config(json.loads((run / "config.json").read_text()))
               for run in arm_runs]
    require(configs[0] == configs[1], "functional config differs between arms")
    for config in configs:
        predictor = config["board"]["processor"]["cores"][1]["core"]["branchPred"]
        require(not predictor["enableIdealFecBtb"] and
                not predictor["enableIdealFecBim"], "ideal FEC unexpectedly enabled")
    rows = [metrics(args.historical_run, "Historical 0.51"),
            metrics(args.rollback_run, "Rollback"),
            metrics(arm_runs[0], "FDIP guard on"),
            metrics(arm_runs[1], "FDIP guard off")]
    # Compare every emitted numeric field, excluding host runtime statistics.
    # The selected fields include execution composition and prefetch behavior.
    fields = [key for key in rows[0]
              if isinstance(rows[0][key], (float, int))]
    pairs = ((1, 2, "guard_on_matches_rollback"),
             (0, 3, "guard_off_matches_historical"))
    comparisons = {}
    for left, right, label in pairs:
        differences = {key: [rows[left][key], rows[right][key]]
                       for key in fields if rows[left][key] != rows[right][key]}
        comparisons[label] = {"exact": not differences,
                              "differences": differences}
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "comparison.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    certificate = {"status": "passed", "functional_configs_equal": True,
                   "complete_formal_arms": "2/2", "comparisons": comparisons,
                   "limitations": [
                       "Different binary arms are an intentional diagnostic ablation.",
                       "Timing changes alter user/kernel instruction composition in this FS ROI.",
                       "No architecture speedup, PDIP baseline normalization or GeoMean."]}
    (args.out / "comparison-validation.json").write_text(
        json.dumps(certificate, indent=2) + "\n")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.8))
    labels = [row["arm"] for row in rows]
    colors = ["#3876a3", "#b65f39", "#b65f39", "#327254"]
    for ax, key, ylabel in zip(axes, ("ipc", "cycles", "user_instruction_pct"),
                               ("IPC", "Cycles", "User instructions (%)")):
        ax.bar(labels, [row[key] for row in rows], color=colors)
        ax.set_ylabel(ylabel)
        ax.tick_params(axis="x", labelrotation=22)
        ax.set_title("TPCC2 SID2, 1M + 1M")
    fig.tight_layout()
    for ext in ("png", "pdf"):
        fig.savefig(args.out / ("comparison." + ext), dpi=180)
    plt.close(fig)
    print(json.dumps(certificate, indent=2))


if __name__ == "__main__":
    main()
