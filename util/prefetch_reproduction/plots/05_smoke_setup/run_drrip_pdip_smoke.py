#!/usr/bin/env python3
"""Bounded FS DRRIP tests of ordinary and virtual PDIP, never a measurement."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import re

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / '03_diagnostics'))
from analyze_pdip_virtual_pair import stats_blocks

REMOVED_FALSE_FIELDS = {'timely_trigger', 'target_dictionary', 'target_dictionary_xor_index',
                        'fec_filter_confirmation', 'fec_bloom_filter'}


def require_policy(policy):
    assert policy['type'] == 'DuelingRP'
    assert policy['team_size'] == 16 and policy['constituency_size'] == 512
    for key, btp in [('replacement_policy_a', 3), ('replacement_policy_b', 100)]:
        child = policy[key]
        assert child['type'] == 'BRRIPRP'
        assert child['num_bits'] == 2 and child['hit_priority'] and child['btp'] == btp


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', required=True, type=Path)
    p.add_argument('--reference', required=True, type=Path)
    p.add_argument('--gem5', required=True, type=Path)
    p.add_argument('--instructions', type=int, default=100000)
    p.add_argument('--output-subdir', default='fs-smoke')
    a = p.parse_args()
    repo = Path.cwd().resolve()
    assert (a.root / 'EXPERIMENT.md').is_file()
    manifest = json.loads((a.reference / 'manifest.json').read_text())
    entries = [e for e in manifest['runs'] if e['workload'] == 'benchbase-tpcc2.no_security_features']
    assert len(entries) == 2

    def run(entry):
        arm = entry['arm']
        assert not Path(a.output_subdir).is_absolute() and '..' not in Path(a.output_subdir).parts
        out = a.root.resolve() / a.output_subdir / arm
        out.mkdir(parents=True, exist_ok=False)
        command, old, i = [], entry['command'], 0
        while i < len(old):
            if old[i] in ('--warmup-insts', '--measurement-insts'):
                i += 2
                continue
            command.append(old[i]); i += 1
        command[:3] = [str(a.gem5.resolve()), '--outdir=' + str(out), str(repo / 'gem5-configs/svr-simpoint-run-x86.py')]
        command[command.index('--l2-rp') + 1] = 'drrip'
        command += ['--test-insts', str(a.instructions)]
        (out / 'command.json').write_text(json.dumps(command, indent=2) + '\n')
        with (out / 'gem5.log').open('w') as log:
            result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT,
                                    env={**os.environ, 'M5_PATH': str(repo)}, timeout=600)
        (out / 'simulation-exit.json').write_text(json.dumps(dict(exit_code=result.returncode))+'\n')
        assert result.returncode == 0 and 'end of short instruction test' in (out / 'gem5.log').read_text(), out
        board = json.loads((out / 'config.json').read_text())['board']
        hierarchy = board['cache_hierarchy']
        for cache in hierarchy['l2caches']:
            require_policy(cache['replacement_policy'])
        pdip = hierarchy['l1icaches'][1]['prefetcher']['prefetchers'][1]
        schema = (repo / 'src/mem/cache/prefetch/Prefetcher.py').read_text()
        for k, v in manifest['expected_pdip_by_arm'][arm].items():
            if k not in pdip and k in REMOVED_FALSE_FIELDS:
                assert v is False and not re.search(r'^\s*'+k+r'\s*=\s*Param\.', schema, re.M)
            else:
                assert pdip.get(k) == v, (arm, k, v, pdip.get(k))
        final = stats_blocks(out / 'stats.txt')[-1]
        count = final['board.processor.cores1.core.thread_0.numInsts']
        assert a.instructions <= count <= a.instructions + 100
        prefix = hierarchy['l2caches'][1]['path']
        counters = {key: int(final[prefix + '.pdipMetadata.' + key]) for key in ('reads', 'hits', 'misses', 'writes', 'reservedBytes')}
        assert counters['reads'] == counters['hits'] + counters['misses']
        assert counters['reservedBytes'] == (40960 if arm == 'virtual-pdip' else 0)
        if arm == 'virtual-pdip':
            assert counters['hits'] > 0 and counters['writes'] > 0
        else:
            assert counters['reads'] == counters['writes'] == 0
        for owner in (pdip['path'], hierarchy['l1icaches'][1]['prefetcher']['path']):
            pre = owner + '.prefetchMetricsV2.'
            assert final[pre + 'accepted'] == sum(final[pre + k] for k in ('timelyUseful', 'lateUseful', 'unused', 'otherClosed', 'unknown', 'pending'))
        for key in ('fillRequests', 'earlyHits'):
            assert pdip['path'] + '.virtualMetadata.' + key not in final
        assert final[pdip['path'] + '.virtualMetadata.staleFeedback'] == 0
        vpre = pdip['path'] + '.virtualMetadata.'
        assert final[vpre+'retryAtReset']+final[vpre+'retryEnqueued'] == final[vpre+'retryDequeued']+final[vpre+'retryAtDump']
        A, B = (int(final[prefix + '.replacement_policy.' + key]) for key in ('selectedA', 'selectedB'))
        assert A > 0 and B > 0
        record = dict(passed=True, arm=arm, instructions=int(count), selectedA=A, selectedB=B, **counters)
        (out / 'exit.json').write_text(json.dumps(record, indent=2) + '\n')
        print(arm, 'bounded DRRIP FS passed', flush=True)
        return record

    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = list(pool.map(run, entries))
    report = dict(passed=True, completed=2, total=2, tests=rows,
                  binary_sha256=hashlib.sha256(a.gem5.read_bytes()).hexdigest(),
                  scope='bounded FS correctness only; no performance result',
                  instructions=a.instructions, output_subdir=a.output_subdir,
                  removed_historical_false_fields=sorted(REMOVED_FALSE_FIELDS),
                  removed_historical_zero_stats=['fillRequests', 'earlyHits'])
    (a.root / 'fs-validation.json').write_text(json.dumps(report, indent=2) + '\n')
    with (a.root / 'fs-smoke.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)
    print(json.dumps(report))


if __name__ == '__main__':
    main()
