#!/usr/bin/env python3
"""Validate actual metadata issue/response times and lazy ownership invariants."""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '03_diagnostics'))
from h2dv_ducb_metrics import digest
from common import stats_blocks
from validate_h2dv_ducb import validate


def validate_se(root, case):
    run = root / case['name']
    assert case['returncode'] == 0
    assert 'LAZY_CLAIM_SMOKE_COMPLETE' in (root / (case['name'] + '.log')).read_text()
    cfg = json.loads((run / 'config.json').read_text())['system']
    l2 = cfg['l2']
    lazy = cfg['cpu']['icache']['prefetcher']['prefetchers'][1]['e2dv_lazy_claim']
    sequential = l2['sequential_access']
    period = int(cfg['clk_domain']['clock'][0])
    tag, data, response = (l2[k] for k in ('tag_latency', 'data_latency', 'response_latency'))
    pending = Counter()
    latency = defaultdict(Counter)
    counts = Counter()
    with (run / 'metadata-lines.csv').open() as stream:
        for event in csv.DictReader(stream):
            name = event['event']
            if not name.startswith('line-'):
                continue
            kind = 'write' if event['write'] == '1' else 'read'
            claimed = event['hit'] == '1'
            tick = int(event['tick'])
            key = (kind, claimed, *(event[k] for k in (
                'source', 'address_space', 'context', 'secure', 'hash')))
            if lazy and kind == 'write':
                delay = data + response
            elif lazy and sequential and not claimed:
                delay = tag + response
            else:
                delay = (tag + data if sequential else max(tag, data)) + response
            if name.endswith('-issue'):
                assert tick % period == 0
                pending[(key, tick + delay * period)] += 1
                counts[kind] += 1
                if kind == 'read' and not claimed:
                    counts['unclaimed'] += 1
                if kind == 'read' and (claimed or not sequential):
                    counts['data_reads'] += 1
            else:
                assert name.endswith('-done')
                assert pending[(key, tick)] > 0, (case['name'], event, delay)
                pending[(key, tick)] -= 1
                latency[(kind, claimed)][delay] += 1
    assert not any(pending.values()), case['name']
    blocks = stats_blocks(run / 'stats.txt')
    assert len(blocks) == 5
    q = 'system.l2.pdipMetadata.'
    for block in blocks:
        assert block[q + 'reads'] == block[q + 'hits'] + block[q + 'misses']
        assert block[q + 'bytes'] == 64 * (block[q + 'dataReadLines'] + block[q + 'dataWriteLines'])
        assert 0 <= block[q + 'claimedBytes'] + block[q + 'retainedOrdinaryBytes'] <= block[q + 'reservedBytes']
        if lazy:
            expected = block[q + 'dataReadLines'] + (block[q + 'unclaimedLineReads'] if sequential else 0)
            assert block[q + 'typeChecks'] == expected
            assert block[q + 'resizeWritebacks'] == 0
    final = blocks[-1]
    assert final[q + 'transactionsStarted'] == final[q + 'transactionsCompleted']
    assert final[q + 'dataReadLines'] == counts['data_reads']
    assert final[q + 'dataWriteLines'] == counts['write']
    if lazy:
        assert final[q + 'typeChecks'] == counts['read']
        assert final[q + 'unclaimedLineReads'] == counts['unclaimed'] > 0
        assert final[q + 'lazyClaimWritebacks'] > 0
        assert final[q + 'retainedOrdinaryHits'] > 0
        assert latency[('read', True)] and latency[('read', False)]
        for block in blocks[1:3]:
            assert block[q + 'claimedBytes'] == block[q + 'lazyClaims'] == 0
            assert block[q + 'retainedOrdinaryBytes'] > 0
    else:
        assert final[q + 'typeChecks'] == final[q + 'lazyClaims'] == 0
        assert final[q + 'resizeWritebacks'] > 0
    return dict(case=case['name'], lazy=lazy, sequential=sequential,
        tag_latency=tag, data_latency=data, response_latency=response,
        line_timing=[dict(kind=k, claimed=c, cycles=d, completions=n)
                     for (k, c), values in latency.items() for d, n in values.items()],
        stats_sha256=digest(run / 'stats.txt'), trace_sha256=digest(run / 'metadata-lines.csv'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    a = parser.parse_args()
    root = a.root.resolve()
    se = [validate_se(root, json.loads(p.read_text())) for p in sorted(root.glob('*-exit.json'))]
    assert len(se) == 8
    fsroot = root / 'fs'
    status = json.loads((fsroot / 'status.json').read_text())
    assert status['completed'] == status['total'] == 3 and status['failed'] == 0
    fs = validate(fsroot / 'online/verilator/simpoint-0', fsroot / 'reference.json', 100000, 2000000)
    assert fs['arms_explored'] == 15
    for row in json.loads((fsroot / 'commands.json').read_text()):
        run = Path(row['run'])
        assert json.loads((run / 'exit-status.json').read_text())['complete']
        cfg = json.loads((run / 'config.json').read_text())['board']
        hierarchy = cfg['cache_hierarchy']
        assert not hierarchy.get('mmucaches') and not hierarchy.get('mmubuses')
        for i in (0, 2):
            assert len(hierarchy['l1icaches'][i]['prefetcher']['prefetchers']) == 1
        for block in stats_blocks(run / 'stats.txt'):
            for i in (0, 2):
                assert block[f'board.cache_hierarchy.l2caches{i}.pdipMetadata.typeChecks'] == 0
            q = 'board.cache_hierarchy.l2caches1.pdipMetadata.'
            if row['arm'] == 'Base-PDIP':
                assert block[q + 'typeChecks'] == block[q + 'bytes'] == 0
            else:
                assert block[q + 'typeChecks'] == block[q + 'dataReadLines'] > 0
                assert block[q + 'resizeWritebacks'] == 0
    residual = [line for line in subprocess.check_output(['ps', '-eo', 'pid,args'], text=True).splitlines()
                if str(root) in line and '/binary/gem5.fast --outdir=' in line]
    assert not residual, residual
    result = dict(passed=True, checked_at=datetime.now().astimezone().isoformat(),
        se_cases=se, fs_online_validation=fs, fs_runs=3, residual_processes=residual,
        binary_sha256=digest(root / 'binary/gem5.fast'),
        source_sha256={str(p): digest(p) for p in (
            Path(__file__).resolve(),
            Path(__file__).resolve().with_name('h2dv_lazy_claim_smoke.py'),
            Path(__file__).resolve().parents[4] / 'src/mem/cache/pdip_metadata.cc')},
        scope='Short correctness/timing validation; no formal performance claim')
    (root / 'validation.json').write_text(json.dumps(result, indent=2) + '\n')
    timing_rows = [dict(case=case['case'], sequential=case['sequential'], **line)
                   for case in se for line in case['line_timing']]
    with (root / 'timing.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(timing_rows[0]))
        writer.writeheader()
        writer.writerows(timing_rows)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(10, 4), layout='constrained')
    for claimed, offset, label in [(True, -.18, 'Claimed metadata'),
                                    (False, .18, 'Unclaimed ordinary')]:
        items = [(i, row['cycles']) for i, case in enumerate(se)
                 for row in case['line_timing']
                 if row['kind'] == 'read' and row['claimed'] == claimed]
        ax.bar([i + offset for i, _ in items], [d for _, d in items], width=.36, label=label)
    ax.set_xticks(range(len(se)), [case['case'] for case in se], rotation=30, ha='right')
    ax.set_ylabel('Issue to response (L2 cycles)')
    ax.set_title('Metadata timing validation | no performance conclusion')
    ax.legend(frameon=False)
    for extension in ('png', 'pdf'):
        fig.savefig(root / ('timing.' + extension), dpi=160)
    plt.close(fig)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
