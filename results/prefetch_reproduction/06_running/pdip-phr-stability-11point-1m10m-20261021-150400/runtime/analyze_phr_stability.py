#!/usr/bin/env python3
"""Analyze three PHR candidates on identical correct-path FEC observations.

Temporal reuse requires training strictly BEFORE the frozen FTQ query, even
within one tick. FEC-only associations cannot estimate full-query precision.
"""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
import math
from pathlib import Path
import sqlite3

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

MASK = (1 << 23) - 1
MODES = ("djolt", "global-cond", "call-frozen")


def combine(g, local):
    return (g ^ ((local << 11) | (local >> 12))) & MASK


def key(row, mode, raw=False):
    if mode == "djolt":
        return row["global_sig"]
    if mode == "global-cond":
        g, local = row["global_sig"], row["local_sig"]
    else:
        g, local = row["call_global"], row["call_cond"]
    return (g, local) if raw else combine(g, local)


def valid(row, mode):
    return bool(row["query_id"] and row["query_epoch"] == row["epoch"] and
                row["query_tick"] <= row["miss_tick"] and
                row["call_valid" if mode == "call-frozen" else "global_valid"])


def fraction(n, d):
    return 100 * n / d if d else None


def percentile(values, p):
    return sorted(values)[round((len(values) - 1) * p)] if values else None


def write_csv(path, rows):
    assert rows
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def stats_blocks(path):
    blocks, current = [], None
    for line in path.read_text().splitlines():
        if "Begin Simulation Statistics" in line:
            current = {}
        elif "End Simulation Statistics" in line:
            blocks.append(current)
            current = None
        elif current is not None:
            f = line.split()
            if len(f) > 1:
                current[f[0]] = f[1]
    assert blocks
    return blocks


