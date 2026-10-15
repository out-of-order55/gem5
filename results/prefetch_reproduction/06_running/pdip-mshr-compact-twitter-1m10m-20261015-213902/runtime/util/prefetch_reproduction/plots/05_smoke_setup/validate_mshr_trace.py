#!/usr/bin/env python3
"""Validate SQLite MSHR identity, lifetime joins, ROI and stats attribution."""
import argparse
import csv
import json
from pathlib import Path
import sqlite3


def require(ok, message):
    if not ok:
        raise ValueError(message)


def stats(path):
    result = {}
    for line in Path(path).read_text().splitlines():
        if 'Begin Simulation Statistics' in line:
            result = {}
        fields = line.split()
        if len(fields) >= 2 and not fields[0].startswith(('#', '-')):
            try:
                result[fields[0]] = float(fields[1])
            except ValueError:
                pass
    return result


def validate(db_path, stat_path, prefix):
    with sqlite3.connect(f'file:{db_path.resolve()}?mode=ro', uri=True) as db:
        require(db.execute('PRAGMA integrity_check').fetchall() == [('ok',)], 'integrity')
        require(not db.execute('PRAGMA foreign_key_check').fetchall(), 'foreign keys')
        one = lambda q: db.execute(q).fetchone()[0]
        metadata = db.execute('SELECT * FROM metadata').fetchall()
        require(len(metadata) == 1 and metadata[0][0] in (1, 2, 3), 'schema')
        version = metadata[0][0]
        mode = metadata[0][2] if version == 3 and len(metadata[0]) == 3 else 'full'
        require(version != 3 or mode == 'pdip-mshr', 'compact trace mode')
        if mode == 'pdip-mshr':
            require(one("SELECT COUNT(*) FROM events WHERE kind='cache_hit'") == 0,
                    'compact trace contains unrequested cache-hit detail')
            require(one("SELECT COUNT(*) FROM events e JOIN requests r ON r.id=e.request "
                        "WHERE e.kind='mshr_hit' AND r.origin!='pdip'") == 0,
                    'compact trace contains non-PDIP hit detail')
        cache = db.execute('SELECT cache FROM metadata').fetchone()[0]
        require(cache == prefix, f'configured instance {cache} != {prefix}')
        checks = {
            'duplicate_allocate': "SELECT COUNT(*) FROM allocations a WHERE (SELECT COUNT(*) FROM events e WHERE e.allocation=a.id AND e.kind='allocate') != 1",
            'retire_closure': "SELECT COUNT(*) FROM allocations a WHERE (SELECT COUNT(*) FROM events e WHERE e.allocation=a.id AND e.kind='retire') != (a.retired IS NOT NULL)",
            'owner_mismatch': "SELECT COUNT(*) FROM events e JOIN allocations a ON a.id=e.allocation WHERE e.kind='allocate' AND (e.request!=a.owner OR e.tick!=a.allocated)",
            'event_outside_lifetime': "SELECT COUNT(*) FROM events e JOIN allocations a ON a.id=e.allocation WHERE e.tick<a.allocated OR (a.retired IS NOT NULL AND e.tick>a.retired)",
            'overlapping_reuse': "SELECT COUNT(*) FROM allocations a JOIN allocations b ON a.slot=b.slot AND a.generation=b.generation+1 WHERE b.retired IS NULL OR b.retired>a.allocated",
            'missing_ftq': "SELECT COUNT(*) FROM requests WHERE origin IN ('fdip','pdip') AND (ftq IS NULL OR core IS NULL OR tid IS NULL OR trigger IS NULL)",
            'address_mismatch': "SELECT COUNT(*) FROM events e JOIN allocations a ON a.id=e.allocation JOIN requests r ON r.id=e.request WHERE e.kind IN ('mshr_hit','allocate','merge') AND (r.target_pa & -64)!=a.line",
            'missing_creation': "SELECT COUNT(*) FROM requests WHERE origin IN ('fdip','pdip','demand') AND created IS NULL",
            'translation_order': "SELECT COUNT(*) FROM requests WHERE translated IS NOT NULL AND translated<created",
            'missing_translation': "SELECT COUNT(*) FROM requests WHERE target_va IS NOT NULL AND origin IN ('fdip','pdip','demand') AND translated IS NULL",
        }
        for name, query in checks.items():
            require(one(query) == 0, name)
        for name in ('open', 'exit'):
            require(one(f"SELECT COUNT(*) FROM boundaries WHERE kind='{name}'") > 0, f'{name} boundary')
        epoch = one('SELECT MAX(epoch) FROM boundaries')
        values = stats(stat_path)
        pairs = [('fdip', 'prefetchers0'), ('pdip', 'prefetchers1')]
        comparisons = []
        not_recorded = []
        for origin, child in pairs:
            for kind, stat in [('mshr_hit', 'duplicateMshr'), ('cache_hit', 'duplicateCache'), ('allocate', 'accepted')]:
                if mode == 'pdip-mshr' and (kind == 'cache_hit' or
                        (kind == 'mshr_hit' and origin != 'pdip')):
                    not_recorded.append(dict(origin=origin, stat=stat,
                                             status='not_recorded'))
                    continue
                stage_filter = '' if kind == 'allocate' else " AND e.stage='admission'"
                count = one(f"SELECT COUNT(*) FROM events e JOIN requests r ON r.id=e.request WHERE e.epoch={epoch} AND r.origin='{origin}' AND e.kind='{kind}'" + stage_filter)
                key = f'{prefix}.prefetcher.{child}.prefetchMetricsV2.{stat}'
                require(key in values, 'missing configured stat: ' + key)
                require(count == values[key], f'{key}: DB={count} stats={values[key]}')
                comparisons.append(dict(origin=origin, stat=stat, count=count))
        rows = db.execute("SELECT stage,origin,owner_origin,COUNT(*) FROM mshr_hits GROUP BY stage,origin,owner_origin ORDER BY 1,2,3").fetchall()
        return dict(db=str(db_path), cache=cache, epoch=epoch,
                    schema_version=version, trace_mode=mode,
                    not_recorded=not_recorded,
                    allocations=one('SELECT COUNT(*) FROM allocations'),
                    retired=one('SELECT COUNT(*) FROM allocations WHERE retired IS NOT NULL'),
                    pending=one('SELECT COUNT(*) FROM allocations WHERE retired IS NULL'),
                    reused_slots=one('SELECT COUNT(*) FROM (SELECT slot FROM allocations GROUP BY slot HAVING MAX(generation)>1)'),
                    cross_origin_hits=one('SELECT COUNT(*) FROM mshr_hits WHERE origin!=owner_origin'),
                    demand_merged_hits=one('SELECT COUNT(*) FROM mshr_hits WHERE demand_merged_before_hit'),
                    checks=list(checks),
                    stats_comparisons=comparisons, hit_groups=rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--db', type=Path, required=True)
    p.add_argument('--stats', type=Path, required=True)
    p.add_argument('--prefix', required=True)
    p.add_argument('--control-stats', type=Path)
    p.add_argument('--require-all-origins', action='store_true')
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    result = validate(a.db, a.stats, a.prefix)
    if a.require_all_origins:
        with sqlite3.connect(a.db) as db:
            owners = {r[0] for r in db.execute('SELECT DISTINCT owner_origin FROM mshr_hits')}
            stages = {r[0] for r in db.execute('SELECT DISTINCT stage FROM mshr_hits')}
        require({'fdip','pdip','demand'} <= owners, f'owner coverage {owners}')
        require({'admission','translation_snoop'} <= stages, f'stage coverage {stages}')
        require(result['reused_slots'] and result['cross_origin_hits'], 'reuse/cross-source coverage')
    if a.control_stats:
        on, off = stats(a.stats), stats(a.control_stats)
        keys = [k for k in on if (k.startswith(a.prefix + '.') or k.endswith(('.ipc','.numCycles','.numInsts'))) and k in off]
        keys += [k for k in ('simTicks','simInsts','simOps') if k in on and k in off]
        mismatch = [k for k in keys if on[k] != off[k] and not (on[k] != on[k] and off[k] != off[k])]
        require(not mismatch, f'DB on/off simulated counters differ: {mismatch[:10]}')
        result['identical_control_counters'] = len(keys)
    with (a.out/'hits.csv').open('w') as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(['stage','origin','owner_origin','count'])
        writer.writerows(result['hit_groups'])
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(10,4))
    rows = result['hit_groups']
    ax.bar(range(len(rows)), [r[3] for r in rows])
    ax.set_xticks(range(len(rows)), [f'{r[0]}\n{r[1]} -> {r[2]}' for r in rows], rotation=45, ha='right')
    ax.set_ylabel('MSHR hit events (smoke only)')
    fig.tight_layout()
    for ext in ('png','pdf'):
        fig.savefig(a.out/f'hits.{ext}')
    result['ready'] = True
    (a.out/'validation.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))


if __name__ == '__main__':
    main()
