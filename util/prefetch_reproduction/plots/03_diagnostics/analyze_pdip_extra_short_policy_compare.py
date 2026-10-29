#!/usr/bin/env python3
"""Accept complete paired short tests and compare extra policies across binaries."""
import argparse
import csv
from datetime import datetime
import json
import math
from pathlib import Path
import subprocess
import sys

import run_pdip_extra_quick_compare as runner

base = runner.base
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '05_smoke_setup'))
from validate_prefetch_metrics_v2 import read_counts, check_counts


def csv_write(path, rows):
    with path.open('w') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def accept(root, new_policy):
    status = json.loads((root / 'run-status.json').read_text())
    assert status['state'] == 'complete' and status['complete'] == status['expected'] == 22
    assert not status['failed']
    provenance = json.loads((root / 'provenance.json').read_text())
    assert provenance['warmup_insts'] == 1000000 and provenance['measurement_insts'] == 10000000
    assert base.digest(root / 'binary/gem5.fast') == provenance['binary_sha256']
    assert base.digest(root / 'commands.json') == provenance['command_sha256']
    tasks = json.loads((root / 'commands.json').read_text())
    assert len(tasks) == len({(t['workload'], t['arm']) for t in tasks}) == 22
    result = {}
    for task in tasks:
        run = Path(task['run'])
        command = task['command']
        assert json.loads((run / 'command.json').read_text()) == command
        assert '--disable-ptw-cache' in command and '--ptw-cache-size' not in command
        exit_status = json.loads((run / 'exit-status.json').read_text())
        assert exit_status['exit_code'] == 0 and exit_status['complete']
        assert not exit_status.get('timed_out') and not exit_status.get('cancelled')
        log = (run / 'gem5.log').read_text(errors='replace')
        assert log.count('end of SimPoint interval') == 1
        assert log.count('end of warmup, starting to simulate SimPoint') == 1
        assert not any(x in log for x in ['fatal:', 'panic:', 'Traceback'])
        config = json.loads((run / 'config.json').read_text())['board']
        h = config['cache_hierarchy']
        assert not h.get('mmucaches') and not h.get('mmubuses')
        blocks = base.common.stats_blocks(run / 'stats.txt')
        assert len(blocks) == 2
        feedback = base.validate(run)
        if new_policy:
            assert all(r['FeedbackVersion'] == 2 and r['ReplacementVersion'] == 1
                       and r['InitialUseful'] == 2 for r in feedback)
        for index, cache in enumerate(h['l1icaches']):
            core = config['processor']['cores'][index]['core']
            for side in ['itb', 'dtb']:
                assert core['mmu'][side]['walker']['port']['peer'].startswith(h['l2buses'][index]['path'] + '.')
            wrapper = cache['prefetcher']
            children = wrapper['prefetchers']
            pf = children[1]
            assert children[0]['type'] == 'FetchDirectedPrefetcher'
            assert pf['overflow_extra_entries'] == task['capacity']
            assert pf['buffered_trigger_training'] and not pf['event_trigger_training']
            assert pf['source_virtualization'] and pf['source_relative_target_encoding']
            assert pf['target_encoding_payload_bits'] == 60
            for block in blocks:
                counts = [read_counts(block, obj['path']) for obj in [wrapper] + children]
                for obj, c in zip([wrapper] + children, counts):
                    check_counts(c, block, obj['path'])
                for key, value in counts[0].items():
                    if key.startswith('demand'):
                        assert all(c[key] == value for c in counts[1:])
                    else:
                        assert value == sum(c[key] for c in counts[1:]), key
                for obj, c in zip(children, counts[1:]):
                    stat = cache['path'] + '.HardPFReq.mshrMisses::' + obj['path'].split('.', 1)[1]
                    assert int(block.get(stat, 0)) == c['accepted']
        cpu = config['processor']['cores'][1]['core']['path'] + '.'
        for block, expected in zip(blocks, [1000000, 10000000]):
            assert expected <= block[cpu + 'thread_0.numInsts'] <= expected + 12
        block = blocks[-1]
        pf = h['l1icaches'][1]['prefetcher']['prefetchers'][1]['path'] + '.'
        row = dict(workload=task['workload'], arm=task['arm'], sid=task['sid'],
                   instructions=int(block[cpu + 'thread_0.numInsts']),
                   cycles=int(block[cpu + 'numCycles']),
                   icache_stall_cycles=int(block[cpu + 'fetchStats0.icacheStallCycles']))
        row['ipc'] = row['instructions'] / row['cycles']
        for key in ['targetAddressOverflowsVaPayload', 'targetAddressOverflowsVaSelected',
                    'overflowExtraAccepted', 'overflowExtraUpdated', 'overflowExtraEvicted',
                    'overflowExtraDeferred', 'overflowExtraCandidates', 'overflowExtraSelectedTouches',
                    'overflowExtraFetchMatches', 'overflowExtraUsefulIncrements',
                    'overflowExtraUsefulSaturated', 'overflowExtraUsefulAtDump',
                    'overflowExtraEntriesAtDump', 'overflowExtraAged']:
            row[key] = int(block[pf + key])
        for key in ['overflowExtraIssuedRequests', 'overflowExtraIssuedStale', 'overflowExtraUsefulStale']:
            row[key] = int(block[pf + key]) if pf + key in block else None
        for key in ['accepted', 'timelyUseful', 'lateUseful', 'unused', 'pending', 'unknown']:
            row['pdip_' + key] = read_counts(block, pf[:-1])[key]
        result[(task['workload'], task['arm'])] = (task, config, row)
    for workload in {t['workload'] for t in tasks}:
        off, on = [result[(workload, arm)] for arm in ['hbe', 'hbe_extra64']]
        a, b = off[0]['command'].copy(), on[0]['command'].copy()
        a[1] = b[1] = 'OUTDIR'
        a[a.index('--pdip-overflow-extra-entries') + 1] = b[b.index('--pdip-overflow-extra-entries') + 1] = 'CAPACITY'
        assert a == b
        assert off[1]['processor'] == on[1]['processor']
    return result, status, provenance


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--new', required=True, type=Path)
    p.add_argument('--old', required=True, type=Path)
    p.add_argument('--out', required=True, type=Path)
    a = p.parse_args()
    new, status, provenance = accept(a.new, True)
    old, old_status, old_provenance = accept(a.old, False)
    assert new.keys() == old.keys()
    inputs = json.loads((a.new / 'external-inputs.json').read_text())
    assert inputs == json.loads((a.old / 'external-inputs.json').read_text())
    for item in inputs:
        s = Path(item['path']).stat()
        assert [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns] == item['identity']
    for key in new:
        nt, nc, _ = new[key]
        ot, oc, _ = old[key]
        x, y = nt['command'].copy(), ot['command'].copy()
        x[:2] = y[:2] = ['BINARY', 'OUTDIR']
        assert x == y and nt['sid'] == ot['sid']
        assert nc['processor'] == oc['processor']
        assert nc['cache_hierarchy'] == oc['cache_hierarchy']
    processes = subprocess.check_output(['ps', '-eo', 'pid,args'], text=True).splitlines()
    residual = [x for x in processes if str(a.new.resolve() / 'binary/gem5.fast') in x
                or ('run_pdip_extra_quick_compare.py run' in x and str(a.new) in x)]
    assert not residual, residual
    rows = []
    for workload in sorted({key[0] for key in new}):
        nh, ne = [new[(workload, arm)][2] for arm in ['hbe', 'hbe_extra64']]
        oh, oe = [old[(workload, arm)][2] for arm in ['hbe', 'hbe_extra64']]
        row = dict(workload=workload, old_hbe_ipc=oh['ipc'], old_extra_ipc=oe['ipc'],
                   new_hbe_ipc=nh['ipc'], new_extra_ipc=ne['ipc'],
                   old_extra_vs_hbe_pct=100 * (oe['ipc'] / oh['ipc'] - 1),
                   new_extra_vs_hbe_pct=100 * (ne['ipc'] / nh['ipc'] - 1),
                   extra_new_vs_old_pct=100 * (ne['ipc'] / oe['ipc'] - 1),
                   hbe_new_vs_old_pct=100 * (nh['ipc'] / oh['ipc'] - 1))
        for version, r in [('old', oe), ('new', ne)]:
            for key in ['targetAddressOverflowsVaPayload', 'targetAddressOverflowsVaSelected',
                        'overflowExtraEvicted', 'overflowExtraDeferred',
                        'overflowExtraCandidates', 'overflowExtraSelectedTouches',
                        'overflowExtraIssuedRequests', 'overflowExtraIssuedStale',
                        'overflowExtraFetchMatches', 'overflowExtraEntriesAtDump',
                        'pdip_accepted', 'pdip_timelyUseful', 'pdip_unused']:
                row[version + '_' + key] = r[key]
        rows.append(row)
    geomeans = {key: 100 * (math.exp(sum(math.log(1 + row[key] / 100) for row in rows) / len(rows)) - 1)
                for key in ['old_extra_vs_hbe_pct', 'new_extra_vs_hbe_pct',
                            'extra_new_vs_old_pct', 'hbe_new_vs_old_pct']}
    a.out.mkdir(parents=True, exist_ok=False)
    csv_write(a.out / 'comparison.csv', rows)
    csv_write(a.out / 'per-arm.csv', [dict(version=version, **item[2])
        for version, data in [('old', old), ('new', new)] for item in data.values()])
    report = dict(passed=True, checked_at=datetime.now().astimezone().isoformat(),
                  completed=22, total=22, failed=[], retries=0, residual_processes=residual,
                  ended_at=status['ended_at'], old_ended_at=old_status['ended_at'],
                  new_binary_sha256=provenance['binary_sha256'],
                  old_binary_sha256=old_provenance['binary_sha256'],
                  geomean_change_pct=geomeans,
                  new_root=str(a.new.resolve()), old_root=str(a.old.resolve()),
                  checks='All markers/exits, both instruction intervals, all-core useful and V2 closures, configured child cache acceptance counts, matched CPU/cache configuration and input identity',
                  limits='1M+10M short tests, no repetitions. Cross-binary policy comparison includes strict feedback attribution and initial2/issue-only LRU changes; old FetchMatches is not extra-attributed usefulness. No debug DB configured.',
                  analyzer_sha256=base.digest(Path(__file__)))
    base.write(a.out / 'acceptance.json', report)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    labels = [r['workload'].replace('benchbase-', '') for r in rows] + ['GeoMean']
    x = list(range(len(labels)))
    fig, ax = plt.subplots(figsize=(13, 5))
    for offset, key, label in [(-.2, 'old_extra_vs_hbe_pct', 'Previous extra64 vs matched HBE'),
                               (.2, 'new_extra_vs_hbe_pct', 'Initial2 + issue-only LRU vs matched HBE')]:
        ax.bar([i + offset for i in x], [r[key] for r in rows] + [geomeans[key]], .4, label=label)
    ax.set_xticks(x, labels, rotation=40, ha='right')
    ax.axhline(0, color='black', linewidth=.7)
    ax.set_ylabel('IPC change (%)')
    ax.set_title('Paired HBE / extra64 short tests: 1M warmup + 10M ROI')
    ax.legend()
    fig.tight_layout()
    for suffix in ['png', 'pdf']:
        fig.savefig(a.out / ('performance.' + suffix))
    plt.close(fig)
    fig, axes = plt.subplots(2, 1, figsize=(13, 8))
    for ax, key, label in zip(axes, ['targetAddressOverflowsVaPayload', 'overflowExtraEvicted'],
                             ['Main payload overflow events', 'Extra table evictions']):
        for offset, version in [(-.2, 'old'), (.2, 'new')]:
            ax.bar([i + offset for i in range(len(rows))], [r[version + '_' + key] for r in rows], .4, label=version)
        ax.set_xticks(range(len(rows)), labels[:-1], rotation=40, ha='right')
        ax.set_ylabel(label)
        ax.legend()
    fig.tight_layout()
    for suffix in ['png', 'pdf']:
        fig.savefig(a.out / ('overflow-evictions.' + suffix))
    print(json.dumps(dict(acceptance=report, rows=rows), indent=2))


if __name__ == '__main__':
    main()
