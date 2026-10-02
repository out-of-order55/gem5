#!/usr/bin/env python3
"""Validate matched runs and analyze dynamic cache-line control windows.

Distances count fetched byte-line segments confirmed on the correct path.
Aggregate shares divide summed cycles; GeoMean is a separate auxiliary result.
No aggregate is generated until every requested workload in both arms passes.
"""
from __future__ import annotations

import argparse
import csv
import json
import sqlite3
from collections import defaultdict
from pathlib import Path

from analyze_fec_coarse_cause import (
    ARMS, VERIFIED_PREFETCH_STATE_SQL, expected_points, fraction, geomean,
    validate_run, write_csv, final_stats,
)

NS = (1, 2, 4, 8, 16, 32)
GROUPS = ("global_only", "local_only", "global_and_local",
          "outside_windows", "association_unknown")
LABELS = ("Global only", "Local only", "Global + local",
          "Outside windows", "Association unknown")
SIZES = ("visits", "requests", "hits", "misses", "buffer_reuse", "unknown", "boundary")


def group_for(g, l, known, n):
    if not known:
        return "association_unknown"
    global_window, local_window = 0 < g <= n, 0 < l <= n
    if global_window and local_window:
        return "global_and_local"
    if global_window:
        return "global_only"
    if local_window:
        return "local_only"
    return "outside_windows"


def readonly(db):
    return sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)


def validate_target_continuity(conn):
    # Addresses are serialized as signed int64. Kernel addresses are negative;
    # only the explicit -1 sentinel denotes an unobserved target.
    observed, unknown, negative, mismatches = conn.execute("""SELECT
        COALESCE(SUM(observed_target!=-1),0),
        COALESCE(SUM(observed_target=-1),0),
        COALESCE(SUM(observed_target<-1),0),
        COALESCE(SUM(observed_target!=-1 AND
            (target_matched!=1 OR target!=observed_target OR
             (observed_target_line!=-1 AND
              observed_target_line!=(observed_target & -64)))),0)
        FROM line_window_controls WHERE confirm_tick>=0""").fetchone()
    if mismatches:
        raise ValueError(f"{mismatches} dynamic target continuity mismatches")
    return dict(target_observed_controls=observed, target_unknown_controls=unknown,
                target_negative_address_controls=negative,
                target_continuity_mismatches=mismatches)


def validate_cross_line_sources(conn):
    sources, bad = conn.execute("""SELECT COUNT(*),COALESCE(SUM(
        first_request_id<=0 OR second_request_id<=0 OR
        first_request_id=second_request_id OR
        first_virtual_line!=(macro_pc & -64) OR
        second_virtual_line!=first_virtual_line+64 OR
        (first_physical_line & 63)!=0 OR (second_physical_line & 63)!=0),0)
        FROM line_window_cross_line_sources""").fetchone()
    if bad:
        raise ValueError(f"{bad} invalid cross-line byte sources")
    return dict(cross_line_sources=sources, cross_line_source_mismatches=bad)


def validate_request_lifetime(conn, fec_events, stall_cycles, retired=None, no_stall=None):
    """Audit every confirmed miss independently of the FEC event table."""
    bad = conn.execute("""SELECT COUNT(*) FROM line_window_requests
        WHERE confirm_tick>=0 AND (retire_tick<confirm_tick OR
            canonical_stall_cycles!=observed_stall_cycles OR canonical_stall_cycles<0)""").fetchone()[0]
    if bad:
        raise ValueError(f"{bad} confirmed demand misses lack complete canonical retirement")
    confirmed, stalled, observed_cycles, unstalled, boundary = conn.execute("""SELECT
        COUNT(*),COALESCE(SUM(observed_stall_cycles>0),0),
        COALESCE(SUM(observed_stall_cycles),0),COALESCE(SUM(observed_stall_cycles=0),0),
        COALESCE(SUM(access_in_roi=0),0)
        FROM line_window_requests WHERE confirm_tick>=0""").fetchone()
    if (stalled, observed_cycles) != (fec_events, stall_cycles):
        raise ValueError("independently observed correct-path miss/stall totals do not close")
    bad = conn.execute("""SELECT COUNT(*) FROM line_window_requests r
        LEFT JOIN line_window_fec_events w ON r.request_id=w.request_id
        LEFT JOIN passive_fec_events e ON e.id=w.fec_event_id
        WHERE r.confirm_tick>=0 AND
          ((r.observed_stall_cycles>0 AND
              (e.id IS NULL OR e.stall_cycles!=r.observed_stall_cycles)) OR
           (r.observed_stall_cycles=0 AND w.fec_event_id IS NOT NULL))""").fetchone()[0]
    if bad:
        raise ValueError(f"{bad} per-request FEC stall/retirement mismatches")
    if retired is not None and (confirmed, unstalled) != (retired, no_stall):
        raise ValueError("all confirmed misses do not match retiredMisses/filteredNoDecodeStall")
    return dict(confirmed_retired_misses=confirmed, confirmed_no_stall_misses=unstalled,
                independently_observed_fec_events=stalled,
                independently_observed_stall_cycles=observed_cycles,
                warmup_boundary_retired_misses=boundary)


