#!/usr/bin/env python3
"""Extract observable duplicate scenarios; leave unsupported causes unknown."""

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3


def write_csv(path, records):
    with path.open('w', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(records[0]),
                                lineterminator='\n')
        writer.writeheader()
        writer.writerows(records)


def hex_address(value):
    return None if value is None else hex(value & ((1 << 64) - 1))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    if args.out.exists():
        raise ValueError('Choose a new analysis output directory')
    accepted = json.loads((root / 'analysis/acceptance.json').read_text())
    validated = json.loads((root / 'analysis/validation.json').read_text())
    if not accepted['ready'] or not validated['ready']:
        raise ValueError('Primary acceptance is required')
    epoch = accepted['epoch']
    if epoch != validated['epoch']:
        raise ValueError('Acceptance and validation epochs differ')
    job = root / 'formal' / accepted['workload'] / 'pdip' / (
        'simpoint-' + str(accepted['sid']))
    board = json.loads((job / 'config.json').read_text())['board']
    cache = board['cache_hierarchy']['l1icaches'][1]
    pdip = next(p for p in cache['prefetcher']['prefetchers']
                if p['type'] == 'PriorityDirectedPrefetcher')
    if pdip['use_trigger_position'] or not pdip['virtual_targets'] or \
            pdip['pdip_key_mode'] != 'unified-trigger':
        raise ValueError('These predicates require the accepted raw-VA line key')
    period = board['clk_domain']['clock'][0]
    db_path = Path(cache['mshr_trace_db']).resolve()
    if db_path != Path(validated['db']).resolve():
        raise ValueError('Database does not match accepted measurement')

    common = '''FROM mshr_hits h
        JOIN pdip_key_context c ON c.request=h.request_id
        LEFT JOIN pdip_key_context o ON o.request=h.owner_request_id
        WHERE h.epoch=? AND h.origin='pdip' '''
    predicates = {
        'same_line_disjoint_positions': '''AND h.owner_origin='pdip'
            AND h.trigger=h.owner_trigger
            AND (c.ftq_start & -64)=h.trigger
            AND (c.ftq_end & -64)=h.trigger
            AND (o.ftq_start & -64)=h.trigger
            AND (o.ftq_end & -64)=h.trigger
            AND c.ftq_start NOT IN (o.ftq_start,o.ftq_end)
            AND c.ftq_end NOT IN (o.ftq_start,o.ftq_end)''',
        'different_key_same_target': '''AND h.owner_origin='pdip'
            AND h.trigger!=h.owner_trigger
            AND (h.target_va & -64)=(h.owner_target_va & -64)''',
        'fdip_owner': "AND h.owner_origin='fdip'",
        'demand_owner': "AND h.owner_origin='demand'",
    }
    counts, examples, timelines = [], [], []
    with sqlite3.connect(f'file:{db_path}?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA query_only=ON')
        if db.execute('SELECT MAX(epoch) FROM boundaries').fetchone()[0] != epoch:
            raise ValueError('Database epoch differs from acceptance')
        actual_admission = db.execute('''SELECT COUNT(*) FROM mshr_hits
            WHERE epoch=? AND origin='pdip' AND stage='admission' ''',
            (epoch,)).fetchone()[0]
        if actual_admission != accepted['pdip_admission_mshr_hits']:
            raise ValueError('Admission count differs from accepted scalar')
        kinds = [list(r) for r in db.execute(
            'SELECT DISTINCT kind,stage FROM events ORDER BY kind,stage')]
        tables = {r[0]: [col[1] for col in db.execute(
            'PRAGMA table_info(' + r[0] + ')')]
            for r in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        for scenario, predicate in predicates.items():
            found = {r['stage']: r['n'] for r in db.execute(
                'SELECT h.stage,COUNT(*) AS n ' + common + predicate +
                ' GROUP BY h.stage', (epoch,))}
            for stage in ('admission', 'translation_snoop'):
                counts.append({'workload': accepted['workload'],
                               'sid': accepted['sid'], 'epoch': epoch,
                               'scenario': scenario, 'stage': stage,
                               'events': found.get(stage, 0)})
            selected = db.execute('SELECT h.event_id ' + common + predicate +
                                  ' ORDER BY h.event_id LIMIT 1',
                                  (epoch,)).fetchone()
            if selected is None:
                raise ValueError('No example for ' + scenario)
            hit = dict(db.execute('SELECT * FROM mshr_hits WHERE event_id=?',
                                  (selected[0],)).fetchone())
            owner = dict(db.execute('SELECT * FROM requests WHERE id=?',
                                    (hit['owner_request_id'],)).fetchone())
            request = dict(db.execute('SELECT * FROM requests WHERE id=?',
                                      (hit['request_id'],)).fetchone())
            contexts = [db.execute(
                'SELECT * FROM pdip_key_context WHERE request=?',
                (rid,)).fetchone() for rid in (owner['id'], request['id'])]
            if hit['retired'] is None:
                raise ValueError('Example is not retired')
            if not hit['allocated'] <= hit['tick'] <= hit['retired']:
                raise ValueError('Hit is outside allocation lifetime')
            if (request['target_pa'] & -64) != hit['line'] or \
                    (owner['target_pa'] & -64) != hit['line'] or \
                    request['secure'] != owner['secure']:
                raise ValueError('Physical/security identity differs')
            lifecycle = [dict(r) for r in db.execute('''
                SELECT id,kind,tick,epoch,stage,request FROM events
                WHERE allocation=? AND (kind IN ('allocate','retire') OR id=?)
                ORDER BY id''', (hit['allocation'], hit['event_id']))]
            if [e['kind'] for e in lifecycle] != ['allocate','mshr_hit','retire']:
                raise ValueError('Example allocation is not uniquely closed')
            anchor = owner['created']
            example = {
                'scenario': scenario, 'stage': hit['stage'],
                'allocation': hit['allocation'], 'event_id': hit['event_id'],
                'owner_origin': owner['origin'], 'core': request['core'],
                'tid': request['tid'], 'owner_request': owner['id'],
                'request': request['id'], 'owner_ftq': owner['ftq'],
                'ftq': request['ftq'],
                'owner_lookup_key': (hex_address(owner['trigger'])
                                     if owner['origin'] == 'pdip' else None),
                'lookup_key': hex_address(request['trigger']),
                'target_va': hex_address(request['target_va']),
                'target_pa': hex_address(request['target_pa']),
                'owner_ftq_start': hex_address(contexts[0]['ftq_start'])
                    if contexts[0] else None,
                'owner_ftq_end': hex_address(contexts[0]['ftq_end'])
                    if contexts[0] else None,
                'ftq_start': hex_address(contexts[1]['ftq_start']),
                'ftq_end': hex_address(contexts[1]['ftq_end']),
                'owner_created_tick': anchor,
                'owner_translated_cycle': (owner['translated'] - anchor) / period,
                'allocated_cycle': (hit['allocated'] - anchor) / period,
                'request_created_cycle': (request['created'] - anchor) / period,
                'request_translated_cycle': (request['translated'] - anchor) / period,
                'duplicate_hit_cycle': (hit['tick'] - anchor) / period,
                'retired_cycle': (hit['retired'] - anchor) / period,
            }
            examples.append(example)
            for event in lifecycle:
                timelines.append({'scenario': scenario,
                                  'allocation': hit['allocation'],
                                  **event,
                                  'cycles_since_owner_created':
                                      (event['tick'] - anchor) / period})

    statuses = [
        {'case': 1, 'scenario': 'repeated_function_entry',
         'status': 'not_identifiable', 'events': None,
         'reason': 'Repeated FTQs do not distinguish calls, loops or refetch. '
                   'The compact DB contains no call stack or committed path.'},
        {'case': 2, 'scenario': 'same_line_disjoint_positions',
         'status': 'observed_strict_subset', 'events': None,
         'reason': 'Both FTQs lie inside the common lookup line and their '
                   'endpoint sets are disjoint. Not a full alias census.'},
        {'case': 3, 'scenario': 'different_key_same_target',
         'status': 'observed', 'events': None,
         'reason': 'PDIP owner and duplicate have different persisted lookup '
                   'keys and the same target VA line.'},
        {'case': 4, 'scenario': 'fdip_or_demand_owner',
         'status': 'observed', 'events': None,
         'reason': 'Allocation owner is FDIP or demand; later PDIP request '
                   'hits the identical live allocation.'},
        {'case': 5, 'scenario': 'squash_then_refetch',
         'status': 'not_identifiable', 'events': None,
         'reason': 'No squash, redirect or committed-path event is retained. '
                   'Event-trigger metadata alone cannot prove refetch.'},
    ]
    args.out.mkdir(parents=True, exist_ok=False)
    write_csv(args.out / 'scenario-status.csv', statuses)
    write_csv(args.out / 'scenario-counts.csv', counts)
    write_csv(args.out / 'examples.csv', examples)
    write_csv(args.out / 'example-events.csv', timelines)
    (args.out / 'selection-predicates.json').write_text(
        json.dumps({'common': common, 'predicates': predicates}, indent=2) + '\n')

    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(2, 2, figsize=(12, 7))
    for ax, row in zip(axes.flat, examples):
        ax.hlines(0, row['allocated_cycle'], row['retired_cycle'],
                  color='#278654', linewidth=4, label='Live MSHR')
        ax.hlines(1, row['request_created_cycle'], row['duplicate_hit_cycle'],
                  color='#4577a9', linewidth=2, label='Duplicate request')
        ax.plot(0, 0, 'o', color='#278654', label='Owner created')
        ax.plot(row['allocated_cycle'], 0, '*', color='#278654', markersize=11)
        ax.plot(row['request_created_cycle'], 1, 'o', color='#4577a9')
        ax.plot(row['duplicate_hit_cycle'], 1, 'x', color='#c23838',
                markersize=9, label='Duplicate dropped')
        ax.set_yticks([0, 1], [row['owner_origin'] + ' owner', 'PDIP duplicate'])
        ax.set_ylim(-0.6, 1.6)
        ax.set_xlabel('Cycles since owner request creation (500 ticks/cycle)')
        ax.set_title(row['scenario'] + '\nallocation ' + str(row['allocation']))
        ax.grid(axis='x', alpha=0.25)
    axes.flat[0].legend(loc='best', fontsize=8)
    fig.suptitle(accepted['workload'] + ' SP' + str(accepted['sid']) +
                 ', epoch ' + str(epoch) + '; observed examples only')
    fig.tight_layout()
    for extension in ('png', 'pdf'):
        fig.savefig(args.out / ('example-timelines.' + extension))
    plt.close(fig)
    digest = hashlib.sha256()
    with db_path.open('rb') as handle:
        for block in iter(lambda: handle.read(8 * 1024 * 1024), b''):
            digest.update(block)
    summary = {
        'ready': True, 'analysis_id': args.out.name,
        'created_at': datetime.now(timezone.utc).isoformat(),
        'measurement_root': str(root), 'workload': accepted['workload'],
        'sid': accepted['sid'], 'epoch': epoch, 'clock_period_ticks': period,
        'db': str(db_path), 'database_sha256': digest.hexdigest(),
        'accepted_admission_mshr_hits': actual_admission,
        'config': {k: pdip[k] for k in (
            'pdip_key_mode', 'virtual_targets', 'use_trigger_position',
            'squash_prefetches', 'target_mask_bits', 'event_trigger_training')},
        'event_kinds': kinds, 'retained_table_columns': tables,
        'scenario_status': statuses, 'counts': counts, 'examples': examples,
        'limits': 'Read-only reanalysis of an accepted single-workload ROI. '
                  'Cases follow the first five rows in the prior explanation. '
                  'Unknown cases are not zero. Categories can overlap; do not '
                  'sum them as exhaustive causes. Line-key subset establishes '
                  'key coalescing but not IPC loss or instruction identity. '
                  'Lookup key is distinct from event_trigger_line. '
                  'No simulation or functional PDIP change.'}
    (args.out / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps({k: summary[k] for k in (
        'ready', 'analysis_id', 'clock_period_ticks', 'counts', 'examples')},
        indent=2))


if __name__ == '__main__':
    main()