def analyze(db, epoch, workload):
    db.row_factory = sqlite3.Row
    assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    rows = [dict(r) for r in db.execute("SELECT * FROM fec ORDER BY train_order")]
    meta = dict(db.execute("SELECT key,value FROM metadata"))
    assert meta["schema"] == "1"
    period = int(meta["clock_period"])
    for e in db.execute("SELECT * FROM counters"):
        g = [r for r in rows if r["epoch"] == e["epoch"]]
        assert e["fecs"] == len(g)
        assert e["missing"] == sum(not r["query_id"] for r in g)
        assert e["boundary"] == sum(bool(r["query_id"] and r["query_epoch"] != r["epoch"]) for r in g)
    roi = [r for r in rows if r["epoch"] == epoch]
    assert roi, "No FEC samples in selected epoch"
    for r in rows:
        assert r["stall_cycles"] > 0
        assert r["finalize_tick"] >= r["miss_tick"]
        assert all(0 <= r[k] <= MASK for k in
                   ("global_sig", "local_sig", "call_sig", "call_global", "call_cond"))
        if r["query_id"]:
            assert r["query_order"] < r["train_order"]
        assert r["call_sig"] == combine(r["call_global"], r["call_cond"])
    summaries, line_rows, records = [], [], []
    for mode in MODES:
        g = [r for r in roi if valid(r, mode)]
        counts = defaultdict(Counter)
        raw_counts = defaultdict(Counter)
        prev, pairs, same, raw_same, index_same, entry_same = {}, 0, 0, 0, 0, 0
        # Only selected-epoch adjacent occurrences are counted. Context reset
        # domains prevent matching unrelated histories across a syscall.
        for r in roi:
            line = (r["tid"], r["domain"], r["pline"])
            if not valid(r, mode):
                prev.pop(line, None)
                continue
            k, raw = key(r, mode), key(r, mode, True)
            counts[line][k] += 1
            raw_counts[line][raw] += 1
            if line in prev:
                pk, pr = prev[line]
                pairs += 1
                same += pk == k
                raw_same += pr == raw
                index_same += (pk & 511) == (k & 511)
                entry_same += (pk & ((1 << 19) - 1)) == (k & ((1 << 19) - 1))
            prev[line] = k, raw
        # Replay training and queries in exact callback order; querying a key
        # must not learn from a prior FEC finalized later than that query.
        events = []
        for r in rows:
            if valid(r, mode):
                events.append((r["train_order"], 1, r))
        for r in g:
            events.append((r["query_order"], 0, r))
        learned_all, learned_roi = set(), set()
        hits_all = hits_roi = 0
        for _, kind, r in sorted(events, key=lambda e: (e[0], e[1])):
            pair = (r["tid"], r["domain"], r["pline"], key(r, mode))
            if kind:
                learned_all.add(pair)
                if r["epoch"] == epoch:
                    learned_roi.add(pair)
            else:
                all_hit, roi_hit = pair in learned_all, pair in learned_roi
                hits_all += all_hit
                hits_roi += roi_hit
                records.append(dict(workload=workload, mode=mode, fec_id=r["id"],
                    pline=r["pline"], tid=r["tid"], domain=r["domain"], key=key(r, mode),
                    query_order=r["query_order"], train_order=r["train_order"],
                    learned_before_query=all_hit, roi_learned_before_query=roi_hit))
        target_counts = defaultdict(Counter)
        raw_per_sig = defaultdict(set)
        for r in g:
            scope_key = (r["tid"], r["domain"], key(r, mode))
            target_counts[scope_key][r["pline"]] += 1
            raw_per_sig[scope_key].add(key(r, mode, True))
        query_lead = [(r["miss_tick"] - r["query_tick"]) / period for r in g]
        anchors = [r["call_tick"] if mode == "call-frozen" else
                   max(r["global_tick"], r["local_tick"]) if mode == "global-cond" else r["global_tick"] for r in g]
        anchor_lead = [(r["miss_tick"] - t) / period for r, t in zip(g, anchors)]
        for line, c in counts.items():
            n = sum(c.values())
            line_rows.append(dict(workload=workload, mode=mode, tid=line[0], domain=line[1],
                pline=line[2], observations=n, distinct_signatures=len(c),
                distinct_raw_keys=len(raw_counts[line]), top1_pct=100 * max(c.values()) / n,
                top4_pct=100 * sum(v for _, v in c.most_common(4)) / n,
                entropy_bits=-sum(v / n * math.log2(v / n) for v in c.values())))
        missing = sum(not r["query_id"] for r in roi)
        boundary = sum(bool(r["query_id"] and r["query_epoch"] != r["epoch"]) for r in roi)
        query_after_miss = sum(bool(r["query_id"] and r["query_epoch"] == r["epoch"] and
            r["query_tick"] > r["miss_tick"]) for r in roi)
        invalid_history = len(roi) - len(g) - missing - boundary - query_after_miss
        assert invalid_history >= 0
        summary = dict(workload=workload, mode=mode, fecs=len(roi), valid=len(g),
            missing_snapshot=missing, epoch_boundary=boundary,
            query_after_miss=query_after_miss, invalid_history=invalid_history,
            excluded=len(roi) - len(g), unique_lines=len(counts), adjacent_pairs=pairs,
            adjacent_same=same, adjacent_same_pct=fraction(same, pairs),
            adjacent_raw_same_pct=fraction(raw_same, pairs),
            adjacent_index9_same_pct=fraction(index_same, pairs),
            adjacent_index9_tag10_same_pct=fraction(entry_same, pairs),
            learned_before_query=hits_all, learned_before_query_pct=fraction(hits_all, len(g)),
            roi_learned_before_query=hits_roi, roi_learned_before_query_pct=fraction(hits_roi, len(g)),
            modal_key_mass_pct=fraction(sum(max(c.values()) for c in counts.values()), len(g)),
            fec_target_purity_pct=fraction(sum(max(c.values()) for c in target_counts.values()), len(g)),
            signatures=len(target_counts), signatures_multiple_raw_keys=sum(len(v) > 1 for v in raw_per_sig.values()),
            query_lead_median_cycles=percentile(query_lead, .5),
            query_lead_p90_cycles=percentile(query_lead, .9),
            anchor_lead_median_cycles=percentile(anchor_lead, .5),
            query_hides_measured_refill_pct=fraction(sum(
                r["refill_tick"] >= r["miss_tick"] and
                r["miss_tick"] - r["query_tick"] >= r["refill_tick"] - r["miss_tick"] for r in g), len(g)))
        summaries.append(summary)
    return summaries, line_rows, records, roi, meta


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", type=Path, required=True)
    p.add_argument("--stats", type=Path, required=True)
    p.add_argument("--prefix", required=True, help="Configured PDIP object path")
    p.add_argument("--workload", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--epoch", type=int)
    a = p.parse_args()
    with sqlite3.connect(f"file:{a.db.resolve()}?mode=ro", uri=True) as db:
        epoch = a.epoch if a.epoch is not None else db.execute("SELECT MAX(epoch) FROM counters").fetchone()[0]
        summaries, lines, records, roi, meta = analyze(db, epoch, a.workload)
    stats = stats_blocks(a.stats)[-1]
    assert len(roi) == int(stats[a.prefix + ".finalizedFECs"])
    assert sum(r["stall_cycles"] for r in roi) == int(stats[a.prefix + ".fecDecodeStallCycles"])
    a.out.mkdir(parents=True, exist_ok=True)
    write_csv(a.out / "summary.csv", summaries)
    if lines:
        write_csv(a.out / "per-line.csv", lines)
    if records:
        write_csv(a.out / "temporal-reuse.csv", records)
    write_csv(a.out / "fec.csv", roi)
    fig, ax = plt.subplots(figsize=(10, 5), layout="constrained")
    x = range(3)
    for offset, metric, label in ((-.22, "adjacent_same_pct", "Adjacent same-line signature repeat"),
                                  (0, "learned_before_query_pct", "Previously trained before query (warm seeded)"),
                                  (.22, "fec_target_purity_pct", "Target concentration among FEC observations")):
        bars = ax.bar([v + offset for v in x], [r[metric] or 0 for r in summaries], .22, label=label)
        ax.bar_label(bars, labels=["N/A" if r[metric] is None else f"{r[metric]:.1f}%" for r in summaries], fontsize=8)
    ax.set_xticks(list(x), MODES)
    ax.set_ylim(0, 110)
    ax.set_ylabel("Percent (%)")
    ax.set_title(a.workload + ": commit-only history, frozen at FTQ insertion\nFEC-only associations; no prefetch accuracy or performance claim")
    ax.legend(fontsize=8, loc="upper center", bbox_to_anchor=(.5, -.12))
    for ext in ("png", "pdf"):
        fig.savefig(a.out / ("stability." + ext), dpi=160)
    plt.close(fig)
    def sha(path):
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    # An exited gem5 can leave committed data in WAL when destructors do not
    # run. Hash every persistent SQLite input, not just its small main file.
    db_inputs = {str(path.resolve()): sha(path) for path in
                 (a.db, Path(str(a.db) + "-wal")) if path.is_file()}
    report = dict(passed=True, epoch=epoch, fecs=len(roi), configured_instance=a.prefix,
        metadata=meta, db_sha256=sha(a.db), db_inputs_sha256=db_inputs,
        stats_sha256=sha(a.stats),
        checks="SQLite integrity; DB counters/FEC rows; final stats FEC count and stall-cycle closure; exact callback temporal order; raw/collapsed call-key equality",
        limitations="Commit-only DJOLT-style current signature, not fetch-stage DJOLT or TAGE PHR; FEC-only association purity is not full-query precision; no bounded-table capacity replay; warmup call history is not checkpoint-restored; no performance claim.")
    (a.out / "validation.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(summaries, indent=2))


if __name__ == "__main__":
    main()