def validate_window(result):
    if result["status"] != "ok":
        return result
    try:
        with readonly(Path(result["db"])) as conn:
            meta = dict(conn.execute("SELECT key,value FROM line_window_metadata"))
            if (meta.get("schema_version"), meta.get("nmax"), meta.get("block_size")) != ("4", "32", "64"):
                raise ValueError(f"unsupported line-window metadata: {meta}")
            rows, cycles, missing = conn.execute("""
                SELECT COUNT(*),COALESCE(SUM(e.stall_cycles),0),
                       SUM(w.fec_event_id IS NULL)
                FROM passive_fec_events e LEFT JOIN line_window_fec_events w
                    ON e.id=w.fec_event_id
            """).fetchone()
            new_rows = conn.execute("SELECT COUNT(*) FROM line_window_fec_events").fetchone()[0]
            if missing or (rows, cycles) != (result["fec_events"], result["stall_cycles"]) or new_rows != rows:
                raise ValueError("line-window FEC event/cycle closure failed")
            bad = conn.execute("""SELECT COUNT(*) FROM line_window_fec_events w
                JOIN passive_fec_events e ON e.id=w.fec_event_id
                WHERE w.global_pos NOT BETWEEN 0 AND 33 OR w.local_pos NOT BETWEEN 0 AND 33
                  OR w.association_known NOT IN (0,1) OR w.physical_line!=e.physical_line
                  OR (w.association_known=1 AND (w.request_id<=0 OR w.line_visit_id<=0
                       OR w.request_access_tick!=e.miss_tick
                       OR w.request_access_tick>w.response_tick
                       OR w.response_tick<0))""").fetchone()[0]
            if bad:
                raise ValueError(f"{bad} invalid request/line associations")
            result.update(validate_target_continuity(conn))
            result.update(validate_cross_line_sources(conn))
            duplicate = conn.execute("""SELECT COUNT(*) FROM (SELECT request_id
                FROM line_window_fec_events WHERE request_id>0
                GROUP BY request_id HAVING COUNT(*)>1)""").fetchone()[0]
            if duplicate:
                raise ValueError(f"{duplicate} demand requests finalized multiple FEC events")
            if conn.execute("SELECT COUNT(*) FROM line_window_counts WHERE requests!=hits+misses").fetchone()[0]:
                raise ValueError("correct-path request hit/miss denominators do not close")
            visits, requests, hits, misses = conn.execute("""SELECT
                COALESCE(SUM(visits),0),COALESCE(SUM(requests),0),
                COALESCE(SUM(hits),0),COALESCE(SUM(misses),0) FROM line_window_counts""").fetchone()
            if not visits or not requests or not hits or not misses:
                raise ValueError("line visits, requests, hits and misses must all be observed")
            request_misses = conn.execute("SELECT COUNT(*) FROM line_window_requests WHERE access_in_roi=1").fetchone()[0]
            all_misses = conn.execute("SELECT COALESCE(SUM(misses),0) FROM line_window_lines").fetchone()[0]
            if request_misses != all_misses or requests > conn.execute(
                    "SELECT COALESCE(SUM(requests),0) FROM line_window_lines").fetchone()[0]:
                raise ValueError("all-demand physical-line counters do not close")
            confirmed_roi = conn.execute("SELECT COUNT(*) FROM line_window_requests WHERE confirm_tick>=0 AND access_in_roi=1").fetchone()[0]
            if confirmed_roi != misses:
                raise ValueError("correct-path miss denominator does not match confirmed ROI requests")
            stats = final_stats(Path(result["run_dir"]) / "stats.txt")
            prefix = result["monitor"] + "."
            result.update(validate_request_lifetime(conn, rows, cycles,
                int(stats[prefix+"retiredMisses"]), int(stats[prefix+"filteredNoDecodeStall"])))
            known = conn.execute("SELECT COUNT(*) FROM line_window_fec_events WHERE association_known=1").fetchone()[0]
            result.update(line_visits=visits, correct_path_requests=requests,
                          correct_path_misses=misses, known_events=known,
                association_unknown_events=rows-known,
                          association_unknown_event_share=fraction(rows-known, rows))
    except (sqlite3.Error, ValueError, OSError) as error:
        result.update(status="failed", errors=str(error))
    return result


