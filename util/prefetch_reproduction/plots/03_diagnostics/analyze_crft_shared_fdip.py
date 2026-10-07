#!/usr/bin/env python3
"""Validate the restored FDIP path in legacy CRFT, aligned CRFT and PDIP."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path

from analyze_crft_fdip import read_stats, require, validate
from analyze_crft_vs_pdip import check_formal


ARMS = ("legacy-crft", "crft", "pdip")
SUFFIX = Path("benchbase-tpcc2.no_security_features/simpoint-2")


def normalize_fdip(value, path: str):
    if isinstance(value, dict):
        return {key: normalize_fdip(item, path) for key, item in value.items()
                if key not in ("name", "path")}
    if isinstance(value, list):
        return [normalize_fdip(item, path) for item in value]
    if isinstance(value, str):
        return value.replace(path, "<fdip>")
    return value


def analyze(root: Path, smoke: bool):
    mode = "smoke" if smoke else "formal"
    rows, certificates, fdip_configs = [], {}, []
    expected_types = {
        "legacy-crft": ["CallRegionPrefetcher", "FetchDirectedPrefetcher"],
        "crft": ["FetchDirectedPrefetcher", "CallRegionPrefetcher"],
        "pdip": ["FetchDirectedPrefetcher", "PriorityDirectedPrefetcher"],
    }
    for arm in ARMS:
        run = root / mode / arm / SUFFIX
        require("Exit status: 0" in (run / "time.txt").read_text(),
                f"{arm}: nonzero simulator exit")
        config = json.loads((run / "config.json").read_text())["board"]
        cache = config["cache_hierarchy"]["l1icaches"][1]
        wrapper = cache["prefetcher"]
        children = wrapper["prefetchers"]
        require([child["type"] for child in children] == expected_types[arm],
                f"{arm}: wrong child order")
        by_type = {child["type"]: child for child in children}
        fdip = by_type["FetchDirectedPrefetcher"]
        fdip_configs.append(normalize_fdip(fdip, fdip["path"]))
        if arm == "pdip":
            row, checks = check_formal(run, "pdip", smoke)
        else:
            row, certificate = validate(run, smoke, 100000 if smoke else 1000000)
            checks = certificate["checks"]
            check_formal(run, "crft", smoke)
        row.update(arm=arm, workload="benchbase-tpcc2.no_security_features",
                   simpoint=2, mode="100K" if smoke else "1M+1M")
        stats = read_stats(run / "stats.txt", smoke)
        core = config["processor"]["cores"][1]["core"]["path"]
        row["user_instructions"] = stats[core + ".commitStats0.numUserInsts"]
        row["user_instruction_pct"] = 100 * row["user_instructions"] / row["instructions"]
        require(0 <= row["user_instructions"] <= row["instructions"],
                f"{arm}: invalid user instruction count")
        total_accepted = stats[cache["path"] + ".HardPFReq.mshrMisses::total"]
        requestor_sum = 0
        for child in children:
            label = "fdip" if child["type"] == "FetchDirectedPrefetcher" else (
                "crft" if child["type"] == "CallRegionPrefetcher" else "pdip")
            key = cache["path"] + ".HardPFReq.mshrMisses::" + child["path"].removeprefix("board.")
            require(key in stats, f"{arm}: missing accepted requestor {key}")
            row[label + "_accepted"] = stats[key]
            row[label + "_pfUseful"] = stats[child["path"] + ".pfUseful"]
            row[label + "_pfIssued"] = stats[child["path"] + ".pfIssued"]
            requestor_sum += stats[key]
        drops = stats[wrapper["path"] + ".pfLate"]
        checks["accepted_requestor_sum"] = total_accepted == requestor_sum
        checks["wrapper_request_closure"] = (
            stats[wrapper["path"] + ".pfIssued"] == total_accepted + drops)
        checks["wrapper_drop_closure"] = drops == sum(
            stats[wrapper["path"] + "." + key]
            for key in ("pfHitInCache", "pfHitInMSHR", "pfHitInWB"))
        if arm == "pdip":
            checks["pdip_cache_accepted_closure"] = (
                row["pdip_accepted"] == row["pdip_pdipAccepted"])
        row["fdip_translation_success"] = stats[fdip["path"] + ".translationSuccess"]
        row["fdip_one_shot_candidates"] = stats[fdip["path"] + ".oneShotCandidates"]
        row["fdip_second_candidates"] = stats[fdip["path"] + ".balancedCandidates"]
        checks["historical_fdip_candidate_pairs"] = (
            row["fdip_one_shot_candidates"] == row["fdip_second_candidates"])
        require(row["fdip_accepted"] > 0 and row["fdip_pfUseful"] > 0,
                f"{arm}: missing FDIP request or useful activity")
        require(all(checks.values()), f"{arm}: failed closures {checks}")
        certificates[arm] = {"status": "passed", "checks": checks,
                             "paths": {child["type"]: child["path"] for child in children}}
        rows.append(row)
    require(fdip_configs[0] == fdip_configs[1] == fdip_configs[2],
            "FDIP configuration differs across arms")
    sha = hashlib.sha256((root / "binary/gem5.fast").read_bytes()).hexdigest()
    require(sha == (root / "binary/SHA256SUMS").read_text().split()[0],
            "frozen binary checksum differs")
    out = root / ("validation-smoke" if smoke else "analysis")
    out.mkdir(parents=True, exist_ok=True)
    fields = sorted({key for row in rows for key in row})
    with (out / "comparison.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    certificate = {"status": "passed", "completed": "3/3", "mode": mode,
                   "binary_sha256": sha, "fdip_parameters_equal": True,
                   "arms": certificates,
                   "limitations": [
                       "Repeated FDIP CPU probes intentionally reproduce historical behavior.",
                       "PDIP and CRFT stateful predictor/cache callbacks remain single registration.",
                       "pfUseful is a window-local observation, not strict accuracy.",
                       "Full-system timing can change the ROI user/kernel instruction population.",
                       "This diagnostic does not register a reusable baseline or matrix aggregate."]}
    (out / "validation.json").write_text(json.dumps(certificate, indent=2) + "\n")
    if not smoke:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, axes = plt.subplots(1, 3, figsize=(11, 3.6))
        labels = ["Legacy CRFT", "Aligned CRFT", "PDIP"]
        colors = ["#3876a3", "#327254", "#b65f39"]
        for ax, metric, label in zip(axes, ("ipc", "cycles", "user_instruction_pct"),
                                     ("IPC", "Cycles", "User instructions (%)")):
            ax.bar(labels, [row[metric] for row in rows], color=colors)
            ax.set_ylabel(label)
            ax.set_title("TPCC2 SID2, 1M+1M")
            ax.tick_params(axis="x", labelrotation=15)
        fig.tight_layout()
        for ext in ("png", "pdf"):
            fig.savefig(out / ("comparison." + ext), dpi=180)
        plt.close(fig)
    print(json.dumps({"metrics": rows, "validation": certificate}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    analyze(args.root, args.smoke)


if __name__ == "__main__":
    main()
