#!/usr/bin/env python3
"""Report all 11 accepted buf/T0 points and descriptive historical GeoMeans."""

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sys

from compare_pdip_redirect_margin_ipc import (
    WORKLOAD_ALIASES, measurement, read_json, require, sha256_file,
    stats_blocks,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "05_smoke_setup"))
from validate_prefetch_metrics_v2 import validate as validate_v2

MULTI = "board.cache_hierarchy.l1icaches1.prefetcher."
PDIP = MULTI + "prefetchers1."
FIELDS = ("dequeued", "accepted", "duplicateDropped", "timelyUseful",
          "lateUseful", "unused", "otherClosed", "unknown", "pending")


def write_csv(path, rows):
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def fractions(counts):
    useful = counts["timelyUseful"] + counts["lateUseful"]
    require(counts["accepted"] > 0 and useful > 0, "undefined outcome ratio")
    return {"accuracy_pct": 100 * useful / counts["accepted"],
            "timely_rate_pct": 100 * counts["timelyUseful"] / useful,
            "timely_yield_pct": 100 * counts["timelyUseful"] / counts["accepted"]}


def geomean(values):
    require(all(math.isfinite(v) and v > 0 for v in values), "invalid GeoMean ratio")
    return math.exp(math.fsum(math.log(v) for v in values) / len(values))