def collect(db):
    with readonly(db) as conn:
        events = list(conn.execute(f"""SELECT w.global_pos,w.local_pos,w.association_known,
            w.global_kind,w.global_prediction,w.local_prediction,e.l1i_state,
            {VERIFIED_PREFETCH_STATE_SQL},e.itlb_state,e.service_path,e.coarse_cause,
            CASE WHEN w.reuse_distance<0 THEN 'unobserved'
                 WHEN w.reuse_distance=0 THEN '0' WHEN w.reuse_distance<=31 THEN '1-31'
                 WHEN w.reuse_distance<=127 THEN '32-127' WHEN w.reuse_distance<=511 THEN '128-511'
                 WHEN w.reuse_distance<=2047 THEN '512-2047' ELSE '2048+' END,
            CASE WHEN w.resident_uses_before_access=0 THEN '0'
                 WHEN w.resident_uses_before_access=1 THEN '1'
                 WHEN w.resident_uses_before_access<=3 THEN '2-3'
                 WHEN w.resident_uses_before_access<=7 THEN '4-7' ELSE '8+' END,
            COUNT(*),SUM(e.stall_cycles)
            FROM line_window_fec_events w JOIN passive_fec_events e ON e.id=w.fec_event_id
            GROUP BY 1,2,3,4,5,6,7,8,9,10,11,12,13"""))
        counts = list(conn.execute("""SELECT global_kind,global_prediction,local_prediction,
            global_pos,local_pos,visits,requests,hits,misses,buffer_reuse,unknown,boundary,association_known
            FROM line_window_counts"""))
        controls = list(conn.execute("""SELECT kind,prediction,close_reason,lines,COUNT(*)
            FROM line_window_controls WHERE confirm_tick>=CAST((SELECT value
            FROM line_window_metadata WHERE key='roi_start_tick') AS INTEGER)
            GROUP BY 1,2,3,4"""))
        physical = list(conn.execute("SELECT * FROM line_window_lines"))
        reuse_misses = list(conn.execute("""SELECT global_pos,local_pos,
            CASE WHEN residency_state=2 THEN 'evicted' WHEN residency_state=3 THEN 'invalidated'
                 WHEN residency_state=1 THEN 'first_observed' ELSE 'unknown' END,
            CASE WHEN reuse_distance<0 THEN 'unobserved'
                 WHEN reuse_distance=0 THEN '0' WHEN reuse_distance<=31 THEN '1-31'
                 WHEN reuse_distance<=127 THEN '32-127' WHEN reuse_distance<=511 THEN '128-511'
                 WHEN reuse_distance<=2047 THEN '512-2047' ELSE '2048+' END,
            CASE WHEN resident_uses_before_access=0 THEN '0'
                 WHEN resident_uses_before_access=1 THEN '1'
                 WHEN resident_uses_before_access<=3 THEN '2-3'
                 WHEN resident_uses_before_access<=7 THEN '4-7' ELSE '8+' END,
            association_known,COUNT(*) FROM line_window_requests
            WHERE confirm_tick>=0 AND access_in_roi=1 GROUP BY 1,2,3,4,5,6"""))
    return dict(events=events, counts=counts, controls=controls, physical=physical,
                reuse_misses=reuse_misses)


