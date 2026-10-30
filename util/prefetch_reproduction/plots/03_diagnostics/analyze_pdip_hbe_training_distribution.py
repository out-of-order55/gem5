#!/usr/bin/env python3
"""Summarize accepted HBE and overflow-extra trigger-target training events."""

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path
import sqlite3


ACCEPTED_ACTIONS = {
    "train_accept": "hbe",
    "extra_train_accept": "extra",
}


def select_databases(root):
    """Use the configured ROI object; never pool warmup/background cores."""
    configs = sorted(root.glob('results/*/*/simpoint-*/config.json'))
    if not configs:
        return sorted(root.rglob('pdip.sqlite'))
    databases = []
    for config in configs:
        run = config.parent
        status = json.loads((run / 'exit-status.json').read_text())
        log = (run / 'gem5.log').read_text(errors='replace')
        if not status.get('complete') or status.get('exit_code') != 0 or 'end of SimPoint interval' not in log:
            print('Excluded incomplete workload: ' + str(run.relative_to(root)))
            continue
        board = json.loads(config.read_text())['board']
        pf = board['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1]
        db = Path(pf['pdip_debug_db'])
        if not db.is_file():
            raise ValueError('Configured ROI training database missing: ' + str(db))
        databases.append(db)
    return databases


def write_csv(path, rows, columns):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def analyze_db(db_path, root):
    relative = db_path.relative_to(root)
    parts = relative.parts
    workload = (parts[parts.index("results") + 1]
                if "results" in parts and parts.index("results") + 1 < len(parts)
                else db_path.parent.parent.name)
    simpoint = next((part for part in parts if part.startswith("simpoint-")), "unknown")
    per_trigger = Counter()
    pairs = Counter()
    trigger_targets = defaultdict(set)
    trigger_physical_targets = defaultdict(set)
    accepted = Counter()
    deferred = 0

    with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as conn:
        if conn.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise ValueError(f'{db_path}: SQLite integrity check failed')
        tables = {row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if "active_lifecycle_events" not in tables:
            raise ValueError(f"{db_path}: active_lifecycle_events is missing")
        columns = {row[1] for row in conn.execute(
            "PRAGMA table_info(active_lifecycle_events)")}
        required = {"action", "trigger_addr", "target_addr", "target_physical_line"}
        if not required <= columns:
            raise ValueError(f"{db_path}: lifecycle schema lacks {sorted(required - columns)}")
        for action, trigger, target, physical in conn.execute(
                "SELECT action,trigger_addr,target_addr,target_physical_line "
                "FROM active_lifecycle_events"):
            if action == "extra_train_deferred":
                deferred += 1
            tier = ACCEPTED_ACTIONS.get(action)
            if tier is None or trigger is None or target is None or trigger == -1 or target == -1:
                continue
            # SQLite stores high-half uint64 addresses as signed int64.
            trigger &= (1 << 64) - 1
            target &= (1 << 64) - 1
            trigger_line = trigger // 64
            target_line = target // 64
            physical_line = ((physical & ((1 << 64) - 1)) // 64
                             if physical is not None and physical != -1 else -1)
            for selected_tier in (tier, "combined"):
                key = (workload, simpoint, selected_tier, trigger_line)
                pair = (workload, simpoint, selected_tier, trigger_line,
                        target_line, physical_line)
                per_trigger[key] += 1
                pairs[pair] += 1
                trigger_targets[key].add(target_line)
                if physical_line >= 0:
                    trigger_physical_targets[key].add(physical_line)
            accepted[tier] += 1

    return workload, simpoint, per_trigger, pairs, trigger_targets, trigger_physical_targets, accepted, deferred


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_root", type=Path,
                        help="HBE+extra experiment root containing results/<workload>/.../pdip.sqlite")
    parser.add_argument("--output", type=Path,
                        help="Output directory (default: <run_root>/analysis-trigger-target)")
    args = parser.parse_args()
    root = args.run_root.resolve()
    output = (args.output or root / "analysis-trigger-target").resolve()
    databases = select_databases(root)
    if not databases:
        parser.error(f"no results/**/pdip.sqlite databases found under {root}")

    trigger_rows = []
    pair_rows = []
    distribution = Counter()
    summary = []
    for db in databases:
        workload, simpoint, per_trigger, pairs, targets, physical_targets, accepted, deferred = analyze_db(db, root)
        summary.append({"workload": workload, "simpoint": simpoint,
                        "database": str(db.relative_to(root)),
                        "hbe_accepted_events": accepted["hbe"],
                        "extra_accepted_events": accepted["extra"],
                        "extra_deferred_events": deferred})
        for key, event_count in sorted(per_trigger.items()):
            wl, sp, tier, trigger = key
            target_count = len(targets[key])
            trigger_rows.append({"workload": wl, "simpoint": sp, "tier": tier,
                                 "trigger_line_va": trigger,
                                 "accepted_events": event_count,
                                 "distinct_target_lines_va": target_count,
                                 "distinct_target_lines_pa": len(physical_targets[key])})
            distribution[(wl, sp, tier, target_count)] += 1
        for key, count in sorted(pairs.items()):
            wl, sp, tier, trigger, target, physical = key
            pair_rows.append({"workload": wl, "simpoint": sp, "tier": tier,
                              "trigger_line_va": trigger,
                              "target_line_va": target,
                              "target_line_pa": physical,
                              "delta_lines_va": target - trigger,
                              "accepted_events": count})

    output.mkdir(parents=True, exist_ok=True)
    write_csv(output / "per-trigger.csv", trigger_rows,
              ["workload", "simpoint", "tier", "trigger_line_va",
               "accepted_events", "distinct_target_lines_va",
               "distinct_target_lines_pa"])
    write_csv(output / "trigger-target-pairs.csv", pair_rows,
              ["workload", "simpoint", "tier", "trigger_line_va",
               "target_line_va", "target_line_pa", "delta_lines_va",
               "accepted_events"])
    write_csv(output / "target-count-distribution.csv",
              [{"workload": wl, "simpoint": sp, "tier": tier,
                "distinct_targets_per_trigger": count, "trigger_count": n}
               for (wl, sp, tier, count), n in sorted(distribution.items())],
              ["workload", "simpoint", "tier", "distinct_targets_per_trigger",
               "trigger_count"])
    write_csv(output / "collection-summary.csv", summary,
              ["workload", "simpoint", "database", "hbe_accepted_events",
               "extra_accepted_events", "extra_deferred_events"])
    print(f"databases={len(databases)} triggers={len(trigger_rows)} "
          f"accepted_hbe={sum(x['hbe_accepted_events'] for x in summary)} "
          f"accepted_extra={sum(x['extra_accepted_events'] for x in summary)} "
          f"output={output}")


if __name__ == "__main__":
    main()