def plot(out, rows, summary):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(2, 2, figsize=(16, 10))
    labels = [r["label"] for r in rows]
    x = list(range(len(rows)))
    for ax, field, title in (
        (axes[0, 0], "ipc_ratio", "IPC relative to historical PDIP T0"),
        (axes[1, 1], "accepted_ratio", "PDIP accepted requests relative to historical T0"),
    ):
        values = [r[field] for r in rows] + [summary["geomean"][field]]
        ax.bar(range(len(values)), values,
               color=["#288d81"] * len(rows) + ["#ce7c34"])
        ax.axhline(1, color="#526070", linewidth=1)
        ax.set_xticks(range(len(values)), labels + ["GeoMean"], rotation=32, ha="right")
        ax.set_title(title)
        ax.set_ylabel("buf / baseline")
    for ax, field, title in (
        (axes[0, 1], "accuracy_pct", "PDIP accuracy: useful / accepted"),
        (axes[1, 0], "timely_rate_pct", "PDIP timeliness: timely / useful"),
    ):
        for arm, offset, color in (("baseline", -0.2, "#71859c"),
                                   ("buf", 0.2, "#288d81")):
            ax.bar([i + offset for i in x], [r[arm + "_" + field] for r in rows],
                   width=0.38, color=color, label=arm)
        ax.set_xticks(x, labels, rotation=32, ha="right")
        ax.set_ylim(0, 105)
        ax.set_ylabel("percent")
        ax.set_title(title)
        ax.legend()
    for ax in axes.flat:
        ax.set_axisbelow(True)
        ax.grid(axis="y", alpha=0.2)
    fig.suptitle("Latest source-line buf vs historical T0: 11 complete points, different binaries\n"
                 "Equal workload weights; descriptive comparison, no isolated buffer effect")
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    for extension in ("png", "pdf"):
        fig.savefig(out / ("buf-baseline-comparison." + extension), dpi=180)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--baseline-root", type=Path, required=True)
    parser.add_argument("--baseline-v2-root", type=Path, required=True)
    parser.add_argument("--buf-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(not args.out.exists(), "use a new output directory")
    registry = read_json(args.registry)
    base_acceptance_path = args.baseline_v2_root / "analysis-v2-20261012-1600/validation.json"
    buf_acceptance_path = args.buf_root / "analysis/validation.json"
    base_acceptance = read_json(base_acceptance_path)
    buf_acceptance = read_json(buf_acceptance_path)
    require(registry["status"] == "validated" and registry["acceptance"]["pdip_completed"] == 11
            and base_acceptance["valid"] and base_acceptance["completed_runs"] == 22
            and buf_acceptance["valid"] and buf_acceptance["completed_runs"] == 11,
            "incomplete accepted inputs")
    require(registry["warmup"] == 10000000 and registry["measurement"] == 100000000
            and registry["measurement_core"] == 1, "wrong registered ROI")
    wrapper = read_json(args.buf_root / "buffer-on/run-status.json")
    require(wrapper["state"] == "complete" and wrapper["exit_code"] == 0
            and wrapper["progress"]["complete"] == 11 and wrapper["progress"]["failed"] == 0,
            "latest buf wrapper incomplete")
    hashes = {}

    def fingerprint(path, expected=None):
        actual = sha256_file(path)
        require(expected is None or actual == expected, "changed accepted file: " + str(path))
        hashes[str(path.resolve())] = actual
        return actual

    for path in (args.registry, base_acceptance_path, buf_acceptance_path,
                 args.buf_root / "buffer-on/run-status.json", Path(__file__),
                 Path(__file__).with_name("compare_pdip_redirect_margin_ipc.py"),
                 Path(__file__).resolve().parents[2] / "pdip_baseline.py",
                 Path(__file__).resolve().parents[2] / "common.py",
                 Path(__file__).resolve().parents[1] / "05_smoke_setup/validate_prefetch_metrics_v2.py"):
        fingerprint(path)
    binaries = {}
    for arm, root, expected in (
        ("registered_baseline", args.baseline_root, registry["binary_sha256"]),
        ("baseline_v2", args.baseline_v2_root, base_acceptance["binary_sha256"]),
        ("buf", args.buf_root, buf_acceptance["binary_sha256"]),
    ):
        binaries[arm] = fingerprint(root / "binary/gem5.fast", expected)
    require(binaries["baseline_v2"] != binaries["buf"],
            "this analyzer reports historical comparisons across different binaries")
    input_fingerprints = Counter(r["sha256"] for r in registry["inputs"])
    require(len(registry["inputs"]) == 70, "wrong external input scope")
    for root in (args.baseline_v2_root, args.buf_root):
        path = root / "provenance.json"
        fingerprint(path)
        inputs = read_json(path)["external_inputs"]
        require(len(inputs) == 70 and Counter(r["sha256"] for r in inputs) == input_fingerprints,
                "external input fingerprints differ")
    buf_csv_path = args.buf_root / "analysis/per-workload.csv"
    fingerprint(buf_csv_path)
    with buf_csv_path.open(newline="") as handle:
        selected = list(csv.DictReader(handle))
    references = {r["workload"]: r for r in registry["runs"] if r["arm"] == "pdip"}
    require(len(selected) == len(references) == 11 and
            {WORKLOAD_ALIASES.get(r["workload"], r["workload"]) for r in selected} == set(references),
            "workload scope differs")
    rows, checks = [], {}
    for source in selected:
        name, sid = source["workload"], int(source["sid"])
        reference = references[WORKLOAD_ALIASES.get(name, name)]
        require(reference["sid"] == sid, "SimPoint differs")
        registered_run = args.baseline_root / reference["path"]
        for filename, expected in reference["files_sha256"].items():
            fingerprint(registered_run / filename, expected)
        registered_measurement = measurement(registered_run, False)
        row = {"workload": name, "label": source["label"], "sid": sid}
        for arm, root, formal, accepted in (
            ("baseline", args.baseline_v2_root, "t0/formal", base_acceptance),
            ("buf", args.buf_root, "buffer-on/formal", buf_acceptance),
        ):
            run = root / formal / name / "pdip" / f"simpoint-{sid}"
            for filename in ("stats.txt", "config.json", "gem5.log", "exit-status.json",
                             "command.json", "command.sh", "config.ini"):
                relative = str((run / filename).relative_to(root))
                require(relative in accepted["input_hashes"], "file lacks accepted hash")
                fingerprint(run / filename, accepted["input_hashes"][relative])
            insts, cycles, ipc = measurement(run, arm == "buf")
            if arm == "baseline":
                require((insts, cycles, ipc) == registered_measurement,
                        "V2 T0 IPC differs from registered baseline")
            else:
                require(insts == int(source["instructions"]) and cycles == int(source["cycles"]),
                        "buf CSV differs from raw ROI")
            children, evidence = validate_v2(run, "formal")
            checks[str(run)] = evidence
            counts = next(c for c in children if c["instance"] == PDIP[:-1])
            stats = stats_blocks(run / "stats.txt")[-1]
            require(counts["dequeued"] == stats[PDIP + "pdipQueueIssued"] and
                    counts["accepted"] == stats[PDIP + "pdipAccepted"] and
                    counts["duplicateDropped"] == stats[PDIP + "pdipDropped"],
                    "legacy/request lifecycle mismatch")
            require(not list(run.glob("*.sqlite*")), "unexpected formal SQLite")
            row.update({arm + "_instructions": insts, arm + "_cycles": cycles, arm + "_ipc": ipc})
            row.update({arm + "_" + field: counts[field] for field in FIELDS})
            row.update({arm + "_" + field: value for field, value in fractions(counts).items()})
            for label, prefix in (("fdip", MULTI + "prefetchers0."), ("total", MULTI)):
                row[arm + "_" + label + "_accepted"] = int(stats[prefix + "prefetchMetricsV2.accepted"])
        for metric in ("ipc", "accepted", "dequeued", "total_accepted", "accuracy_pct", "timely_rate_pct"):
            row[metric + "_ratio"] = row["buf_" + metric] / row["baseline_" + metric]
        row["ipc_change_pct"] = 100 * (row["ipc_ratio"] - 1)
        row["accuracy_change_pp"] = row["buf_accuracy_pct"] - row["baseline_accuracy_pct"]
        row["timely_rate_change_pp"] = row["buf_timely_rate_pct"] - row["baseline_timely_rate_pct"]
        rows.append(row)
    summary = {"scope": "11 fixed SimPoints; equal workload weights; historical comparison",
               "same_binary": False, "arms": {}, "geomean": {}}
    for arm in ("baseline", "buf"):
        totals = {field: sum(r[arm + "_" + field] for r in rows)
                  for field in FIELDS + ("fdip_accepted", "total_accepted")}
        summary["arms"][arm] = {**totals, **fractions(totals)}
    for metric in ("ipc", "accepted", "dequeued", "total_accepted", "accuracy_pct", "timely_rate_pct"):
        value = geomean([r[metric + "_ratio"] for r in rows])
        summary["geomean"][metric + "_ratio"] = value
        summary["geomean"][metric + "_change_pct"] = 100 * (value - 1)
    summary["increases"] = sum(r["ipc_ratio"] > 1 for r in rows)
    summary["decreases"] = sum(r["ipc_ratio"] < 1 for r in rows)
    validation = {"valid_historical_comparison": True,
                  "validated_at": datetime.now(timezone.utc).isoformat(),
                  "matched_workloads": 11, "binary_sha256": binaries,
                  "registered_baseline_version": registry["measurement_version"],
                  "baseline_v2_ipc_identical_to_registered": True,
                  "input_content_fingerprints_match": 70,
                  "measurement": "core1; second/final complete block; 10M warmup / 100M measurement",
                  "raw_sha256": hashes, "v2_checks": checks,
                  "baseline_wrapper_state": base_acceptance["original_wrapper_states"]["t0"],
                  "baseline_completion_policy": base_acceptance["completion_policy"],
                  "metric_definitions": {
                      "queue_issued": "PDIP V2 dequeued = pdipQueueIssued; includes duplicate drops",
                      "accepted": "PDIP V2 accepted; actual L1I MSHR admission, not DRAM requests",
                      "accuracy_pct": "100*(timelyUseful+lateUseful)/accepted",
                      "timely_rate_pct": "100*timelyUseful/(timelyUseful+lateUseful)",
                      "ipc": "core1 commitStats0.numInsts/numCycles",
                      "geomean": "exp(sum(log(buf/baseline))/11); one equal-weight point per workload",
                      "pooled": "sum raw numerator / sum raw denominator; not a GeoMean",
                  },
                  "limits": ["User-requested descriptive historical GeoMeans across different binaries.",
                             "Not an isolated buffer effect or a new reusable baseline measurement.",
                             "One SimPoint per workload, no full-workload weighting.",
                             "Registered Oct8 baseline lacks V2; use accepted Oct11 T0 V2 and verify all IPC counts match.",
                             "External inputs use accepted content hashes; large input bytes not rehashed here."]}
    args.out.mkdir(parents=True)
    write_csv(args.out / "per-workload.csv", rows)
    write_csv(args.out / "summary.csv", [
        {"aggregation": "GeoMean of normalized ratios", "metric": metric,
         "baseline": 1.0, "buf": value}
        for metric, value in summary["geomean"].items() if metric.endswith("_ratio")
    ] + [
        {"aggregation": "Pooled ratio" if field.endswith("_pct") else "Sum of raw counts",
         "metric": field, "baseline": summary["arms"]["baseline"][field],
         "buf": summary["arms"]["buf"][field]}
        for field in summary["arms"]["baseline"]
    ])
    for name, value in (("summary.json", summary), ("validation.json", validation)):
        (args.out / name).write_text(json.dumps(value, indent=2) + "\n")
    plot(args.out, rows, summary)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