def make_rows(arm, workload, data):
    breakdown, positions, evidence, reuse = [], [], [], []
    total_events = sum(row[-2] for row in data["events"])
    total_cycles = sum(row[-1] for row in data["events"])
    for n in NS:
        grouped = {group: defaultdict(int) for group in GROUPS}
        ev = defaultdict(lambda: [0, 0])
        rd = defaultdict(lambda: [0, 0, 0])
        for row in data["events"]:
            g, l, known, kind, gp, lp, l1i, pf, itlb, service, coarse, distance, uses, events, cycles = row
            group = group_for(g, l, known, n)
            grouped[group]["fec_events"] += events
            grouped[group]["stall_cycles"] += cycles
            if coarse == "unknown_or_overlap":
                grouped[group]["legacy_coarse_unknown_cycles"] += cycles
            for dimension, value in (("l1i_state", l1i), ("prefetch_state_verified", pf),
                                     ("itlb_state", itlb), ("service_path", service),
                                     ("reuse_distance", distance), ("resident_demand_uses", uses),
                                     ("global_prediction", str(gp)), ("local_prediction", str(lp))):
                dest = ev[group, dimension, value]
                dest[0] += events
                dest[1] += cycles
            rd[group, l1i if l1i in ("evicted", "invalidated") else "unknown", distance, uses][1] += events
            rd[group, l1i if l1i in ("evicted", "invalidated") else "unknown", distance, uses][2] += cycles
        for kind, gp, lp, g, l, *values in data["counts"]:
            group = group_for(g, l, values[len(SIZES)], n)
            for size, value in zip(SIZES, values):
                grouped[group][size] += value
        for g, l, state, distance, uses, known, misses in data["reuse_misses"]:
            state = state if state in ("evicted", "invalidated") else "unknown"
            rd[group_for(g, l, known, n), state, distance, uses][0] += misses
        for group, values in grouped.items():
            breakdown.append(dict(arm=arm, workload=workload, n=n, group=group,
                **{key: values[key] for key in ("fec_events", "stall_cycles", *SIZES)},
                event_share=fraction(values["fec_events"], total_events),
                stall_cycle_share=fraction(values["stall_cycles"], total_cycles),
                miss_rate=fraction(values["misses"], values["requests"]),
                fec_events_per_line_visit=fraction(values["fec_events"], values["visits"]),
                stall_cycles_per_line_visit=fraction(values["stall_cycles"], values["visits"]),
                legacy_coarse_unknown_stall_cycles=values["legacy_coarse_unknown_cycles"],
                total_fec_events=total_events, total_stall_cycles=total_cycles))
        for (group, dimension, value), (events, cycles) in ev.items():
            evidence.append(dict(arm=arm, workload=workload, n=n, group=group,
                dimension=dimension, value=value, fec_events=events, stall_cycles=cycles,
                event_share=fraction(events, total_events), stall_cycle_share=fraction(cycles, total_cycles)))
        for (group, state, distance, uses), (misses, events, cycles) in rd.items():
            reuse.append(dict(arm=arm, workload=workload, n=n, group=group,
                residency_state=state, reuse_distance=distance, resident_demand_uses=uses,
                correct_path_misses=misses,
                fec_events=events, stall_cycles=cycles,
                fec_events_per_miss=fraction(events, misses)))
    # Position distributions retain global call/return and the local window.
    bins = defaultdict(lambda: defaultdict(int))
    for kind, gp, lp, g, l, *values in data["counts"]:
        if not values[len(SIZES)]:
            continue
        for scope, position in (("global_call" if kind == 1 else "global_return", g), ("local", l)):
            if not 1 <= position <= 32 or (scope.startswith("global") and kind not in (1, 2)):
                continue
            for size, value in zip(SIZES, values):
                bins[scope, position][size] += value
    for row in data["events"]:
        g, l, known, kind = row[:4]
        if not known:
            continue
        for scope, position in (("global_call" if kind == 1 else "global_return", g), ("local", l)):
            if not 1 <= position <= 32 or (scope.startswith("global") and kind not in (1, 2)):
                continue
            bins[scope, position]["fec_events"] += row[-2]
            bins[scope, position]["stall_cycles"] += row[-1]
    for scope in ("global_call", "global_return", "local"):
        for position in range(1, 33):
            values = bins[scope, position]
            positions.append(dict(arm=arm, workload=workload, scope=scope, line_position=position,
                **{key: values[key] for key in (*SIZES, "fec_events", "stall_cycles")},
                miss_rate=fraction(values["misses"], values["requests"]),
                fec_events_per_line_visit=fraction(values["fec_events"], values["visits"]),
                stall_cycles_per_line_visit=fraction(values["stall_cycles"], values["visits"])))
    return breakdown, positions, evidence, reuse


