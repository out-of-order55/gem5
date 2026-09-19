#!/usr/bin/env python3
"""Analyze PDIP V1 target-dictionary SQLite traces."""
import argparse
import csv
import re
import sqlite3
from pathlib import Path

import matplotlib.pyplot as plt


def lookup_count(stats):
    rows = []
    pat = re.compile(r"prefetchers1\.targetDictionaryLookups\s+(\d+)")
    for line in Path(stats).read_text(errors="replace").splitlines():
        m = pat.search(line)
        if m:
            rows.append(int(m.group(1)))
    if not rows:
        raise ValueError(f"no targetDictionaryLookups in {stats}")
    # stats.txt contains repeated dumps for all cores/threads; the configured
    # PDIP instance is the nonzero measurement dump.  Use the largest value,
    # which is the final measurement interval for this run.
    return max(rows)


def analyze(name, db_path, stats_path):
    n = lookup_count(stats_path)
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    total = con.execute("select count(*) from dictionary_events").fetchone()[0]
    if n > total:
        raise ValueError(f"stats lookup count {n} exceeds DB events {total}")
    start_id = total - n + 1
    first = con.execute("select tick from dictionary_events where id=?", (start_id,)).fetchone()
    start_tick = first[0]
    end_tick = con.execute("select max(tick) from dictionary_events where id>=?", (start_id,)).fetchone()[0]
    events = con.execute("select * from dictionary_events where id>=? order by id", (start_id,)).fetchall()
    refs = con.execute("select * from target_ref_events where tick>=? and tick<=? order by id", (start_tick, end_tick)).fetchall()
    triggers = con.execute("select * from trigger_events where tick>=? and tick<=? order by id", (start_tick, end_tick)).fetchall()
    counts = {r[0]: r[1] for r in con.execute("select event,count(*) from dictionary_events where id>=? group by event", (start_id,))}
    top_sets = con.execute("select set_idx,count(*) n from dictionary_events where id>=? and event='set_full' group by set_idx order by n desc limit 10", (start_id,)).fetchall()
    set_rows = []
    for s in top_sets:
        rows = con.execute("""select e.id, sum(w.ref_count) refs, min(w.ref_count) min_ref,
            max(w.ref_count) max_ref, sum(case when w.ref_count>0 then 1 else 0 end) live
            from dictionary_events e join dictionary_way_state w on w.event_id=e.id
            where e.id>=? and e.event='set_full' and e.set_idx=? group by e.id""", (start_id, s[0])).fetchall()
        full = sum(r["live"] == 4 for r in rows)
        set_rows.append((s[0], s[1], len(rows), full, sum(r["refs"] for r in rows)/len(rows) if rows else 0,
                         max((r["max_ref"] for r in rows), default=0)))
    shared = con.execute("""select target_line,count(*) n,count(distinct trigger_addr) triggers,
        max(new_ref_count) max_ref from target_ref_events
        where action='retain_shared' and tick>=? and tick<=?
        group by target_line order by n desc limit 10""", (start_tick, end_tick)).fetchall()
    lifecycles = con.execute("""select target_line,count(*) transitions,
        sum(case when action='retain' then 1 else 0 end) retains,
        sum(case when action='retain_shared' then 1 else 0 end) shared,
        sum(case when action='release' then 1 else 0 end) releases,
        sum(case when action='rebase_retain' then 1 else 0 end) rebase_retains,
        sum(case when action='rebase_release' then 1 else 0 end) rebase_releases,
        min(old_ref_count) min_old, max(new_ref_count) max_new,
        max(tick)-min(tick) active_ticks
        from target_ref_events where tick>=? and tick<=? group by target_line
        order by shared desc, transitions desc limit 20""", (start_tick, end_tick)).fetchall()
    transition_counts = con.execute("""select action,count(*) from target_ref_events
        where tick>=? and tick<=? group by action""", (start_tick, end_tick)).fetchall()
    bad_transitions = con.execute("""select count(*) from target_ref_events
        where tick>=? and tick<=? and new_ref_count < 0""", (start_tick, end_tick)).fetchone()[0]
    final_live = con.execute("""select count(*) from (select target_line,max(id) last_id
        from target_ref_events where tick>=? and tick<=? group by target_line)
        join target_ref_events r on r.id=last_id where r.new_ref_count>0""", (start_tick, end_tick)).fetchone()[0]
    final_ref_sum = con.execute("""select coalesce(sum(r.new_ref_count),0) from (select target_line,max(id) last_id
        from target_ref_events where tick>=? and tick<=? group by target_line)
        join target_ref_events r on r.id=last_id""", (start_tick, end_tick)).fetchone()[0]
    initial_ref_sum = con.execute("""select coalesce(sum(r.new_ref_count),0) from (select target_line,max(id) last_id
        from target_ref_events where tick<? group by target_line)
        join target_ref_events r on r.id=last_id where r.new_ref_count>0""", (start_tick,)).fetchone()[0]
    result = dict(name=name, lookups=n, start_id=start_id, start_tick=start_tick,
                  end_tick=end_tick, events=len(events), refs=len(refs), triggers=len(triggers),
                  counts=counts, top_sets=set_rows, shared=[tuple(r) for r in shared],
                  lifecycles=[tuple(r) for r in lifecycles],
                  transition_counts={r[0]: r[1] for r in transition_counts},
                  bad_transitions=bad_transitions, final_live=final_live, final_ref_sum=final_ref_sum,
                  initial_ref_sum=initial_ref_sum)
    con.close()
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    cases = []
    for stats in sorted(args.root.glob("*/pdip/simpoint-*/stats.txt")):
        db = stats.parent / "pdip-debug.sqlite.core1"
        if db.exists():
            cases.append(analyze(stats.parts[-4], db, stats))
    if not cases:
        raise SystemExit("no workload DBs found")
    with (args.out / "pdip-debug-summary.csv").open("w", newline="") as f:
        w = csv.writer(f); w.writerow(["workload", "lookups", "allocate", "hit", "set_full", "set_full_rate", "refs", "trigger_events"])
        for c in cases:
            sf = c["counts"].get("set_full", 0)
            w.writerow([c["name"], c["lookups"], c["counts"].get("allocate", 0), c["counts"].get("hit", 0), sf, sf/c["lookups"], c["refs"], c["triggers"]])
    with (args.out / "pdip-debug-top-sets.csv").open("w", newline="") as f:
        w = csv.writer(f); w.writerow(["workload", "set", "set_full", "samples", "all_four_live", "all_four_ratio", "avg_ref_sum", "max_way_ref"])
        for c in cases:
            for row in c["top_sets"]:
                w.writerow([c["name"], row[0], row[1], row[2], row[3], row[3]/row[2] if row[2] else 0, row[4], row[5]])
    with (args.out / "pdip-debug-top-targets.csv").open("w", newline="") as f:
        w = csv.writer(f); w.writerow(["workload", "target_line", "retain_shared", "distinct_triggers", "max_ref"])
        for c in cases:
            for row in c["shared"]: w.writerow([c["name"], *row])
    with (args.out / "pdip-debug-target-lifecycles.csv").open("w", newline="") as f:
        w = csv.writer(f); w.writerow(["workload", "target_line", "transitions", "retains", "retain_shared", "releases", "rebase_retains", "rebase_releases", "min_old_ref", "max_new_ref", "active_ticks"])
        for c in cases:
            for row in c["lifecycles"]: w.writerow([c["name"], *row])
    with (args.out / "pdip-debug-report.md").open("w") as f:
        f.write("# PDIP V1 Target Dictionary SQLite 诊断\n\n")
        f.write("本报告仅统计 measurement 段：取 SQLite 最后 `targetDictionaryLookups` 条 dictionary event；不是性能归因。\n\n")
        f.write("| workload | lookups | allocate | hit | set-full | set-full rate | ref events | trigger events |\n|---|---:|---:|---:|---:|---:|---:|---:|\n")
        for c in cases:
            sf=c["counts"].get("set_full",0); f.write(f"| {c['name']} | {c['lookups']} | {c['counts'].get('allocate',0)} | {c['counts'].get('hit',0)} | {sf} | {sf/c['lookups']:.4f} | {c['refs']} | {c['triggers']} |\n")
        f.write("\n## Top sets\n\n| workload | set | set-full | all 4 ways live ratio | avg ref sum | max way ref |\n|---|---:|---:|---:|---:|---:|\n")
        for c in cases:
            for row in c["top_sets"][:5]: f.write(f"| {c['name']} | {row[0]} | {row[1]} | {row[3]/row[2] if row[2] else 0:.3f} | {row[4]:.2f} | {row[5]} |\n")
        f.write("\n结论边界：若 all-four-live ratio 接近 1，说明 set-full 时四个 dictionary way 都仍被 Trigger 引用；这解释训练无法插入，但不单独证明该策略的 IPC 影响。\n")
        f.write("\n## 引用生命周期\n\n")
        f.write("| workload | retain | retain_shared | release | rebase retain | rebase release | initial ref sum | final live targets | final ref sum | negative transitions |\n|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|\n")
        for c in cases:
            f.write(f"| {c['name']} | {c['transition_counts'].get('retain',0)} | {c['transition_counts'].get('retain_shared',0)} | {c['transition_counts'].get('release',0)} | {c['transition_counts'].get('rebase_retain',0)} | {c['transition_counts'].get('rebase_release',0)} | {c['initial_ref_sum']} | {c['final_live']} | {c['final_ref_sum']} | {c['bad_transitions']} |\n")
        f.write("\n`final live targets` 是 measurement 时间窗内最后一次引用状态仍大于 0 的 Target 数量；它不等于整个模拟结束时的 live 数量。`negative transitions` 用于检查 refCount 下溢。\n")
    labels=[c["name"] for c in cases]; rates=[c["counts"].get("set_full",0)/c["lookups"] for c in cases]
    plt.figure(figsize=(7,4)); plt.bar(labels, rates, color="#4472c4"); plt.ylabel("set-full / dictionary lookup"); plt.title("PDIP V1 target dictionary: per-workload set-full rate"); plt.xticks(rotation=15, ha="right"); plt.tight_layout(); plt.savefig(args.out/"pdip-debug-set-full.png", dpi=180); plt.savefig(args.out/"pdip-debug-set-full.pdf"); plt.close()


if __name__ == "__main__": main()
