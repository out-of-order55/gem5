#!/usr/bin/env python3
"""Accept a complete, matched two-arm PDIP virtualization comparison."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import subprocess


def stats_blocks(path):
    # Same complete-block selection as prefetch_reproduction/common.py.
    blocks, current = [], None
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
    return blocks


def require(condition, message):
    if not condition:
        raise ValueError(message)


def comparable(obj):
    if isinstance(obj, dict):
        return {k: comparable(v) for k, v in obj.items()
                if k not in {"name", "path", "power_state"}}
    if isinstance(obj, list):
        return [comparable(v) for v in obj]
    return obj


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    a = p.parse_args()
    root = a.root.resolve()
    manifest = json.loads((root / "manifest.json").read_text())
    status = json.loads((root / "run-status.json").read_text())
    require(status["state"] == "complete" and status["exit_code"] == 0 and
            status["expected_runs"] == 2, "wrapper not complete: no performance output")
    ready = json.loads((root / "validation/launch-readiness.json").read_text())
    binary_hash = hashlib.sha256((root / "binary/gem5.fast").read_bytes()).hexdigest()
    require(binary_hash == ready["binary_sha256"], "binary hash changed")
    procs = subprocess.check_output(["ps", "-eo", "pid,comm,args"], text=True)
    residual = [line for line in procs.splitlines() if str(root) in line and
                len(line.split(None, 2)) == 3 and
                (line.split(None, 2)[1] == "gem5.fast" or
                 ("python" in line.split(None, 2)[1] and "runtime/run_pair.py" in line))]
    require(not residual, "runner/gem5 processes remain")
    require(set(manifest["arms"]) == {"pdip", "virtual-pdip"}, "wrong arms")
    require({path.parent.resolve() for path in root.rglob("gem5.log")} ==
            {Path(item["run_output"]).resolve() for item in manifest["arms"].values()},
            "run scope differs from the frozen pair")
    rows, configs, metadata = [], {}, {}
    for arm, item in manifest["arms"].items():
        run = Path(item["run_output"])
        require(all((run / name).is_file() and (run / name).stat().st_size > 0
                    for name in ["gem5.log", "stats.txt", "config.json", "command.json", "exit.json"]),
                f"{arm}: missing files")
        exit_record = json.loads((run / "exit.json").read_text())
        require(exit_record["complete"] and exit_record["exit_code"] == 0 and
                not exit_record["timed_out"] and
                "end of SimPoint interval" in (run / "gem5.log").read_text(),
                f"{arm}: completion gate failed")
        command = json.loads((run / "command.json").read_text())
        require(command == item["command"], f"{arm}: command changed")
        for field, expected in [("--warmup-insts", manifest["warmup"]),
                                ("--measurement-insts", manifest["measurement"])]:
            require(int(command[command.index(field) + 1]) == expected,
                    f"{arm}: wrong measurement interval")
        config = json.loads((run / "config.json").read_text())["board"]
        core = config["processor"]["cores"][1]["core"]
        hierarchy = config["cache_hierarchy"]
        children = hierarchy["l1icaches"][1]["prefetcher"]["prefetchers"]
        require([pf["type"] for pf in children] ==
                ["FetchDirectedPrefetcher", "PriorityDirectedPrefetcher"],
                f"{arm}: wrong configured prefetchers")
        pdip = children[1]
        require(pdip["source_virtualization"] == (arm == "virtual-pdip"),
                f"{arm}: wrong virtualization mode")
        expected = {"table_sets": 512, "table_assoc": 8, "tag_bits": 10,
                    "training_probability": 25, "buffered_trigger_training": True,
                    "buffered_trigger_entries": 6, "source_relative_target_encoding": True,
                    "target_encoding_payload_bits": 60, "target_encoding_confidence_bits": 2,
                    "target_encoding_usefulness_feedback": True, "pdip_key_mode": "unified-trigger"}
        require(all(pdip.get(k) == v for k, v in expected.items()),
                f"{arm}: wrong PDIP controls")
        pred = core["branchPred"]
        require(pred["btb"]["numEntries"] == 8192 and not pred["enableFecBtb"] and
                not pred["enableIdealFecBtb"] and pred["btb"]["victimBtb"] is None,
                f"{arm}: wrong BTB modes")
        if arm == "virtual-pdip":
            require(pdip["local_entries"] == 64 and pdip["local_assoc"] == 8 and
                    pdip["backing_size"] == 40960, "wrong local/backing size")
        final = stats_blocks(run / "stats.txt")[-1]
        prefix = core["path"]
        instructions, cycles = final[prefix + ".thread_0.numInsts"], final[prefix + ".numCycles"]
        require(abs(instructions - manifest["measurement"]) <= 100 and
                cycles > 0 and math.isfinite(cycles), f"{arm}: wrong ROI block")
        require(math.isclose(final[prefix + ".ipc"], instructions / cycles, abs_tol=1e-6),
                f"{arm}: IPC mismatch")
        l2prefix = hierarchy["l2caches"][1]["path"] + ".pdipMetadata."
        fields = ["reads", "hits", "misses", "writes", "reservedBytes",
                  "serializedRecordBytes", "capacityRecords"]
        counters = {key: final[l2prefix + key] for key in fields}
        require(counters["reads"] == counters["hits"] + counters["misses"],
                f"{arm}: L2 read closure failed")
        require(counters["reservedBytes"] == (40960 if arm == "virtual-pdip" else 0),
                f"{arm}: wrong real reservation")
        if arm == "virtual-pdip":
            require(counters["serializedRecordBytes"] == 10 and counters["capacityRecords"] == 4096,
                    "wrong packed format")
            for name in ["restores", "restoreMisses", "pendingAtDump", "writebacksAtDump"]:
                counters[name] = final[pdip["path"] + ".virtualMetadata." + name]
        for dbfile in run.rglob("*"):
            if dbfile.is_file() and dbfile.suffix in {".db", ".sqlite", ".sqlite3"}:
                with sqlite3.connect(f"file:{dbfile}?mode=ro", uri=True) as db:
                    require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)],
                            f"bad database: {dbfile}")
        rows.append({"workload": manifest["workload"], "sid": manifest["sid"],
                     "arm": arm, "instructions": int(instructions), "cycles": int(cycles),
                     "ipc": instructions / cycles})
        configs[arm] = {"pdip": comparable(pdip), "fdip": comparable(children[0]),
                        "mmu": comparable(core["mmu"]), "branchPred": comparable(pred)}
        metadata[arm] = counters
    allowed = {"source_virtualization", "local_entries", "local_assoc", "backing_size"}
    for cfg in configs.values():
        for key in allowed:
            cfg["pdip"].pop(key, None)
    require(configs["pdip"] == configs["virtual-pdip"], "unmatched core/prefetcher settings")
    out = root / "analysis"
    out.mkdir(exist_ok=True)
    baseline_ipc = next(row["ipc"] for row in rows if row["arm"] == "pdip")
    for row in rows:
        row["ipc_ratio_vs_pdip"] = row["ipc"] / baseline_ipc
    with (out / "performance.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    report = {"accepted": 2, "total": 2, "metadata": metadata, "performance": rows,
              "binary_sha256": binary_hash,
              "scope": "One workload only; matched buffered/encoded control, not historical raw-VA baseline. No suite aggregate or causal claim. ROI-end pending operations are reported, not required to drain."}
    (out / "validation.json").write_text(json.dumps(report, indent=2) + chr(10))
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(6, 4))
    ax.bar([row["arm"] for row in rows], [row["ipc"] for row in rows], color=["#777777", "#386cb0"])
    ax.set_ylabel("IPC (target core1)")
    ax.set_title(manifest["workload"] + " / SimPoint" + str(manifest["sid"]))
    fig.tight_layout()
    for suffix in ["png", "pdf"]:
        fig.savefig(out / ("ipc." + suffix), dpi=160)
    plt.close(fig)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
