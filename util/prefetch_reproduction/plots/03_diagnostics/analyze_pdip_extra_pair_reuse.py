#!/usr/bin/env python3
"""Analyze completed extra64 overflow traces without inventing victim identities.

Measured insert/update/eviction counters are kept separate from VA-pair frequency
and an explicitly simplified sampled-training-only LRU replay. The overflow DB
does not contain CR3/context, extra lookup recency, or the warmup resident keys.
"""
import argparse
from collections import Counter, OrderedDict, defaultdict
import csv
import json
from pathlib import Path
import sqlite3
import sys

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / 'util/prefetch_reproduction'))
import common


def address(value):
    return '0x%016x' % (value & ((1 << 64) - 1))


def count_for_share(counts, fraction):
    threshold = sum(counts) * fraction
    subtotal = 0
    for index, value in enumerate(sorted(counts, reverse=True), 1):
        subtotal += value
        if subtotal >= threshold:
            return index
    return 0


def write_csv(path, rows):
    if not rows:
        return
    with path.open('x', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def analyze(root, out):
    validation = json.loads((root / 'analysis/validation.json').read_text())
    if not validation['passed'] or validation['completed'] != 4:
        raise ValueError('Requires the existing completed four-workload data validation')
    if out.exists():
        raise ValueError('Use a fresh output directory: ' + str(out))
    summaries, triggers, pairs, replays, examples = [], [], [], [], []
    tasks = json.loads((root / 'commands.json').read_text())
    for task in tasks:
        workload = task['workload']
        run = root / 'results' / workload / 'hbe_extra64' / ('simpoint-%s' % task['sid'])
        board = json.loads((run / 'config.json').read_text())['board']
        pf = board['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1]
        stats = common.stats_blocks(run / 'stats.txt')[-1]
        get = lambda name: int(stats[pf['path'] + '.' + name])
        with sqlite3.connect((run / 'pdip.sqlite.core1').as_uri() + '?mode=ro', uri=True) as db:
            events = db.execute('SELECT id,tick,source,target,selected '
                                'FROM pdip_target_overflow_events ORDER BY id').fetchall()
        counts = Counter((e[2], e[3]) for e in events)
        sampled = [e for e in events if e[4]]
        selected_counts = Counter((e[2], e[3]) for e in sampled)
        assert len(events) == get('targetAddressOverflows')
        assert len(sampled) == get('targetAddressOverflowsVaSelected')
        inserted, updated, evicted = (get('overflowExtra' + name) for name in
                                      ('Accepted', 'Updated', 'Evicted'))
        assert inserted + updated + evicted == len(sampled)
        by_source = defaultdict(Counter)
        first, last = {}, {}
        for event in events:
            key = event[2:4]
            by_source[key[0]][key[1]] += 1
            first.setdefault(key, event)
            last[key] = event
        for (source, target), count in counts.most_common():
            key = source, target
            pairs.append(dict(workload=workload, source=address(source),
                              target=address(target), events=count,
                              selected=selected_counts[key], first_id=first[key][0],
                              last_id=last[key][0], first_tick=first[key][1],
                              last_tick=last[key][1]))
        for source, targets in sorted(by_source.items(), key=lambda x: sum(x[1].values()), reverse=True):
            total = sum(targets.values())
            triggers.append(dict(workload=workload, source=address(source), events=total,
                unique_targets=len(targets),
                sampled_unique_targets=sum(selected_counts[source, target] > 0 for target in targets),
                targets_for_80pct=count_for_share(list(targets.values()), .8),
                targets_for_90pct=count_for_share(list(targets.values()), .9),
                top2_event_pct=100 * sum(x for _, x in targets.most_common(2)) / total))
        summary = dict(workload=workload, overflow_events=len(events),
            unique_va_pairs=len(counts), one_event_va_pairs=sum(x == 1 for x in counts.values()),
            one_event_pair_event_pct=100 * sum(x == 1 for x in counts.values()) / len(events),
            repeat_after_first_event_pct=100 * (len(events) - len(counts)) / len(events),
            selected=len(sampled), selected_unique_va_pairs=len(selected_counts),
            actual_inserted=inserted, actual_updated=updated, actual_evicted=evicted,
            actual_update_pct=100 * updated / len(sampled),
            repeat_va_replacement_lower_bound=max(0, evicted - len(selected_counts)),
            hottest64_va_pair_event_pct=100 * sum(x for _, x in counts.most_common(64)) / len(events),
            fixed_va_pairs_for_80pct=count_for_share(list(counts.values()), .8),
            fixed_va_pairs_for_90pct=count_for_share(list(counts.values()), .9))
        summaries.append(summary)
        previous = {}
        spans = []
        for index, event in enumerate(sampled):
            key = event[2:4]
            if key in previous:
                prev = previous[key]
                middle = sampled[prev + 1:index]
                distinct = len({e[2:4] for e in middle})
                if distinct >= 64:
                    spans.append(dict(workload=workload, source=address(key[0]),
                        target=address(key[1]), pair_events=counts[key],
                        pair_selected_events=selected_counts[key],
                        previous_db_id=sampled[prev][0], next_db_id=event[0],
                        previous_tick=sampled[prev][1], next_tick=event[1],
                        intervening_sampled_events=len(middle),
                        intervening_distinct_other_va_pairs=distinct,
                        intervening_same_source_distinct_targets=len({e[3] for e in middle if e[2] == key[0]})))
            previous[key] = index
        summary['selected_reuses_with_64_other_va_pairs_between'] = len(spans)
        examples.extend(sorted(spans, key=lambda x: (x['pair_events'], x['intervening_distinct_other_va_pairs']), reverse=True)[:5])
        # This replay deliberately excludes warmup, CR3/context, and all lookup
        # refreshes. It is a locality diagnostic, never the actual table trace.
        for capacity in (64, 128, 256):
            stack = OrderedDict()
            seen = set()
            hit = cold = capacity_miss = 0
            for event in sampled:
                key = event[2:4]
                if key in stack:
                    hit += 1
                    stack.move_to_end(key)
                else:
                    if key in seen:
                        capacity_miss += 1
                    else:
                        cold += 1
                    if len(stack) == capacity:
                        stack.popitem(last=False)
                    stack[key] = None
                seen.add(key)
            assert hit + cold + capacity_miss == len(sampled)
            replays.append(dict(workload=workload, model='VA-pair sampled-training-only empty-start LRU',
                capacity=capacity, hits=hit, first_seen_misses=cold,
                recurrent_capacity_misses=capacity_miss, hit_pct=100 * hit / len(sampled)))
    out.mkdir(parents=True)
    for name, rows in [('summary.csv', summaries), ('per-trigger.csv', triggers),
                       ('per-pair.csv', pairs), ('reuse-examples.csv', examples),
                       ('simplified-lru.csv', replays)]:
        write_csv(out / name, rows)
    report = dict(scope='Four completed core1 100M ROIs; extra64 overflow subset only',
        measured='Actual sampled-update/insert/eviction counters; exact overflow VA-pair event order',
        frequency_limit='Top64 and fixed-pair coverage are retrospective frequency weights, not actual lookup or useful-prefetch coverage.',
        replacement_bound='max(0, actual evictions - sampled unique VA pairs) is a lower bound on replacements of VA pairs already seen in this ROI; context-qualified reuse is unknown.',
        example_limit='IDs are actual DB rows. Intervening-pair counts are exact. They do not identify an actual victim or eviction tick.',
        replay_limit='Simplified LRU ignores warmup residents, CR3/context, all extra lookup refreshes, and issue limits; not a prediction of measured capacity scaling.',
        source_facts=['The table stores one metadata-key plus delta per entry.',
                      'Lookup promotes all matching source-key entries, although issue stops at targets_per_entry=2.',
                      'The metadata key includes source VA, address space (x86 CR3), context, and secure bit.'],
        summaries=summaries)
    (out / 'interpretation.json').write_text(json.dumps(report, indent=2) + '\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    labels = [r['workload'].replace('benchbase-', '').replace('.dacapo-new', '') for r in summaries]
    fig, axes = plt.subplots(1, 2, figsize=(11, 4))
    for ax, keys, legend, title in [
        (axes[0], ['actual_update_pct', 'hottest64_va_pair_event_pct'],
         ['Measured sampled-update residency', 'Retrospective top64 VA-pair event weight'], 'Residency and frequency (different denominators)'),
        (axes[1], ['repeat_after_first_event_pct', 'one_event_pair_event_pct'],
         ['Events after first occurrence of same VA pair', 'Events belonging to one-event VA pairs'], 'Observed VA-pair repetition')]:
        for j, (key, name) in enumerate(zip(keys, legend)):
            ax.bar([i + (j - .5) * .38 for i in range(len(labels))], [r[key] for r in summaries], width=.38, label=name)
        ax.set_xticks(range(len(labels)), labels, rotation=15)
        ax.set_ylim(0, 110)
        ax.set_ylabel('Percent')
        ax.set_title(title, fontsize=10)
        ax.legend(fontsize=7, loc='lower left')
    fig.tight_layout()
    for extension in ('png', 'pdf'):
        fig.savefig(out / ('pair-reuse.' + extension), dpi=180)
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    analyze(root, args.out.resolve() if args.out else root / 'analysis/pair-reuse')
