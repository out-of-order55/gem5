#!/usr/bin/env python3
"""Explain retained MSHR duplicates with timing and one exact allocation."""

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess


def write_csv(path, rows):
    with path.open('w', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]),
                                lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def function_body(source, name):
    start = source.index(name)
    opening = source.index('{', start)
    depth = 0
    for index in range(opening, len(source)):
        if source[index] == '{':
            depth += 1
        elif source[index] == '}':
            depth -= 1
            if depth == 0:
                return source[start:index + 1]
    raise ValueError('Unterminated source function: ' + name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    accepted = json.loads((root / 'analysis/acceptance.json').read_text())
    validated = json.loads((root / 'analysis/validation.json').read_text())
    if not accepted['ready'] or not validated['ready']:
        raise ValueError('Primary acceptance is required')
    job = root / ('formal/' + accepted['workload'] + '/pdip/simpoint-' +
                  str(accepted['sid']))
    config = json.loads((job / 'config.json').read_text())['board']
    cache = config['cache_hierarchy']['l1icaches'][1]
    db_path = Path(cache['mshr_trace_db']).resolve()
    if db_path != Path(validated['db']).resolve():
        raise ValueError('Database does not match acceptance')
    epoch = accepted['epoch']
    with sqlite3.connect(f'file:{db_path}?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        if db.execute('SELECT MAX(epoch) FROM boundaries').fetchone()[0] != epoch:
            raise ValueError('Database epoch differs from acceptance')
        groups = [dict(row) for row in db.execute('''
            SELECT stage,owner_origin,COUNT(*) AS hits,
                   SUM(created<allocated) AS created_before_allocation,
                   SUM(created=allocated) AS created_at_allocation_tick,
                   SUM(created>allocated) AS created_after_allocation,
                   SUM(translated<allocated) AS translated_before_allocation,
                   SUM(translated=allocated) AS translated_at_allocation_tick,
                   SUM(translated>allocated) AS translated_after_allocation,
                   SUM(translated=created) AS same_tick_translation,
                   SUM(tick=translated) AS hit_at_translation_tick,
                   AVG(tick-translated) AS mean_translation_to_hit_ticks
            FROM mshr_hits WHERE epoch=? AND origin='pdip'
            GROUP BY stage,owner_origin ORDER BY stage,owner_origin
        ''', (epoch,))]
        example_id = db.execute('''
            SELECT allocation FROM mshr_hits
            WHERE epoch=? AND origin='pdip' AND owner_origin='pdip'
            GROUP BY allocation
            HAVING MIN(trigger=owner_trigger)=1
               AND MIN((target_va & -64)=(owner_target_va & -64))=1
            ORDER BY COUNT(*) DESC,allocation LIMIT 1
        ''', (epoch,)).fetchone()[0]
        allocation = dict(db.execute('SELECT * FROM allocations WHERE id=?',
                                     (example_id,)).fetchone())
        owner = dict(db.execute('SELECT * FROM requests WHERE id=?',
                               (allocation['owner'],)).fetchone())
        fields = '''e.id AS event_id,e.kind,e.stage,e.tick,e.epoch,
            r.id AS request_id,r.origin,r.core,r.tid,r.ftq,r.trigger,
            r.target_va,r.target_pa,r.created,r.translated,
            c.ftq_start,c.ftq_end,c.event_trigger_pc,c.event_trigger_line,
            c.source_ftq,c.source_lookup_key,c.source_lookup_tick,c.event_tick'''
        events = [dict(row) for row in db.execute('SELECT ' + fields + '''
            FROM events e LEFT JOIN requests r ON r.id=e.request
            LEFT JOIN pdip_key_context c ON c.request=r.id
            WHERE e.allocation=? ORDER BY e.id
        ''', (example_id,))]
    if sum(row['hits'] for row in groups if row['stage'] == 'admission') != \
            accepted['pdip_admission_mshr_hits']:
        raise ValueError('Admission count differs from accepted scalar')
    if sum(row['kind'] == 'allocate' for row in events) != 1:
        raise ValueError('Example must contain exactly one allocation')
    if sum(row['kind'] == 'retire' for row in events) != 1:
        raise ValueError('Example must contain exactly one retirement')
    anchor = owner['created']
    for row in events:
        row['ticks_since_owner_created'] = row['tick'] - anchor
    requests = []
    for row in events:
        if row['request_id'] is None:
            continue
        record = dict(row)
        record['created_relative_ticks'] = row['created'] - anchor
        record['translated_relative_ticks'] = row['translated'] - anchor
        for name in ('trigger', 'target_va', 'target_pa', 'ftq_start', 'ftq_end',
                     'event_trigger_pc', 'event_trigger_line'):
            record[name + '_hex'] = hex(row[name] & ((1 << 64) - 1))
        requests.append(record)
    args.out.mkdir(parents=True, exist_ok=False)
    write_csv(args.out / 'timing-by-stage-owner.csv', groups)
    write_csv(args.out / 'example-events.csv', events)
    write_csv(args.out / 'example-requests.csv', requests)

    # Inspect the original binary source commit, rather than the new TLB code.
    repo = Path(__file__).resolve().parents[4]
    provenance = json.loads((root / 'provenance.json').read_text())
    commit = provenance['binary_build_source_commit']
    source_path = 'src/mem/cache/prefetch/pdip.cc'
    reference = subprocess.check_output(
        ['git', 'show', commit + ':' + source_path], cwd=repo, text=True)
    current = (repo / source_path).read_text()
    functions = ('lookupKey', 'notifyFTQInsert', 'issueTargets', 'enqueue',
                 'translationComplete', 'getPacket')
    source_checks = []
    excerpts = []
    for name in functions:
        full_name = 'PriorityDirectedPrefetcher::' + name
        original = function_body(reference, full_name)
        live = function_body(current, full_name)
        source_checks.append({
            'function': full_name,
            'current_matches_binary_source_commit': original == live,
            'reference_sha256': hashlib.sha256(original.encode()).hexdigest()})
        excerpts.append(original)
    tlb = subprocess.check_output(
        ['git', 'show', commit + ':src/arch/x86/tlb.cc'], cwd=repo, text=True)
    excerpts.append(function_body(tlb, 'TLB::translateTiming'))
    (args.out / 'source-reference.txt').write_text(
        'Binary build source commit: ' + commit + '\n\n' +
        '\n\n'.join(excerpts) + '\n')

    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    shown = ([row for row in requests if row['kind'] == 'allocate'] +
             [row for row in requests if row['stage'] == 'admission'][:3] +
             [row for row in requests if row['stage'] == 'translation_snoop'][:4])
    fig, ax = plt.subplots(figsize=(10, 5))
    for index, row in enumerate(shown):
        begin, end = row['created_relative_ticks'], row['ticks_since_owner_created']
        ax.hlines(index, begin, end, color='#4577a9', linewidth=2)
        ax.plot(begin, index, 'o', color='#4577a9')
        if row['kind'] == 'allocate':
            ax.hlines(index, end, allocation['retired'] - anchor,
                      color='#278654', linewidth=4)
            ax.plot(end, index, '*', color='#278654', markersize=12)
        else:
            ax.plot(end, index, 'x', color='#c23838', markersize=9)
    ax.axvline(allocation['allocated'] - anchor, linestyle='--',
               color='#278654', label='MSHR allocated')
    ax.axvline(allocation['retired'] - anchor, linestyle=':',
               color='#666666', label='MSHR retired')
    ax.set_yticks(range(len(shown)),
                 [f"FTQ {r['ftq']} / {r['stage'] or 'owner'}" for r in shown])
    ax.invert_yaxis()
    ax.set_xlabel('Ticks since owner request creation (blue: request waiting; red x: duplicate drop)')
    ax.set_title(f"{accepted['workload']} SP{accepted['sid']}, allocation {example_id}, epoch {epoch}")
    ax.legend(loc='lower right')
    fig.tight_layout()
    for extension in ('png', 'pdf'):
        fig.savefig(args.out / ('example-timeline.' + extension))
    plt.close(fig)
    summary = {
        'ready': True, 'analysis_id': args.out.name,
        'created_at': datetime.now(timezone.utc).isoformat(),
        'measurement_root': str(root), 'db': str(db_path),
        'database_sha256': hashlib.file_digest(db_path.open('rb'), 'sha256').hexdigest()
        if hasattr(hashlib, 'file_digest') else hashlib.sha256(db_path.read_bytes()).hexdigest(),
        'epoch': epoch, 'clock_period_ticks': config['clk_domain']['clock'][0],
        'timing_groups': groups, 'example_allocation': allocation,
        'example_owner': owner, 'source_commit': commit,
        'source_checks': source_checks,
        'limits': 'Read-only analysis of the accepted ROI. Cache-snoop misses, '
                  'PFQ insertion and arbitration decisions are not SQL events; '
                  'their ordering is inferred from retained timestamps and '
                  'the source path. FTQ prediction repetition is not proof '
                  'of a committed loop. Same-tick translation has zero elapsed '
                  'ticks; the DB has no per-request TLB-hit flag. No new simulation.'}
    (args.out / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
