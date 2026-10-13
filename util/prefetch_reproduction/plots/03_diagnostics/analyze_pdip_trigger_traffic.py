#!/usr/bin/env python3
"""Diagnose PDIP admission and FDIP substitution in accepted historical runs."""

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import difflib
import hashlib
import json
from pathlib import Path
import re
import subprocess

from compare_pdip_redirect_margin_ipc import (
    measurement, read_json, require, sha256_file, stats_blocks,
)


MULTI = "board.cache_hierarchy.l1icaches1.prefetcher."
PDIP = MULTI + "prefetchers1."
V2 = PDIP + "prefetchMetricsV2."
SCALARS = (
    "tableLookups", "predictorHits", "criticalBlocks", "trainingEvents",
    "droppedMSHR", "droppedQueue", "droppedCacheSnoop",
    "pdipIcacheHitCandidates", "pdipQueueIssued", "pdipAccepted", "pdipDropped",
)
STAGES = (
    "candidates", "candidateFiltered", "candidateMerged", "physicalCandidates",
    "pfqEnqueued", "pfqCanceled", "pfqPending", "pfqDequeued", "dequeued",
    "duplicateDropped", "accepted", "timelyUseful", "lateUseful", "unused",
    "otherClosed", "unknown", "pending",
)


def reconstruct_source(root, path):
    """Apply recorded unified hunks in memory and verify the recorded git blob."""
    commit = (root / "source/commit.txt").read_text().strip()
    base = subprocess.check_output(["git", "show", commit + ":" + path])
    patch = (root / "source/working-source.patch").read_text()
    section = patch.split(f"diff --git a/{path} b/{path}\n", 1)[1]
    section = section.split("\ndiff --git ", 1)[0].rstrip("\n") + "\n"
    postimage = re.search(r"^index [0-9a-f]+\.\.([0-9a-f]+)", section).group(1)
    old = base.decode().splitlines(keepends=True)
    lines, out, cursor, index = section.splitlines(keepends=True), [], 0, 0
    while index < len(lines):
        match = re.match(r"@@ -(\d+)(?:,\d+)? \+\d+(?:,\d+)? @@", lines[index])
        if not match:
            index += 1
            continue
        start = int(match.group(1)) - 1
        require(start >= cursor, "overlapping source patch hunks")
        out.extend(old[cursor:start])
        cursor, index = start, index + 1
        while index < len(lines) and not lines[index].startswith("@@ "):
            line = lines[index]
            if line.startswith((" ", "-")):
                require(old[cursor] == line[1:], "source patch preimage mismatch")
                cursor += 1
            if line.startswith((" ", "+")):
                out.append(line[1:])
            index += 1
    out.extend(old[cursor:])
    source = "".join(out)
    blob = subprocess.check_output(
        ["git", "hash-object", "--stdin"], input=source.encode()
    ).decode().strip()
    require(blob.startswith(postimage), "source patch postimage mismatch")
    return source, commit, blob


