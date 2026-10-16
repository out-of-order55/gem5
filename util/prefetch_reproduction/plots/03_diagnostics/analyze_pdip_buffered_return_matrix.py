#!/usr/bin/env python3
"""Gate all 22 ROI measurements before comparing buffered with historical PDIP."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime
import json
import math
import os
from pathlib import Path
import re
import sys

from run_pdip_buffered_return_matrix import MEASUREMENT, WARMUP, setup, verify

CORE = "board.processor.cores1.core"
PDIP = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1"
RAW = ("finalizedFECs retiredMisses filteredNoDecodeStall criticalBlocks trainingEvents "
       "predictorHits predictorMisses ftqInsertions pdipAcceptedRefills pdipOutstandingInflight "
       "targetTranslationRequests droppedCacheSnoop droppedMSHR droppedQueue "
       "bufferedTriggerSelected bufferedTriggerTimelySelected bufferedTriggerFallback "
       "bufferedTriggerObserved bufferedTriggerLookups bufferedTriggerSourceLookupMissing "
       "bufferedTriggerSourceLookupMismatch bufferedRedirectSeen bufferedRedirectIgnored "
       "bufferedRedirectRejected bufferedRedirectDuplicate").split()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def objects(value):
    if isinstance(value, dict):
        if "type" in value and "path" in value:
            yield value
        for child in value.values():
            yield from objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from objects(child)


def read_run(run, arm, common, smoke=False, expected_command=None, candidate_encoded=False,
             candidate_issue_all=False):
    from pdip_baseline import EVENT_TRIGGER_BASELINE_PARAMS
    from validate_prefetch_metrics_v2 import COUNTERS, SHARED, check_counts, read_counts
    for name in ("config.json", "command.json", "stats.txt", "gem5.log", "exit-status.json", "process.json", "time.txt"):
        require((run / name).is_file() and (run / name).stat().st_size > 0,
                f"{run}: missing/empty {name}")
    status = json.loads((run / "exit-status.json").read_text())
    require(status["exit_code"] == 0 and status["complete"] and
            not status.get("cancelled") and not status.get("timed_out"), f"{run}: failed status")
    log = (run / "gem5.log").read_text(errors="replace")
    marker = "end of short instruction test" if smoke else "end of SimPoint interval"
    require(log.count(marker) == 1, f"{run}: missing unique completion marker")
    require(not re.search(r"fatal:|panic:|Traceback|Assertion .*failed", log), f"{run}: simulator error")
    require(not any(p for p in run.rglob("*") if p.suffix in (".db", ".sqlite", ".sqlite3")),
            f"{run}: unexpected database (no-SQL matrix)")
    argv = json.loads((run / "command.json").read_text())
    if expected_command is not None:
        require(argv == expected_command, f"{run}: command differs from frozen manifest")
    config = {x["path"]: x for x in objects(json.loads((run / "config.json").read_text()))}
    pdip = config[PDIP]
    enabled = arm == "pdip-buffered"
    expected = dict(EVENT_TRIGGER_BASELINE_PARAMS,
                    event_trigger_training=not enabled, buffered_trigger_training=enabled,
                    ignore_returns=not enabled, buffered_trigger_entries=6,
                    buffered_trigger_queue_margin=10)
    encoded = enabled and candidate_encoded
    expected.update(virtual_targets=not encoded, source_relative_target_encoding=encoded,
                    target_encoding_payload_bits=60, target_encoding_confidence_bits=2,
                    target_encoding_issue_all=encoded and candidate_issue_all)
    for key, value in expected.items():
        require(pdip[key] == value, f"{run}: config {key}={pdip[key]}, expected {value}")
    require(pdip["cpu"] == CORE, f"{run}: wrong PDIP CPU")
    require(config[CORE + ".branchPred.btb"]["numEntries"] == 8192, f"{run}: wrong BTB")
    for key in ("enableFecBtb", "enableIdealFecBtb", "enableIdealFecBim", "enableVictimBtb"):
        require(not config[CORE + ".branchPred"].get(key, False), f"{run}: {key} enabled")
    for obj in config.values():
        require(obj["type"] != "MMUCache", f"{run}: PTW cache enabled")
        if obj["type"] == "X86TLB":
            require(obj["size"] == (1536 if obj["path"].endswith(".l2") else 64),
                    f"{run}: wrong TLB size")
            if obj["path"].endswith(".l2"):
                require(obj["lookup_latency"] == 8, f"{run}: wrong L2 TLB latency")
    blocks = common.stats_blocks(run / "stats.txt")
    require(len(blocks) == (1 if smoke else 2), f"{run}: unexpected stats block count {len(blocks)}")
    if not smoke:
        require(log.count("end of warmup, starting to simulate SimPoint") == 1,
                f"{run}: warmup reset marker missing")
        require("--test-insts" not in argv, f"{run}: short test substituted for ROI")
        require(int(argv[argv.index("--warmup-insts") + 1]) == WARMUP and
                int(argv[argv.index("--measurement-insts") + 1]) == MEASUREMENT,
                f"{run}: wrong instruction limits")
        require(WARMUP <= blocks[0][CORE + ".commitStats0.numInsts"] < WARMUP + 100,
                f"{run}: wrong warmup block")
    wrapper = "board.cache_hierarchy.l1icaches1.prefetcher"
    children = config[wrapper]["prefetchers"]
    require(len(children) == 2 and children[0]["type"] == "FetchDirectedPrefetcher" and
            children[1]["path"] == PDIP, f"{run}: wrong FDIP+PDIP topology")
    for block in blocks:
        counts = [read_counts(block, child["path"]) for child in children]
        total = read_counts(block, wrapper)
        for child, count in zip(children, counts):
            check_counts(count, block, child["path"])
        check_counts(total, block, wrapper)
        require(all(total[k] == sum(c[k] for c in counts) for k in COUNTERS if k not in SHARED),
                f"{run}: wrapper/child counter sum")
        require(all(c[k] == total[k] for c in counts for k in SHARED), f"{run}: shared denominator")
        require(total["demandEpisodes"] == sum(c["timelyEpisodes"] for c in counts) +
                total["demandMissEpisodes"] + total["demandUnknownEpisodes"], f"{run}: episode closure")
    s = blocks[-1]  # final complete reset-based ROI; never sum warmup and ROI
    row = {f: int(s[PDIP + "." + f]) for f in RAW}
    row.update(read_counts(s, PDIP))
    for field in ("targetEncodingVictimEvictions", "targetEncodingConfidenceIncrements",
                  "targetEncodingConfidenceDecrements", "targetEncodingConfidenceInvalidations"):
        row[field] = int(s[PDIP + "." + field])
        if not encoded or field != "targetEncodingVictimEvictions":
            require(row[field] == 0, f"{run}: unexpected encoding feedback/eviction {field}")
    row["encodedLiveRows"] = sum(int(s[PDIP + ".targetEncodingModeEntries::" + label])
                                 for label in ("Mode1Target", "Mode2Targets", "Mode3Targets", "Mode4Targets"))
    require(row["encodedLiveRows"] <= 512 * 8, f"{run}: encoded row capacity exceeded")
    if not encoded:
        require(row["encodedLiveRows"] == 0, f"{run}: raw targets have encoded rows")
    row["instructions"] = int(s[CORE + ".commitStats0.numInsts"])
    row["cycles"] = int(s[CORE + ".numCycles"])
    require(MEASUREMENT <= row["instructions"] < MEASUREMENT + 100 and row["cycles"] > 0,
            f"{run}: wrong measurement instructions/cycles")
    row["ipc"] = row["instructions"] / row["cycles"]
    require(row["accepted"] == row["pdipAcceptedRefills"] + row["pdipOutstandingInflight"],
            f"{run}: accepted/refill/inflight closure")
    require(row["retiredMisses"] == row["finalizedFECs"] + row["filteredNoDecodeStall"],
            f"{run}: FEC classification closure")
    require(row["criticalBlocks"] <= row["finalizedFECs"], f"{run}: critical FEC bound")
    require(row["predictorHits"] + row["predictorMisses"] == row["ftqInsertions"], f"{run}: FTQ lookup closure")
    require(row["bufferedTriggerSelected"] == row["bufferedTriggerTimelySelected"] +
            row["bufferedTriggerFallback"], f"{run}: buffer selection closure")
    require(row["bufferedTriggerObserved"] == sum(row[k] for k in
            ("bufferedTriggerLookups", "bufferedTriggerSourceLookupMissing", "bufferedTriggerSourceLookupMismatch")),
            f"{run}: source diagnostic closure")
    require(row["bufferedRedirectSeen"] == sum(row[k] for k in
            ("bufferedTriggerObserved", "bufferedRedirectIgnored", "bufferedRedirectRejected", "bufferedRedirectDuplicate")),
            f"{run}: redirect classification closure")
    require(row["bufferedRedirectIgnored"] == 0, f"{run}: Return ignored by buffered arm")
    if not enabled:
        require(row["bufferedTriggerSelected"] == 0, f"{run}: base unexpectedly selected buffer")
    lead = {int(k.rsplit("::", 1)[1]): int(v) for k, v in s.items()
            if k.startswith(PDIP + ".bufferedTriggerLeadCycles::") and k.rsplit("::", 1)[1].isdigit()}
    samples = sum(lead.values())
    require(samples == row["bufferedTriggerSelected"], f"{run}: lead histogram sample closure")
    row["bufferedLeadSamples"] = samples
    row["bufferedLeadMeanCycles"] = sum(age * n for age, n in lead.items()) / samples if samples else 0
    row["bufferedLeadOver1000"] = sum(n for age, n in lead.items() if age > 1000)
    cumulative = 0
    row["bufferedLeadMedianCycles"] = 0
    for age, count in sorted(lead.items()):
        cumulative += count
        if cumulative * 2 >= samples:
            row["bufferedLeadMedianCycles"] = age
            break
    row["returnContextFecs"] = int(s.get(PDIP + ".fecEventsByTriggerBranchType::Return", 0))
    row["unknown_or_overlap"] = row["unknown"] + row["pending"]
    return row


def csv_write(path, rows):
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def residual_processes(root):
    result = []
    for proc in Path("/proc").glob("[0-9]*"):
        if int(proc.name) == os.getpid():
            continue
        try:
            argv = (proc / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
            if str(root) in argv and ("gem5.fast" in argv or
                    "run_pdip_buffered_return_matrix.py" in argv or "run_experiment.py run" in argv):
                result.append(dict(pid=int(proc.name), command=argv))
        except (OSError, ProcessLookupError):
            continue
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--smoke-evidence", action="store_true",
                        help="revalidate frozen base-ignore and buffered-include smoke evidence only")
    args = parser.parse_args()
    root = args.root.resolve()
    common = setup(root)
    candidate_encoded = json.loads((root / "provenance.json").read_text()).get("candidate_encoding", False)
    candidate_issue_all = json.loads((root / "provenance.json").read_text()).get("candidate_issue_all", False)
    manifest = verify(root)
    out = root / "analysis"
    out.mkdir(exist_ok=True)
    if args.smoke_evidence:
        evidence = json.loads((root / "provenance.json").read_text())["smoke_evidence"]
        for arm, directory in evidence.items():
            read_run(Path(directory), arm, common, smoke=True, candidate_encoded=candidate_encoded)
        (out / "smoke-validation.json").write_text(json.dumps(dict(
            passed=True, evidence=evidence, includes_new_measurements=False), indent=2) + "\n")
        print("Existing base-ignore/buffered-include smoke config and counter gates passed; no matrix launched")
        return 0
    rows, errors = [], []
    reused = manifest.get("reused_baseline")
    measurements = [(root, j) for j in manifest["jobs"]]
    if reused:
        measurements += [(Path(reused["root"]), j) for j in reused["jobs"]]
    for source, job in measurements:
        run = source / "formal" / job["workload"] / job["arm"] / f"simpoint-{job['sid']}"
        try:
            row = read_run(run, job["arm"], common, expected_command=job["command"],
                           candidate_encoded=candidate_encoded, candidate_issue_all=candidate_issue_all)
            rows.append(dict(workload=job["workload"], simpoint=job["sid"], arm=job["arm"],
                             reused=source != root, source_run=str(run), **row))
        except (ValueError, KeyError, OSError, AssertionError) as error:
            errors.append(dict(run=str(run), error=str(error)))
    residuals = residual_processes(root)
    status = json.loads((root / "run-status.json").read_text()) if (root / "run-status.json").is_file() else {}
    runner_status = (json.loads((root / "runner-results.json").read_text())
                     if (root / "runner-results.json").is_file() else [])
    expected_jobs = {(j["workload"], j["sid"], j["arm"]) for j in manifest["jobs"]}
    completed_jobs = {(j["workload"], j["sid"], j["arm"]) for j in runner_status if j.get("complete")}
    valid = (len(rows) == 22 and not errors and not residuals and
             status.get("state") == "complete" and status.get("exit_code") == 0 and
             status.get("expected_runs") == len(manifest["jobs"]) and len(runner_status) == len(manifest["jobs"]) and
             completed_jobs == expected_jobs)
    validation = dict(passed=valid, completed=len(rows), total=22, errors=errors,
                      new_tasks=len(manifest["jobs"]), reused_baselines=len(reused["jobs"]) if reused else 0,
                      residual_processes=residuals, wrapper_state=status.get("state"),
                      checked_at=datetime.now().astimezone().isoformat(), roi_stats_block="last of exactly two")
    (out / "validation.json").write_text(json.dumps(validation, indent=2) + "\n")
    require(valid, f"matrix gate incomplete/failed: {len(rows)}/22; see {out / 'validation.json'}; no aggregates emitted")
    csv_write(out / "per-arm.csv", rows)
    point_order = {j["workload"]: i for i, j in enumerate(manifest["jobs"])}
    rows.sort(key=lambda r: (point_order[r["workload"]], r["arm"]))
    comparisons = []
    for workload in dict.fromkeys(r["workload"] for r in rows):
        by_arm = {r["arm"]: r for r in rows if r["workload"] == workload}
        base, buf = by_arm["pdip"], by_arm["pdip-buffered"]
        comparisons.append(dict(workload=workload, simpoint=base["simpoint"],
            pdip_ipc=base["ipc"], buffered_ipc=buf["ipc"],
            ipc_ratio=buf["ipc"] / base["ipc"],
            ipc_change_pct=100 * (buf["ipc"] / base["ipc"] - 1),
            pdip_cycles=base["cycles"], buffered_cycles=buf["cycles"],
            cycle_change_pct=100 * (buf["cycles"] / base["cycles"] - 1)))
    csv_write(out / "per-point.csv", comparisons)
    ratio = math.exp(sum(math.log(r["ipc_ratio"]) for r in comparisons) / len(comparisons))
    summary = dict(completed=22, total=22, geomean_ipc_ratio=ratio,
                   geomean_ipc_change_pct=100 * (ratio - 1),
                   candidate_encoding=candidate_encoded,
                   candidate_issue_all=candidate_issue_all,
                   limitation="11 fixed points, not a full weighted suite; buffer and Return policy change together" +
                   ("; candidate also uses source-relative target encoding" if candidate_encoded else ""),
                   raw_counter_sums={arm: {k: sum(r[k] for r in rows if r["arm"] == arm)
                       for k in ("instructions", "cycles", "accepted", "timelyUseful", "lateUseful", "unused",
                                 "pending", "unknown", "trainingEvents", "criticalBlocks")}
                       for arm in ("pdip", "pdip-buffered")})
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    names = [r["workload"].replace("benchbase-", "") for r in comparisons] + ["GeoMean"]
    changes = [r["ipc_change_pct"] for r in comparisons] + [100 * (ratio - 1)]
    fig, ax = plt.subplots(figsize=(11, 5))
    bars = ax.bar(range(len(names)), changes, color=["#328661" if x >= 0 else "#bf6555" for x in changes])
    ax.bar_label(bars, fmt="%.2f", padding=3, fontsize=8)
    ax.axhline(0, color="black", linewidth=.7)
    ax.set_xticks(range(len(names)), names, rotation=45, ha="right", fontsize=8)
    ax.set_ylabel("IPC change vs PDIP base (%)")
    ax.set_title("11 fixed points: 1M warmup + 10M ROI\nPDIP ignores Return; buffered includes Return" +
                 (" + target encoding" if candidate_encoded else "") +
                 (" (confidence issue gate disabled)" if candidate_issue_all else ""))
    ax.margins(y=.2)
    fig.tight_layout()
    for suffix in ("png", "pdf"):
        fig.savefig(out / f"performance.{suffix}", dpi=180)
    plt.close(fig)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
