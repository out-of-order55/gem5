#!/usr/bin/env python3
"""Analyze PDIP/demand races from an accepted final-epoch provenance DB."""
import argparse
from collections import Counter
import csv
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import statistics


def csv_file(path, columns, rows):
    with path.open('w', newline='') as handle:
        writer = csv.writer(handle, lineterminator='\n')
        writer.writerow(columns)
        writer.writerows(rows)


def describe(values):
    values = sorted(values)
    return dict(count=len(values), min=values[0], mean=statistics.mean(values),
                median=statistics.median(values),
                p90=values[math.ceil(.9 * len(values)) - 1], max=values[-1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--job', type=Path, required=True)
    parser.add_argument('--validation', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    validation = json.loads(args.validation.read_text())
    config = json.loads((args.job / 'config.json').read_text())
    board = config['board']
    cache = board['cache_hierarchy']['l1icaches'][1]
    db_path = Path(cache['mshr_trace_db']).resolve()
    if not validation.get('ready') or Path(validation['db']).resolve() != db_path:
        raise ValueError('Require accepted validation for this database')
    cpu = board['processor']['cores'][1]['core']
    if cpu['clk_domain'] != board['clk_domain']['path']:
        raise ValueError('Resolve the actual core clock before converting ticks')
    period = board['clk_domain']['clock'][0]
    with sqlite3.connect(f'file:{db_path}?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        epoch = db.execute('SELECT MAX(epoch) FROM boundaries').fetchone()[0]
        if epoch != validation['epoch']:
            raise ValueError('Epoch changed since validation')
        records = db.execute('''
            SELECT h.*,r.origin_target,o.created AS demand_created,
                   o.translated AS demand_translated
            FROM mshr_hits h JOIN requests r ON r.id=h.request_id
            JOIN requests o ON o.id=h.owner_request_id
            WHERE h.epoch=? AND h.origin='pdip' AND h.stage='admission'
              AND h.owner_origin='demand' AND h.ftq=h.owner_ftq
              AND h.core=h.owner_core AND h.tid=h.owner_tid
            ORDER BY h.event_id
        ''', (epoch,)).fetchall()
        outcome_rows = db.execute('''
            SELECT e.kind,e.stage,(r.target_va-r.trigger)/64 AS offset_lines,
                   COUNT(*) AS count FROM events e
            JOIN requests r ON r.id=e.request
            WHERE e.epoch=? AND r.origin='pdip'
              AND e.kind IN ('allocate','mshr_hit','cache_hit')
            GROUP BY 1,2,3 ORDER BY 1,2,3
        ''', (epoch,)).fetchall()
    if not records:
        raise ValueError('No same-FTQ demand-owned admission hits')
    for row in records:
        assert row['target_va'] == row['owner_target_va']
        assert row['created'] <= row['demand_created']
        assert row['created'] <= row['translated'] <= row['tick']
        assert row['allocated'] <= row['tick']
    metrics = {
        'pdip_creation_lead_over_demand_cycles':
            lambda r: (r['demand_created'] - r['created']) / period,
        'pdip_translation_cycles':
            lambda r: (r['translated'] - r['created']) / period,
        'translation_complete_to_admission_cycles':
            lambda r: (r['tick'] - r['translated']) / period,
        'demand_translation_cycles':
            lambda r: (r['demand_translated'] - r['demand_created']) / period,
        'demand_mshr_age_at_hit_cycles':
            lambda r: (r['tick'] - r['allocated']) / period,
    }
    timing = {name: describe([fn(row) for row in records])
              for name, fn in metrics.items()}
    offsets = Counter((r['target_va'] - r['trigger']) // 64 for r in records)
    tests = {
        'created_same_tick': lambda r: r['created'] == r['demand_created'],
        'pdip_created_earlier': lambda r: r['created'] < r['demand_created'],
        'pdip_zero_observed_translation_latency':
            lambda r: r['translated'] == r['created'],
        'pdip_translation_before_demand_allocation':
            lambda r: r['translated'] < r['allocated'],
        'pdip_translation_same_tick_demand_allocation':
            lambda r: r['translated'] == r['allocated'],
        'pdip_translation_after_demand_allocation':
            lambda r: r['translated'] > r['allocated'],
        'pdip_nominal_ready_no_later_than_demand_allocation':
            lambda r: r['translated'] + period <= r['allocated'],
        'demand_allocated_at_translation_completion':
            lambda r: r['allocated'] == r['demand_translated'],
    }
    counts = {name: sum(test(row) for row in records)
              for name, test in tests.items()}
    args.out.mkdir(parents=True, exist_ok=True)
    csv_file(args.out / 'distance.csv', ['target_minus_lookup_lines', 'count'],
             sorted(offsets.items()))
    csv_file(args.out / 'timing.csv',
             ['metric', 'count', 'min', 'mean', 'median', 'p90', 'max'],
             [(name, *(item[k] for k in ('count', 'min', 'mean', 'median', 'p90', 'max')))
              for name, item in timing.items()])
    csv_file(args.out / 'timing-counts.csv', ['condition', 'count', 'percent'],
             [(name, n, 100 * n / len(records)) for name, n in counts.items()])
    csv_file(args.out / 'all-outcomes-distance.csv',
             ['kind', 'stage', 'target_minus_lookup_lines', 'count'],
             [tuple(row) for row in outcome_rows])
    fields = ['event_id', 'request_id', 'allocation', 'ftq', 'trigger',
              'target_va', 'origin_target', 'owner_request_id', 'owner_ftq',
              'owner_target_va', 'created', 'translated', 'demand_created',
              'demand_translated', 'allocated', 'tick']
    csv_file(args.out / 'same-ftq-events.csv', fields + list(metrics),
             [[*(row[k] for k in fields), *(fn(row) for fn in metrics.values())]
              for row in records])
    # Example preserves real event identity; relative times avoid unwieldy ticks.
    example = next(r for r in records
                   if r['created'] == r['demand_created'] == r['translated']
                   and r['allocated'] == r['demand_translated']
                   and r['tick'] - r['created'] <= period * 1.01)
    example_json = {key: example[key] for key in fields}
    for name in ('created', 'translated', 'demand_created', 'demand_translated',
                 'allocated', 'tick'):
        example_json[name + '_relative_cycles'] = (
            example[name] - example['created']) / period
    summary = dict(epoch=epoch, workload=args.job.parent.parent.name,
                   ticks_per_cycle=period, count=len(records),
                   unique_ftqs=len({r['ftq'] for r in records}),
                   unique_allocations=len({r['allocation'] for r in records}),
                   signed_line_offsets=dict(offsets), timing=timing,
                   counts=counts, example=example_json,
                   limitations=['VA offset is not dynamic control-flow distance',
                                'post-translation delay includes fixed latency, queue and scheduling',
                                'same-tick timestamps do not encode intra-tick ordering'])
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.8))
    axes[0].bar([str(k) for k in sorted(offsets)],
                [offsets[k] for k in sorted(offsets)])
    axes[0].set_xlabel('Target minus PDIP lookup key (64B lines)')
    axes[0].set_ylabel('Same-FTQ demand-owned admission hits')
    for name, label in [('pdip_creation_lead_over_demand_cycles', 'PDIP creation lead'),
                        ('translation_complete_to_admission_cycles', 'After translation')]:
        values = sorted(metrics[name](row) for row in records)
        axes[1].plot(values, [(i + 1) / len(values) for i in range(len(values))], label=label)
    axes[1].set_xlabel('Core cycles')
    axes[1].set_ylabel('Cumulative fraction')
    axes[1].legend()
    fig.suptitle(f'Twitter ROI: {len(records)} same-FTQ demand-owned MSHR hits')
    fig.tight_layout()
    for extension in ('png', 'pdf'):
        fig.savefig(args.out / f'distance-and-timing.{extension}')
    plt.close(fig)
    summary['analyzer_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    (args.out / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