def plot(out, breakdown, positions, workloads, geo, reuse_rows):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.ticker import PercentFormatter
    colors = ("#4477AA", "#228833", "#66CCEE", "#BBBBBB", "#CC6677")
    names = [*workloads, "Aggregate"]
    short = [name.split(".")[0].replace("benchbase-", "") for name in names]
    index = {(r["arm"], r["workload"], r["n"], r["group"]): r for r in breakdown}
    def save(fig, name):
        for ext in ("png", "pdf"):
            fig.savefig(out / f"{name}.{ext}", dpi=180)
        plt.close(fig)
    for n in NS:
        fig, axes = plt.subplots(2, 1, figsize=(15, 9), constrained_layout=True)
        for ax, arm in zip(axes, ARMS):
            bottom = np.zeros(len(names))
            for group, label, color in zip(GROUPS, LABELS, colors):
                values = np.array([index[arm, w, n, group]["stall_cycle_share"] or 0 for w in names])
                ax.bar(range(len(names)), values, bottom=bottom, color=color, label=label)
                bottom += values
            ax.set(title=f"{arm}: target first {n} dynamic cache-line segments", ylabel="FEC stall-cycle share")
            ax.set_xticks(range(len(names)))
            ax.set_xticklabels(short, rotation=25, ha="right", fontsize=9)
            ax.yaxis.set_major_formatter(PercentFormatter(1))
            ax.set_ylim(0, 1.02)
            ax.grid(axis="y", alpha=.2)
        axes[0].legend(ncol=5, loc="upper center", bbox_to_anchor=(.5, 1.2), fontsize=9)
        save(fig, f"fec-control-line-breakdown-n{n}")
    # All 11 workloads and the ratio of summed cycles, with separate GeoMean.
    fig, axes = plt.subplots(3, 4, figsize=(17, 11), constrained_layout=True)
    for ax, workload in zip(axes.flat, names):
        for arm, color in zip(ARMS, ("#4477AA", "#CC6677")):
            values = [sum(index[arm, workload, n, group]["stall_cycle_share"] or 0
                          for group in GROUPS[:3]) for n in NS]
            ax.plot(NS, values, "o-", color=color, label=arm)
        ax.set_title(workload.replace("benchbase-", ""), fontsize=9)
        ax.set_xscale("log", base=2)
        ax.set_xticks(NS, [str(n) for n in NS])
        ax.set_ylim(0, 1)
        ax.yaxis.set_major_formatter(PercentFormatter(1))
        ax.grid(alpha=.2)
    axes[0, 0].legend(fontsize=8)
    fig.supxlabel("N: dynamic cache-line segments after actual target")
    fig.supylabel("Share of all FEC stall cycles in global or local windows")
    save(fig, "fec-control-line-n-coverage")
    pi = {(r["arm"], r["workload"], r["scope"], r["line_position"]): r for r in positions}
    for metric, label in (("miss_rate", "Misses / actual L1-I demand requests"),
                          ("stall_cycles_per_line_visit", "FEC stall cycles / dynamic line visit")):
        fig, axes = plt.subplots(2, 3, figsize=(18, 10), constrained_layout=True)
        for row, arm in enumerate(ARMS):
            for col, scope in enumerate(("global_call", "global_return", "local")):
                values = np.array([[pi[arm, w, scope, p][metric] if pi[arm, w, scope, p][metric] is not None
                                    else np.nan for p in range(1, 33)] for w in names])
                ax = axes[row, col]
                im = ax.imshow(np.ma.masked_invalid(values), aspect="auto", interpolation="nearest", cmap="YlOrRd")
                ax.set_title(f"{arm}: {scope}")
                ax.set_yticks(range(len(names)), short, fontsize=8)
                ax.set_xticks((0, 3, 7, 15, 23, 31), (1, 4, 8, 16, 24, 32))
                ax.set_xlabel("Dynamic line position after target")
                fig.colorbar(im, ax=ax, shrink=.8)
        fig.suptitle(label)
        save(fig, f"fec-control-line-position-{metric.replace('_', '-')}")
    fig, ax = plt.subplots(figsize=(8, 5), constrained_layout=True)
    for arm in ARMS:
        values = [next(r["control_union_stall_cycle_share"] for r in geo if r["arm"] == arm and r["n"] == n) for n in NS]
        ax.plot(NS, values, "o-", label=arm)
    ax.set_xscale("log", base=2)
    ax.set_xticks(NS, [str(n) for n in NS])
    ax.yaxis.set_major_formatter(PercentFormatter(1))
    ax.set(xlabel="N", ylabel="GeoMean of per-workload union stall-cycle share",
           title="Auxiliary GeoMean; independent of Aggregate")
    ax.legend()
    save(fig, "fec-control-line-geomean")
    for dimension, bins, xlabel in (
        ("reuse_distance", ("unobserved", "0", "1-31", "32-127", "128-511", "512-2047", "2048+"),
         "Distinct physical lines between actual demand requests"),
        ("resident_demand_uses", ("0", "1", "2-3", "4-7", "8+"),
         "Actual demand uses in the preceding residency")):
        totals = defaultdict(lambda: [0, 0])
        for r in reuse_rows:
            if r["n"] == 8 and r["residency_state"] == "evicted":
                v = totals[r["arm"], r["workload"], r[dimension]]
                v[0] += r["correct_path_misses"]
                v[1] += r["fec_events"]
        fig, axes = plt.subplots(3, 4, figsize=(17, 11), constrained_layout=True)
        for ax, workload in zip(axes.flat, names):
            for arm, color in zip(ARMS, ("#4477AA", "#CC6677")):
                values = [fraction(totals[arm, workload, b][1], totals[arm, workload, b][0]) for b in bins]
                ax.plot(range(len(bins)), [np.nan if v is None else v for v in values], "o-", color=color, label=arm)
            ax.set_title(workload.replace("benchbase-", ""), fontsize=9)
            ax.set_xticks(range(len(bins)), bins, rotation=30, fontsize=8)
            ax.yaxis.set_major_formatter(PercentFormatter(1))
            ax.grid(alpha=.2)
        axes[0, 0].legend(fontsize=8)
        fig.supxlabel(xlabel)
        fig.supylabel("FEC events / correct-path demand misses of evicted lines")
        save(fig, f"fec-control-line-evicted-{dimension.replace('_', '-')}-fec-rate")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--quick-points", type=Path, default=Path(
        "results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv"))
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--arm", action="append", choices=ARMS)
    args = parser.parse_args()
    points = expected_points(args.quick_points, args.smoke)
    output = args.out or args.root
    output.mkdir(parents=True, exist_ok=True)
    results = [validate_window(validate_run(args.root / arm / workload / ARMS[arm] / f"simpoint-{sid}",
                                            arm, workload, args.smoke))
               for arm in (args.arm or ARMS) for workload, sid in points.items()]
    fields = tuple(dict.fromkeys(key for r in results for key in r))
    write_csv(output / "fec-control-line-verification.csv", results, fields)
    good = sum(r["status"] == "ok" for r in results)
    print(f"validated {good}/{len(results)} workloads", flush=True)
    for r in results:
        if r["status"] != "ok":
            print(f"{r['arm']}/{r['workload']}: {r['errors']}", flush=True)
    if good != len(results):
        print("Completion gate failed; no Aggregate or GeoMean generated.")
        return 1
    if args.check_only:
        return 0
    if args.arm and set(args.arm) != set(ARMS):
        parser.error("matched analysis requires both arms")
    datasets = {(r["arm"], r["workload"]): collect(Path(r["db"])) for r in results}
    breakdown, positions, evidence, reuse_rows, physical, controls = [], [], [], [], [], []
    geo = []
    for arm in ARMS:
        combined = {key: [] for key in ("events", "counts", "controls", "physical", "reuse_misses")}
        for workload in points:
            data = datasets[arm, workload]
            for key in combined:
                combined[key].extend(data[key])
            b, p, e, rd = make_rows(arm, workload, data)
            breakdown.extend(b); positions.extend(p); evidence.extend(e); reuse_rows.extend(rd)
            for line, visits, requests, hits, misses, fills, evictions, invalidations in data["physical"]:
                physical.append(dict(arm=arm, workload=workload, physical_line=line,
                    correct_path_visits=visits, all_demand_requests=requests,
                    all_demand_hits=hits, all_demand_misses=misses,
                    fills=fills, evictions=evictions, invalidations=invalidations))
            for kind, prediction, reason, length, count in data["controls"]:
                controls.append(dict(arm=arm, workload=workload, kind=kind, prediction=prediction,
                    close_reason=reason, line_length=length, windows=count))
        b, p, e, rd = make_rows(arm, "Aggregate", combined)
        breakdown.extend(b); positions.extend(p); evidence.extend(e); reuse_rows.extend(rd)
        for n in NS:
            metrics = defaultdict(list)
            for workload in points:
                rows = [r for r in breakdown if r["arm"] == arm and r["workload"] == workload and r["n"] == n]
                control_rows = [r for r in rows if r["group"] in GROUPS[:3]]
                metrics["control_union_stall_cycle_share"].append(fraction(
                    sum(r["stall_cycles"] for r in control_rows), rows[0]["total_stall_cycles"]))
                metrics["control_union_event_share"].append(fraction(
                    sum(r["fec_events"] for r in control_rows), rows[0]["total_fec_events"]))
                metrics["window_miss_rate"].append(fraction(
                    sum(r["misses"] for r in control_rows), sum(r["requests"] for r in control_rows)))
                metrics["window_stall_cycles_per_line_visit"].append(fraction(
                    sum(r["stall_cycles"] for r in control_rows), sum(r["visits"] for r in control_rows)))
                for r in rows:
                    metrics[r["group"] + "_stall_cycle_share"].append(r["stall_cycle_share"])
            geo.append(dict(arm=arm, workload="GeoMean", n=n,
                **{metric: geomean(values) for metric, values in metrics.items()},
                zero_policy="include_zero", undefined_policy="undefined_if_any_denominator_zero"))
    for name, rows in (("by-workload", breakdown), ("by-position", positions),
                       ("by-evidence", evidence), ("by-reuse-distance", reuse_rows),
                       ("physical-lines", physical), ("window-truncation", controls), ("geomean", geo)):
        write_csv(output / f"fec-control-line-{name}.csv", rows)
    plot(output, breakdown, positions, list(points), geo, reuse_rows)
    metadata = dict(n_values=NS, workloads=list(points), arms=list(ARMS),
        main_aggregation="sum group stall cycles / sum all FEC stall cycles",
        distance="dynamic correct-path fetched byte-line segments; target segment is 1",
        cache_line_bytes=64, event_attribution="first correct-path use of stable demand request",
        physical_line_request_counters="all actual demands including unconfirmed speculative requests",
        window_request_counters="unique demand requests confirmed on correct path, ROI accesses only",
        boundary="warmup histories/anchors retained; initial ROI visit fragments counted separately",
        evidence_limits="window membership is association; prefetch snapshots require lifecycle checks",
        verification=results)
    (output / "fec-control-line-metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    print(f"Saved matched analysis and PNG/PDF figures to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
