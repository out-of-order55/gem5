#!/usr/bin/env python3
"""Expand an accepted 22-run capacity matrix into auditable per-line evidence.

Requires the frozen matrix analyzer's acceptance first. No simulation, changes
to frozen inputs, inferred address joins, or per-line counterfactual attribution.
"""
import argparse
from collections import deque
import csv
from datetime import datetime
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import sqlite3


def module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def write_csv(path, rows):
    assert rows, path
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def owners(db, request, owner):
    todo = deque([(request, str(request))])
    visited = set()
    while todo:
        node, path = todo.popleft()
        if node == owner:
            return path
        if node in visited:
            continue
        visited.add(node)
        for edge in db.execute('SELECT owner_request_id,stage FROM merges WHERE request_id=?', (node,)):
            todo.append((edge[0], path + ' --' + edge[1] + '--> ' + str(edge[0])))
    raise AssertionError(('missing explicit ownership path', request, owner))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    root, out = args.root.resolve(), args.out.resolve()
    matrix = module(root / 'runtime/capacity_line_matrix.py', 'capacity_matrix')
    validator = module(root / 'runtime/validate_capacity_line_trace.py', 'capacity_validator')
    manifest = matrix.frozen(root)
    gate = json.loads((root / 'analysis/validation.json').read_text())
    assert gate['passed'] and gate['completed'] == gate['total'] == 22
    assert gate['binary_sha256'] == manifest['binary_sha256']
    out.mkdir(parents=True, exist_ok=False)
    runs, owner_rows, demand_rows, samples, set_rows, provenance = [], [], [], [], [], []
    for entry in manifest['runs']:
        run = Path(entry['run_output'])
        accepted = json.loads((run / 'capacity-validation.json').read_text())
        assert accepted['passed']
        stats = validator.final_stats(run / 'stats.txt')
        cache = accepted['cache']
        context = dict(workload=entry['workload'], sid=str(entry['sid']), arm=entry['arm'])
        row = dict(context, ipc=stats['board.processor.cores1.core.ipc'],
                   cpu_cycles=int(stats['board.processor.cores1.core.numCycles']),
                   l2_demand_misses=int(stats[cache + '.demandMisses::total']),
                   l2_demand_accesses=int(stats[cache + '.demandAccesses::total']))
        row['l2_demand_miss_rate'] = row['l2_demand_misses'] / row['l2_demand_accesses']
        row.update(accepted['stats'])
        for key, value in accepted['stats'].items():
            assert value == stats[cache + '.capacityEvidence.' + key]
        db_path = run / 'capacity.sqlite'
        db = sqlite3.connect('file:' + str(db_path.resolve()) + '?mode=ro', uri=True)
        db.row_factory = sqlite3.Row
        epoch = db.execute('SELECT epoch FROM boundaries WHERE kind="dump" ORDER BY id DESC LIMIT 1').fetchone()[0]
        allocation_from = (' FROM allocations a JOIN events e ON e.id=a.id '
                           'JOIN events ev ON ev.id=e.prior_eviction ')
        demand_from = (' FROM demand_epochs d JOIN allocations a ON a.id=d.allocation '
                      'JOIN events e ON e.id=a.id JOIN events ev ON ev.id=e.prior_eviction ')
        owner_groups = [dict(x) for x in db.execute('''
            SELECT e.requestor_name AS allocation_owner, ev.requestor_name AS old_fill_source,
                   a.reserved_set, COUNT(*) AS allocations,
                   COUNT(DISTINCT printf('%llx:%d',e.line,e.secure)) AS distinct_lines
        ''' + allocation_from + ''' WHERE a.epoch=? AND a.refetch=1
            GROUP BY e.requestor_name,ev.requestor_name,a.reserved_set
        ''', (epoch,))]
        assert sum(x['allocations'] for x in owner_groups) == row['refetchAllocations']
        owner_rows.extend(dict(context, **x) for x in owner_groups)
        row['fdip_owned_refetch_allocations'] = sum(x['allocations'] for x in owner_groups
                                                   if x['allocation_owner'].endswith('l1icaches1.prefetcher.prefetchers0'))
        row['old_fdip_fill_refetch_allocations'] = sum(x['allocations'] for x in owner_groups
                                                      if x['old_fill_source'].endswith('l1icaches1.prefetcher.prefetchers0'))
        groups = [dict(x) for x in db.execute('''
            SELECT e.requestor_name AS allocation_owner,ev.requestor_name AS old_fill_source,
                   a.reserved_set,d.status,(d.retired_tick IS NOT NULL) AS committed,
                   COUNT(*) AS demands,SUM(d.fetch_wait_cycles) AS fetch_wait_cycles,
                   SUM(d.decode_zero_output_cycles) AS decode_zero_output_cycles
        ''' + demand_from + ''' WHERE d.epoch=? AND a.refetch=1
            GROUP BY e.requestor_name,ev.requestor_name,a.reserved_set,d.status,committed
        ''', (epoch,))]
        demand_rows.extend(dict(context, **x) for x in groups)
        assert sum(x['fetch_wait_cycles'] for x in groups) == row['refetchFetchWaitCycles']
        assert sum(x['decode_zero_output_cycles'] for x in groups) == row['refetchDecodeZeroOutputCycles']
        row['refetch_linked_demands'] = sum(x['demands'] for x in groups)
        row['refetch_retired_demands'] = sum(x['demands'] for x in groups if x['committed'])
        row['refetch_squash_demands'] = sum(x['demands'] for x in groups if x['status'] == 'squash')
        row['refetch_retired_fetch_wait_cycles'] = sum(x['fetch_wait_cycles'] for x in groups if x['committed'])
        row['refetch_retired_decode_zero_cycles'] = sum(x['decode_zero_output_cycles'] for x in groups if x['committed'])
        row['reserved_refetch_retired_demands'] = sum(x['demands'] for x in groups if x['committed'] and x['reserved_set'])
        row['reserved_refetch_retired_fetch_wait_cycles'] = sum(x['fetch_wait_cycles'] for x in groups if x['committed'] and x['reserved_set'])
        row['fdip_owned_refetch_retired_demands'] = sum(x['demands'] for x in groups if x['committed'] and
                                                      x['allocation_owner'].endswith('l1icaches1.prefetcher.prefetchers0'))
        row['fdip_old_fill_refetch_retired_demands'] = sum(x['demands'] for x in groups if x['committed'] and
                                                         x['old_fill_source'].endswith('l1icaches1.prefetcher.prefetchers0'))
        row['fdip_both_refetch_retired_demands'] = sum(x['demands'] for x in groups if x['committed'] and
                                                     x['allocation_owner'].endswith('l1icaches1.prefetcher.prefetchers0') and
                                                     x['old_fill_source'].endswith('l1icaches1.prefetcher.prefetchers0'))
        line_counts = db.execute('''SELECT COUNT(*) AS distinct_lines, COALESCE(SUM(n>1),0) AS repeated_lines,
            COALESCE(MAX(n),0) AS max_refetch_per_line FROM
            (SELECT COUNT(*) AS n FROM allocations a JOIN events e ON e.id=a.id
             WHERE a.epoch=? AND a.refetch=1 GROUP BY e.line,e.secure)''', (epoch,)).fetchone()
        row['refetch_distinct_lines'], row['refetch_repeated_lines'], row['max_refetch_per_line'] = tuple(line_counts)
        sets = {x['set_id']: dict(x) for x in db.execute('''
            SELECT e.set_id,COUNT(*) AS read_allocations,SUM(a.refetch) AS refetch_allocations,
                   SUM(a.refetch AND a.reserved_set) AS reserved_refetch_allocations
            FROM allocations a JOIN events e ON e.id=a.id WHERE a.epoch=? GROUP BY e.set_id
        ''', (epoch,))}
        for set_id in range(1024):
            counts = sets.get(set_id, dict(set_id=set_id, read_allocations=0,
                                          refetch_allocations=0, reserved_refetch_allocations=0))
            set_rows.append(dict(context, **counts))
        row['reserved_index_refetch_allocations'] = sum(x['refetch_allocations'] for x in sets.values() if x['set_id'] < 640)
        row['other_index_refetch_allocations'] = row['refetchAllocations'] - row['reserved_index_refetch_allocations']
        candidates = db.execute('''
            SELECT d.request_id,printf('0x%llx',d.line) AS physical_line,d.secure,
                   e.set_id,e.reserved_ways,ev.id AS eviction_id,ev.way AS eviction_way,
                   ev.tick AS eviction_tick,
                   ev.prior_fill AS old_fill_id,ev.requestor_name AS old_fill_source,
                   e.id AS allocation_id,e.request_id AS owner_request_id,e.requestor_name AS allocation_owner,
                   e.tick AS allocation_tick,a.sent_tick,a.response_tick,a.retired_tick AS mshr_release_tick,
                   d.first_wait_tick,d.last_wait_tick,d.end_tick AS demand_end_tick,
                   d.status,d.fetch_wait_cycles,d.decode_zero_output_cycles,d.retired_tick AS first_commit_tick
        ''' + demand_from + '''
            WHERE d.epoch=? AND a.refetch=1 AND d.retired_tick IS NOT NULL
                  AND a.reserved_set=? AND d.ambiguous=0
            ORDER BY (e.requestor_name LIKE '%l1icaches1.prefetcher.prefetchers0' AND
                      ev.requestor_name LIKE '%l1icaches1.prefetcher.prefetchers0') DESC,
                     d.fetch_wait_cycles DESC,d.request_id LIMIT 64
        ''', (epoch, int(entry['arm'] == 'reserve-40kib'))).fetchall()
        seen = set()
        for candidate in candidates:
            example = dict(candidate)
            line = (example['physical_line'], example['secure'])
            if line in seen:
                continue
            seen.add(line)
            example['ownership_path'] = owners(db, example['request_id'], example['owner_request_id'])
            samples.append(dict(context, **example))
            if len(seen) == 2:
                break
        db.close()
        runs.append(row)
        st = db_path.stat()
        provenance.append(dict(context, stats_file=str(run / 'stats.txt'),
                               stats_sha256=hashlib.sha256((run / 'stats.txt').read_bytes()).hexdigest(),
                               database=str(db_path), db_size=st.st_size, db_mtime_ns=st.st_mtime_ns,
                               schema_version=2, dump_epoch=epoch, validation=str(run / 'capacity-validation.json')))
        print(entry['workload'], entry['arm'], 'evidence expanded', flush=True)
    assert len(runs) == 22
    paired = []
    metrics = [k for k in runs[0] if k not in ('workload', 'sid', 'arm')]
    for point in manifest['workloads']:
        pair = [next(x for x in runs if x['workload'] == point['workload'] and x['sid'] == str(point['sid'])
                     and x['arm'] == arm) for arm in ('reserve-off', 'reserve-40kib')]
        off, on = pair
        row = dict(workload=point['workload'], sid=str(point['sid']),
                   ipc_ratio=on['ipc'] / off['ipc'], ipc_change_pct=100 * (on['ipc'] / off['ipc'] - 1))
        for key in metrics:
            row[key + '_off'], row[key + '_reserved'] = off[key], on[key]
            row[key + '_delta'] = on[key] - off[key]
        paired.append(row)
    for name, rows in (('run-metrics', runs), ('per-workload', paired), ('owner-breakdown', owner_rows),
                       ('demand-breakdown', demand_rows), ('line-examples', samples), ('set-breakdown', set_rows)):
        write_csv(out / (name + '.csv'), rows)
    (out / 'provenance.json').write_text(json.dumps(provenance, indent=2) + '\n')
    geomean = math.exp(sum(math.log(x['ipc_ratio']) for x in paired) / len(paired))
    assert abs(geomean - gate['ipc_ratio_geomean']) < 1e-12
    plot(out, paired, geomean)
    result = dict(passed=True, completed=22, total=22, points=11,
                  analyzed_at=datetime.now().astimezone().isoformat(), binary_sha256=manifest['binary_sha256'],
                  analyzer_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  matrix_gate_sha256=hashlib.sha256((root / 'analysis/validation.json').read_bytes()).hexdigest(),
                  ipc_ratio_geomean=geomean, ipc_change_pct_geomean=100 * (geomean - 1),
                  raw_sums_by_arm={arm: {k: sum(x[k] for x in runs if x['arm'] == arm) for k in metrics
                                       if k not in ('ipc', 'l2_demand_miss_rate', 'max_refetch_per_line')}
                                   for arm in ('reserve-off', 'reserve-40kib')},
                  ghost_drop_runs=[dict(workload=x['workload'], arm=x['arm'], ghostDrops=x['ghostDrops'])
                                   for x in runs if x['ghostDrops']],
                  limits=['L2 demandMisses includes upstream FDIP ReadReq traffic; not just CPU demand fetches.',
                          'Ghost refetch proves eviction reuse, not a 16-way counterfactual hit.',
                          'Reserved-set context does not attribute a particular miss to lost capacity.',
                          'Fetch waits and per-thread decode empty cycles are overlapping observations, not recoverable CPU cycles.',
                          'Committed requests are a subset by dump-time visible commit, not per-line unique instructions.',
                          'Different dynamic request streams across arms; differences are not matched individual requests.',
                          'No repeat runs or confidence intervals; small IPC changes need repetition before robust claims.'])
    (out / 'validation.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(dict(passed=True, points=11, ipc_ratio_geomean=geomean)))


def plot(out, rows, geomean):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    labels = ['verilator', 'kafka', 'tpcc2', 'tomcat', 'ycsb', 'twitter', 'voter',
              'smallbank', 'tatp', 'sibench', 'noop']
    fig, axes = plt.subplots(2, 3, figsize=(18, 10))
    change = [x['ipc_change_pct'] for x in rows] + [100 * (geomean - 1)]
    ax = axes.flat[0]
    ax.bar(range(12), change, color=['#c15c50' if x < 0 else '#388b76' for x in change])
    for i, val in enumerate(change):
        ax.text(i, val, f'{val:+.2f}', ha='center', va='bottom' if val >= 0 else 'top', fontsize=8)
    ax.axhline(0, color='gray', linewidth=.7)
    ax.set_xticks(range(12), labels + ['GeoMean'], rotation=60, ha='right')
    ax.set_ylabel('100 * (IPC reserved / off - 1) [%]')
    ax.set_title('Matched capacity intervention: IPC')
    families = [('l2_demand_misses', 'L2 demandMisses (includes upstream FDIP reads)'),
                ('refetchAllocations', 'Observed eviction-reuse read MSHRs'),
                ('refetchFetchWaitCycles', 'Fetch waits linked to refetch MSHRs'),
                ('refetchDecodeZeroOutputCycles', 'Strict per-thread decode empty cycles'),
                ('refetch_retired_fetch_wait_cycles', 'Refetch waits with committed instruction use')]
    for ax, (key, title) in zip(list(axes.flat)[1:], families):
        x = range(11)
        ax.bar([i - .2 for i in x], [r[key + '_off'] for r in rows], .4, label='off', color='#597b9d')
        ax.bar([i + .2 for i in x], [r[key + '_reserved'] for r in rows], .4, label='640 lines reserved', color='#c17b53')
        ax.set_yscale('log')
        ax.set_xticks(x, labels, rotation=60, ha='right')
        ax.set_title(title)
        ax.set_ylabel('Raw observations (log scale)')
        ax.legend(fontsize=8)
        ax.grid(axis='y', alpha=.2)
    fig.suptitle('11 fixed SimPoints, 1M warmup / 10M ROI; wait cycles are not recoverable IPC')
    fig.tight_layout()
    for ext in ('png', 'pdf'):
        fig.savefig(out / ('capacity-evidence.' + ext), dpi=160)


if __name__ == '__main__':
    main()
