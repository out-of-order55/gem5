#!/usr/bin/env python3
"""Snapshot completed old/new extra64 pairs without partial aggregate claims."""
import argparse
import csv
from datetime import datetime
import json
from pathlib import Path

import run_pdip_extra_useful as base


def without_extra_policy(value):
    """Compare shared settings while reporting the selected policy separately."""
    if isinstance(value, dict):
        return {k: without_extra_policy(v) for k, v in value.items()
                if k != 'overflow_extra_policy'}
    if isinstance(value, list):
        return [without_extra_policy(v) for v in value]
    return value


def without_policy_option(command):
    result = command.copy()
    flag = '--pdip-overflow-extra-policy'
    if flag in result:
        index = result.index(flag)
        assert result[index + 1] in ['original', 'useful2']
        del result[index:index + 2]
    return result


def read_run(task, is_new):
    run = Path(task['run'])
    log = (run / 'gem5.log').read_text(errors='replace')
    assert log.count('end of SimPoint interval') == 1
    assert log.count('end of warmup, starting to simulate SimPoint') == 1
    assert not any(x in log for x in ['fatal:', 'panic:', 'Traceback'])
    status = json.loads((run / 'exit-status.json').read_text())
    assert status['exit_code'] == 0 and status['complete']
    board = json.loads((run / 'config.json').read_text())['board']
    blocks = base.common.stats_blocks(run / 'stats.txt')
    assert len(blocks) == 2
    cpu = board['processor']['cores'][1]['core']['path']
    for block, key in zip(blocks, ['--warmup-insts', '--measurement-insts']):
        expected = int(task['command'][task['command'].index(key) + 1])
        assert expected <= block[cpu + '.thread_0.numInsts'] <= expected + 12
    h = board['cache_hierarchy']
    assert not h.get('mmucaches') and not h.get('mmubuses')
    pf = h['l1icaches'][1]['prefetcher']['prefetchers'][1]
    assert pf['overflow_extra_entries'] == 64
    s = blocks[-1]
    p = pf['path'] + '.'
    counts = {key: int(s[p + key]) for key in [
        'targetAddressOverflows', 'targetAddressOverflowsVaPayload',
        'targetAddressOverflowsVaSelected', 'overflowExtraAccepted',
        'overflowExtraUpdated', 'overflowExtraEvicted', 'overflowExtraEntriesAtDump']}
    if is_new:
        base.validate(run)
        counts['overflowExtraDeferred'] = int(s[p + 'overflowExtraDeferred'])
        counts['overflowExtraAged'] = int(s[p + 'overflowExtraAged'])
    else:
        counts['overflowExtraDeferred'] = 0
        assert counts['targetAddressOverflowsVaSelected'] == sum(counts[k] for k in [
            'overflowExtraAccepted', 'overflowExtraUpdated', 'overflowExtraEvicted'])
    counts['instructions'] = int(s[cpu + '.thread_0.numInsts'])
    counts['cycles'] = int(s[cpu + '.numCycles'])
    counts['ipc'] = counts['instructions'] / counts['cycles']
    return board, counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--new', type=Path, required=True)
    parser.add_argument('--old', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    new_tasks = json.loads((args.new / 'commands.json').read_text())
    old_tasks = {x['workload']: x for x in json.loads((args.old / 'commands.json').read_text())}
    new_inputs = json.loads((args.new / 'external-inputs.json').read_text())
    assert new_inputs == json.loads((args.old / 'inputs/external-inputs.json').read_text())
    for x in new_inputs:
        s = Path(x['path']).stat()
        assert [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns] == x['identity']
    rows, pending = [], []
    for new in new_tasks:
        run = Path(new['run'])
        if not (run / 'extra-useful-validation.json').exists():
            pending.append(new['workload'])
            continue
        old = old_tasks[new['workload']]
        assert old['sid'] == new['sid']
        oc, nc = old['command'].copy(), new['command'].copy()
        oc[0] = nc[0] = 'BINARY'
        oc[1] = nc[1] = 'OUTDIR'
        assert without_policy_option(oc) == without_policy_option(nc)
        ob, old_counts = read_run(old, False)
        nb, new_counts = read_run(new, True)
        assert ob['processor'] == nb['processor']
        for index in range(len(ob['cache_hierarchy']['l1icaches'])):
            assert without_extra_policy(ob['cache_hierarchy']['l1icaches'][index]['prefetcher']) == without_extra_policy(nb['cache_hierarchy']['l1icaches'][index]['prefetcher'])
        row = dict(workload=new['workload'], sid=new['sid'])
        row['old_extra_policy'] = ob['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1].get('overflow_extra_policy', 'original')
        row['new_extra_policy'] = nb['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1].get('overflow_extra_policy', 'useful2')
        row.update({'old_' + key: value for key, value in old_counts.items()})
        row.update({'new_' + key: value for key, value in new_counts.items()})
        row['ipc_change_pct'] = 100 * (new_counts['ipc'] / old_counts['ipc'] - 1)
        a, b = old_counts['targetAddressOverflowsVaPayload'], new_counts['targetAddressOverflowsVaPayload']
        row['overflow_change_pct'] = 100 * (b / a - 1) if a else None
        a, b = old_counts['overflowExtraEvicted'], new_counts['overflowExtraEvicted']
        row['eviction_change_pct'] = 100 * (b / a - 1) if a else None
        rows.append(row)
    assert rows, 'No completed pairs'
    args.out.mkdir(parents=True, exist_ok=False)
    with (args.out / 'comparison.csv').open('w') as stream:
        keys = list(dict.fromkeys(k for row in rows for k in row))
        writer = csv.DictWriter(stream, fieldnames=keys)
        writer.writeheader()
        writer.writerows(rows)
    report = dict(snapshot_at=datetime.now().astimezone().isoformat(), completed_pairs=len(rows),
                  total=len(new_tasks), pending=pending, rows=rows,
                  old_root=str(args.old.resolve()), new_root=str(args.new.resolve()),
                  old_binary_sha256=json.loads((args.old / 'provenance.json').read_text())['binary_sha256'],
                  new_binary_sha256=json.loads((args.new / 'provenance.json').read_text())['binary_sha256'],
                  checks='Matched commands except binary/outdir/extra policy; policy reported separately; matched frozen inputs, CPU and shared prefetch parameters; final ROI block; completion and admission/useful closures',
                  limits='Partial per-workload version comparison; no aggregate or GeoMean. Different binaries include replacement changes and statistics refactors; no isolated attribution to LRU or useful alone.',
                  analyzer_sha256=base.digest(Path(__file__)))
    base.write(args.out / 'comparison.json', report)
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
