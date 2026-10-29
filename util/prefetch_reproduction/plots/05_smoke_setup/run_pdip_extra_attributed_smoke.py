#!/usr/bin/env python3
"""Bounded tests of request-attributed extra useful feedback, not IPC studies."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import signal
import shutil
import subprocess

from validate_pdip_extra_useful import objects, validate
from validate_prefetch_metrics_v2 import check_counts, read_counts
from common import stats_blocks

REPO = Path(__file__).resolve().parents[4]
SETUP = Path(__file__).resolve().parent


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            result.update(block)
    return result.hexdigest()


def validate_fs(run):
    """Check a saved production HBE+extra short-test command, not T0 params."""
    config = json.loads((run / 'config.json').read_text())['board']
    command = json.loads((run / 'command.json').read_text())
    status = json.loads((run / 'exit-status.json').read_text())
    assert status['complete'] and status['exit_code'] == 0
    assert '--disable-ptw-cache' in command and '--ptw-cache-size' not in command
    log = (run / 'gem5.log').read_text()
    assert log.count('end of short instruction test') == 1
    assert not any(x in log for x in ['fatal:', 'panic:', 'Traceback'])
    hierarchy = config['cache_hierarchy']
    assert not hierarchy.get('mmucaches') and not hierarchy.get('mmubuses')
    rows = validate(run)
    assert all(x['FeedbackVersion'] == 2 for x in rows)
    assert all((x['ReplacementVersion'], x['InitialUseful']) in [(1, 2), (2, 0)] for x in rows)
    if rows[0]['ReplacementVersion'] == 1:
        assert any(x['UsefulIncrements'] > 0 for x in rows)
    metrics = []
    for stats in stats_blocks(run / 'stats.txt'):
        core = config['processor']['cores'][1]['core']
        limit = int(command[command.index('--test-insts') + 1])
        assert limit <= stats[core['path'] + '.thread_0.numInsts'] <= limit + 12
        for index, cache in enumerate(hierarchy['l1icaches']):
            for side in ['itb', 'dtb']:
                walker = config['processor']['cores'][index]['core']['mmu'][side]['walker']
                assert walker['port']['peer'].startswith(hierarchy['l2buses'][index]['path'] + '.')
            wrapper = cache['prefetcher']
            children = wrapper['prefetchers']
            assert children[0]['type'] == 'FetchDirectedPrefetcher'
            pdip = children[1]
            assert pdip['overflow_extra_entries'] == 64
            assert pdip['source_virtualization'] and pdip['buffered_trigger_training']
            assert pdip['source_relative_target_encoding'] and pdip['target_encoding_payload_bits'] == 60
            counts = []
            for child in children:
                path = child['path']
                c = read_counts(stats, path)
                check_counts(c, stats, path)
                key = cache['path'] + '.HardPFReq.mshrMisses::' + path.split('.', 1)[1]
                assert stats.get(key, 0) == c['accepted']
                counts.append(c)
            total = read_counts(stats, wrapper['path'])
            check_counts(total, stats, wrapper['path'])
            for key in total:
                if key.startswith('demand'):
                    assert all(c[key] == total[key] for c in counts)
                else:
                    assert total[key] == sum(c[key] for c in counts), key
            assert total['demandEpisodes'] == sum(c['timelyEpisodes'] for c in counts) + total['demandMissEpisodes'] + total['demandUnknownEpisodes']
            prefix = pdip['path'] + '.overflowExtra'
            assert stats[prefix + 'FetchMatches'] <= counts[1]['timelyUseful'] + counts[1]['carryInTimely']
            metrics.append(dict(cache=cache['path'], children=counts, total=total))
    result = dict(passed=True, extra=rows, metrics=metrics)
    write(run / 'validation.json', result)
    return result


def run_case(root, binary, workload, name, entries, combined=False, reset=False, policy='original'):
    run = root / name
    run.mkdir()
    script = 'pdip_extra_useful_reset_smoke.py' if reset else 'pdip_source_virtualization_smoke.py'
    command = [str(binary), '--outdir=' + str(run), str(SETUP / script),
               '--binary', str(workload), '--overflow-extra-entries', str(entries),
               '--payload-bits', '12',
               '--max-ticks', '2000000000', '--pdip-debug-db', str(run / 'pdip.sqlite')]
    if policy != 'original':
        command.extend(['--overflow-extra-policy', policy])
    if combined:
        command.append('--with-fdip')
    write(run / 'command.json', command)
    with (run / 'gem5.log').open('w') as log:
        process = subprocess.Popen(command, cwd=REPO, stdout=log,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            code = process.wait(timeout=120)
        except BaseException:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            raise
    assert code == 0, (name, code)
    text = (run / 'gem5.log').read_text()
    assert 'PDIP virtualization smoke exit: exiting with last active thread context (code 0)' in text
    assert not any(x in text for x in ['fatal:', 'panic:', 'Traceback'])
    rows = validate(run)
    assert all(x['FeedbackVersion'] == 2 for x in rows)
    expected = (1, 2) if policy == 'useful2' else (2, 0)
    assert all((x['ReplacementVersion'], x['InitialUseful']) == expected for x in rows)
    if entries:
        assert any(x['IssuedRequests'] > 0 for x in rows)
        if policy == 'useful2':
            assert any(x['SelectedTouches'] > 0 for x in rows)
    if name == 'extra64':
        assert sum(x['UsefulIncrements'] for x in rows) > 0
    config = json.loads((run / 'config.json').read_text())
    pf = config['system']['cpu']['icache']['prefetcher']
    children = pf['prefetchers'] if combined else [pf]
    assert sum(x['type'] == 'FetchDirectedPrefetcher' for x in children) == int(combined)
    assert all(pdip['overflow_extra_policy'] == policy for pdip in objects(config))
    metrics = []
    for index, stats in enumerate(stats_blocks(run / 'stats.txt')):
        counts = {}
        for child in children:
            path = child['path']
            counts[path] = read_counts(stats, path)
            check_counts(counts[path], stats, path)
        pdip = next(objects(config))
        path = pdip['path']
        metrics.append(dict(block=index, counts=counts))
        # Without a stats reset there can be no prior-epoch feedback in flight.
        if not reset:
            assert rows[index]['FetchMatches'] <= counts[path]['timelyUseful']
        if combined:
            total = read_counts(stats, pf['path'])
            check_counts(total, stats, pf['path'])
            for key in total:
                if key.startswith('demand'):
                    assert all(c[key] == total[key] for c in counts.values())
                else:
                    assert total[key] == sum(c[key] for c in counts.values()), key
    write(run / 'validation.json', dict(passed=True, extra=rows, metrics=metrics,
                                       exit_code=code, process_reaped=True))
    return dict(name=name, passed=True, extra=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--workload-binary', type=Path, required=True)
    args = parser.parse_args()
    root = args.out.resolve()
    root.mkdir(parents=True, exist_ok=False)
    (root / 'binary').mkdir()
    binary = root / 'binary/gem5.fast'
    shutil.copy2(REPO / 'build/X86/gem5.fast', binary)
    workload = root / 'binary/nested-calls'
    shutil.copy2(args.workload_binary.resolve(), workload)
    write(root / 'provenance.json', dict(
        started_at=datetime.now().astimezone().isoformat(),
        binary_sha256=digest(binary), workload_sha256=digest(workload),
        source_commit=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=REPO, text=True).strip(),
        scope='twelve bounded SE tests, default original and explicit useful2, max 1M instructions / 2e9 ticks, timeout 120s, jobs 4; no formal performance claims'))
    cases = [('extra0', 0, False, False), ('extra1', 1, False, False),
             ('extra64', 64, False, False), ('reset-extra1', 1, False, True),
             ('combined-extra0', 0, True, False), ('combined-extra64', 64, True, False)]
    cases = [(*case, 'useful2') for case in cases] + [
        ('original-' + case[0], *case[1:], 'original') for case in cases]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda c: run_case(root, binary, workload, *c), cases))
    write(root / 'validation.json', dict(passed=True, complete=len(results), total=len(cases),
        ended_at=datetime.now().astimezone().isoformat(), results=results,
        failures=[], retries=0, processes_reaped=True))
    print(json.dumps(dict(passed=True, complete=len(results), output=str(root)), indent=2))


if __name__ == '__main__':
    main()
