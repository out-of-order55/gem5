#!/usr/bin/env python3
"""Reconstruct exclusive control windows without modifying the simulator trace.

The latest local anchor takes precedence over an enclosing call/return, even
when its position exceeds N. Strict mode leaves old direction-mismatch local
anchors unknown: schema v4 cannot distinguish actual taken from not-taken
recovery. Recorded mode is an explicitly labelled diagnostic projection.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import random
import sqlite3
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from analyze_fec_coarse_cause import (
    ARMS, ERROR_PATTERN, expected_points, final_stats, fraction, geomean,
)

NS = (1, 2, 4, 8, 16, 32)
VARIANTS = ("strict", "recorded")
PARTITION = ("call_window", "return_window", "local_window",
             "outside_control_windows", "window_association_unknown")
SCOPES = ("all", *PARTITION, "call_return_window", "control_windows")
COUNTERS = ("visits", "requests", "hits", "misses", "buffer_reuse",
            "unknown_visits", "boundary", "fec_events", "stall_cycles")
METRICS = ("event_share", "stall_cycle_share", "line_visit_share",
           "request_share", "miss_share", "miss_rate",
           "stall_cycles_per_line_visit")
POSITION_SCOPES = ("call_window", "return_window", "local_window")
LABELS = {"call_window": "Call", "return_window": "Return",
          "call_return_window": "Call / return", "local_window": "Local",
          "outside_control_windows": "Outside", "window_association_unknown": "Window unknown"}
COLORS = {"call_window": "#4477AA", "return_window": "#66AADD",
          "call_return_window": "#4477AA", "local_window": "#228833",
          "outside_control_windows": "#BBBBBB", "window_association_unknown": "#CC6677"}


def stamp():
    return datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def zero():
    return {f: 0 for f in COUNTERS}


def add(dest, source):
    for f in COUNTERS:
        dest[f] += source[f]


def anchor(dims, variant):
    kind, gp, lp, g, l, known = dims
    if not known:
        return "window_association_unknown", 0
    if l:
        if variant == "strict" and lp == 2:
            return "window_association_unknown", 0
        return "local_window", l
    if g:
        if kind not in (1, 2):
            raise ValueError("global position without a call/return kind")
        return ("call_window" if kind == 1 else "return_window"), g
    return "outside_control_windows", 0


def scope(dims, variant, n):
    name, position = anchor(dims, variant)
    if name in POSITION_SCOPES and position > n:
        return "outside_control_windows"
    return name


def metrics(values, total):
    return dict(event_share=fraction(values["fec_events"], total["fec_events"]),
                stall_cycle_share=fraction(values["stall_cycles"], total["stall_cycles"]),
                line_visit_share=fraction(values["visits"], total["visits"]),
                request_share=fraction(values["requests"], total["requests"]),
                miss_share=fraction(values["misses"], total["misses"]),
                miss_rate=fraction(values["misses"], values["requests"]),
                stall_cycles_per_line_visit=fraction(values["stall_cycles"], values["visits"]))


def descriptors(paths):
    result = {}
    for path in paths:
        for suffix in ("", "-wal"):
            p = Path(str(path) + suffix)
            if p.exists():
                s = p.stat()
                result[str(p)] = dict(size=s.st_size, mtime_ns=s.st_mtime_ns)
    return result


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def provenance(root, points):
    files = [root / "EXPERIMENT.md", root / "fec-control-line-verification.csv",
             root / "post-completion-review.json", root / "binary-gem5.fast",
             root / "source-used/src/mem/cache/prefetch/fec_line_monitor.cc",
             root / "source-used/src/mem/cache/prefetch/fec_control_window.hh"]
    files += [root / arm / w / ARMS[arm] / f"simpoint-{sid}" / name
              for arm in ARMS for w, sid in points.items()
              for name in ("stats.txt", "config.json", "gem5.log")]
    return {str(p): sha(p) for p in files}


def residual_processes(root, output):
    result = []
    ids = (root.name, output.name)
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit() or int(proc.name) == os.getpid():
            continue
        try:
            argv = (proc / "cmdline").read_bytes().decode(errors="replace").split("\0")
        except OSError:
            continue
        candidates = [Path(a).name for a in argv[:3] if a]
        runner = any(n in ("gem5.fast", "gem5.opt", "binary-gem5.fast",
                           "run_prefetchers.py", "run_fec_control_line_window.py")
                     for n in candidates)
        if runner and any(i in a for i in ids for a in argv):
            result.append(dict(pid=int(proc.name), argv=argv))
    return result


def read_run(root, arm, workload, sid, parent):
    run = root / arm / workload / ARMS[arm] / f"simpoint-{sid}"
    log = (run / "gem5.log").read_text(errors="replace")
    if "end of SimPoint interval" not in log or ERROR_PATTERN.search(log):
        raise ValueError(f"completion marker/error gate failed: {run}")
    if "warmup=10000000, measurement=100000000" not in log:
        raise ValueError(f"incorrect measurement scope: {run}")
    if not (run / "stats.txt").stat().st_size:
        raise ValueError(f"empty stats: {run}")
    board = json.loads((run / "config.json").read_text())["board"]
    monitor = board["cache_hierarchy"]["l1icaches"][1]["prefetcher"]["prefetchers"][1]
    if bool(monitor["monitor_only"]) != (arm == "passive"):
        raise ValueError(f"wrong monitor mode: {run}")
    if board["processor"]["cores"][1]["core"]["branchPred"]["btb"]["numEntries"] != 8192:
        raise ValueError(f"wrong BTB capacity: {run}")
    prior = parent[arm, workload]
    if prior["status"] != "ok" or prior["integrity_check"] != "ok":
        raise ValueError(f"parent integrity/completion gate not accepted: {run}")
    stats = final_stats(run / "stats.txt")
    prefix = monitor["path"] + "."
    events, cycles = [int(stats[prefix + f]) for f in ("finalizedFECs", "fecDecodeStallCycles")]
    if (events, cycles) != (int(prior["fec_events"]), int(prior["stall_cycles"])):
        raise ValueError(f"parent versus current stats mismatch: {run}")
    if int(stats[prefix + "decodeStallCyclesByCause::total"]) != cycles:
        raise ValueError(f"cause cycle closure: {run}")
    db = run / "pdip-debug.sqlite.core1"
    bins = defaultdict(zero)
    with sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True) as conn:
        conn.execute("PRAGMA query_only=ON")
        meta = dict(conn.execute("SELECT key,value FROM line_window_metadata"))
        if tuple(meta.get(k) for k in ("schema_version", "nmax", "block_size")) != ("4", "32", "64"):
            raise ValueError(f"unsupported schema: {run}")
        control_columns = [r[1] for r in conn.execute("PRAGMA table_info(line_window_controls)")]
        counts = conn.execute("""SELECT global_kind,global_prediction,local_prediction,
            global_pos,local_pos,association_known,visits,requests,hits,misses,
            buffer_reuse,unknown,boundary FROM line_window_counts""").fetchall()
        for row in counts:
            dims = tuple(row[:6])
            if dims[3] and dims[4] and dims[3] < dims[4]:
                raise ValueError(f"position chronology invalid: {run}")
            if row[7] != row[8] + row[9]:
                raise ValueError(f"per-bin hit/miss closure: {run}")
            for f, value in zip(COUNTERS[:7], row[6:]):
                bins[dims][f] += value
        # Independent request-owned cycles avoid rescanning the much wider
        # passive_fec_events table; both populations already passed parent gates.
        requests = conn.execute("""SELECT global_kind,global_prediction,local_prediction,
            global_pos,local_pos,association_known,
            COUNT(*),SUM(access_in_roi=1),SUM(observed_stall_cycles>0),
            SUM(observed_stall_cycles),SUM(canonical_stall_cycles),
            SUM(retire_tick<confirm_tick OR canonical_stall_cycles!=observed_stall_cycles
                OR canonical_stall_cycles<0),
            SUM(global_id>0 AND local_id>0 AND global_id>=local_id),
            SUM(association_known=1 AND
                ((global_pos>0 AND global_id<=0) OR (local_pos>0 AND local_id<=0)))
            FROM line_window_requests WHERE confirm_tick>=0 GROUP BY 1,2,3,4,5,6""").fetchall()
    retired, roi_misses, stalled, observed, canonical = [sum(r[i] for r in requests) for i in range(6, 11)]
    if (stalled, observed, canonical) != (events, cycles, cycles):
        raise ValueError(f"independent event/cycle closure: {run}")
    if any(sum(r[i] for r in requests) for i in (11, 12, 13)):
        raise ValueError(f"retirement/anchor identity gate: {run}")
    if retired != int(stats[prefix + "retiredMisses"]) or retired - events != int(stats[prefix + "filteredNoDecodeStall"]):
        raise ValueError(f"retired miss/no-stall closure: {run}")
    request_bins = {}
    for row in requests:
        dims = tuple(row[:6])
        if dims[3] and dims[4] and dims[3] < dims[4]:
            raise ValueError(f"request position chronology invalid: {run}")
        if bins[dims]["misses"] != row[7]:
            raise ValueError(f"independent per-bin ROI miss closure: {run}, {dims}")
        bins[dims]["fec_events"] += row[8]
        bins[dims]["stall_cycles"] += row[9]
        request_bins[dims] = row[7]
    if any(values["misses"] != request_bins.get(dims, 0) for dims, values in bins.items()):
        raise ValueError(f"missing request bin: {run}")
    if roi_misses != sum(v["misses"] for v in bins.values()):
        raise ValueError(f"ROI miss closure: {run}")
    strict_unknown = zero()
    for dims, values in bins.items():
        if anchor(dims, "strict")[0] == "window_association_unknown":
            add(strict_unknown, values)
    digest = hashlib.sha256(json.dumps(sorted((k, v) for k, v in bins.items()), sort_keys=True).encode()).hexdigest()
    audit = dict(arm=arm, workload=workload, status="ok", db=str(db), monitor=monitor["path"],
                 completion_marker="end of SimPoint interval", parent_integrity="inherited_ok_3_core_dbs",
                 independently_observed_fec_events=events, independently_observed_stall_cycles=cycles,
                 confirmed_retired_misses=retired, roi_confirmed_misses=roi_misses,
                 warmup_boundary_retired_misses=retired-roi_misses,
                 strict_window_unknown_events=strict_unknown["fec_events"],
                 strict_window_unknown_cycles=strict_unknown["stall_cycles"],
                 actual_taken_column_available=int("actual_taken" in control_columns),
                 exact_new_window_length_available=0,
                 aggregate_bin_sha256=digest)
    return bins, audit


def generate(datasets, points, ns):
    scope_rows, position_rows = [], []
    for arm in ARMS:
        combined = defaultdict(zero)
        for workload in points:
            for dims, values in datasets[arm, workload].items():
                add(combined[dims], values)
        arm_data = {w: datasets[arm, w] for w in points} | {"Aggregate": combined}
        for variant in VARIANTS:
            for workload, bins in arm_data.items():
                total = zero()
                for values in bins.values():
                    add(total, values)
                if total["requests"] != total["hits"] + total["misses"]:
                    raise ValueError("total hit/miss closure")
                positions = defaultdict(zero)
                for dims, values in bins.items():
                    name, p = anchor(dims, variant)
                    if name in POSITION_SCOPES and 1 <= p <= 32:
                        add(positions[name, p], values)
                for n in ns:
                    grouped = {s: zero() for s in SCOPES}
                    grouped["all"] = total.copy()
                    for dims, values in bins.items():
                        add(grouped[scope(dims, variant, n)], values)
                    for s in ("call_window", "return_window"):
                        add(grouped["call_return_window"], grouped[s])
                    for s in ("call_return_window", "local_window"):
                        add(grouped["control_windows"], grouped[s])
                    for f in COUNTERS:
                        if sum(grouped[s][f] for s in PARTITION) != total[f]:
                            raise ValueError(f"exclusive scope closure: {arm}/{workload}/{variant}/{n}/{f}")
                        for s in POSITION_SCOPES:
                            if sum(positions[s, p][f] for p in range(1, n+1)) != grouped[s][f]:
                                raise ValueError(f"exclusive position closure: {s}/{f}")
                    for s in SCOPES:
                        scope_rows.append(dict(variant=variant, arm=arm, workload=workload, n=n, scope=s,
                                               **grouped[s], **metrics(grouped[s], total)))
                for s in POSITION_SCOPES:
                    for p in range(1, 33):
                        values = positions[s, p]
                        position_rows.append(dict(variant=variant, arm=arm, workload=workload,
                                                  scope=s, line_position=p, **values, **metrics(values, total)))
            for n in ns:
                for s in SCOPES:
                    rows = [r for r in scope_rows if (r["variant"], r["arm"], r["n"], r["scope"]) == (variant, arm, n, s)
                            and r["workload"] in points]
                    if len(rows) != 11:
                        raise ValueError("GeoMean requires all 11 workloads")
                    scope_rows.append(dict(variant=variant, arm=arm, workload="GeoMean", n=n, scope=s,
                                           **{f: "" for f in COUNTERS},
                                           **{m: geomean([r[m] for r in rows]) for m in METRICS}))
            for s in POSITION_SCOPES:
                for p in range(1, 33):
                    rows = [r for r in position_rows if (r["variant"], r["arm"], r["scope"], r["line_position"]) == (variant, arm, s, p)
                            and r["workload"] in points]
                    position_rows.append(dict(variant=variant, arm=arm, workload="GeoMean", scope=s, line_position=p,
                                              **{f: "" for f in COUNTERS},
                                              **{m: geomean([r[m] for r in rows]) for m in METRICS}))
    for rows, keys in ((scope_rows, ("variant", "arm", "n", "scope")),
                       (position_rows, ("variant", "arm", "scope", "line_position"))):
        grouped = defaultdict(list)
        for r in rows:
            grouped[tuple(r[k] for k in keys)].append(r)
        for group in grouped.values():
            aggregate = next(r for r in group if r["workload"] == "Aggregate")
            workloads = [r for r in group if r["workload"] in points]
            if len(workloads) != 11:
                raise ValueError("incomplete Aggregate input")
            if any(aggregate[f] != sum(r[f] for r in workloads) for f in COUNTERS):
                raise ValueError("Aggregate != sum11")
    index = {(r["variant"], r["arm"], r["workload"], r["n"], r["scope"]): r for r in scope_rows}
    for v in VARIANTS:
        for a in ARMS:
            for w in (*points, "Aggregate"):
                for f in COUNTERS:
                    union = [index[v, a, w, n, "control_windows"][f] for n in ns]
                    unknown = [index[v, a, w, n, "window_association_unknown"][f] for n in ns]
                    if union != sorted(union) or len(set(unknown)) != 1:
                        raise ValueError("N monotonicity / unknown invariance")
    return scope_rows, position_rows


def plot(output, scopes, positions, points, ns):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.ticker import PercentFormatter

    names = [*points, "Aggregate"]
    labels = [w.removeprefix("benchbase-").split(".")[0] for w in names]
    si = {(r["variant"], r["arm"], r["workload"], r["n"], r["scope"]): r for r in scopes}
    pi = {(r["variant"], r["arm"], r["workload"], r["scope"], r["line_position"]): r for r in positions}
    artifacts = []

    def save(fig, name):
        for ext in ("png", "pdf"):
            p = output / f"{name}.{ext}"
            fig.savefig(p, dpi=165)
            artifacts.append(p.name)
        plt.close(fig)

    main_groups = ("call_return_window", "local_window", "outside_control_windows", "window_association_unknown")
    for variant in VARIANTS:
        for n in (2, 4, 8):
            if n not in ns:
                continue
            fig, axes = plt.subplots(2, 2, figsize=(20, 9), gridspec_kw={"width_ratios": [4.4, 1.2]}, constrained_layout=True)
            for row, arm in enumerate(ARMS):
                ax, gm = axes[row]
                bottom = np.zeros(len(names))
                for s in main_groups:
                    values = np.array([si[variant, arm, w, n, s]["stall_cycle_share"] for w in names])
                    bars = ax.bar(range(len(names)), values, bottom=bottom, label=LABELS[s], color=COLORS[s])
                    if s == "window_association_unknown":
                        for bar in bars:
                            bar.set_hatch("///")
                    bottom += values
                if not np.allclose(bottom, 1):
                    raise ValueError("plot shares do not sum to 1")
                ax.set_xticks(range(len(names)), labels, rotation=25, ha="right", fontsize=9)
                ax.set_ylim(0, 1.02)
                ax.set_title(f"{arm}: all FEC stall cycles, N={n}")
                ax.set_ylabel("Share of all FEC stall cycles")
                ax.yaxis.set_major_formatter(PercentFormatter(1))
                ax.grid(axis="y", alpha=.18)
                ax.axvline(10.5, color="gray", linestyle=":")
                values = [si[variant, arm, "GeoMean", n, s]["stall_cycle_share"] for s in main_groups]
                gm.bar(range(len(main_groups)), values, color=[COLORS[s] for s in main_groups])
                gm.set_xticks(range(len(main_groups)), [LABELS[s] for s in main_groups], rotation=35, ha="right", fontsize=8)
                gm.set_ylim(0, 1.02)
                gm.yaxis.set_major_formatter(PercentFormatter(1))
                gm.grid(axis="y", alpha=.18)
                gm.set_title("Independent GeoMean\n(not additive)", fontsize=10)
            axes[0, 0].legend(ncol=4, loc="upper center", bbox_to_anchor=(.5, 1.20), fontsize=9)
            title = ("Strict actual-control windows: unresolved direction recovery remains unknown"
                     if variant == "strict" else "Recorded-event projection: direction-recovery anchors included (diagnostic)")
            fig.suptitle(title, fontsize=14)
            fig.supxlabel("Most recent control target only; next control closes the previous window. Target segment = 1. Window association is not root cause.", fontsize=10)
            save(fig, f"{variant}-scope-n{n}")
    for metric, label in (("miss_rate", "Misses / confirmed ROI L1-I demand requests"),
                          ("stall_cycle_share", "Share of all FEC stall cycles")):
        fig, axes = plt.subplots(2, 3, figsize=(19, 10), constrained_layout=True)
        for i, arm in enumerate(ARMS):
            for j, s in enumerate(POSITION_SCOPES):
                ax = axes[i, j]
                values = np.array([[np.nan if pi["strict", arm, w, s, p][metric] is None
                                    else pi["strict", arm, w, s, p][metric]
                                    for p in range(1, 9)] for w in names])
                im = ax.imshow(np.ma.masked_invalid(values), aspect="auto", cmap="YlOrRd", interpolation="nearest", vmin=0)
                ax.set_title(f"{arm}: {LABELS[s]}")
                ax.set_yticks(range(len(names)), labels, fontsize=8)
                ax.set_xticks(range(8), range(1, 9))
                ax.set_xlabel("Dynamic line position after target")
                bar = fig.colorbar(im, ax=ax, shrink=.83)
                bar.ax.yaxis.set_major_formatter(PercentFormatter(1))
        fig.suptitle(f"Strict exclusive windows: {label}")
        fig.supxlabel("Known window associations only; ambiguous direction-recovery intervals remain in the workload unknown totals.")
        save(fig, "strict-position-" + ("miss-rate" if metric == "miss_rate" else "stall-share"))
    fig, axes = plt.subplots(4, 4, figsize=(18, 13), constrained_layout=True)
    for ax, w in zip(axes.flat, [*names, "GeoMean"]):
        for arm, color in zip(ARMS, ("#4477AA", "#CC6677")):
            for variant, style in (("strict", "-"), ("recorded", "--")):
                values = [si[variant, arm, w, n, "control_windows"]["stall_cycle_share"] for n in ns]
                ax.plot(ns, values, "o"+style, label=f"{arm} {variant}", color=color, markersize=4)
        ax.set_title(w.removeprefix("benchbase-"), fontsize=9)
        ax.set_xscale("log", base=2)
        ax.set_xticks(ns, [str(n) for n in ns])
        ax.set_ylim(0, 1.02)
        ax.yaxis.set_major_formatter(PercentFormatter(1))
        ax.grid(alpha=.2)
    for ax in list(axes.flat)[len(names)+1:]:
        ax.set_visible(False)
    axes[0, 0].legend(fontsize=7, loc="lower right")
    fig.supxlabel("N: dynamic 64-byte line segments before the next control")
    fig.supylabel("Share of all FEC stall cycles in confirmed windows")
    save(fig, "n-coverage")
    return artifacts


def self_test():
    assert scope((1, 1, 1, 8, 4, 1), "recorded", 2) == "outside_control_windows"
    assert scope((1, 1, 1, 5, 1, 1), "strict", 8) == "local_window"
    assert scope((1, 1, 2, 5, 1, 1), "strict", 8) == "window_association_unknown"
    assert scope((1, 1, 2, 33, 33, 1), "strict", 2) == "window_association_unknown"
    assert scope((2, 1, 0, 1, 0, 1), "strict", 1) == "return_window"
    assert scope((0, 0, 0, 0, 0, 0), "strict", 8) == "window_association_unknown"
    # Compare against a separate single-anchor window state machine.
    rng = random.Random(103)
    old_g, old_l, old_kind, latest, latest_pos = 0, 0, 0, "outside_control_windows", 0
    checks = 0
    for _ in range(5000):
        event = rng.choice(("call", "return", "local", "visit", "visit", "visit", "reset"))
        if event == "reset":
            old_g = old_l = old_kind = latest_pos = 0
            latest = "outside_control_windows"
        elif event in ("call", "return", "local"):
            latest = {"call": "call_window", "return": "return_window", "local": "local_window"}[event]
            latest_pos = 0
            if event in ("call", "return"):
                old_kind = 1 if event == "call" else 2
                old_g, old_l = 0, 0
            else:
                old_l = 0
            # Target starts a new segment even if it shares the old line.
            event = "visit"
        if event == "visit" and latest != "outside_control_windows":
            latest_pos = min(latest_pos + 1, 33)
            if old_kind:
                old_g = min(old_g + 1, 33)
            if latest == "local_window":
                old_l = min(old_l + 1, 33)
        dims = (old_kind, 1, 1 if old_l else 0, old_g, old_l, 1)
        for n in NS:
            expected = latest if latest_pos <= n else "outside_control_windows"
            assert scope(dims, "strict", n) == expected, (dims, latest, latest_pos, n)
            checks += 1
    print(f"self-test passed: {checks} independent state-machine comparisons plus boundary/unknown cases")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--quick-points", type=Path, default=Path("results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv"))
    parser.add_argument("--n", type=int, nargs="+", choices=NS, default=list(NS))
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=3)
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return 0
    if not args.root or not args.out:
        parser.error("--root and --out are required")
    root, out, ns = args.root.resolve(), args.out.resolve(), sorted(set(args.n))
    if out == root or root in out.parents or out in root.parents:
        parser.error("use a separate output directory")
    if not (out / "EXPERIMENT.md").exists():
        parser.error("create the timestamped EXPERIMENT.md first")
    points = expected_points(args.quick_points)
    parent_rows = list(csv.DictReader((root / "fec-control-line-verification.csv").open()))
    parent = {(r["arm"], r["workload"]): r for r in parent_rows}
    if len(parent_rows) != 22 or set(parent) != {(a, w) for a in ARMS for w in points}:
        raise ValueError("parent must contain exactly the requested 22 accepted inputs")
    residual = residual_processes(root, out)
    if residual:
        raise ValueError(f"input/output still used by a simulator or runner: {residual}")
    databases = [root / a / w / ARMS[a] / f"simpoint-{sid}" / f"pdip-debug.sqlite.core{i}"
                 for a in ARMS for w, sid in points.items() for i in range(3)]
    before = descriptors(databases)
    inputs = provenance(root, points)
    print(f"Read-only reconstruction: {len(parent)} accepted runs; {args.workers} database readers", flush=True)
    datasets, audits = {}, []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(read_run, root, a, w, sid, parent): (a, w)
                   for a in ARMS for w, sid in points.items()}
        for future in as_completed(futures):
            a, w = futures[future]
            bins, audit = future.result()
            datasets[a, w] = bins
            audits.append(audit)
            print(f"validated {len(audits)}/22: {a}/{w}; independent events/cycles and per-bin misses close", flush=True)
    scopes, positions = generate(datasets, points, ns)
    after = descriptors(databases)
    if before != after:
        raise ValueError("input database descriptors changed during analysis")
    if inputs != provenance(root, points):
        raise ValueError("provenance/config/stats/log hashes changed during analysis")
    residual = residual_processes(root, out)
    if residual:
        raise ValueError(f"remaining simulator/runner processes: {residual}")
    if args.check_only:
        print("22/22 inputs and all exclusive scope/position/Aggregate/GeoMean gates passed; no writes")
        return 0
    write_csv(out / "scope-by-workload.csv", scopes)
    write_csv(out / "scope-by-position.csv", positions)
    write_csv(out / "reconstruction-audit.csv", sorted(audits, key=lambda r: (r["arm"], list(points).index(r["workload"]))))
    artifacts = plot(out, scopes, positions, points, ns)
    validation = dict(status="complete", completed_total="22/22", completed_at=stamp(),
                      source=str(root), output=str(out), n_values=ns, workloads=list(points), arms=list(ARMS),
                      input_hashes=inputs, database_descriptors=before, input_descriptors_unchanged=True,
                      analysis_sha256=sha(Path(__file__)), residual_processes=residual,
                      parent_sqlite_integrity="inherited: 66 DBs passed parent integrity gate; not rescanned in this offline analysis",
                      checks=["all completion markers and current configured measurement stats", "independent request-owned event/cycle closure",
                              "per-bin ROI confirmed miss closure", "canonical retirement and anchor-ID chronology",
                              "latest anchor overrides enclosing global", "zero window overlap; exhaustive scope counters",
                              "per-position closure", "Aggregate=sum11", "complete independent GeoMean with zero included",
                              "N-monotone coverage; unknown population invariant", "input descriptors and provenance hashes unchanged"],
                      limitations=["strict mode leaves local prediction=2 intervals unknown: actual_taken was not stored per control",
                                   "recorded mode includes direction-recovery anchors and is only a diagnostic projection",
                                   "exact new window length/truncation histogram is unavailable from aggregate hit/visit records",
                                   "window association unknown is separate from root-cause unknown_or_overlap",
                                   "request counters exclude pre-ROI accesses; FEC includes inherited warmup-boundary retired misses",
                                   "window membership is association, not causality; no IPC or prefetch usefulness claim"],
                      scope_rows=len(scopes), position_rows=len(positions), artifacts=artifacts)
    (out / "validation.json").write_text(json.dumps(validation, indent=2) + "\n")
    print(f"Saved {len(artifacts)} figures and all 22 workload inputs to {out}", flush=True)
    for variant in VARIANTS:
        for arm in ARMS:
            for n in (2, 4, 8):
                rows = {r["scope"]: r for r in scopes if (r["variant"], r["arm"], r["workload"], r["n"]) == (variant, arm, "Aggregate", n)}
                print(variant, arm, n, {s: round(100*rows[s]["stall_cycle_share"], 3)
                                       for s in ("call_return_window", "local_window", "outside_control_windows", "window_association_unknown")})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
