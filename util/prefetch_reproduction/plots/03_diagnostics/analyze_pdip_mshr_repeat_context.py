#!/usr/bin/env python3
"""Describe PDIP self-duplicates in an accepted compact-MSHR final ROI."""

import argparse
import csv
import json
from pathlib import Path
import sqlite3


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    acceptance = json.loads((root / 'analysis/acceptance.json').read_text())
    validation = json.loads((root / 'analysis/validation.json').read_text())
    if not acceptance.get('ready') or not validation.get('ready'):
        raise ValueError('Complete primary acceptance before context analysis')
    epoch = acceptance['epoch']
    if epoch != validation['epoch']:
        raise ValueError('Acceptance and validation epochs differ')
    job = root / ('formal/' + acceptance['workload'] + '/pdip/simpoint-' +
                  str(acceptance['sid']))
    config = json.loads((job / 'config.json').read_text())
    cache = config['board']['cache_hierarchy']['l1icaches'][1]
    db_path = Path(cache['mshr_trace_db']).resolve()
    if db_path != Path(validation['db']).resolve():
        raise ValueError('Validation belongs to a different database')
    with sqlite3.connect(f'file:{db_path}?mode=ro', uri=True) as db:
        if db.execute('SELECT MAX(epoch) FROM boundaries').fetchone()[0] != epoch:
            raise ValueError('Database epoch differs from acceptance')
        missing_context = db.execute('''
            SELECT COUNT(*) FROM mshr_hits h
            LEFT JOIN pdip_key_context r ON r.request=h.request_id
            LEFT JOIN pdip_key_context o ON o.request=h.owner_request_id
            WHERE h.epoch=? AND h.origin='pdip' AND h.owner_origin='pdip'
              AND (r.request IS NULL OR o.request IS NULL
                   OR r.table_lookup_key IS NOT h.trigger
                   OR o.table_lookup_key IS NOT h.owner_trigger)
        ''', (epoch,)).fetchone()[0]
        if missing_context:
            raise ValueError('Missing or inconsistent PDIP lookup context')
        rows = db.execute('''
            SELECT stage,COUNT(*),
                   SUM(core=owner_core AND tid=owner_tid),
                   SUM(core=owner_core AND tid=owner_tid AND ftq=owner_ftq),
                   SUM(trigger=owner_trigger),
                   SUM((target_va & -64)=(owner_target_va & -64)),
                   COUNT(DISTINCT allocation),
                   SUM(demand_merged_before_hit),AVG(tick-allocated)
            FROM mshr_hits
            WHERE epoch=? AND origin='pdip' AND owner_origin='pdip'
            GROUP BY stage ORDER BY stage
        ''', (epoch,)).fetchall()
        overlap = db.execute('''
            SELECT COUNT(*) FROM (
                SELECT e.request FROM events e JOIN requests r ON r.id=e.request
                WHERE e.epoch=? AND e.kind='mshr_hit' AND r.origin='pdip'
                GROUP BY e.request HAVING COUNT(DISTINCT e.stage)>1)
        ''', (epoch,)).fetchone()[0]
    fields = ['stage', 'pdip_owner_hits', 'same_core_tid', 'same_ftq',
              'same_lookup_key', 'same_target_va_line', 'distinct_allocations',
              'demand_merged_before_hit', 'mean_mshr_age_ticks']
    records = [dict(zip(fields, row)) for row in rows]
    for row in records:
        row['workload'] = acceptance['workload']
        row['sid'] = acceptance['sid']
        row['epoch'] = epoch
        row['same_lookup_key_fraction'] = (row['same_lookup_key'] /
                                           row['pdip_owner_hits'])
    output = root / 'analysis'
    with (output / 'repeat-context.csv').open('w', newline='') as handle:
        writer = csv.DictWriter(
            handle, fieldnames=fields + ['workload', 'sid', 'epoch',
                                         'same_lookup_key_fraction'])
        writer.writeheader()
        writer.writerows(records)
    summary = {
        'ready': True, 'epoch': epoch, 'db': str(db_path), 'stages': records,
        'request_ids_observed_at_both_mshr_hit_stages': overlap,
        'limits': 'Final ROI; lookup key is recorded table_lookup_key, not '
                  'event_trigger_line. Counts are per-stage events; no common '
                  'hit-rate denominator or causal/performance inference. '
                  'Same FTQ requires matching core, tid and FTQ. '
                  'MSHR ages are ticks, not cycles.'}
    (output / 'repeat-context.json').write_text(
        json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
