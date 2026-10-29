#!/usr/bin/env python3
"""Report extra runs against Base/HBE; aggregate only with complete acceptance."""
import argparse
import csv
from datetime import datetime
import json
import math
from pathlib import Path
import re
import subprocess

import compare_pdip_extra_versions as comparison

base = comparison.base


def normalize_ports(value):
    if isinstance(value, dict):
        return {k: normalize_ports(v) for k, v in value.items()}
    if isinstance(value, list):
        return [normalize_ports(v) for v in value]
    if isinstance(value, str) and re.search(r'\.(mem_side_ports|cpu_side_ports)\[\d+\]$', value):
        return re.sub(r'\[\d+\]$', '[PORT]', value)
    return value


def read_reference(run, task):
    log = (run / 'gem5.log').read_text(errors='replace')
    assert log.count('end of SimPoint interval') == 1
    assert log.count('end of warmup, starting to simulate SimPoint') == 1
    assert not any(x in log for x in ['fatal:', 'panic:', 'Traceback'])
    board = json.loads((run / 'config.json').read_text())['board']
    hierarchy = board['cache_hierarchy']
    assert not hierarchy.get('mmucaches') and not hierarchy.get('mmubuses')
    for index, core in enumerate(board['processor']['cores']):
        for side in ['itb', 'dtb']:
            assert core['core']['mmu'][side]['walker']['port']['peer'].startswith(hierarchy['l2buses'][index]['path'] + '.')
    blocks = base.common.stats_blocks(run / 'stats.txt')
    assert len(blocks) == 2
    cpu = board['processor']['cores'][1]['core']['path'] + '.'
    for block, flag in zip(blocks, ['--warmup-insts', '--measurement-insts']):
        expected = int(task['command'][task['command'].index(flag) + 1])
        assert expected <= block[cpu + 'thread_0.numInsts'] <= expected + 12
    s = blocks[-1]
    return board, s[cpu + 'thread_0.numInsts'] / s[cpu + 'numCycles']


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--current', type=Path, required=True)
    p.add_argument('--matrix', type=Path, required=True)
    p.add_argument('--registry', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--complete', action='store_true')
    a = p.parse_args()
    status = json.loads((a.current / 'run-status.json').read_text())
    if a.complete:
        assert status['state'] == 'complete' and status['complete'] == status['expected'] == 11
        assert not status['failed']
    registry = json.loads(a.registry.read_text())
    assert registry['status'] == 'validated' and registry['ptw_cache_enabled'] is False
    matrix_validation = json.loads((a.matrix / 'analysis/validation.json').read_text())
    assert matrix_validation['passed'] and matrix_validation['completed'] == matrix_validation['total'] == 44
    provenance = json.loads((a.current / 'provenance.json').read_text())
    assert base.digest(a.current / 'commands.json') == provenance['command_sha256']
    assert base.digest(a.current / 'binary/gem5.fast') == provenance['binary_sha256']
    historical = json.loads((a.matrix / 'provenance.json').read_text())
    assert registry['binary_sha256'] == historical['binary_sha256']
    inputs = json.loads((a.current / 'external-inputs.json').read_text())
    previous = {i['path']: i for i in historical['external_inputs']}
    for i in inputs:
        assert i['identity'] == previous[i['path']]['identity']
        s = Path(i['path']).stat()
        assert [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns] == i['identity']
    official = {r['workload']: r for r in csv.DictReader(Path(registry['csv']['pdip']).open())}
    rows, pending = [], []
    tasks = json.loads((a.current / 'commands.json').read_text())
    for task in tasks:
        run = Path(task['run'])
        if not (run / 'extra-useful-validation.json').exists():
            pending.append(task['workload'])
            continue
        nc, counts = comparison.read_run(task, True)
        exit_status = json.loads((run / 'exit-status.json').read_text())
        assert not exit_status.get('timed_out') and not exit_status.get('cancelled')
        feedback = base.validate(run)
        assert all(r['FeedbackVersion'] == 2 and
                   (r['ReplacementVersion'], r['InitialUseful']) in [(1, 2), (2, 0)]
                   for r in feedback)
        refs = {}
        for arm in ['base', 'hier_buffer_encode']:
            ref = a.matrix / 'formal/results' / task['workload'] / arm / ('simpoint-' + str(task['sid']))
            board, ipc = read_reference(ref, task)
            assert normalize_ports(board['processor']) == normalize_ports(nc['processor'])
            for index in range(len(board['cache_hierarchy']['l1icaches'])):
                op = board['cache_hierarchy']['l1icaches'][index]['prefetcher']['prefetchers']
                np = nc['cache_hierarchy']['l1icaches'][index]['prefetcher']['prefetchers']
                assert op[0] == np[0]
                assert not op[1].get('overflow_extra_entries', 0)
                if arm == 'hier_buffer_encode':
                    differences = {k for k in set(op[1]) | set(np[1]) if op[1].get(k) != np[1].get(k)}
                    assert differences - {'overflow_extra_policy'} == {'overflow_extra_entries'}, differences
            refs[arm] = ipc
        assert int(official[task['workload']]['sid']) == task['sid']
        assert float(official[task['workload']]['ipc']) == refs['base']
        row = dict(workload=task['workload'], sid=task['sid'], base_ipc=refs['base'],
                   hbe_ipc=refs['hier_buffer_encode'], extra_ipc=counts['ipc'],
                   extra_vs_base_pct=100 * (counts['ipc'] / refs['base'] - 1),
                   extra_vs_hbe_pct=100 * (counts['ipc'] / refs['hier_buffer_encode'] - 1))
        row['extra_policy'] = nc['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1].get('overflow_extra_policy', 'useful2')
        row.update({k: counts[k] for k in ['targetAddressOverflowsVaPayload',
                    'targetAddressOverflowsVaSelected', 'overflowExtraAccepted', 'overflowExtraUpdated',
                    'overflowExtraEvicted', 'overflowExtraDeferred', 'overflowExtraEntriesAtDump']})
        s = base.common.stats_blocks(run / 'stats.txt')[-1]
        prefix = nc['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1]['path'] + '.overflowExtra'
        for k in ['FetchMatches', 'IssuedRequests', 'SelectedTouches', 'IssuedStale',
                  'Candidates', 'UsefulIncrements', 'UsefulSaturated', 'UsefulStale',
                  'UsefulAtReset', 'UsefulAtDump', 'Aged']:
            row['extra_' + k] = int(s[prefix + k])
        rows.append(row)
    assert rows
    if a.complete:
        assert len(rows) == len(tasks) == 11 and not pending
    a.out.mkdir(parents=True, exist_ok=False)
    with (a.out / 'per-workload.csv').open('w') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    report = dict(snapshot_at=datetime.now().astimezone().isoformat(), completed=len(rows),
                  total=len(tasks), pending=pending, run_status_at_start=status,
                  current_binary_sha256=provenance['binary_sha256'],
                  reference_binary_sha256=historical['binary_sha256'],
                  base_measurement_version=registry['measurement_version'],
                  checks='Completed ROI markers, exits, interval counts, useful/admission closure, same frozen input identities, CPU parameters and FDIP config; Base raw IPC matches registered CSV; HBE parameters differ only by extra capacity and reported extra policy',
                  limits='Partial per-workload snapshot; no aggregate or GeoMean. Historical Base/HBE use a different binary, so ratios are descriptive, not a same-binary ablation. Base and HBE differ in training, encoding, storage and virtualization by design.',
                  rows=rows)
    base.write(a.out / 'snapshot.json', report)
    if a.complete:
        processes = subprocess.check_output(['ps', '-eo', 'pid,args'], text=True).splitlines()
        residual = [x for x in processes if str(a.current.resolve() / 'binary/gem5.fast') in x
                    or ('run_pdip_extra_useful.py run' in x and
                        (str(a.current) in x or str(a.current.resolve()) in x))]
        assert not residual, residual
        geo = {key: 100 * (math.exp(sum(math.log(1 + r[key] / 100) for r in rows) / len(rows)) - 1)
               for key in ['extra_vs_base_pct', 'extra_vs_hbe_pct']}
        report.update(passed=True, geomean_change_pct=geo, residual_processes=residual,
                      failed=[], retries=0, sqlite='Not enabled',
                      completed_at=status['ended_at'],
                      limits='All eleven fixed 10M+100M points accepted. Historical Base/HBE use a different binary; ratios are descriptive, not a same-binary ablation. No repeat trials. Base/HBE architecture differences are intentional.')
        base.write(a.out / 'acceptance.json', report)
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        labels = [r['workload'].replace('benchbase-', '') for r in rows] + ['GeoMean']
        fig, ax = plt.subplots(figsize=(13, 5))
        for offset, key, label in [(-.2, 'extra_vs_base_pct', 'Current extra64 vs historical Base'),
                                   (.2, 'extra_vs_hbe_pct', 'Current extra64 vs historical HBE')]:
            ax.bar([i + offset for i in range(len(labels))], [r[key] for r in rows] + [geo[key]], .4, label=label)
        ax.set_xticks(range(len(labels)), labels, rotation=40, ha='right')
        ax.set_ylabel('IPC change (%)')
        ax.set_title('11 fixed points: 10M warmup + 100M ROI; cross-binary comparison')
        ax.axhline(0, color='black', linewidth=.7)
        ax.legend()
        fig.tight_layout()
        for suffix in ['png', 'pdf']:
            fig.savefig(a.out / ('ipc-comparison.' + suffix))
        plt.close(fig)
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
