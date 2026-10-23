#!/usr/bin/env python3
"""Run bounded FS tests from the frozen four-task manifest; no formal ROI."""
import argparse
import csv
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--experiment", required=True, type=Path)
    parser.add_argument("--instructions", type=int, default=100000)
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[4]
    sys.path.insert(0, str(repo / "util/prefetch_reproduction/plots/03_diagnostics"))
    from analyze_pdip_virtual_pair import require, stats_blocks
    from run_pdip_virtual_matrix import digest
    root, experiment = args.root.resolve(), args.experiment.resolve()
    require((root / "EXPERIMENT.md").is_file(), "prepare smoke document first")
    manifest = json.loads((experiment / "manifest.json").read_text())

    def run(entry):
        out = root / entry["workload"] / entry["arm"]
        out.mkdir(parents=True, exist_ok=False)
        old = entry["command"]
        command = [old[0], "--outdir=" + str(out), old[2]]
        skip = False
        for arg in old[3:]:
            if skip:
                skip = False
            elif arg in {"--warmup-insts", "--measurement-insts"}:
                skip = True
            else:
                command.append(arg)
        command += ["--test-insts", str(args.instructions)]
        (out / "command.json").write_text(json.dumps(command, indent=2) + "\n")
        start = time.time()
        with (out / "gem5.log").open("w") as log:
            process = subprocess.run(command, cwd=repo, env={**os.environ, "M5_PATH": str(repo)},
                                     stdout=log, stderr=subprocess.STDOUT, timeout=180)
        record = dict(exit_code=process.returncode, seconds=time.time() - start)
        (out / "exit.json").write_text(json.dumps(record, indent=2) + "\n")
        return record

    if not args.validate_only:
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(run, manifest["runs"]))
        require(all(row["exit_code"] == 0 for row in results), "FS test failed")
    rows = []
    for entry in manifest["runs"]:
        out = root / entry["workload"] / entry["arm"]
        require(json.loads((out / "exit.json").read_text())["exit_code"] == 0, "exit failed")
        require("end of short instruction test" in (out / "gem5.log").read_text(), "wrong completion marker")
        board = json.loads((out / "config.json").read_text())["board"]
        pdip = board["cache_hierarchy"]["l1icaches"][1]["prefetcher"]["prefetchers"][1]
        virtual = entry["arm"] == "virtual-pdip"
        require(pdip["local_entries"] == 512 and pdip["source_virtualization"] == virtual, "wrong configuration")
        final = stats_blocks(out / "stats.txt")[-1]
        instructions = final["board.processor.cores1.core.thread_0.numInsts"]
        require(args.instructions <= instructions <= args.instructions + 100, "wrong test instructions")
        p = pdip["path"] + "."
        counters = {key: final[p + "virtualMetadata." + key] for key in
                    ("directResponses", "directHits", "directMisses", "directSquashed", "directContextChanged",
                     "directIssued", "directWithoutFtq", "directPackets", "directFills")}
        require(counters["directResponses"] == counters["directHits"] + counters["directMisses"], "response closure")
        require(counters["directHits"] == counters["directIssued"] + counters["directSquashed"] + counters["directContextChanged"], "outcome closure")
        require(counters["directWithoutFtq"] <= counters["directIssued"], "retired FTQ bound")
        capacity = final[p + "tableEntryCapacityAtDump"]
        require(capacity == (512 if virtual else 4096), "actual table capacity")
        l2 = board["cache_hierarchy"]["l2caches"][1]["path"] + ".pdipMetadata."
        require(final[l2 + "reads"] == final[l2 + "hits"] + final[l2 + "misses"], "read closure")
        for owner in (p, board["cache_hierarchy"]["l1icaches"][1]["prefetcher"]["path"] + "."):
            metric = owner + "prefetchMetricsV2."
            require(final[metric + "accepted"] == sum(final[metric + key] for key in
                    ("timelyUseful", "lateUseful", "unused", "otherClosed", "unknown", "pending")), "prefetch outcome closure")
        require(counters["directIssued"] > 0 and counters["directPackets"] > 0 and counters["directFills"] > 0
                if virtual else all(value == 0 for value in counters.values()), "direct instruction fill not exercised or nonzero on base")
        rows.append(dict(workload=entry["workload"], arm=entry["arm"], instructions=instructions,
                         local_capacity=capacity, **counters))
    report = dict(passed=True, tests=rows, binary_sha256=digest(experiment / "binary/gem5.fast"),
                  limits=f"{args.instructions:,} instruction correctness test; no warmup/reset/ROI/performance claim. Direct fills can include in-flight boundary effects.")
    (root / "validation.json").write_text(json.dumps(report, indent=2) + "\n")
    with (root / "smoke.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.bar([row["workload"].replace("benchbase-", "") + "\n" + row["arm"] for row in rows],
           [row["directFills"] for row in rows], color=["#777777" if row["arm"] == "pdip" else "#386cb0" for row in rows])
    ax.set_ylabel("L1I fills from direct metadata lookups")
    ax.set_title(f"Correctness test: {args.instructions:,} instructions; no performance claim")
    fig.tight_layout()
    for suffix in ("png", "pdf"):
        fig.savefig(root / ("smoke." + suffix), dpi=160)
    plt.close(fig)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
