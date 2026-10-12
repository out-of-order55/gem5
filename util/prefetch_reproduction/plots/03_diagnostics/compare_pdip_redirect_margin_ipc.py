#!/usr/bin/env python3
"""Compare accepted buf IPC with the registered historical PDIP T0 baseline."""

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pdip_baseline import BASELINE_KEY, BASELINE_PARAMS, sha256_file


CORE = "board.processor.cores1.core."
WORKLOAD_ALIASES = {"benchbase-tpcc2.no_security_features": "benchbase-tpcc",
                    "kafka.final": "dacapo-kafka", "tomcat.dacapo-new": "dacapo-tomcat"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path):
    return json.loads(path.read_text())


def stats_blocks(path):
    blocks, current = [], None
    for line in path.read_text().splitlines():
        if "Begin Simulation Statistics" in line:
            require(current is None, "nested stats block")
            current = {}
        elif "End Simulation Statistics" in line:
            require(current is not None, "unmatched stats terminator")
            blocks.append(current)
            current = None
        elif current is not None:
            fields = line.split()
            if len(fields) >= 2:
                try:
                    current[fields[0]] = float(fields[1])
                except ValueError:
                    pass
    require(current is None and len(blocks) == 2, "expected two complete stats blocks")
    return blocks


def measurement(run, buffered):
    config = read_json(run / "config.json")["board"]
    core = config["processor"]["cores"][1]["core"]
    children = config["cache_hierarchy"]["l1icaches"][1]["prefetcher"]["prefetchers"]
    require(core["path"] == CORE[:-1] and
            [p["type"] for p in children] == ["FetchDirectedPrefetcher", "PriorityDirectedPrefetcher"]
            and all(p["cpu"] == core["path"] for p in children), "wrong target core/topology")
    pdip = children[1]
    require(pdip["pdip_key_mode"] == BASELINE_KEY and
            all(pdip[k] == v for k, v in BASELINE_PARAMS.items()) and
            pdip.get("buffered_trigger_training", False) == buffered, "wrong PDIP configuration")
    if buffered:
        require(pdip["buffered_trigger_entries"] == 6 and
                pdip["buffered_trigger_queue_margin"] == 10, "wrong buf history/margin")
    pred = core["branchPred"]
    require(pred["btb"]["numEntries"] == 8192 and pred["btb"]["victimBtb"] is None and
            not any(pred.get(k) for k in ("enableFecBtb", "enableIdealFecBtb", "enableIdealFecBim")),
            "wrong BTB configuration")
    require((run / "gem5.log").read_text().count("end of SimPoint interval") == 1,
            "missing/duplicate completion marker")
    blocks = stats_blocks(run / "stats.txt")
    for block, limit in zip(blocks, (10000000, 100000000)):
        instructions = block[CORE + "commitStats0.numInsts"]
        cycles = block[CORE + "numCycles"]
        require(instructions == block[CORE + "thread_0.numInsts"] and
                limit <= instructions <= limit + 12 and cycles > 0 and cycles.is_integer(),
                "wrong instruction/cycle ROI")
        require(math.isclose(instructions / cycles, block[CORE + "ipc"], abs_tol=1e-6),
                "IPC differs from committed instructions/cycles")
    return int(instructions), int(cycles), instructions / cycles


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--baseline-root", type=Path, required=True)
    parser.add_argument("--buf-root", type=Path, required=True)
    parser.add_argument("--buf-analysis", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(not args.out.exists(), "use a new analysis directory")
    registry = read_json(args.registry)
    provenance = read_json(args.buf_root / "provenance.json")
    accepted = read_json(args.buf_analysis / "validation.json")
    require(registry["status"] == "validated" and registry["acceptance"]["pdip_completed"] == 11
            and accepted["valid"] and accepted["completed_runs"] == 11, "incomplete accepted input")
    require(registry["warmup"] == 10000000 and registry["measurement"] == 100000000
            and registry["measurement_core"] == 1, "wrong baseline scope")
    require(Counter(r["sha256"] for r in registry["inputs"]) ==
            Counter(r["sha256"] for r in provenance["external_inputs"])
            and len(registry["inputs"]) == 70, "external input content fingerprints differ")
    hashes = {}

    def fingerprint(path, expected=None):
        value = sha256_file(path)
        require(expected is None or value == expected, "changed accepted input: " + str(path))
        hashes[str(path.resolve())] = value
        return value

    base_binary = fingerprint(args.baseline_root / "binary/gem5.fast", registry["binary_sha256"])
    buf_binary = fingerprint(args.buf_root / "binary/gem5.fast", accepted["binary_sha256"])
    require(base_binary != buf_binary, "this report is for historical comparisons across binaries")
    for path in (args.registry, args.buf_root / "provenance.json",
                 args.buf_analysis / "validation.json", Path(__file__)):
        fingerprint(path)
    csv_path = args.buf_analysis / "per-workload.csv"
    fingerprint(csv_path)
    with csv_path.open(newline="") as handle:
        buf_rows = list(csv.DictReader(handle))
    baseline_runs = {r["workload"]: r for r in registry["runs"] if r["arm"] == "pdip"}
    require(len(buf_rows) == len(baseline_runs) == 11 and
            {WORKLOAD_ALIASES.get(r["workload"], r["workload"]) for r in buf_rows} ==
            set(baseline_runs), "workload selection differs")
    rows = []
    for source in buf_rows:
        workload, sid = source["workload"], int(source["sid"])
        reference = baseline_runs[WORKLOAD_ALIASES.get(workload, workload)]
        require(reference["sid"] == sid and reference["warmup"] == 10000000
                and reference["measurement"] == 100000000, "SimPoint/ROI differs")
        base_run = args.baseline_root / reference["path"]
        buf_run = args.buf_root / "buffer-on/formal" / workload / "pdip" / ("simpoint-" + str(sid))
        for name in ("stats.txt", "config.json", "gem5.log"):
            fingerprint(base_run / name, reference["files_sha256"][name])
            fingerprint(buf_run / name, accepted["input_hashes"][str((buf_run / name).relative_to(args.buf_root))])
        bi, bc, bipc = measurement(base_run, False)
        ni, nc, nipc = measurement(buf_run, True)
        require(ni == int(source["instructions"]) and nc == int(source["cycles"]) and
                math.isclose(nipc, float(source["ipc"]), abs_tol=1e-12), "buf CSV differs from raw stats")
        rows.append({"workload": workload, "label": source["label"], "sid": sid,
                     "baseline_instructions": bi, "buf_instructions": ni,
                     "baseline_cycles": bc, "buf_cycles": nc,
                     "baseline_ipc": bipc, "buf_ipc": nipc,
                     "historical_ipc_change_pct": 100 * (nipc / bipc - 1)})
    args.out.mkdir(parents=True)
    with (args.out / "per-workload.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    validation = {"valid_historical_comparison": True, "validated_at": datetime.now(timezone.utc).isoformat(),
                  "baseline_version": registry["measurement_version"], "matched_workloads": len(rows),
                  "baseline_binary_sha256": base_binary, "buf_binary_sha256": buf_binary,
                  "same_binary": False, "external_input_hashes_match": 70,
                  "measurement": "core1; second/final complete stats block; 10M warmup/100M measurement",
                  "increases": sum(r["historical_ipc_change_pct"] > 0 for r in rows),
                  "decreases": sum(r["historical_ipc_change_pct"] < 0 for r in rows),
                  "raw_sha256": hashes,
                  "limits": ["Historical per-workload differences across binaries, without causal attribution.",
                             "No controlled speedup/GeoMean or reusable baseline registration.",
                             "One fixed SimPoint per workload, without full-workload weighting.",
                             "External hashes compared from accepted provenance; large inputs not rehashed here."]}
    (args.out / "validation.json").write_text(json.dumps(validation, indent=2) + "\n")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    x = list(range(len(rows)))
    fig, ax = plt.subplots(figsize=(12, 4.7))
    for key, offset, color, label in (("baseline_ipc", -0.2, "#73849a", "Registered PDIP T0 baseline"),
                                      ("buf_ipc", 0.2, "#27867f", "Redirect buf +10 cycles")):
        ax.bar([i + offset for i in x], [r[key] for r in rows], width=0.38, color=color, label=label)
    ax.set_xticks(x, [r["label"] for r in rows], rotation=25, ha="right")
    ax.set_ylabel("IPC (core1 committed instructions / cycles)")
    ax.set_title("Historical IPC comparison: matched SimPoints, different binaries")
    ax.grid(axis="y", alpha=0.2)
    ax.set_axisbelow(True)
    ax.legend()
    fig.tight_layout()
    for extension in ("png", "pdf"):
        fig.savefig(args.out / ("ipc-comparison." + extension), dpi=180)
    plt.close(fig)
    for r in rows:
        print(f'{r["label"]:12} {r["baseline_ipc"]:.6f} -> {r["buf_ipc"]:.6f} '
              f'{r["historical_ipc_change_pct"]:+.3f}%')


if __name__ == "__main__":
    main()
