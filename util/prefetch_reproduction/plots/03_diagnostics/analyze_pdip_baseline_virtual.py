#!/usr/bin/env python3
"""Validate baseline PDIP versus current virtualized PDIP after all runs complete."""

import argparse
import csv
import json
import math
from pathlib import Path
import sqlite3
import subprocess

from analyze_pdip_virtual_pair import comparable, require, stats_blocks
from run_pdip_virtual_matrix import digest, identity


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    manifest = json.loads((root / "manifest.json").read_text())
    expected_pairs = len(manifest["workloads"])
    expected_runs = expected_pairs * 2
    warmup, measurement = manifest['warmup'], manifest['measurement']
    require(warmup > 0 and measurement > 0, "invalid instruction scope")
    status = json.loads((root / "run-status.json").read_text())
    require(status["state"] == "complete" and status["exit_code"] == 0 and
            status["progress"]["complete"] == status["progress"]["discovered"] == expected_runs,
            "all runs must complete before performance analysis")
    ready = json.loads((root / "validation/launch-readiness.json").read_text())
    require(digest(root / "binary/gem5.fast") == ready["binary_sha256"], "binary changed")
    for relative, expected in json.loads((root / "validation/input-sha256.json").read_text()).items():
        require(digest(root / relative) == expected, "frozen input changed: " + relative)
    for entry in json.loads((root / "validation/external-inputs.json").read_text()):
        require(identity(Path(entry["path"])) == entry["identity"], "external input changed")
    procs = subprocess.check_output(["ps", "-eo", "pid,comm,args"], text=True)
    residual = [line for line in procs.splitlines() if str(root) in line and
                len(line.split(None, 2)) == 3 and
                (line.split(None, 2)[1] == "gem5.fast" or
                 ("python" in line.split(None, 2)[1] and "runtime/run_pdip_virtual_matrix.py" in line))]
    require(not residual, "runner/gem5 processes remain")
    require({log.parent.resolve() for log in root.rglob("gem5.log")} ==
            {Path(entry["run_output"]).resolve() for entry in manifest["runs"]}, "unexpected run scope")
    pairs, metadata, configs = {}, [], {}
    expected_by_arm = manifest["expected_pdip_by_arm"]
    for entry in manifest["runs"]:
        run, arm, workload = Path(entry["run_output"]), entry["arm"], entry["workload"]
        require(all((run / name).is_file() and (run / name).stat().st_size > 0 for name in
                    ("gem5.log", "stats.txt", "config.json", "command.json", "exit.json")), "missing files")
        exited = json.loads((run / "exit.json").read_text())
        require(exited["complete"] and exited["exit_code"] == 0 and not exited["timed_out"], "run failed")
        require((run / "gem5.log").read_text().count("end of SimPoint interval") == 1, "wrong marker count")
        command = json.loads((run / "command.json").read_text())
        require(command == entry["command"], "command changed")
        for flag, value in (("--warmup-insts", warmup), ("--measurement-insts", measurement),
                            ("--sid", entry["sid"])):
            require(int(command[command.index(flag) + 1]) == value, "wrong instruction scope or SID")
        board = json.loads((run / "config.json").read_text())["board"]
        core, hierarchy = board["processor"]["cores"][1]["core"], board["cache_hierarchy"]
        children = hierarchy["l1icaches"][1]["prefetcher"]["prefetchers"]
        require([pf["type"] for pf in children] == ["FetchDirectedPrefetcher", "PriorityDirectedPrefetcher"], "wrong prefetchers")
        pdip = children[1]
        virtual = arm == "virtual-pdip"
        require(pdip["source_virtualization"] == virtual and
                all(pdip.get(key) == value for key, value in expected_by_arm[arm].items()), "wrong PDIP configuration")
        require(pdip["local_entries"] == manifest.get("local_entries", 64) and pdip["local_assoc"] == 8 and pdip["backing_size"] == 40960, "wrong capacities")
        pred = core["branchPred"]
        require(pred["btb"]["numEntries"] == 8192 and not pred["enableFecBtb"] and
                not pred["enableIdealFecBtb"] and pred["btb"]["victimBtb"] is None, "wrong BTB")
        require(core["mmu"]["l2"]["size"] == 1536 and core["mmu"]["l2"]["lookup_latency"] == 8,
                "wrong L2 TLB")
        require(hierarchy["mmucaches"][1]["size"] == 32768, "wrong PTW cache")
        controls = hierarchy.get("pdip_metadata_controls", [])
        require(len(controls) == (3 if virtual else 0), "wrong MMIO device count")
        for i, control in enumerate(controls):
            require(control["pdip"] == hierarchy["l1icaches"][i]["prefetcher"]["prefetchers"][1]["path"] and
                    control["pio_addr"] == 0x100000000000 + i * 4096 and control["pio_size"] == 4096,
                    "wrong MMIO binding")
        blocks = stats_blocks(run / "stats.txt")
        require(len(blocks) >= 2, "missing warmup/ROI blocks")
        final = blocks[-1]
        prefix = core["path"]
        instructions, cycles = final[prefix + ".thread_0.numInsts"], final[prefix + ".numCycles"]
        require(abs(instructions - measurement) <= 100 and cycles > 0 and math.isfinite(cycles), "wrong ROI")
        ipc = instructions / cycles
        require(math.isclose(ipc, final[prefix + ".ipc"], abs_tol=1e-6), "IPC mismatch")
        row = dict(workload=workload, sid=entry["sid"], arm=arm, instructions=int(instructions), cycles=int(cycles), ipc=ipc)
        pairs.setdefault(workload, {})[arm] = row
        for owner in (pdip["path"], hierarchy["l1icaches"][1]["prefetcher"]["path"]):
            metric = owner + ".prefetchMetricsV2."
            require(final[metric + "accepted"] == sum(final[metric + key] for key in
                    ("timelyUseful", "lateUseful", "unused", "otherClosed", "unknown", "pending")), "prefetch accepted-outcome closure")
        l2prefix = hierarchy["l2caches"][1]["path"] + ".pdipMetadata."
        counters = {key: int(final[l2prefix + key]) for key in
                    ("reads", "hits", "misses", "writes", "reservedBytes", "serializedRecordBytes", "capacityRecords")}
        require(counters["reads"] == counters["hits"] + counters["misses"], "L2 read closure")
        require(counters["reservedBytes"] == (40960 if virtual else 0), "reservation mismatch")
        if virtual:
            require(counters["serializedRecordBytes"] == 10 and counters["capacityRecords"] == 4096, "wrong serialization")
            for key in ("restores", "restoreMisses", "pendingAtDump", "writebacksAtDump"):
                counters[key] = int(final[pdip["path"] + ".virtualMetadata." + key])
        if manifest.get("direct_l2_issue"):
            for key in ("directResponses", "directHits", "directMisses", "directSquashed",
                        "directContextChanged", "directIssued", "directWithoutFtq", "directPackets", "directFills"):
                counters[key] = int(final[pdip["path"] + ".virtualMetadata." + key])
            require(counters["directResponses"] == counters["directHits"] + counters["directMisses"], "direct response closure")
            require(counters["directHits"] == counters["directIssued"] + counters["directSquashed"] + counters["directContextChanged"], "direct outcome closure")
            require(counters["directWithoutFtq"] <= counters["directIssued"], "direct no-FTQ bound")
            require(final[pdip["path"] + ".tableEntryCapacityAtDump"] == (manifest["local_entries"] if virtual else 4096), "wrong actual local capacity")
            # A workload can have no backing hits (and therefore no decoded
            # return or packet). Exercise coverage belongs to the suite, not
            # to each workload. The response/outcome closures above still hold.
            if not virtual:
                require(all(counters[key] == 0 for key in
                            ("directResponses", "directPackets", "directFills")),
                        "direct path enabled on base")
        vprefix = pdip["path"] + ".virtualMetadata."
        for name in ["fillRequests", "earlyHits", "staleFeedback"]:
            if name in manifest.get("removed_historical_zero_stats", []):
                require(vprefix + name not in final, "removed statistic reappeared")
            else:
                require(final[vprefix + name] == 0, "unexpected refill or stale feedback")
        for name in ["targetEncodingConfidenceIncrements", "targetEncodingConfidenceDecrements",
                     "targetEncodingConfidenceInvalidations"]:
            require(final[pdip["path"] + "." + name] == 0, "feedback should be disabled")
        require(final[vprefix+"retryAtReset"]+final[vprefix+"retryEnqueued"] ==
                final[vprefix+"retryDequeued"]+final[vprefix+"retryAtDump"], "retry closure")
        metadata.append(dict(workload=workload, arm=arm, **counters))
        cfg = dict(pdip=comparable(pdip), fdip=comparable(children[0]), mmu=comparable(core["mmu"]), branchPred=comparable(pred))
        for key in manifest["allowed_pdip_differences"]:
            cfg["pdip"].pop(key, None)
        configs.setdefault(workload, {})[arm] = cfg
        for dbpath in run.rglob("*"):
            if dbpath.is_file() and dbpath.suffix in (".db", ".sqlite", ".sqlite3"):
                with sqlite3.connect(f"file:{dbpath}?mode=ro", uri=True) as db:
                    require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "DB integrity failed")
    require(len(pairs) == expected_pairs and all(set(pair) == {"pdip", "virtual-pdip"} for pair in pairs.values()), "wrong pair scope")
    require(all(pair["pdip"] == pair["virtual-pdip"] for pair in configs.values()), "unexpected controls differ outside declared PDIP changes")
    if manifest.get("direct_l2_issue"):
        for name in ("directIssued", "directPackets", "directFills"):
            require(sum(row[name] for row in metadata if row["arm"] == "virtual-pdip") > 0,
                    "direct path not exercised by suite: " + name)
    summary, rows = [], []
    for workload, pair in pairs.items():
        base, virtual = pair["pdip"], pair["virtual-pdip"]
        ratio = virtual["ipc"] / base["ipc"]
        summary.append(dict(workload=workload, sid=base["sid"], base_ipc=base["ipc"], virtual_ipc=virtual["ipc"],
                            speedup=ratio, change_percent=(ratio - 1) * 100))
        rows.extend(pair.values())
    geomean = math.exp(sum(math.log(row["speedup"]) for row in summary) / len(summary))
    summary.append(dict(workload="GeoMean", sid="", base_ipc="", virtual_ipc="", speedup=geomean, change_percent=(geomean - 1) * 100))
    out = root / "analysis"
    out.mkdir(exist_ok=True)
    for name, data in (("performance.csv", rows), ("speedup.csv", summary), ("metadata.csv", metadata)):
        with (out / name).open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(dict.fromkeys(key for row in data for key in row)))
            writer.writeheader()
            writer.writerows(data)
    report = dict(accepted=expected_runs, total=expected_runs, pairs=expected_pairs, geomean=geomean, performance=summary,
                  metadata=metadata, residual_processes=residual, binary_sha256=ready["binary_sha256"],
                  limits=f"{expected_pairs} fixed representative points, unweighted GeoMean; baseline PDIP buffering/encoding off versus current buffered/encoded virtualization; joint configuration comparison, not isolated virtualization causality. Pending callbacks need not drain.")
    (out / "validation.json").write_text(json.dumps(report, indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    labels = [row["workload"].replace("benchbase-", "").replace(".no_security_features", "").replace(".dacapo-new", "").replace(".final", "") for row in summary]
    fig, ax = plt.subplots(figsize=(11, 4.5))
    ax.bar(labels, [row["change_percent"] for row in summary], color=["#386cb0"] * expected_pairs + ["#666666"])
    ax.axhline(0, color="black", linewidth=0.7)
    ax.set_ylabel("IPC change vs baseline PDIP (%)")
    ax.set_title(f"{warmup / 1000000:g}M warmup + {measurement / 1000000:g}M ROI; {expected_pairs} fixed SimPoints")
    ax.tick_params(axis="x", labelrotation=35)
    fig.tight_layout()
    for suffix in ("png", "pdf"):
        fig.savefig(out / ("speedup." + suffix), dpi=160)
    plt.close(fig)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
