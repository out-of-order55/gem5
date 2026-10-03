#!/usr/bin/env python3
"""Plot matched global/local windows and audit joint physical-line evidence.

All inputs are completed derived results. No simulator or SQLite writes.
Window association and eviction/reuse evidence are not root-cause labels.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from analyze_fec_coarse_cause import fraction, geomean, write_csv
from analyze_fec_global_local_line import (
    COLORS, COUNTS, LABELS, METRICS, RELATIONS, SCOPES, counts,
    equal_counts, indexed, read_rows,
)
from finalize_fec_control_line_window import GROUPS, NS, audit

CATEGORIES = ("non_evicted_or_unknown", "evicted_reuse_unobserved",
              "evicted_long_reuse_low_use", "evicted_long_reuse_other_use",
              "evicted_shorter_reuse_low_use", "evicted_shorter_reuse_other_use")
EVIDENCE_FIELDS = ("correct_path_misses", "fec_events", "stall_cycles")
EVIDENCE_METRICS = ("within_scope_miss_share", "within_scope_event_share",
                    "within_scope_stall_cycle_share", "stall_cycle_share",
                    "fec_events_per_miss")
EVIDENCE_SCOPES = ("all", "global", "local", "union", "outside_windows")


def input_hashes(root, trace):
    paths = [root / name for name in ("scope-by-workload.csv", "scope-overlap.csv",
                                     "scope-validation.json", "analysis-status.json")]
    paths.extend(trace / name for name in (
        "fec-control-line-by-reuse-distance.csv", "fec-control-line-by-workload.csv",
        "fec-control-line-metadata.json", "fec-control-line-verification.csv", "run-status.json"))
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def same_ratio(actual, expected, context):
    if expected is None:
        if actual not in (None, ""):
            raise ValueError(f"{context}: expected an undefined ratio")
    elif actual in (None, "") or not math.isclose(float(actual), expected, rel_tol=1e-10, abs_tol=1e-12):
        raise ValueError(f"{context}: ratio differs from its verified denominator")


def category(row):
    if row["residency_state"] != "evicted":
        return CATEGORIES[0]
    distance, uses = row["reuse_distance"], row["resident_demand_uses"]
    if distance == "unobserved":
        return CATEGORIES[1]
    if distance not in ("0", "1-31", "32-127", "128-511", "512-2047", "2048+"):
        raise ValueError("unexpected reuse-distance bin")
    if uses not in ("0", "1", "2-3", "4-7", "8+"):
        raise ValueError("unexpected resident-use bin")
    long, low = distance == "2048+", uses in ("0", "1")
    return CATEGORIES[2 if long and low else 3 if long else 4 if low else 5]


def collect(root, ns):
    status = json.loads((root / "analysis-status.json").read_text())
    validated = json.loads((root / "scope-validation.json").read_text())
    if status["status"] != "complete" or validated["status"] != "ok":
        raise ValueError("input scope analysis must be complete and verified")
    trace = Path(validated["source"])
    trace_status = json.loads((trace / "run-status.json").read_text())
    if trace_status["status"] != "complete" or trace_status.get("final_record_status") != "verified":
        raise ValueError("parent trace experiment must pass completion gates")
    for name, value in validated["input_sha256"].items():
        if hashlib.sha256((trace / name).read_bytes()).hexdigest() != value:
            raise ValueError(f"changed verified parent input: {name}")
    parent, _ = audit(trace)
    metadata = json.loads((trace / "fec-control-line-metadata.json").read_text())
    arms, workloads = metadata["arms"], metadata["workloads"]
    names = [*workloads, "Aggregate", "GeoMean"]
    scope_rows = [r for r in read_rows(root / "scope-by-workload.csv") if int(r["n"]) in ns]
    relation_rows = [r for r in read_rows(root / "scope-overlap.csv") if int(r["n"]) in ns]
    si = indexed(scope_rows, ("arm", "workload", "n", "scope"))
    ri = indexed(relation_rows, ("arm", "workload", "n", "relation"))
    bi = indexed(parent, ("arm", "workload", "n", "group"))
    relation_names = set(RELATIONS) - {"global", "local"}
    if set(si) != {(a, w, n, s) for a in arms for w in names for n in ns for s in SCOPES}:
        raise ValueError("incomplete scope workload coverage")
    if set(ri) != {(a, w, n, s) for a in arms for w in names for n in ns for s in relation_names}:
        raise ValueError("incomplete relation workload coverage")

    def raw(a, w, n, s):
        if s == "all":
            return counts([bi[a, w, n, g] for g in GROUPS])
        return counts([(si if s in SCOPES else ri)[a, w, n, s]])

    for a in arms:
        for n in ns:
            for w in names[:-1]:
                total = raw(a, w, n, "all")
                for s, gs in RELATIONS.items():
                    actual = raw(a, w, n, s)
                    equal_counts(actual, counts([bi[a, w, n, g] for g in gs]), "parent relation closure")
                equal_counts(counts([si[a, w, n, s] for s in SCOPES[1:3]]),
                             raw(a, w, n, "global"), "call + return = global")
                for s in (*SCOPES, *relation_names):
                    row = (si if s in SCOPES else ri)[a, w, n, s]
                    same_ratio(row["stall_cycle_share"], fraction(int(row["stall_cycles"]), total["stall_cycles"]), "stall share")
                    same_ratio(row["event_share"], fraction(int(row["fec_events"]), total["fec_events"]), "event share")
                    same_ratio(row["request_share"], fraction(int(row["requests"]), total["requests"]), "request share")
                    same_ratio(row["miss_rate"], fraction(int(row["misses"]), int(row["requests"])), "miss rate")
            for index, labels in ((si, SCOPES), (ri, relation_names)):
                for s in labels:
                    equal_counts(counts([index[a, w, n, s] for w in workloads]),
                                 counts([index[a, "Aggregate", n, s]]), "scope Aggregate")
                    for metric in METRICS:
                        values = [float(index[a, w, n, s][metric]) if index[a, w, n, s][metric] else None for w in workloads]
                        same_ratio(index[a, "GeoMean", n, s][metric], geomean(values), "independent GeoMean")
                    if any(index[a, "GeoMean", n, s][f] for f in COUNTS):
                        raise ValueError("GeoMean must leave raw counts blank")

    # These are joint observations, not products of evidence marginal shares.
    reuse = [r for r in read_rows(trace / "fec-control-line-by-reuse-distance.csv") if int(r["n"]) in ns]
    buckets = defaultdict(lambda: {f: 0 for f in EVIDENCE_FIELDS})
    for row in reuse:
        a, w, n, g = row["arm"], row["workload"], int(row["n"]), row["group"]
        if a not in arms or w not in names[:-1] or g not in GROUPS:
            raise ValueError("joint evidence has unexpected population")
        c = category(row)
        for s in EVIDENCE_SCOPES:
            if s == "all" or g in RELATIONS[s]:
                for f in EVIDENCE_FIELDS:
                    buckets[a, w, n, s, c][f] += int(row[f])
    evidence_rows = []
    for a in arms:
        for n in ns:
            for s in EVIDENCE_SCOPES:
                selected = defaultdict(list)
                for w in names[:-1]:
                    denom = raw(a, w, n, s)
                    for f, field in (("correct_path_misses", "misses"), ("fec_events", "fec_events"), ("stall_cycles", "stall_cycles")):
                        if sum(buckets[a, w, n, s, c][f] for c in CATEGORIES) != denom[field]:
                            raise ValueError(f"joint evidence closure: {a}, {w}, {n}, {s}, {f}")
                    for c in CATEGORIES:
                        values = buckets[a, w, n, s, c]
                        row = dict(arm=a, workload=w, n=n, scope=s, category=c, **values,
                            scope_misses=denom["misses"], scope_events=denom["fec_events"], scope_stall_cycles=denom["stall_cycles"],
                            within_scope_miss_share=fraction(values["correct_path_misses"], denom["misses"]),
                            within_scope_event_share=fraction(values["fec_events"], denom["fec_events"]),
                            within_scope_stall_cycle_share=fraction(values["stall_cycles"], denom["stall_cycles"]),
                            stall_cycle_share=fraction(values["stall_cycles"], raw(a, w, n, "all")["stall_cycles"]),
                            fec_events_per_miss=fraction(values["fec_events"], values["correct_path_misses"]))
                        evidence_rows.append(row)
                        if w != "Aggregate":
                            selected[c].append(row)
                        else:
                            for f in EVIDENCE_FIELDS:
                                if values[f] != sum(buckets[a, x, n, s, c][f] for x in workloads):
                                    raise ValueError("joint evidence Aggregate closure")
                for c, rows in selected.items():
                    if len(rows) != 11:
                        raise ValueError("joint evidence GeoMean requires all 11 workloads")
                    evidence_rows.append(dict(arm=a, workload="GeoMean", n=n, scope=s, category=c,
                                              **{f: geomean([r[f] for r in rows]) for f in EVIDENCE_METRICS}))
    return scope_rows, relation_rows, evidence_rows, metadata, trace


def plot(out, scopes, relations, metadata, ns):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.ticker import PercentFormatter

    names = [*metadata["workloads"], "Aggregate", "GeoMean"]
    labels = [w.removeprefix("benchbase-").split(".")[0] for w in names]
    si = indexed(scopes, ("arm", "workload", "n", "scope"))
    ri = indexed(relations, ("arm", "workload", "n", "relation"))
    files = []
    for n in ns:
        fig, axes = plt.subplots(2, 2, figsize=(21, 10), constrained_layout=True)
        for i, a in enumerate(metadata["arms"]):
            for j, groups in enumerate((("global", "local", "overlap"), SCOPES[1:])):
                ax = axes[i, j]
                x = np.arange(len(names))
                for k, s in enumerate(groups):
                    values = [(ri if s == "overlap" else si)[a, w, n, s]["stall_cycle_share"] for w in names]
                    ax.bar(x + (k - 1) * .26, [float(v) for v in values], width=.26, label=LABELS[s], color=COLORS[s])
                ax.set_xticks(x, labels, rotation=28, ha="right")
                ax.set_ylim(0, 1.05)
                ax.yaxis.set_major_formatter(PercentFormatter(1))
                ax.grid(axis="y", alpha=.2)
                ax.axvline(10.5, color="grey", linestyle=":", linewidth=.8)
                ax.set_ylabel("Share of all FEC stall cycles")
                ax.set_title(f"{a}: {'G / L and intersection' if j == 0 else 'Call / return / local'} (N={n})")
                ax.legend(fontsize=8)
        fig.supxlabel("Target first N dynamic 64-byte line segments. G and L overlap; independent GeoMeans are not additive.")
        for ext in ("png", "pdf"):
            name = f"scope-coverage-n{n}.{ext}"
            fig.savefig(out / name, dpi=170)
            files.append(name)
        plt.close(fig)
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--n", type=int, choices=NS, nargs="+", default=[2, 4, 8])
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    root, out, ns = args.root.resolve(), args.out.resolve(), sorted(set(args.n))
    trace = Path(json.loads((root / "scope-validation.json").read_text())["source"])
    if out in (root, trace):
        parser.error("use a separate output directory to preserve validated inputs")
    before = input_hashes(root, trace)
    if (out / "analysis-status.json").exists():
        recorded = json.loads((out / "analysis-status.json").read_text())["inputs"]
        if before != recorded:
            parser.error("inputs differ from preflight hashes")
    scopes, relations, evidence, metadata, trace = collect(root, ns)
    if args.check_only:
        if input_hashes(root, trace) != before:
            raise ValueError("input changed during validation")
        print("22/22 inputs, scopes, Aggregate/GeoMean and joint evidence closure passed")
        return 0
    out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "scope-by-workload-n248.csv", scopes)
    write_csv(out / "scope-overlap-n248.csv", relations)
    write_csv(out / "scope-joint-evidence.csv", evidence)
    figures = plot(out, scopes, relations, metadata, ns)
    if input_hashes(root, trace) != before:
        raise ValueError("input changed during analysis")
    validation = dict(status="ok", parent_completed_workloads="22/22", ns=ns,
        source=str(root), trace_root=str(trace), input_sha256=before, figures=figures,
        generated=datetime.now().astimezone().isoformat(),
        script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        joint_categories=list(CATEGORIES),
        long_reuse="2048+ distinct physical lines between actual demand accesses",
        low_use="0 or 1 demand uses in the prior residency; not time-normalized frequency",
        closure="scope counts and ratios, Aggregate, independent GeoMean, joint misses/events/cycles",
        evidence_limit="observed association and lifecycle conditions; no upstream cause relabeling")
    (out / "validation.json").write_text(json.dumps(validation, indent=2) + "\n")
    for a in metadata["arms"]:
        for n in ns:
            rows = [r for r in evidence if (r["arm"], r["workload"], r["n"], r["scope"]) == (a, "Aggregate", n, "all")]
            evicted = sum(r["stall_cycles"] for r in rows if r["category"] != CATEGORIES[0])
            joint = next(r for r in rows if r["category"] == CATEGORIES[2])
            print(f"{a} N={n}: all-FEC evicted cycles {evicted / rows[0]['scope_stall_cycles']:.3%}; "
                  f"evicted + reuse 2048+ + resident uses <=1: {joint['within_scope_stall_cycle_share']:.3%}")
    print(f"Saved {len(figures)} figures and verified CSVs to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