def function(source, name):
    start = source.index("PriorityDirectedPrefetcher::" + name + "(")
    return source[start:source.index("\n}\n", start) + 3]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--t0-root", type=Path, required=True)
    parser.add_argument("--buf-root", type=Path, required=True)
    parser.add_argument("--accepted-diagnostic", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(not args.out.exists(), "use a new output directory")
    accepted = read_json(args.accepted_diagnostic)
    require(accepted["valid_historical_diagnostic"] and accepted["matched_runs"] == 11
            and accepted["ipc_identical_to_registered_baseline"]
            and accepted["input_identity_records_equal"], "unaccepted historical input")
    for path, expected in accepted["raw_sha256"].items():
        require(sha256_file(Path(path)) == expected, "changed raw input: " + path)
    old_validation = read_json(args.t0_root / "analysis-v2-20261012-1600/validation.json")
    new_validation = read_json(args.buf_root / "analysis/validation.json")
    require(old_validation["valid"] and old_validation["completed_runs"] == 22
            and new_validation["valid"] and new_validation["completed_runs"] == 11,
            "incomplete accepted measurement")
    for root, expected in ((args.t0_root, old_validation["binary_sha256"]),
                           (args.buf_root, new_validation["binary_sha256"])):
        require(sha256_file(root / "binary/gem5.fast") == expected, "changed binary")
    old_inputs = read_json(args.t0_root / "provenance.json")["external_inputs"]
    new_inputs = read_json(args.buf_root / "provenance.json")["external_inputs"]
    require(len(old_inputs) == len(new_inputs) == 70
            and Counter(r["sha256"] for r in old_inputs)
            == Counter(r["sha256"] for r in new_inputs), "input content differs")
    with (args.buf_root / "analysis/per-workload.csv").open(newline="") as handle:
        selection = list(csv.DictReader(handle))
    require(len(selection) == 11, "wrong workload scope")
    rows = []
    for selected in selection:
        workload, sid = selected["workload"], int(selected["sid"])
        row = {"workload": workload, "label": selected["label"], "sid": sid}
        for arm, root, formal in (("t0", args.t0_root, "t0/formal"),
                                  ("buf", args.buf_root, "buffer-on/formal")):
            run = root / formal / workload / "pdip" / f"simpoint-{sid}"
            measurement(run, arm == "buf")
            for name in ("stats.txt", "config.json", "gem5.log", "exit-status.json"):
                path = run / name
                require(accepted["raw_sha256"].get(str(path)) == sha256_file(path),
                        "run is outside accepted diagnostic: " + str(path))
            stats = stats_blocks(run / "stats.txt")[-1]
            for prefix, fields in ((PDIP, SCALARS), (V2, STAGES)):
                for field in fields:
                    value = stats[prefix + field]
                    require(value >= 0 and value.is_integer(), "noninteger event count")
                    row[arm + "_" + field] = int(value)
            for field in ("fdip_accepted", "total_accepted"):
                prefix = MULTI + ("prefetchers0." if field == "fdip_accepted" else "")
                row[arm + "_" + field] = int(stats[prefix + "prefetchMetricsV2.accepted"])
            get = lambda field: row[arm + "_" + field]
            require(get("candidates") == get("candidateFiltered")
                    + get("candidateMerged") + get("physicalCandidates"), "candidate closure")
            require(get("physicalCandidates") == get("pfqEnqueued"), "direct enqueue closure")
            require(get("pfqEnqueued") == get("pfqDequeued")
                    + get("pfqCanceled") + get("pfqPending"), "PFQ closure")
            require(get("dequeued") == get("accepted") + get("duplicateDropped"), "admission closure")
            require(get("accepted") == sum(get(f) for f in (
                "timelyUseful", "lateUseful", "unused", "otherClosed", "unknown", "pending"
            )), "outcome closure")
            require(get("total_accepted") == get("fdip_accepted") + get("accepted"), "Multi closure")
            require(get("pdipAccepted") == get("accepted")
                    and get("pdipQueueIssued") == get("dequeued"), "lifecycle cross-check")
            require(get("candidateFiltered") == get("droppedCacheSnoop")
                    and get("droppedQueue") == 0, "unexpected candidate filter")
            row[arm + "_stage_carry_in_dequeues"] = get("dequeued") - get("pfqDequeued")
            require(row[arm + "_stage_carry_in_dequeues"] >= 0, "negative carry-in")
            row[arm + "_enqueue_pct"] = 100 * get("pfqEnqueued") / get("candidates")
            row[arm + "_accept_pct_of_dequeued"] = 100 * get("accepted") / get("dequeued")
        rows.append(row)

    path = "src/mem/cache/prefetch/pdip.cc"
    old_source, commit, blob = reconstruct_source(args.t0_root, path)
    frozen = read_json(args.buf_root / "source/configured-source-sha256.json")
    require(sha256_file(Path(path)) == frozen[path], "current source differs from frozen binary source")
    new_source = Path(path).read_text()
    functions, diffs = {}, []
    for name in ("predictorKey", "lookupKey", "trainingKey", "issueTargets", "enqueue",
                 "notifyFTQInsert", "selectBufferedTrigger", "notifyFetchRedirect", "finalizeFEC"):
        old, new = function(old_source, name), function(new_source, name)
        functions[name] = old == new
        diffs.extend(difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True),
                     fromfile="historical-T0/" + name, tofile="current/" + name))
    args.out.mkdir(parents=True)
    with (args.out / "per-workload.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    (args.out / "source-functions.diff").write_text("".join(diffs))
    evidence = {
        "valid_historical_diagnostic": True, "matched_workloads": len(rows),
        "validated_at": datetime.now(timezone.utc).isoformat(),
        "same_binary": False, "measurement": "core1; final block; 10M warmup/100M measurement",
        "raw_sha256": accepted["raw_sha256"],
        "script_sha256": sha256_file(Path(__file__)),
        "historical_source_commit": commit, "historical_source_git_blob": blob,
        "historical_source_sha256": hashlib.sha256(old_source.encode()).hexdigest(),
        "current_source_sha256": frozen[path], "source_function_identical": functions,
        "source_patch_sha256": sha256_file(args.t0_root / "source/working-source.patch"),
        "binary_sha256": {"t0": old_validation["binary_sha256"], "buf": new_validation["binary_sha256"]},
        "limits": ["Different binaries and both lookup-key and training selection changed; no isolated causal claim.",
                   "Accepted means L1I MSHR admission, not DRAM traffic.",
                   "No aggregate speedup, GeoMean or reusable baseline registration.",
                   "Historical PFQ-stage carry-in dequeues are separate from ROI enqueue counts.",
                   "Large external inputs use accepted content fingerprints, without rereading all bytes."],
    }
    (args.out / "validation.json").write_text(json.dumps(evidence, indent=2) + "\n")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(2, 1, figsize=(12, 8), sharex=True)
    x = list(range(len(rows)))
    for arm, offset, alpha in (("t0", -0.2, 0.6), ("buf", 0.2, 1.0)):
        positions = [i + offset for i in x]
        fdip = [r[arm + "_fdip_accepted"] / 1e6 for r in rows]
        pdip = [r[arm + "_accepted"] / 1e6 for r in rows]
        axes[0].bar(positions, fdip, width=0.38, color="#71859c", alpha=alpha, label=arm + " FDIP")
        axes[0].bar(positions, pdip, bottom=fdip, width=0.38, color="#288d81", alpha=alpha, label=arm + " PDIP")
        axes[1].bar(positions, [r[arm + "_enqueue_pct"] for r in rows], width=0.38,
                    color="#71859c" if arm == "t0" else "#288d81", label=arm)
    axes[0].set_ylabel("L1I accepted prefetch requests (million)")
    axes[1].set_ylabel("PDIP enqueued / candidates (%)")
    axes[1].set_xticks(x, [r["label"] for r in rows], rotation=25, ha="right")
    for axis in axes:
        axis.set_axisbelow(True)
        axis.grid(axis="y", alpha=0.2)
        axis.legend()
    fig.suptitle("Historical trigger comparison: matched inputs, different binaries")
    fig.tight_layout()
    for extension in ("png", "pdf"):
        fig.savefig(args.out / ("trigger-traffic." + extension), dpi=180)
    plt.close(fig)
    for row in rows:
        print(f'{row["label"]:12} PDIP {row["t0_accepted"]:,} -> {row["buf_accepted"]:,}; '
              f'total {row["t0_total_accepted"]:,} -> {row["buf_total_accepted"]:,}')


if __name__ == "__main__":
    main()
