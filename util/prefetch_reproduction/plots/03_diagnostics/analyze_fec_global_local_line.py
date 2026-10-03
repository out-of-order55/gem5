#!/usr/bin/env python3
"""Separate global call/return and local FEC line-window associations.

Read only verified derived CSVs, never the simulator databases. G and L overlap;
their independent scope statistics must not be added. Counts are summed for
Aggregate. GeoMean includes all workloads, keeps zero ratios, leaves counts
blank, and is undefined if any workload lacks a metric's denominator.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from analyze_fec_coarse_cause import fraction, geomean, write_csv
from finalize_fec_control_line_window import GROUPS, NS, audit

COUNTS = ("fec_events", "stall_cycles", "visits", "requests", "hits", "misses",
          "buffer_reuse", "unknown", "boundary")
SCOPES = ("global", "global_call", "global_return", "local")
RELATIONS = {
    "global": ("global_only", "global_and_local"),
    "local": ("local_only", "global_and_local"),
    "union": GROUPS[:3],
    "global_only": ("global_only",),
    "local_only": ("local_only",),
    "overlap": ("global_and_local",),
    "outside_windows": ("outside_windows",),
    "association_unknown": ("association_unknown",),
}
DIMENSIONS = ("l1i_state", "prefetch_state_verified", "itlb_state", "service_path",
              "reuse_distance", "resident_demand_uses", "global_prediction", "local_prediction")
INPUTS = ("fec-control-line-by-workload.csv", "fec-control-line-by-position.csv",
          "fec-control-line-by-evidence.csv", "fec-control-line-geomean.csv",
          "fec-control-line-verification.csv", "fec-control-line-metadata.json",
          "run-status.json")
METRICS = ("event_share", "stall_cycle_share", "request_share", "line_visit_share",
           "miss_rate", "fec_events_per_line_visit", "stall_cycles_per_line_visit",
           "stall_cycles_per_request", "cycles_per_fec", "stall_share_over_request_share",
           "miss_rate_relative_to_all")
POSITION_METRICS = METRICS + ("within_first_32_stall_share", "within_first_n_stall_share")
COLORS = {"global": "#4477AA", "global_call": "#4477AA", "global_return": "#EEAA33",
          "local": "#228833", "overlap": "#AA3377"}
LABELS = {"global": "Global (call + return)", "global_call": "Call",
          "global_return": "Return", "local": "Local", "overlap": "G / L overlap"}


def read_rows(path):
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def hashes(root):
    return {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in INPUTS}


def counts(rows):
    return {field: sum(int(row[field]) for row in rows) for field in COUNTS}


def equal_counts(left, right, context):
    for field in COUNTS:
        if left[field] != right[field]:
            raise ValueError(f"{context}: {field}: {left[field]} != {right[field]}")


def metrics(row, total):
    row.update({f"total_{field}": total[field] for field in COUNTS})
    row.update(event_share=fraction(row["fec_events"], total["fec_events"]),
               stall_cycle_share=fraction(row["stall_cycles"], total["stall_cycles"]),
               request_share=fraction(row["requests"], total["requests"]),
               line_visit_share=fraction(row["visits"], total["visits"]),
               miss_rate=fraction(row["misses"], row["requests"]),
               fec_events_per_line_visit=fraction(row["fec_events"], row["visits"]),
               stall_cycles_per_line_visit=fraction(row["stall_cycles"], row["visits"]),
               stall_cycles_per_request=fraction(row["stall_cycles"], row["requests"]),
               cycles_per_fec=fraction(row["stall_cycles"], row["fec_events"]))
    row["stall_share_over_request_share"] = fraction(row["stall_cycle_share"], row["request_share"])
    row["miss_rate_relative_to_all"] = (
        fraction(row["miss_rate"], fraction(total["misses"], total["requests"]))
        if row["miss_rate"] is not None else None)
    return row


def geo_row(rows, identity, metric_names=METRICS):
    # Explicitly leave raw event/cycle counters and denominators blank.
    return dict(**identity, workload="GeoMean",
                **{field: geomean([row[field] for row in rows]) for field in metric_names})


def indexed(rows, keys):
    result = {}
    for row in rows:
        key = tuple(int(row[k]) if k in ("n", "line_position") else row[k] for k in keys)
        if key in result:
            raise ValueError(f"duplicate input row: {key}")
        result[key] = row
    return result


def analyze(root, n):
    state = json.loads((root / "run-status.json").read_text())
    if (state["status"] != "complete" or state.get("final_record_status") != "verified"
            or state.get("residual_pids")):
        raise ValueError("parent experiment has not passed its complete matched gate")
    breakdown, _ = audit(root)
    metadata = json.loads((root / "fec-control-line-metadata.json").read_text())
    workloads, arms = metadata["workloads"], metadata["arms"]
    if len(workloads) != 11 or set(arms) != {"passive", "active"}:
        raise ValueError("expected both arms and all 11 workloads")
    names = [*workloads, "Aggregate"]
    bi = indexed(breakdown, ("arm", "workload", "n", "group"))
    positions = read_rows(root / "fec-control-line-by-position.csv")
    pi = indexed(positions, ("arm", "workload", "scope", "line_position"))
    expected = {(a, w, s, p) for a in arms for w in names
                for s in SCOPES[1:] for p in range(1, 33)}
    if set(pi) != expected:
        raise ValueError("incomplete arm/workload/scope/position input")
    for key, row in list(pi.items()):
        if int(row["requests"]) != int(row["hits"]) + int(row["misses"]):
            raise ValueError(f"position request hit/miss closure failed: {key}")
    for a in arms:
        for w in names:
            for p in range(1, 33):
                pi[a, w, "global", p] = counts([pi[a, w, s, p] for s in SCOPES[1:3]])
    for a in arms:
        for s in SCOPES:
            for p in range(1, 33):
                equal_counts(counts([pi[a, w, s, p] for w in workloads]),
                             counts([pi[a, "Aggregate", s, p]]), "position Aggregate")
    scope_rows, overlap_rows, position_rows = [], [], []
    totals, cumulative, relation_counts = {}, {}, {}
    for a in arms:
        for w in names:
            total = counts([bi[a, w, 1, g] for g in GROUPS])
            totals[a, w] = total
            for k in NS:
                equal_counts(total, counts([bi[a, w, k, g] for g in GROUPS]), "N population")
                for relation, groups in RELATIONS.items():
                    raw = counts([bi[a, w, k, g] for g in groups])
                    relation_counts[a, w, k, relation] = raw
                    if relation not in ("global", "local"):
                        overlap_rows.append(metrics(dict(arm=a, workload=w, n=k,
                                                         relation=relation, **raw), total))
                for s in SCOPES:
                    raw = counts([pi[a, w, s, p] for p in range(1, k + 1)])
                    cumulative[a, w, k, s] = raw
                    if s in ("global", "local"):
                        equal_counts(raw, relation_counts[a, w, k, s], f"{s} position closure")
                    scope_rows.append(metrics(dict(arm=a, workload=w, n=k, scope=s, **raw), total))
                equal_counts(counts([cumulative[a, w, k, s] for s in SCOPES[1:3]]),
                             cumulative[a, w, k, "global"], "call + return = global")
                union = {f: cumulative[a, w, k, "global"][f] + cumulative[a, w, k, "local"][f]
                         - relation_counts[a, w, k, "overlap"][f] for f in COUNTS}
                equal_counts(union, relation_counts[a, w, k, "union"], "G + L - overlap = union")
            for s in SCOPES:
                for p in range(1, 33):
                    raw = counts([pi[a, w, s, p]])
                    row = metrics(dict(arm=a, workload=w, scope=s, line_position=p, **raw), total)
                    row["within_first_32_stall_share"] = fraction(
                        raw["stall_cycles"], cumulative[a, w, 32, s]["stall_cycles"])
                    row["within_first_n_stall_share"] = (fraction(
                        raw["stall_cycles"], cumulative[a, w, n, s]["stall_cycles"]) if p <= n else None)
                    position_rows.append(row)
    for a in arms:
        equal_counts(totals[a, "Aggregate"], counts([totals[a, w] for w in workloads]), "all-FEC Aggregate")
        for k in NS:
            for s in SCOPES:
                equal_counts(cumulative[a, "Aggregate", k, s],
                             counts([cumulative[a, w, k, s] for w in workloads]), "scope Aggregate")
            for rel in RELATIONS:
                equal_counts(relation_counts[a, "Aggregate", k, rel],
                             counts([relation_counts[a, w, k, rel] for w in workloads]), "relation Aggregate")

    # Evidence values are separate marginals; each dimension closes independently.
    evidence = read_rows(root / "fec-control-line-by-evidence.csv")
    ei = indexed(evidence, ("arm", "workload", "n", "group", "dimension", "value"))
    if any(r["dimension"] not in DIMENSIONS or r["group"] not in GROUPS for r in evidence):
        raise ValueError("unexpected evidence dimension or relation")
    universe = {d: sorted({r["value"] for r in evidence if r["dimension"] == d}) for d in DIMENSIONS}
    evidence_rows = []
    for a in arms:
        for k in NS:
            for w in names:
                for g in GROUPS:
                    for d in DIMENSIONS:
                        group = [ei.get((a, w, k, g, d, v), {}) for v in universe[d]]
                        for f in COUNTS[:2]:
                            if sum(int(r.get(f, 0)) for r in group) != int(bi[a, w, k, g][f]):
                                raise ValueError(f"input evidence closure: {a}, {w}, {k}, {g}, {d}, {f}")
                for s, gs in RELATIONS.items():
                    denom = relation_counts[a, w, k, s]
                    for d in DIMENSIONS:
                        for v in universe[d]:
                            selected = [ei.get((a, w, k, g, d, v), {}) for g in gs]
                            raw = {f: sum(int(r.get(f, 0)) for r in selected) for f in COUNTS[:2]}
                            label = {"0": "unset", "1": "correct_successor", "2": "direction_change",
                                     "3": "target_change"}.get(v, v) if d.endswith("prediction") else v
                            evidence_rows.append(dict(arm=a, workload=w, n=k, scope=s, dimension=d,
                                value=v, value_label=label, **raw,
                                event_share=fraction(raw["fec_events"], totals[a, w]["fec_events"]),
                                stall_cycle_share=fraction(raw["stall_cycles"], totals[a, w]["stall_cycles"]),
                                within_scope_event_share=fraction(raw["fec_events"], denom["fec_events"]),
                                within_scope_stall_cycle_share=fraction(raw["stall_cycles"], denom["stall_cycles"])))
    er = indexed(evidence_rows, ("arm", "workload", "n", "scope", "dimension", "value"))
    for a in arms:
        for k in NS:
            for s in RELATIONS:
                for d in DIMENSIONS:
                    for v in universe[d]:
                        for f in COUNTS[:2]:
                            if er[a, "Aggregate", k, s, d, v][f] != sum(
                                    er[a, w, k, s, d, v][f] for w in workloads):
                                raise ValueError("evidence Aggregate closure failed")
                    for w in names:
                        for f in COUNTS[:2]:
                            if sum(er[a, w, k, s, d, v][f] for v in universe[d]) != relation_counts[a, w, k, s][f]:
                                raise ValueError("derived evidence scope closure failed")

    for collection, keys, metric_names in (
            (scope_rows, ("arm", "n", "scope"), METRICS),
            (overlap_rows, ("arm", "n", "relation"), METRICS),
            (position_rows, ("arm", "scope", "line_position"), POSITION_METRICS),
            (evidence_rows, ("arm", "n", "scope", "dimension", "value", "value_label"),
             ("event_share", "stall_cycle_share", "within_scope_event_share", "within_scope_stall_cycle_share"))):
        groups = defaultdict(list)
        for row in collection:
            if row["workload"] in workloads:
                groups[tuple(row[k] for k in keys)].append(row)
        for key, selected in groups.items():
            if len(selected) != 11:
                raise ValueError("GeoMean requires all 11 workloads")
            collection.append(geo_row(selected, dict(zip(keys, key)), metric_names))
    validation = dict(status="ok", parent_completed_workloads="22/22",
        parent_integrity="66 DBs checked by parent; 22 target-core verification rows ok",
        population={a: totals[a, "Aggregate"] for a in arms},
        checks=["complete matched parent audit", "no duplicate or missing positions",
                "request = hit + miss", "call + return = global",
                "global = global_only + overlap", "local = local_only + overlap",
                "global + local - overlap = union", "position/N counts close for all counters",
                "Aggregate equals sum of all 11 workloads for every raw counter",
                "each evidence dimension closes to its scope",
                "independent GeoMean uses all 11 workloads, including zeros"])
    return scope_rows, position_rows, overlap_rows, evidence_rows, metadata, validation


def plot(out, scopes, positions, relations, metadata, n):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.ticker import PercentFormatter

    names = [*metadata["workloads"], "Aggregate", "GeoMean"]
    short = {w: w.removeprefix("benchbase-").split(".")[0] for w in names}
    si = indexed(scopes, ("arm", "workload", "n", "scope"))
    pi = indexed(positions, ("arm", "workload", "scope", "line_position"))
    ri = indexed(relations, ("arm", "workload", "n", "relation"))
    artifacts = []

    def number(value):
        return value if value is not None else np.nan

    def save(fig, stem):
        for ext in ("png", "pdf"):
            name = f"{stem}.{ext}"
            fig.savefig(out / name, dpi=170)
            artifacts.append(name)
        plt.close(fig)

    def bars(ax, series):
        x = np.arange(len(names))
        width = .8 / len(series)
        for j, (label, color, values) in enumerate(series):
            ax.bar(x + (j - (len(series)-1)/2) * width, [number(v) for v in values],
                   width=width, label=label, color=color)
        ax.set_xticks(x, [short[w] for w in names], rotation=28, ha="right")
        ax.yaxis.set_major_formatter(PercentFormatter(1))
        ax.grid(axis="y", alpha=.2)
        ax.axvline(10.5, color="grey", linestyle=":", linewidth=.8)
        ax.legend(fontsize=8)

    fig, axes = plt.subplots(2, 2, figsize=(21, 10), constrained_layout=True)
    for i, a in enumerate(metadata["arms"]):
        bars(axes[i, 0], [(LABELS[s], COLORS[s], [
            (ri[a, w, n, s] if s == "overlap" else si[a, w, n, s])["stall_cycle_share"]
            for w in names]) for s in ("global", "local", "overlap")])
        bars(axes[i, 1], [(LABELS[s], COLORS[s], [si[a, w, n, s]["stall_cycle_share"]
             for w in names]) for s in SCOPES[1:]])
        for j in range(2):
            axes[i, j].set_ylim(0, 1.05)
            axes[i, j].set_ylabel("Share of all FEC stall cycles")
            axes[i, j].set_title(f"{a}: {'G / L and intersection' if j == 0 else 'Call / return / local'} (N={n})")
    fig.supxlabel("G and L overlap. Aggregate sums cycles; GeoMean computes each share independently.")
    save(fig, f"scope-coverage-n{n}")

    fig, axes = plt.subplots(2, 1, figsize=(15, 9), constrained_layout=True)
    for ax, a in zip(axes, metadata["arms"]):
        bars(ax, [(LABELS[s], COLORS[s], [pi[a, w, s, 1]["miss_rate"] for w in names]) for s in SCOPES[1:]])
        ax.set_title(f"{a}: first dynamic line segment after the target")
        ax.set_ylabel("Misses / actual demand requests")
    fig.supxlabel("Retry is not a new request. Buffer reuse has no cache request denominator.")
    save(fig, "target-first-line-miss-rate")

    for a in metadata["arms"]:
        for metric, stem, ylabel, percent in (
                ("miss_rate", "position-miss-rate", "Misses / actual requests", True),
                ("stall_cycles_per_line_visit", "position-stall-cost", "FEC stall cycles / dynamic line visit", False),
                ("stall_cycle_share", "position-stall-share", "Share of all FEC stall cycles", True)):
            fig, axes = plt.subplots(4, 4, figsize=(17, 13), constrained_layout=True)
            for ax, w in zip(axes.flat, names):
                for s in SCOPES[1:]:
                    ax.plot(range(1, 33), [number(pi[a, w, s, p][metric]) for p in range(1, 33)],
                            color=COLORS[s], label=LABELS[s], marker=".", markersize=3, linewidth=1.4)
                ax.set_title(short[w])
                ax.set_xscale("log", base=2)
                ax.set_xticks(NS, [str(v) for v in NS])
                ax.set_ylim(bottom=0)
                ax.grid(alpha=.2)
                if percent:
                    ax.yaxis.set_major_formatter(PercentFormatter(1))
            for ax in list(axes.flat)[len(names):]:
                ax.set_visible(False)
            fig.suptitle(f"{a}: call / return / local - {ylabel}", fontsize=15)
            fig.supxlabel("Dynamic cache-line segment after target (1-32); undefined denominators leave gaps")
            fig.supylabel(ylabel)
            handles, labels = axes.flat[0].get_legend_handles_labels()
            fig.legend(handles, labels, loc="lower right", bbox_to_anchor=(.93, .17), fontsize=12)
            save(fig, f"{stem}-{a}")

        fig, axes = plt.subplots(4, 4, figsize=(17, 13), constrained_layout=True)
        for ax, w in zip(axes.flat, names):
            for s in SCOPES:
                ax.plot(NS, [si[a, w, k, s]["stall_cycle_share"] for k in NS],
                        label=LABELS[s], color=COLORS[s],
                        linestyle="--" if s == "global_call" else "-", marker=".")
            ax.set_title(short[w])
            ax.set_xscale("log", base=2)
            ax.set_xticks(NS, [str(v) for v in NS])
            ax.set_ylim(0, 1.05)
            ax.yaxis.set_major_formatter(PercentFormatter(1))
            ax.grid(alpha=.2)
        for ax in list(axes.flat)[len(names):]:
            ax.set_visible(False)
        fig.suptitle(f"{a}: cumulative G / call / return / L target-window coverage", fontsize=15)
        fig.supxlabel("First N dynamic cache-line segments; G and L are overlapping associations")
        fig.supylabel("Share of all FEC stall cycles")
        handles, labels = axes.flat[0].get_legend_handles_labels()
        fig.legend(handles, labels, loc="lower right", bbox_to_anchor=(.97, .14), fontsize=11)
        save(fig, f"n-coverage-{a}")
    return artifacts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--n", type=int, choices=NS, default=8)
    parser.add_argument("--check-only", action="store_true", help="audit input and decomposition without writes")
    args = parser.parse_args()
    root, out = args.root.resolve(), args.out.resolve()
    if root == out:
        parser.error("use an independent output directory to preserve parent results")
    before = hashes(root)
    if (out / "analysis-status.json").exists():
        recorded = json.loads((out / "analysis-status.json").read_text()).get("inputs", {})
        if any(before.get(k) != v for k, v in recorded.items()):
            parser.error("input hashes differ from the preflight record")
    scopes, positions, relations, evidence, metadata, validation = analyze(root, args.n)
    if args.check_only:
        if hashes(root) != before:
            raise ValueError("input changed during analysis")
        print("All 22 inputs, decomposition, position, evidence and Aggregate gates passed")
        return 0
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in (("scope-by-workload", scopes), ("scope-by-position", positions),
                       ("scope-overlap", relations), ("scope-evidence", evidence)):
        write_csv(out / f"{name}.csv", rows)
    artifacts = plot(out, scopes, positions, relations, metadata, args.n)
    if hashes(root) != before:
        raise ValueError("input changed during analysis")
    for name in artifacts:
        if not (out / name).stat().st_size:
            raise ValueError(f"empty figure: {name}")
    validation.update(source=str(root), input_sha256=before, main_n=args.n,
        generated=datetime.now().astimezone().isoformat(), figures=artifacts,
        definitions={"G": "latest executed call or return; latest anchor replaces earlier one",
            "L": "latest taken non-call/return control or direction recovery; global control closes L",
            "distance": "64-byte dynamic correct-path byte-line segments; retry excluded; A-B-A counts 3",
            "miss_rate": "misses / unique correct-path actual L1-I demand requests",
            "stall_cost": "FEC stall cycles / dynamic correct-path line visits",
            "evidence": "marginals only; cannot split lifecycle evidence into call/return using these CSVs",
            "GeoMean": "independent ratios over all 11 workloads; no rescaling; raw counts blank"})
    (out / "scope-validation.json").write_text(json.dumps(validation, indent=2) + "\n")
    for a in metadata["arms"]:
        for s in SCOPES:
            row = next(r for r in scopes if (r["arm"], r["workload"], r["n"], r["scope"])
                       == (a, "Aggregate", args.n, s))
            print(f"{a} {s}: {row['stall_cycles']:,} cycles, {row['stall_cycle_share']:.3%}; "
                  f"miss rate {row['miss_rate']:.3%}; request share {row['request_share']:.3%}")
    print(f"Saved verified global/local analysis and {len(artifacts)} figures to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
