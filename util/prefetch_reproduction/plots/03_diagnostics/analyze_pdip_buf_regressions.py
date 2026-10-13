#!/usr/bin/env python3
"""Extract bottleneck evidence from all 11 accepted historical T0/buf pairs."""

import argparse
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import subprocess

from compare_pdip_redirect_margin_ipc import require, sha256_file, stats_blocks
from analyze_pdip_trigger_traffic import reconstruct_source

CPU = "board.processor.cores1.core."
IC = "board.cache_hierarchy.l1icaches1."
MULTI = IC + "prefetcher."
FDIP = MULTI + "prefetchers0."
PDIP = MULTI + "prefetchers1."
MMUC = "board.cache_hierarchy.mmucaches1."
MEM = "board.memory.mem_ctrl."

STATS = {
    "instructions": CPU + "commitStats0.numInsts",
    "cycles": CPU + "numCycles",
    "idle": CPU + "idleCycles",
    "user_instructions": CPU + "commitStats0.numUserInsts",
    "micro_ops": CPU + "commitStats0.numOps",
    "icache_wait": CPU + "fetchStats0.icacheStallCycles",
    "itlb_wait": CPU + "fetch.status::itlbWait",
    "itlb_accesses_shared": CPU + "mmu.itb.exAccesses",
    "itlb_misses_shared": CPU + "mmu.itb.exMisses",
    "dtlb_read_misses": CPU + "mmu.dtb.rdMisses",
    "dtlb_write_misses": CPU + "mmu.dtb.wrMisses",
    "serialize_stall": CPU + "rename.status::SerializeStall",
    "serializing": CPU + "rename.serializing",
    "temp_serializing": CPU + "rename.tempSerializing",
    "rename_iq_full_events": CPU + "rename.IQFullEvents",
    "rename_rob_full_events": CPU + "rename.ROBFullEvents",
    "commit_sample_cycles": CPU + "commit.numCommittedDist::samples",
    "commit_zero_samples": CPU + "commit.numCommittedDist::0",
    "commit_squashed_instructions": CPU + "commit.commitSquashedInsts",
    "branch_mispredictions": CPU + "branchPred.mispredicted_0::total",
    "return_mispredictions": CPU + "branchPred.mispredicted_0::Return",
    "icache_accesses": IC + "demandAccesses::total",
    "icache_misses": IC + "demandMisses::total",
    "icache_mshr_misses": IC + "demandMshrMisses::total",
    "icache_mshr_miss_ticks": IC + "demandMshrMissLatency::total",
    "icache_replacements": IC + "replacements",
    "icache_no_mshr_cycles": IC + "blockedCycles::no_mshrs",
    "icache_no_target_cycles": IC + "blockedCycles::no_targets",
    "fec_decode_stall": PDIP + "fecDecodeStallCycles",
    "pdip_table_replacements": PDIP + "tableReplacements",
    "memory_read_requests": MEM + "readReqs",
}
for name, prefix in (("total", MULTI), ("fdip", FDIP), ("pdip", PDIP)):
    for field in ("accepted", "timelyUseful", "lateUseful", "unused",
                  "demandEpisodes", "demandMissEpisodes", "translationStarted",
                  "translationSuccess", "translationFailed", "translationTicks"):
        STATS[name + "_" + field] = prefix + "prefetchMetricsV2." + field
for name, req in (("itb", "processor.cores1.core.mmu.itb.walker"),
                  ("dtb", "processor.cores1.core.mmu.dtb.walker")):
    for field in ("demandAccesses", "demandMisses", "demandMshrMisses",
                  "demandMshrMissLatency"):
        STATS[name + "_mmuc_" + field] = MMUC + field + "::" + req
    STATS[name + "_dram_reads"] = MEM + "requestorReadAccesses::" + req
for name, req in (("fdip", "cache_hierarchy.l1icaches1.prefetcher.prefetchers0"),
                  ("pdip", "cache_hierarchy.l1icaches1.prefetcher.prefetchers1")):
    STATS[name + "_dram_reads"] = MEM + "requestorReadAccesses::" + req
