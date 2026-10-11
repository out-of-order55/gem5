#!/usr/bin/env python3
"""Accept both frozen 11-SimPoint arms before comparing buffered PDIP."""

import argparse
import csv
import json
import math
from pathlib import Path
import subprocess

from analyze_pdip_buffered_trigger_formal import (
    BUFFER_FIELDS, CORE, PDIP, collect, stats_blocks,
)
from pdip_baseline import BASELINE_KEY, BASELINE_PARAMS, sha256_file
from validate_prefetch_metrics_v2 import validate, read_counts, check_counts


def require(condition, message):
    if not condition:
        raise ValueError(message)


def params(obj):
    return {k: v for k, v in obj.items() if k not in ("path", "name", "power_state")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    provenance = json.loads((root / "provenance.json").read_text())
    for relative, digest in provenance["frozen_sha256"].items():
        require(sha256_file(root / relative) == digest, "frozen artifact changed: " + relative)
    for record in provenance["external_inputs"]:
        stat = Path(record["path"]).stat()
        require([stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns,
                 stat.st_ctime_ns] == record["identity"], "external input changed")
    buffered, errors = collect(root / "buffer-on/formal", "measured-refill")
    require(not errors and len(buffered) == 11, "buffer-on acceptance: " + str(errors))
    status = json.loads((root / "t0/run-status.json").read_text())
    require(status["state"] == "complete" and status["exit_code"] == 0 and
            status["expected_runs"] == status["progress"]["complete"] == 11 and
            status["progress"]["failed"] == 0, "T0 wrapper is incomplete")
    scope = {(r["workload"], int(r["simpoint"])) for r in buffered}
    require({r.parent for r in (root / "t0/formal").rglob("gem5.log")} ==
            {root / "t0/formal" / w / "pdip" / f"simpoint-{s}" for w, s in scope},
            "T0 workload/SimPoint scope differs")
    processes = subprocess.check_output(["ps", "-eo", "args="], text=True).splitlines()
    require(not any(str(root) in p and any(token in p for token in
                    ("gem5.fast", "run_prefetchers.py", "run_pdip_buffered_refill_arm.py"))
                    for p in processes), "owned runner/gem5 process remains")
    require(not list(root.rglob("*.sqlite*")), "unexpected SQLite output")
    rows, evidence = [], {}
    for current in buffered:
        w, sid = current["workload"], int(current["simpoint"])
        runs = {arm: root / arm / "formal" / w / "pdip" / f"simpoint-{sid}"
                for arm in ("t0", "buffer-on")}
        configs, commands = {}, {}
        for arm, run in runs.items():
            require(all((run / name).is_file() and (run / name).stat().st_size for name in
                        ("gem5.log", "stats.txt", "config.json", "command.json",
                         "exit-status.json", "time.txt")), "missing run evidence")
            _, checks = validate(run, "formal")
            evidence[str(run.relative_to(root))] = checks
            configs[arm] = json.loads((run / "config.json").read_text())
            commands[arm] = json.loads((run / "command.json").read_text())
            require(Path(commands[arm][0]).resolve() == root / "binary/gem5.fast" and
                    Path(commands[arm][2]).resolve() == root / "configuration/svr-simpoint-run-x86.py",
                    "wrong frozen binary/config")
        old = configs["t0"]["board"]
        new = configs["buffer-on"]["board"]
        before = old["cache_hierarchy"]["l1icaches"][1]["prefetcher"]["prefetchers"]
        after = new["cache_hierarchy"]["l1icaches"][1]["prefetcher"]["prefetchers"]
        require([c["type"] for c in before] ==
                ["FetchDirectedPrefetcher", "PriorityDirectedPrefetcher"], "wrong T0 topology")
        baseline = before[1]
        require(baseline["pdip_key_mode"] == BASELINE_KEY and
                all(baseline.get(k) == v for k, v in BASELINE_PARAMS.items()) and
                baseline["buffered_trigger_training"] is False, "wrong T0 configuration")
        require(params(before[0]) == params(after[0]), "FDIP parameters differ")
        b, a = params(before[1]), params(after[1])
        b.pop("buffered_trigger_training")
        a.pop("buffered_trigger_training")
        require(b == a, "non-buffer PDIP parameters differ")
        require(params(old["processor"]["cores"][1]["core"]["branchPred"]) ==
                params(new["processor"]["cores"][1]["core"]["branchPred"]),
                "branch predictor parameters differ")
        def normalize(argv):
            result, index = [], 3
            while index < len(argv):
                if argv[index] == "--pdip-buffered-trigger-training":
                    index += 1
                elif argv[index] == "--pdip-buffered-trigger-entries":
                    index += 2
                else:
                    result.append(argv[index])
                    index += 1
            return result
        require(normalize(commands["t0"]) == normalize(commands["buffer-on"]),
                "non-buffer workload/ROI arguments differ")
        blocks = stats_blocks(runs["t0"] / "stats.txt")
        require(len(blocks) == 2, "T0 requires warmup and final stats blocks")
        for block, limit in zip(blocks, (10000000, 100000000)):
            require(limit <= block[CORE + "thread_0.numInsts"] <= limit + 12, "wrong T0 ROI")
            require(all(block.get(PDIP + field) == 0 for field in BUFFER_FIELDS),
                    "T0 has buffered activity")
        final = blocks[-1]
        for left, right in (
                ("pdipQueueIssued", ("pdipAccepted", "pdipDropped")),
                ("pdipAccepted", ("pdipAcceptedRefills", "pdipOutstandingInflight")),
                ("pdipAcceptedRefills", ("pdipPrefetchFills",)),
                ("tableLookups", ("predictorHits", "predictorMisses"))):
            require(final[PDIP + left] == sum(final[PDIP + k] for k in right),
                    "T0 lifecycle closure failed: " + left)
        instructions, cycles = final[CORE + "commitStats0.numInsts"], final[CORE + "numCycles"]
        require(cycles > 0 and math.isclose(final[CORE + "ipc"], instructions / cycles,
                abs_tol=1e-6), "wrong T0 IPC")
        _, ratios = check_counts(read_counts(final, PDIP[:-1]), final, PDIP[:-1])
        ipc = instructions / cycles
        rows.append({"workload": w, "simpoint": sid, "t0_ipc": ipc,
                     "buffer_on_ipc": current["ipc"],
                     "ipc_ratio": current["ipc"] / ipc,
                     "ipc_speedup_pct": (current["ipc"] / ipc - 1) * 100,
                     "selected": int(current["bufferedTriggerSelected"]),
                     "timely": int(current["bufferedTriggerTimelySelected"]),
                     "fallback": int(current["bufferedTriggerFallback"]),
                     **{"t0_v2_" + k: v for k, v in ratios.items()},
                     **{k: v for k, v in current.items() if k.startswith("v2_")}})
    ratio = math.exp(sum(math.log(r["ipc_ratio"]) for r in rows) / len(rows))
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "per-workload.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        # Only normalized IPC ratios are aggregated; raw counters and request
        # percentages have distinct denominators and are left blank here.
        writer.writerow({"workload": "GeoMean", "ipc_ratio": ratio,
                         "ipc_speedup_pct": (ratio - 1) * 100})
    (args.out / "validation.json").write_text(json.dumps(
        {"valid": True, "completed_runs": 22, "expected_runs": 22,
         "binary_sha256": provenance["frozen_sha256"]["binary/gem5.fast"],
         "ipc_ratio_geomean": ratio, "ipc_speedup_geomean_pct": (ratio - 1) * 100,
         "checks": evidence, "baseline_registration": False}, indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    figure, axes = plt.subplots(figsize=(14, 5))
    names = [r["workload"].replace("benchbase-", "") for r in rows] + ["GeoMean"]
    values = [r["ipc_speedup_pct"] for r in rows] + [(ratio - 1) * 100]
    axes.bar(names, values)
    axes.axhline(0, color="black", linewidth=0.7)
    axes.set_ylabel("Buffer on IPC change over T0 (%)")
    axes.tick_params(axis="x", rotation=55)
    figure.tight_layout()
    for extension in ("png", "pdf"):
        figure.savefig(args.out / ("ipc-speedup." + extension))
    print("Accepted 22/22 matched runs; " + str(args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
