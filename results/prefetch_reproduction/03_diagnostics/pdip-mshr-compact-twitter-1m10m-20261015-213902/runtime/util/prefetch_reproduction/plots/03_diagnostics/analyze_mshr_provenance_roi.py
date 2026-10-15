#!/usr/bin/env python3
"""Summarize one validated PDIP DB using only the final statistics epoch."""
import argparse
import csv
import json
from pathlib import Path
import sqlite3


def write_csv(path, fields, rows):
    with path.open('w', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(fields)
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--job', type=Path, required=True)
    parser.add_argument('--validation', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    validation = json.loads(args.validation.read_text())
    if not validation.get('ready'):
        raise ValueError('Run the lifecycle/statistics validator first')
    config = json.loads((args.job / 'config.json').read_text())
    cache = config['board']['cache_hierarchy']['l1icaches'][1]
    db_path = Path(cache['mshr_trace_db']).resolve()
    if Path(validation['db']).resolve() != db_path:
        raise ValueError('Validation belongs to a different database')
    if validation['cache'] != cache['path']:
        raise ValueError('Validation belongs to a different cache')
    args.out.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(f'file:{db_path}?mode=ro', uri=True) as db:
        epoch = db.execute('SELECT MAX(epoch) FROM boundaries').fetchone()[0]
        if epoch != validation['epoch']:
            raise ValueError('Validation belongs to a different epoch')
        events = db.execute('''
            SELECT e.stage,e.kind,COUNT(*) FROM events e
            JOIN requests r ON r.id=e.request
            WHERE e.epoch=? AND r.origin='pdip'
            GROUP BY e.stage,e.kind ORDER BY e.stage,e.kind
        ''', (epoch,)).fetchall()
        hits = db.execute('''
            SELECT stage,owner_origin,COUNT(*),
                   SUM(demand_merged_before_hit),AVG(tick-allocated)
            FROM mshr_hits WHERE epoch=? AND origin='pdip'
            GROUP BY stage,owner_origin ORDER BY stage,owner_origin
        ''', (epoch,)).fetchall()
        totals = {}
        for stage, _, count, _, _ in hits:
            totals[stage] = totals.get(stage, 0) + count
        owner_rows = [(*row[:3], 100 * row[2] / totals[row[0]], *row[3:])
                      for row in hits]
        examples = db.execute('''
            SELECT stage,owner_origin,core,tid,ftq,trigger,
                   owner_core,owner_tid,owner_ftq,owner_trigger,COUNT(*)
            FROM mshr_hits WHERE epoch=? AND origin='pdip'
            GROUP BY stage,owner_origin,core,tid,ftq,trigger,
                     owner_core,owner_tid,owner_ftq,owner_trigger
            ORDER BY COUNT(*) DESC,stage,owner_origin,ftq LIMIT 20
        ''', (epoch,)).fetchall()
        relations = db.execute('''
            SELECT stage,owner_origin,
                   CASE WHEN owner_ftq IS NULL OR ftq IS NULL
                             OR owner_core IS NULL OR core IS NULL
                             OR owner_tid IS NULL OR tid IS NULL THEN 'unknown'
                        WHEN core=owner_core AND tid=owner_tid AND ftq=owner_ftq
                             THEN 'same_ftq' ELSE 'different_ftq' END,
                   COUNT(*)
            FROM mshr_hits WHERE epoch=? AND origin='pdip'
            GROUP BY 1,2,3 ORDER BY 1,2,3
        ''', (epoch,)).fetchall()
    write_csv(args.out / 'pdip-events-roi.csv', ['stage', 'kind', 'count'], events)
    write_csv(args.out / 'pdip-owners-roi.csv',
              ['stage', 'owner_origin', 'count', 'percent_of_stage_mshr_hits',
               'demand_merged_before_hit', 'mean_mshr_age_ticks'], owner_rows)
    write_csv(args.out / 'pdip-ftq-examples-roi.csv',
              ['stage', 'owner_origin', 'core', 'tid', 'ftq', 'trigger',
               'owner_core', 'owner_tid', 'owner_ftq', 'owner_trigger', 'count'],
              examples)
    write_csv(args.out / 'pdip-ftq-relations-roi.csv',
              ['stage', 'owner_origin', 'relation', 'count'], relations)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    stages = sorted(totals)
    fig, ax = plt.subplots(figsize=(7, 4))
    bottom = [0] * len(stages)
    for origin in ('demand', 'fdip', 'pdip', 'unknown'):
        counts = [sum(row[2] for row in hits
                      if row[0] == stage and row[1] == origin) for stage in stages]
        ax.bar(stages, counts, bottom=bottom, label=origin)
        bottom = [left + right for left, right in zip(bottom, counts)]
    ax.set_ylabel('PDIP MSHR hit events in final epoch')
    ax.set_title(f'{args.job.parent.parent.name}, epoch {epoch}')
    ax.legend(title='Initial MSHR owner')
    fig.tight_layout()
    for extension in ('png', 'pdf'):
        fig.savefig(args.out / f'pdip-owners-roi.{extension}')
    plt.close(fig)
    summary = dict(db=str(db_path), epoch=epoch, events=events,
                   owner_rows=owner_rows, ftq_relations=relations,
                   stage_mshr_totals=totals,
                   scope='final epoch only; carry-in allocation owners retained')
    (args.out / 'roi-summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