for field in ("demandMisses", "demandMshrMisses", "demandMshrMissLatency"):
    STATS["dcache_" + field] = "board.cache_hierarchy.l1dcaches1." + field + "::total"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--accepted-metrics", type=Path, required=True)
    parser.add_argument("--baseline-v2-root", type=Path, required=True)
    parser.add_argument("--buf-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(not args.out.exists(), "use a new output directory")
    validation_path = args.accepted_metrics / "validation.json"
    accepted = json.loads(validation_path.read_text())
    require(accepted["valid_historical_comparison"] and
            accepted["matched_workloads"] == 11 and
            accepted["baseline_v2_ipc_identical_to_registered"], "unaccepted scope")
    for path, expected in accepted["raw_sha256"].items():
        require(sha256_file(Path(path)) == expected, "changed accepted input: " + path)
    with (args.accepted_metrics / "per-workload.csv").open(newline="") as handle:
        selected = list(csv.DictReader(handle))
    require(len(selected) == 11, "wrong workload scope")
    source_evidence = {}
    old_commit = (args.baseline_v2_root / "source/commit.txt").read_text().strip()
    old_patch = (args.baseline_v2_root / "source/working-source.patch").read_text()
    buf_commit = json.loads((args.buf_root / "provenance.json").read_text())["source_commit"]
    for path in ("src/cpu/o3/cpu.cc", "src/cpu/o3/rename.cc",
                 "src/arch/x86/pagetable_walker.cc", "src/arch/generic/mmu.hh",
                 "src/mem/cache/prefetch/fdp.cc", "src/mem/cache/prefetch/fdp.hh"):
        marker = f"diff --git a/{path} b/{path}\n"
        if marker in old_patch:
            old_source, _, _ = reconstruct_source(args.baseline_v2_root, path)
        else:
            old_source = subprocess.check_output(["git", "show", old_commit + ":" + path]).decode()
        new_source = subprocess.check_output(["git", "show", buf_commit + ":" + path]).decode()
        require(old_source == new_source == Path(path).read_text(),
                "counter/translation semantics changed: " + path)
        source_evidence[path] = sha256_file(Path(path))
    configured = json.loads((args.buf_root / "source/configured-source-sha256.json").read_text())
    for path in ("src/cpu/o3/fetch.cc", "src/mem/cache/prefetch/pdip.cc"):
        require(sha256_file(Path(path)) == configured[path], "configured source changed")
        source_evidence[path] = configured[path]
    rows, counters = [], []
    for source in selected:
        row = {key: source[key] for key in ("workload", "label", "sid")}
        values = {}
        for arm, root, formal in (("baseline", args.baseline_v2_root, "t0/formal"),
                                  ("buf", args.buf_root, "buffer-on/formal")):
            path = root / formal / row["workload"] / "pdip" / f"simpoint-{row['sid']}" / "stats.txt"
            require(accepted["raw_sha256"][str(path.resolve())] == sha256_file(path),
                    "raw stats not in accepted evidence")
            blocks = stats_blocks(path)
            require(len(blocks) == 2, "unexpected stats blocks")
            config = json.loads(path.with_name("config.json").read_text())
            require(config["board"]["clk_domain"]["clock"] == [500],
                    "unexpected configured core clock")
            stats = blocks[-1]
            v = {key: stats[stat] for key, stat in STATS.items()}
            require(all(math.isfinite(x) and x >= 0 and x.is_integer() for x in v.values()),
                    "invalid raw integer counter")
            v = {key: int(value) for key, value in v.items()}
            require(v["instructions"] == int(source[arm + "_instructions"]) and
                    v["cycles"] == int(source[arm + "_cycles"]), "metric CSV differs from ROI")
            require(v["total_accepted"] == v["fdip_accepted"] + v["pdip_accepted"],
                    "prefetch admission closure failed")
            require(v["pdip_translationStarted"] == v["pdip_translationTicks"] == 0,
                    "not a direct physical PDIP arm")
            # CPU::wakeCPU adds exactly the idle interval to both counters;
            # stage statistics run only on tick(), not during skipped idle.
            v["active_tick_cycles"] = v["cycles"] - v["idle"]
            v["ipc"] = v["instructions"] / v["cycles"]
            # Translation ticks include both successes and failures.
            completed = v["fdip_translationSuccess"] + v["fdip_translationFailed"]
            v["fdip_mean_translation_cycles"] = v["fdip_translationTicks"] / completed / 500
            for name in ("itb", "dtb"):
                v[name + "_mmuc_mean_mshr_cycles"] = (
                    v[name + "_mmuc_demandMshrMissLatency"] /
                    v[name + "_mmuc_demandMshrMisses"] / 500)
            values[arm] = v
        for metric in values["baseline"]:
            a, b = values["baseline"][metric], values["buf"][metric]
            row.update({"baseline_" + metric: a, "buf_" + metric: b,
                        "delta_" + metric: b - a})
            counters.append({"workload": row["workload"], "label": row["label"],
                             "sid": row["sid"], "metric": metric,
                             "source_stat": STATS.get(metric, "derived; see script"),
                             "baseline": a, "buf": b, "delta": b-a,
                             "change_pct": 100*(b/a-1) if a else ""})
        row["ipc_change_pct"] = 100 * (values["buf"]["ipc"] / values["baseline"]["ipc"] - 1)
        require(row["delta_cycles"] == row["delta_idle"] + row["delta_active_tick_cycles"],
                "CPU accounting mismatch")
        rows.append(row)
    args.out.mkdir(parents=True)
    for name, records in (("per-workload.csv", rows), ("counter-evidence.csv", counters)):
        with (args.out / name).open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(records[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(records)
    result = {"valid_historical_diagnostic": True,
              "created_at": datetime.now(timezone.utc).isoformat(),
              "matched_workloads": len(rows), "regressions": [r for r in rows if r["ipc_change_pct"] < 0],
              "accepted_hashes_checked": len(accepted["raw_sha256"]),
              "accepted_validation_sha256": sha256_file(validation_path),
              "accepted_metrics_csv_sha256": sha256_file(args.accepted_metrics / "per-workload.csv"),
              "source_evidence_sha256": source_evidence,
              "script_sha256": sha256_file(Path(__file__)),
              "output_sha256": {name: sha256_file(args.out/name)
                                for name in ("per-workload.csv", "counter-evidence.csv")},
              "limits": ["different binaries and changed lookup/training semantics; no isolated buf effect",
                         "ITLB execute counters and itb.walker include FDIP and demand; not demand-only",
                         "stage waits overlap; they must not be summed as total lost cycles",
                         "idle is skipped O3 tick time added to numCycles, not an OS sleep counter",
                         "MMU/cache latency sums are request service sums, not critical-path CPU time",
                         "500 ticks/cycle is the frozen 2GHz target-core clock"]}
    (args.out / "validation.json").write_text(json.dumps(result, indent=2) + "\n")
    for r in result["regressions"]:
        print(r["label"], "IPC", f"{r['ipc_change_pct']:.6f}%", "cycles", r["delta_cycles"],
              "active", r["delta_active_tick_cycles"], "idle", r["delta_idle"],
              "Iwait", r["delta_icache_wait"], "ITLBwait", r["delta_itlb_wait"],
              "serialize", r["delta_serialize_stall"])


if __name__ == "__main__":
    main()
