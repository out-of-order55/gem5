#!/usr/bin/env python3
"""Paired HBE versus HBE+selectable extra64 short tests using the existing runner."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import copy
import csv
import json
import math
from pathlib import Path
import signal

import run_pdip_extra_useful as base

common = base.common


def prepare(args, root):
    base.prepare(args, root)
    originals = json.loads((root / 'commands.json').read_text())
    tasks = []
    for original in originals:
        for capacity in [0, 64]:
            task = copy.deepcopy(original)
            task['arm'] = 'hbe' if not capacity else 'hbe_extra64'
            task['capacity'] = capacity
            run = root / 'results' / task['workload'] / task['arm'] / ('simpoint-%s' % task['sid'])
            task['run'] = str(run)
            c = task['command']
            c[1] = '--outdir=' + str(run)
            c[c.index('--pdip-overflow-extra-entries') + 1] = str(capacity)
            tasks.append(task)
    base.write(root / 'commands.json', tasks)
    p = json.loads((root / 'provenance.json').read_text())
    p.update(command_sha256=base.digest(root / 'commands.json'),
             test_scope='11 paired points; HBE versus HBE+new extra64; not old versus new policy')
    p['file_hashes'][str(Path(__file__).resolve())] = base.digest(Path(__file__))
    base.write(root / 'provenance.json', p)
    return tasks


def verify(root, args):
    p = json.loads((root / 'provenance.json').read_text())
    assert base.digest(root / 'binary/gem5.fast') == p['binary_sha256']
    assert base.digest(root / 'commands.json') == p['command_sha256']
    for name, sha in p['file_hashes'].items():
        assert base.digest(name) == sha, name
    for x in json.loads((root / 'external-inputs.json').read_text()):
        s = Path(x['path']).stat()
        assert [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns] == x['identity'], x['path']
    assert args.warmup_insts == p['warmup_insts'] and args.measurement_insts == p['measurement_insts']
    assert args.extra_policy == p.get('extra_policy', 'useful2')
    tasks = json.loads((root / 'commands.json').read_text())
    assert len(tasks) == 22 and len({(x['workload'], x['arm']) for x in tasks}) == 22
    return tasks


def check(task, args):
    run = Path(task['run'])
    rows = base.validate(run)
    blocks = common.stats_blocks(run / 'stats.txt')
    assert len(blocks) == 2
    board = json.loads((run / 'config.json').read_text())['board']
    cpu = board['processor']['cores'][1]['core']['path']
    for block, expected in zip(blocks, [args.warmup_insts, args.measurement_insts]):
        assert expected <= block[cpu + '.thread_0.numInsts'] <= expected + 12
    h = board['cache_hierarchy']
    assert not h.get('mmucaches') and not h.get('mmubuses')
    for index, core in enumerate(board['processor']['cores']):
        for side in ['itb', 'dtb']:
            assert core['core']['mmu'][side]['walker']['port']['peer'].startswith(h['l2buses'][index]['path'] + '.')
        pf = h['l1icaches'][index]['prefetcher']['prefetchers'][1]
        assert pf['overflow_extra_entries'] == task['capacity']
        assert pf['buffered_trigger_training'] and not pf['event_trigger_training']
        assert pf['source_virtualization'] and pf['source_relative_target_encoding']
        assert pf['target_encoding_payload_bits'] == 60
    log = (run / 'gem5.log').read_text(errors='replace')
    assert log.count('end of SimPoint interval') == 1
    assert log.count('end of warmup, starting to simulate SimPoint') == 1
    assert not any(x in log for x in ['fatal:', 'panic:', 'Traceback'])
    base.write(run / 'extra-useful-validation.json', dict(passed=True, rows=rows))


def run(root, tasks, args):
    assert not list((root / 'results').rglob('gem5.log')), 'Refusing to overwrite results'
    commands = {(x['workload'], x['arm']): x['command'] for x in tasks}
    common.command_for_paper = lambda output, workload, config, *a, **kw: commands[workload, config]
    common._stop_event.clear()
    signal.signal(signal.SIGINT, common._stop_all)
    signal.signal(signal.SIGTERM, common._stop_all)
    status = dict(state='running', started_at=datetime.now().astimezone().isoformat(),
                  expected=22, complete=0, failed=[], failure_reasons={}, jobs=args.jobs, timeout=args.timeout)
    base.write(root / 'run-status.json', status)
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        pending = {pool.submit(common._run_paper_job, root / 'results', x['workload'], x['arm'],
                   Path('/data2'), Path('/data2'), 512, 8, 8192, 'lru', False,
                   args.timeout, False, 'simpoint', 0, args.warmup_insts,
                   args.measurement_insts, x['sid']): x for x in tasks}
        for future in as_completed(pending):
            task = pending[future]
            name = task['workload'] + '/' + task['arm']
            try:
                ok = future.result()
                if ok:
                    check(task, args)
            except Exception as error:
                ok = False
                status['failure_reasons'][name] = repr(error)
            if ok:
                status['complete'] += 1
            else:
                status['failed'].append(name)
                common._stop_all(signal.SIGTERM, None)
            base.write(root / 'run-status.json', status)
    status.update(state='complete' if status['complete'] == 22 else 'failed',
                  ended_at=datetime.now().astimezone().isoformat())
    base.write(root / 'run-status.json', status)
    assert status['state'] == 'complete', status


def analyze(root, tasks, args):
    assert json.loads((root / 'run-status.json').read_text())['complete'] == 22
    pairs = {}
    raw = []
    for task in tasks:
        check(task, args)
        run = Path(task['run'])
        board = json.loads((run / 'config.json').read_text())['board']
        cpu = board['processor']['cores'][1]['core']['path']
        pf = board['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1]
        b = common.stats_blocks(run / 'stats.txt')[-1]
        row = dict(workload=task['workload'], sid=task['sid'], arm=task['arm'],
                   ipc=b[cpu + '.thread_0.numInsts'] / b[cpu + '.numCycles'], cycles=b[cpu + '.numCycles'],
                   instructions=b[cpu + '.thread_0.numInsts'])
        for key in ['targetAddressOverflowsVaSelected', 'overflowExtraEvicted',
                    'overflowExtraUpdated', 'overflowExtraDeferred', 'overflowExtraAged',
                    'overflowExtraFetchMatches', 'overflowExtraUsefulIncrements',
                    'overflowExtraCandidates', 'overflowExtraHits',
                    'overflowExtraLookups', 'overflowExtraEntriesAtDump', 'pfIssued', 'pfUseful']:
            row[key] = b[pf['path'] + '.' + key]
        raw.append(row)
        pairs.setdefault(task['workload'], {})[task['arm']] = row
    rows = []
    for workload, pair in pairs.items():
        a, b = pair['hbe'], pair['hbe_extra64']
        rows.append(dict(workload=workload, sid=a['sid'], hbe_ipc=a['ipc'], extra64_ipc=b['ipc'],
                         speedup=b['ipc'] / a['ipc'], ipc_change_pct=100 * (b['ipc'] / a['ipc'] - 1),
                         extra64_evictions=b['overflowExtraEvicted'], extra64_fetch_matches=b['overflowExtraFetchMatches'],
                         extra64_candidates=b['overflowExtraCandidates'],
                         hbe_pdip_useful=a['pfUseful'], extra64_pdip_useful=b['pfUseful']))
    for name, data in [('per-arm.csv', raw), ('comparison.csv', rows)]:
        with (root / name).open('w') as f:
            w = csv.DictWriter(f, fieldnames=list(data[0])); w.writeheader(); w.writerows(data)
    geo = math.exp(sum(math.log(x['speedup']) for x in rows) / len(rows))
    base.write(root / 'analysis.json', dict(passed=True, complete=22, total=22,
               geomean_speedup=geo, rows=rows,
               limits='Short 1M+10M test; HBE vs new extra64; no old-policy arm; FetchMatches is resident target use, not extra-prefetch usefulness attribution'))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(12, 5), layout='constrained')
    labels = [x['workload'].replace('benchbase-', '') for x in rows] + ['GeoMean']
    values = [x['ipc_change_pct'] for x in rows] + [100 * (geo - 1)]
    ax.bar(labels, values, color=['#267a4b' if x >= 0 else '#b94436' for x in values])
    ax.axhline(0, color='black', linewidth=0.7)
    ax.set_ylabel('IPC change vs HBE (%)')
    ax.set_title('HBE + extra64 vs HBE; 1M warmup + 10M ROI')
    ax.tick_params(axis='x', labelrotation=45)
    for ext in ['png', 'pdf']:
        fig.savefig(root / ('comparison.' + ext), dpi=170)
    print(json.dumps(dict(complete=22, total=22, geomean_speedup=geo, rows=rows), indent=2), flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['prepare', 'run', 'analyze'])
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--reference', type=Path, default=base.REFERENCE)
    p.add_argument('--extra-policy', '--pdip-overflow-extra-policy', dest='extra_policy', choices=['original', 'useful2'], default='original')
    p.add_argument('--jobs', type=int, default=16)
    p.add_argument('--timeout', type=int, default=12000)
    p.add_argument('--warmup-insts', type=int, default=1_000_000)
    p.add_argument('--measurement-insts', type=int, default=10_000_000)
    args = p.parse_args()
    assert 1 <= args.jobs <= 16 and min(args.timeout, args.warmup_insts, args.measurement_insts) > 0
    root = args.out.resolve()
    if args.action == 'prepare':
        prepare(args, root)
    tasks = verify(root, args)
    if args.action == 'run':
        run(root, tasks, args)
        analyze(root, tasks, args)
    elif args.action == 'analyze':
        analyze(root, tasks, args)
    else:
        print(json.dumps(dict(prepared=True, tasks=len(tasks), output=str(root)), indent=2))


if __name__ == '__main__':
    main()
