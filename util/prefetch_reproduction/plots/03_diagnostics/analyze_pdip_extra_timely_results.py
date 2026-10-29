#!/usr/bin/env python3
"""Validate attributed-extra results; compare only completed broad-feedback pairs."""
import argparse
import csv
import json
from pathlib import Path
import subprocess

import compare_pdip_extra_versions as comparison

base = comparison.base


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--new', type=Path, required=True)
    p.add_argument('--old', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    status = json.loads((a.new / 'run-status.json').read_text())
    tasks = json.loads((a.new / 'commands.json').read_text())
    assert status['state'] == 'complete' and status['complete'] == len(tasks) == 11
    assert not status['failed']
    provenance = json.loads((a.new / 'provenance.json').read_text())
    assert base.digest(a.new / 'binary/gem5.fast') == provenance['binary_sha256']
    assert base.digest(a.new / 'commands.json') == provenance['command_sha256']
    inputs = json.loads((a.new / 'external-inputs.json').read_text())
    assert inputs == json.loads((a.old / 'external-inputs.json').read_text())
    for item in inputs:
        s = Path(item['path']).stat()
        assert [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns] == item['identity']
    processes = subprocess.check_output(['ps', '-eo', 'pid,args'], text=True).splitlines()
    residual = [line for line in processes if str(a.new.resolve()) in line
                and ('/binary/gem5.fast' in line or 'run_pdip_extra_useful.py run' in line)]
    assert not residual, residual
    old_tasks = {t['workload']: t for t in json.loads((a.old / 'commands.json').read_text())}
    rows = []
    for task in tasks:
        run = Path(task['run'])
        board, counts = comparison.read_run(task, True)
        feedback = base.validate(run)
        assert all(r['FeedbackVersion'] == 2 for r in feedback)
        exit_status = json.loads((run / 'exit-status.json').read_text())
        assert not exit_status['timed_out'] and not exit_status['cancelled']
        s = base.common.stats_blocks(run / 'stats.txt')[-1]
        prefix = board['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1]['path'] + '.'
        row = dict(workload=task['workload'], **counts)
        for key in ['FetchMatches', 'UsefulIncrements', 'UsefulSaturated', 'UsefulStale',
                    'UsefulAtDump', 'Candidates']:
            row[key] = int(s[prefix + 'overflowExtra' + key])
        old = old_tasks[task['workload']]
        old_run = Path(old['run'])
        old_exit = json.loads((old_run / 'exit-status.json').read_text())
        row.update(old_ipc=None, ipc_change_pct=None, old_overflow=None,
                   overflow_change_pct=None, old_evictions=None, eviction_change_pct=None)
        if old_exit['complete'] and old_exit['exit_code'] == 0:
            oc, nc = old['command'].copy(), task['command'].copy()
            oc[:2] = nc[:2] = ['BINARY', 'OUTDIR']
            assert oc == nc and old['sid'] == task['sid']
            ob, old_counts = comparison.read_run(old, True)
            assert ob['processor'] == board['processor']
            for index in range(len(ob['cache_hierarchy']['l1icaches'])):
                assert (ob['cache_hierarchy']['l1icaches'][index]['prefetcher'] ==
                        board['cache_hierarchy']['l1icaches'][index]['prefetcher'])
            row.update(old_ipc=old_counts['ipc'],
                       ipc_change_pct=100 * (counts['ipc'] / old_counts['ipc'] - 1),
                       old_overflow=old_counts['targetAddressOverflowsVaPayload'],
                       old_evictions=old_counts['overflowExtraEvicted'])
            for dest, new_key, old_key in [('overflow_change_pct', 'targetAddressOverflowsVaPayload', 'old_overflow'),
                                           ('eviction_change_pct', 'overflowExtraEvicted', 'old_evictions')]:
                row[dest] = 100 * (row[new_key] / row[old_key] - 1) if row[old_key] else None
        rows.append(row)
    a.out.mkdir(parents=True, exist_ok=False)
    with (a.out / 'results.csv').open('w') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    base.write(a.out / 'validation.json', dict(passed=True, status=status,
        completed=len(rows), compared=sum(r['old_ipc'] is not None for r in rows),
        residual_processes=residual, retries=0, binary_sha256=provenance['binary_sha256'],
        new_root=str(a.new.resolve()), old_root=str(a.old.resolve()),
        checks='All completion markers and exit codes; ROI intervals; all-object useful/admission closures; frozen inputs; matched pair commands, CPU and prefetch settings; binary digest',
        limits='Old run incomplete: per-workload comparisons only, no comparative aggregate. Different binaries; old broad FetchMatches is not comparable to attributed FetchMatches. No debug databases configured.',
        rows=rows))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(12, 5))
    ax.bar(range(len(rows)), [r['overflowExtraEvicted'] for r in rows])
    ax.set_xticks(range(len(rows)), [r['workload'] for r in rows], rotation=40, ha='right')
    ax.set_ylabel('Extra table evictions (100M ROI)')
    ax.set_title('HBE + extra64: request-attributed timely useful2')
    fig.tight_layout()
    for suffix in ['png', 'pdf']:
        fig.savefig(a.out / ('evictions.' + suffix))
    print(json.dumps(rows, indent=2))


if __name__ == '__main__':
    main()
