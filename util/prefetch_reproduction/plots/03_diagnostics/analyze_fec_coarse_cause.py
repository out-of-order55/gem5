#!/usr/bin/env python3
"""Validate and summarize exclusive FEC attribution; never aggregate partial runs.

Shares are fractions. Each cause share uses its workload/dimension-group total.
Unknown shares describe that same denominator. GeoMean includes zero shares,
leaves raw counts blank, and is undefined if any workload has no group events.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sqlite3
from collections import defaultdict
from pathlib import Path


CAUSES = ("control_flow", "l1i_residency", "prefetch", "itlb_residency",
          "unknown_or_overlap")
ARMS = {"passive": "pdip-monitor", "active": "pdip"}
DIMENSIONS = ("control_region", "blocking_condition", "service_path")
FIELDS = ("arm", "workload", "dimension", "group", "coarse_cause",
          "fec_events", "stall_cycles", "event_share", "stall_cycle_share",
          "unknown_overlap_event_share", "unknown_overlap_stall_cycle_share",
          "group_fec_events", "group_stall_cycles", "group_event_share",
          "group_stall_cycle_share")
REQUIRED = set(DIMENSIONS) | {
    "coarse_cause", "l1i_state", "prefetch_state", "itlb_state",
    "cause_confidence", "control_flow_mode", "redirect_tick", "redirect_pc",
    "redirect_target", "line_fill_tick", "line_removal_tick",
    "prefetch_issue_tick", "prefetch_arrival_tick", "prefetch_use_tick",
    "prefetch_removal_tick", "translation_start_tick", "translation_end_tick",
    "itlb_capacity_eviction_tick", "first_itlb_decode_stall_tick",
    "itlb_decode_stall_cycles", "prefetch_opportunity", "prefetch_source",
    "physical_line", "target_pc", "miss_tick", "refill_tick", "stall_tick",
    "stall_cycles",
}
ERROR_PATTERN = re.compile(
    r"\bfatal\s*:|\bpanic\s*:|Assertion .*failed|assertion failed|"
    r"\bTIMEOUT\b|timed out|terminated by signal|Segmentation fault", re.I)

# The raw state is a demand-miss snapshot. If arrival/use was not observed,
# retain that snapshot separately and make no lifecycle claim in analysis.
VERIFIED_PREFETCH_STATE_SQL = """CASE
    WHEN prefetch_state='prefetch_late' AND NOT (
        prefetch_source IN ('fdip','pdip') AND prefetch_issue_tick>=0
        AND prefetch_issue_tick<=miss_tick AND miss_tick<=prefetch_arrival_tick
        AND prefetch_use_tick=prefetch_arrival_tick)
        THEN 'prefetch_state_unknown'
    WHEN prefetch_state='prefetched_line_evicted' AND NOT (
        prefetch_source IN ('fdip','pdip') AND prefetch_issue_tick>=0
        AND prefetch_issue_tick<=prefetch_arrival_tick
        AND prefetch_arrival_tick<=prefetch_removal_tick
        AND prefetch_removal_tick<=miss_tick
        AND line_fill_tick=prefetch_arrival_tick
        AND line_removal_tick=prefetch_removal_tick AND l1i_state='evicted'
        AND (prefetch_use_tick=-1 OR (prefetch_arrival_tick<=prefetch_use_tick
                                    AND prefetch_use_tick<=prefetch_removal_tick)))
        THEN 'prefetch_state_unknown'
    ELSE prefetch_state END"""


def write_csv(path, rows, fields=None):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields or list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def final_stats(path):
    text = path.read_text()
    section = text.split("---------- Begin Simulation Statistics ----------")[-1]
    values = {}
    for line in section.splitlines():
        parts = line.split()
        if len(parts) >= 2 and not line.startswith(("#", "-")):
            try:
                values[parts[0]] = float(parts[1])
            except ValueError:
                pass
    return values


def expected_points(path, smoke=False):
    if smoke:
        return {"benchbase-noop": 0}
    with path.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    points = {row["workload"]: int(row["sid"]) for row in rows}
    if len(points) != 11 or len(rows) != 11:
        raise ValueError("formal input must contain exactly 11 unique workloads")
    return points


def geomean(values):
    if any(value is None for value in values):
        return None
    if any(value == 0 for value in values):
        return 0.0
    return math.exp(sum(math.log(value) for value in values) / len(values))


def fraction(numerator, denominator):
    return numerator / denominator if denominator else None


def audit_events(conn, arm):
    """Reject causal claims lacking the recorded physical/time-chain evidence."""
    cols = {row[1] for row in conn.execute("PRAGMA table_info(passive_fec_events)")}
    if REQUIRED - cols:
        raise ValueError(f"missing columns: {sorted(REQUIRED - cols)}")
    bad_domain = conn.execute("""
        SELECT COUNT(*) FROM passive_fec_events
        WHERE coarse_cause NOT IN ('control_flow','l1i_residency','prefetch',
                                  'itlb_residency','unknown_or_overlap')
           OR coarse_cause IS NULL OR stall_cycles <= 0
           OR l1i_state NOT IN ('first_fill','evicted','invalidated','resident_unknown')
           OR prefetch_state NOT IN ('no_prefetch','prefetch_ready','prefetch_late',
                    'prefetch_wrong_target','prefetched_line_evicted','prefetch_state_unknown')
           OR itlb_state NOT IN ('itlb_hit','itlb_miss','page_walk',
                    'instruction_page_fault','itlb_state_unknown')
           OR cause_confidence NOT IN ('insufficient_evidence','overlap','temporal_chain')
           OR control_flow_mode NOT IN ('none','direct_direction_change','indirect_target_change')
    """).fetchone()[0]
    if bad_domain:
        raise ValueError(f"{bad_domain} events have invalid attribution/state values")
    temporal = "miss_tick >= 0 AND miss_tick <= stall_tick AND stall_tick <= refill_tick"
    redirect = """redirect_tick >= 0 AND redirect_tick <= translation_start_tick
        AND translation_start_tick <= miss_tick AND (redirect_target & -64)=target_pc
        AND control_flow_mode IN ('direct_direction_change','indirect_target_change')"""
    removed = """line_fill_tick >= 0 AND line_fill_tick <= line_removal_tick
        AND line_removal_tick <= miss_tick AND l1i_state IN ('evicted','invalidated')"""
    prefetched_removed = """prefetch_state='prefetched_line_evicted'
        AND prefetch_issue_tick >= 0 AND prefetch_issue_tick <= prefetch_arrival_tick
        AND prefetch_arrival_tick <= prefetch_removal_tick
        AND prefetch_removal_tick <= miss_tick AND prefetch_use_tick=-1"""
    late = """prefetch_state='prefetch_late' AND prefetch_issue_tick >= 0
        AND prefetch_issue_tick <= miss_tick AND prefetch_arrival_tick >= miss_tick
        AND prefetch_use_tick=prefetch_arrival_tick"""
    translation = """itlb_capacity_eviction_tick >= 0
        AND itlb_capacity_eviction_tick <= translation_start_tick
        AND translation_start_tick <= first_itlb_decode_stall_tick
        AND first_itlb_decode_stall_tick <= translation_end_tick
        AND translation_end_tick <= miss_tick AND itlb_decode_stall_cycles > 0"""
    unused_removed = f"({removed}) AND ({prefetched_removed})"
    candidates = {
        "control_flow": redirect,
        "l1i_residency": f"({removed}) AND NOT ({unused_removed})",
        "prefetch": f"({late}) OR ({unused_removed})",
        "itlb_residency": translation,
    }
    if arm == "passive":
        candidates["prefetch"] = "0"
    candidate_count = " + ".join(f"CASE WHEN ({test}) THEN 1 ELSE 0 END"
                                 for test in candidates.values())
    cause_cases = " ".join(f"WHEN ({test}) THEN '{cause}'"
                           for cause, test in candidates.items())
    computed = f"""CASE WHEN NOT ({temporal}) OR ({candidate_count}) != 1
        THEN 'unknown_or_overlap' ELSE CASE {cause_cases} END END"""
    invalid = conn.execute(f"""SELECT COUNT(*) FROM passive_fec_events
        WHERE coarse_cause != ({computed})""").fetchone()[0]
    if invalid:
        raise ValueError(f"{invalid} events violate exclusive temporal evidence attribution")
    if arm == "passive":
        invalid = conn.execute("""SELECT COUNT(*) FROM passive_fec_events
            WHERE coarse_cause='prefetch' OR prefetch_state!='prefetch_state_unknown'
               OR prefetch_issue_tick!=-1 OR prefetch_arrival_tick!=-1""").fetchone()[0]
        if invalid:
            raise ValueError("monitor-only opportunities were treated as actual coverage")
    counts = conn.execute("SELECT COUNT(*),COALESCE(SUM(stall_cycles),0) "
                          "FROM passive_fec_events").fetchone()
    return counts


def validate_run(run, arm, workload, smoke):
    result = {"arm": arm, "workload": workload, "run_dir": str(run),
              "status": "failed", "errors": ""}
    try:
        log = (run / "gem5.log").read_text(errors="replace")
        if "end of SimPoint interval" not in log:
            raise ValueError("missing end of SimPoint interval")
        if ERROR_PATTERN.search(log):
            raise ValueError("fatal/panic/assert/timeout in gem5.log")
        if not (run / "stats.txt").stat().st_size:
            raise ValueError("empty stats.txt")
        config = json.loads((run / "config.json").read_text())["board"]
        monitor = config["cache_hierarchy"]["l1icaches"][1]["prefetcher"]["prefetchers"][1]
        if monitor["cpu"] != config["processor"]["cores"][1]["core"]["path"]:
            raise ValueError("monitor not attached to configured target core")
        if monitor["monitor_only"] != (arm == "passive") or not monitor["enabled"]:
            raise ValueError("incorrect monitor mode")
        if config["processor"]["cores"][1]["core"]["branchPred"]["btb"]["numEntries"] != 8192:
            raise ValueError("incorrect primary BTB capacity")
        warmup, measurement = (100000, 500000) if smoke else (10000000, 100000000)
        if f"warmup={warmup}, measurement={measurement}" not in log:
            raise ValueError("incorrect instruction intervals")
        stats = final_stats(run / "stats.txt")
        prefix = monitor["path"] + "."
        events, cycles = int(stats[prefix + "finalizedFECs"]), int(stats[prefix + "fecDecodeStallCycles"])
        if int(stats[prefix + "decodeStallCyclesByCause::total"]) != cycles:
            raise ValueError("legacy cause cycles fail closure")
        call, ret = int(stats[prefix + "callEntries"]), int(stats[prefix + "returnEntries"])
        if smoke and (call == 0 or ret == 0):
            raise ValueError("smoke callEntries/returnEntries must be nonzero")
        databases = list(run.glob("pdip-debug.sqlite.core[0-9]*"))
        databases = [db for db in databases if not db.name.endswith(("-wal", "-shm"))]
        if len(databases) != 3:
            raise ValueError(f"expected three core databases, found {len(databases)}")
        for db in databases:
            with sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True) as conn:
                if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ValueError(f"integrity_check failed: {db}")
        db = run / "pdip-debug.sqlite.core1"
        with sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True) as conn:
            observed = audit_events(conn, arm)
        if observed != (events, cycles):
            raise ValueError(f"DB closure {observed} != stats {(events, cycles)}")
        result.update(status="ok", fec_events=events, stall_cycles=cycles,
                      call_entries=call, return_entries=ret, integrity_check="ok",
                      monitor=monitor["path"], db=str(db))
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        result["errors"] = str(error)
    return result


def collect(db):
    counts = defaultdict(lambda: [0, 0])
    evidence = defaultdict(lambda: [0, 0, 0, 0])
    with sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True) as conn:
        for row in conn.execute(f"""SELECT coarse_cause,control_region,blocking_condition,
            service_path,l1i_state,prefetch_state,itlb_state,control_flow_mode,
            cause_confidence,{VERIFIED_PREFETCH_STATE_SQL} AS verified_prefetch_state,
            COUNT(*),SUM(stall_cycles) FROM passive_fec_events
            GROUP BY coarse_cause,control_region,blocking_condition,service_path,
                l1i_state,prefetch_state,itlb_state,control_flow_mode,cause_confidence,
                verified_prefetch_state"""):
            cause, *labels, events, cycles = row
            for dimension, group in [("all", "all"), *zip(DIMENSIONS, labels[:3])]:
                dest = counts[dimension, group, cause]
                dest[0] += events
                dest[1] += cycles
            for dimension, group in zip(
                    ("l1i_state", "prefetch_state_observed", "itlb_state", "control_flow_mode",
                     "cause_confidence", "prefetch_state"),
                    labels[3:]):
                dest = evidence[dimension, group]
                dest[0] += events
                dest[1] += cycles
                if cause == "unknown_or_overlap":
                    dest[2] += events
                    dest[3] += cycles
    return counts, evidence


def rows_for(arm, workload, dimension, group, counts):
    total_events = sum(counts["all", "all", cause][0] for cause in CAUSES)
    total_cycles = sum(counts["all", "all", cause][1] for cause in CAUSES)
    events = sum(counts[dimension, group, cause][0] for cause in CAUSES)
    cycles = sum(counts[dimension, group, cause][1] for cause in CAUSES)
    unknown = counts[dimension, group, "unknown_or_overlap"]
    return [dict(zip(FIELDS, (
        arm, workload, dimension, group, cause, *counts[dimension, group, cause],
        fraction(counts[dimension, group, cause][0], events),
        fraction(counts[dimension, group, cause][1], cycles),
        fraction(unknown[0], events), fraction(unknown[1], cycles), events, cycles,
        fraction(events, total_events), fraction(cycles, total_cycles)))) for cause in CAUSES]


def plot(output, rows, workloads):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter
    colors = ("#4477AA", "#66CCEE", "#228833", "#CCBB44", "#BBBBBB")
    figure, axes = plt.subplots(2, 1, figsize=(14, 10), constrained_layout=True)
    labels = [name.split(".")[0].removeprefix("benchbase-") for name in workloads]
    for axis, arm in zip(axes, ARMS):
        bottom = [0.] * len(workloads)
        for cause, color in zip(CAUSES, colors):
            values = [next(row["stall_cycle_share"] for row in rows
                           if row["arm"] == arm and row["workload"] == workload
                           and row["coarse_cause"] == cause) or 0. for workload in workloads]
            axis.bar(workloads, values, bottom=bottom, color=color, label=cause)
            bottom = [a + b for a, b in zip(bottom, values)]
        axis.set_title(f"{arm}: FEC stall cycles by evidence chain")
        axis.set_ylabel("Stall-cycle share")
        axis.set_ylim(0, 1.02)
        axis.yaxis.set_major_formatter(PercentFormatter(1.0))
        axis.set_xticks(range(len(workloads)))
        axis.set_xticklabels(labels)
        axis.tick_params(axis="x", rotation=30, labelsize=8)
        axis.grid(axis="y", alpha=.2)
    axes[0].legend(ncol=5, fontsize=9, loc="upper center", bbox_to_anchor=(.5, 1.22))
    if "GeoMean" in workloads:
        figure.supxlabel("GeoMean is the geometric mean of each cause share; its segments need not sum to 100%.",
                         fontsize=10)
    for extension in ("png", "pdf"):
        figure.savefig(output / f"fec-coarse-cause-stall-cycles.{extension}", dpi=180)
    plt.close(figure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--quick-points", type=Path, default=Path(
        "results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv"))
    parser.add_argument("--arm", choices=ARMS, action="append")
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    points = expected_points(args.quick_points, args.smoke)
    arms = args.arm or list(ARMS)
    output = args.out or args.root
    output.mkdir(parents=True, exist_ok=True)
    results = [validate_run(args.root / arm / workload / ARMS[arm] / f"simpoint-{sid}",
                            arm, workload, args.smoke)
               for arm in arms for workload, sid in points.items()]
    fields = ("arm", "workload", "run_dir", "status", "errors", "fec_events",
              "stall_cycles", "call_entries", "return_entries", "integrity_check", "monitor", "db")
    write_csv(output / "fec-coarse-cause-verification.csv", results, fields)
    good = sum(row["status"] == "ok" for row in results)
    print(f"validated {good}/{len(results)} workloads", flush=True)
    for row in results:
        if row["status"] != "ok":
            print(f"{row['arm']}/{row['workload']}: {row['errors']}", flush=True)
    if good != len(results):
        print("No aggregate or GeoMean generated: completion gate failed.", flush=True)
        return 1
    if args.check_only:
        return 0
    if set(arms) != set(ARMS):
        parser.error("matched analysis requires both arms; use --check-only for one arm")
    counters, evidence_rows = {}, []
    groups = {dimension: set() for dimension in DIMENSIONS}
    for row in results:
        counts, evidence = collect(Path(row["db"]))
        counters[row["arm"], row["workload"]] = counts
        for dimension, group, _ in counts:
            if dimension in groups:
                groups[dimension].add(group)
        for (dimension, group), (events, cycles, unknown_events, unknown_cycles) in evidence.items():
            evidence_rows.append(dict(arm=row["arm"], workload=row["workload"],
                                      dimension=dimension, group=group,
                                      fec_events=events, stall_cycles=cycles,
                                      event_share=fraction(events, row["fec_events"]),
                                      stall_cycle_share=fraction(cycles, row["stall_cycles"]),
                                      unknown_overlap_event_share=fraction(unknown_events, events),
                                      unknown_overlap_stall_cycle_share=fraction(unknown_cycles, cycles)))
    summary, workload_rows, dimension_rows = [], [], defaultdict(list)
    for arm in arms:
        aggregate = defaultdict(lambda: [0, 0])
        for workload in points:
            for key, values in counters[arm, workload].items():
                aggregate[key][0] += values[0]
                aggregate[key][1] += values[1]
        summary.extend(rows_for(arm, "Aggregate", "all", "all", aggregate))
        for dimension, labels in {"all": {"all"}, **groups}.items():
            target = workload_rows if dimension == "all" else dimension_rows[dimension]
            for group in sorted(labels):
                per_workload = [rows_for(arm, workload, dimension, group, counters[arm, workload])
                                for workload in points]
                target.extend(row for rows in per_workload for row in rows)
                if dimension != "all":
                    target.extend(rows_for(arm, "Aggregate", dimension, group, aggregate))
                if not args.smoke:
                    for index, cause in enumerate(CAUSES):
                        gm = {field: "" for field in FIELDS}
                        gm.update(arm=arm, workload="GeoMean", dimension=dimension,
                                  group=group, coarse_cause=cause)
                        for field in ("event_share", "stall_cycle_share",
                                      "unknown_overlap_event_share", "unknown_overlap_stall_cycle_share",
                                      "group_event_share", "group_stall_cycle_share"):
                            gm[field] = geomean([rows[index][field] for rows in per_workload])
                        target.append(gm)
    write_csv(output / "fec-coarse-cause-summary.csv", summary, FIELDS)
    write_csv(output / "fec-coarse-cause-by-workload.csv", workload_rows, FIELDS)
    for dimension in DIMENSIONS:
        write_csv(output / f"fec-coarse-cause-by-{dimension.replace('_', '-')}.csv",
                  dimension_rows[dimension], FIELDS)
    write_csv(output / "fec-coarse-evidence-by-workload.csv", evidence_rows)
    plot(output, workload_rows, [*points, *([] if args.smoke else ["GeoMean"])])
    for arm in arms:
        rows = [r for r in summary if r["arm"] == arm]
        print(arm, "events=", sum(r["fec_events"] for r in rows),
              "cycles=", sum(r["stall_cycles"] for r in rows),
              "unknown_cycle_share=", rows[-1]["stall_cycle_share"], flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
