#!/usr/bin/env python3
"""Reuse the known eleven HBE commands with selectable extra replacement."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import signal
import sqlite3
import subprocess
import sys

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / 'util/prefetch_reproduction'))
import common
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '05_smoke_setup'))
from validate_pdip_extra_useful import validate

REFERENCE = REPO / 'results/prefetch_reproduction/06_running/pdip-hbe-overflow-extra-11pt-10m100m-20261028-141905'


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def prepare(args, root):
    if root.exists():
        raise ValueError('Fresh output directory required: ' + str(root))
    tasks = json.loads((args.reference / 'commands.json').read_text())
    assert len(tasks) == 11 and len({x['workload'] for x in tasks}) == 11
    root.mkdir(parents=True)
    (root / 'binary').mkdir()
    binary = root / 'binary/gem5.fast'
    shutil.copy2(REPO / 'build/X86/gem5.fast', binary)
    for task in tasks:
        run = root / 'results' / task['workload'] / 'hbe_extra64' / ('simpoint-%s' % task['sid'])
        c = task['command']
        c[0], c[1] = str(binary), '--outdir=' + str(run)
        for flag, value in [('--warmup-insts', args.warmup_insts),
                            ('--measurement-insts', args.measurement_insts)]:
            c[c.index(flag) + 1] = str(value)
        assert '--disable-ptw-cache' in c and '--ptw-cache-size' not in c
        assert '--pdip-debug-db' not in c
        assert c[c.index('--pdip-overflow-extra-entries') + 1] == '64'
        policy_flag = '--pdip-overflow-extra-policy'
        if policy_flag in c:
            c[c.index(policy_flag) + 1] = args.extra_policy
        else:
            c.extend([policy_flag, args.extra_policy])
        if args.collect_training_db:
            c.extend(['--pdip-debug-db', str(run / 'pdip.sqlite'),
                      '--pdip-debug-mode', 'full'])
        if args.shared_base:
            assert '--pdip-source-relative-target-encoding' in c
            c.append('--pdip-shared-base-target-encoding')
            c[c.index('--pdip-target-encoding-confidence-bits')+1] = '0'
            c[c.index('--pdip-row-replacement')+1] = 'nru'
        task['run'] = str(run)
    write(root / 'commands.json', tasks)
    inputs = json.loads((args.reference / 'inputs/external-inputs.json').read_text())
    write(root / 'external-inputs.json', inputs)
    files = [Path(__file__).resolve(), REPO / 'util/prefetch_reproduction/common.py',
             REPO / 'gem5-configs/svr-simpoint-run-x86.py',
             Path(__file__).resolve().parents[1] / '05_smoke_setup/validate_pdip_extra_useful.py']
    files += sorted((REPO / 'gem5-configs/util').glob('*.py'))
    write(root / 'provenance.json', dict(binary_sha256=digest(binary),
        command_sha256=digest(root / 'commands.json'),
        file_hashes={str(p): digest(p) for p in files},
        source_commit=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=REPO, text=True).strip(),
        reference=str(args.reference), jobs=args.jobs, timeout=args.timeout,
        warmup_insts=args.warmup_insts, measurement_insts=args.measurement_insts,
        extra_policy=args.extra_policy,
        collect_training_db=args.collect_training_db,
        shared_base=args.shared_base,
        algorithm=('original pair LRU touched on training and all lookup matches; unconditional victim'
                   if args.extra_policy == 'original' else
                   'acceptance-only LRU; request-attributed timely useful2; zero-only victim; one bounded scan'),
        extra_feedback_version=2,
        extra_replacement_version=2 if args.extra_policy == 'original' else 1,
        counter_initial=0 if args.extra_policy == 'original' else 2,
        counter_saturation=0 if args.extra_policy == 'original' else 3, formal_started=False))


def verify(root, args):
    p = json.loads((root / 'provenance.json').read_text())
    assert digest(root / 'binary/gem5.fast') == p['binary_sha256'], 'binary changed'
    assert digest(root / 'commands.json') == p['command_sha256'], 'commands changed'
    for name, expected in p['file_hashes'].items():
        assert digest(name) == expected, 'runtime/config changed: ' + name
    for x in json.loads((root / 'external-inputs.json').read_text()):
        s = Path(x['path']).stat()
        assert [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns] == x['identity'], x['path']
    assert args.warmup_insts == p['warmup_insts'] and args.measurement_insts == p['measurement_insts']
    assert args.extra_policy == p.get('extra_policy', 'useful2'), 'policy differs from prepared commands'
    assert args.collect_training_db == p.get('collect_training_db', False), 'DB collection differs from prepared commands'
    assert args.shared_base == p.get('shared_base', False), 'encoding differs from prepared commands'
    tasks = json.loads((root / 'commands.json').read_text())
    assert len(tasks) == 11 and len({x['workload'] for x in tasks}) == 11
    return tasks


def check_run(run):
    rows = validate(run)
    assert all(x['FeedbackVersion'] == 2 for x in rows), 'requires request-attributed extra feedback binary'
    assert all((x['ReplacementVersion'], x['InitialUseful']) in [(1, 2), (2, 0)] for x in rows)
    board = json.loads((run / 'config.json').read_text())['board']
    blocks = common.stats_blocks(run / 'stats.txt')
    assert len(blocks) == 2
    cpu = board['processor']['cores'][1]['core']['path']
    command = json.loads((run / 'command.json').read_text())
    if '--pdip-debug-db' in command:
        pf = board['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1]
        db_path = Path(pf['pdip_debug_db'])
        assert db_path.is_file() and db_path.stat().st_size > 0, 'PDIP training DB missing'
        with sqlite3.connect(f'file:{db_path}?mode=ro', uri=True) as conn:
            tables = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            assert 'active_lifecycle_events' in tables, 'PDIP lifecycle table missing'
            accepted = conn.execute(
                "SELECT COUNT(*) FROM active_lifecycle_events "
                "WHERE action IN ('train_accept','extra_train_accept')").fetchone()[0]
            assert accepted > 0, 'no accepted HBE/extra training relations recorded'
            actions = dict(conn.execute(
                "SELECT action,COUNT(*) FROM active_lifecycle_events GROUP BY action"))
            prefix = pf['path'] + '.'
            assert actions.get('train_accept', 0) == int(blocks[-1][prefix + 'trainingEvents'])
            assert actions.get('extra_train_accept', 0) == sum(
                int(blocks[-1][prefix + 'overflowExtra' + key])
                for key in ('Accepted', 'Updated', 'Evicted'))
            assert actions.get('extra_train_deferred', 0) == int(
                blocks[-1][prefix + 'overflowExtraDeferred'])
    for block, flag in zip(blocks, ['--warmup-insts', '--measurement-insts']):
        expected = int(command[command.index(flag) + 1])
        assert expected <= block[cpu + '.thread_0.numInsts'] <= expected + 12
    hierarchy = board['cache_hierarchy']
    assert not hierarchy.get('mmucaches') and not hierarchy.get('mmubuses')
    for index, core in enumerate(board['processor']['cores']):
        for side in ['itb', 'dtb']:
            assert core['core']['mmu'][side]['walker']['port']['peer'].startswith(hierarchy['l2buses'][index]['path'] + '.')
        pf = hierarchy['l1icaches'][index]['prefetcher']['prefetchers'][1]
        assert pf['overflow_extra_entries'] == 64 and pf['source_virtualization']
        if '--pdip-overflow-extra-policy' in command:
            assert pf['overflow_extra_policy'] == command[command.index('--pdip-overflow-extra-policy') + 1]
        assert pf['buffered_trigger_training'] and not pf['event_trigger_training']
        assert pf['source_relative_target_encoding'] and pf['target_encoding_payload_bits'] == 60
        assert pf.get('shared_base_target_encoding', False) == ('--pdip-shared-base-target-encoding' in command)
    log = (run / 'gem5.log').read_text(errors='replace')
    assert log.count('end of SimPoint interval') == 1
    assert log.count('end of warmup, starting to simulate SimPoint') == 1
    assert not any(x in log for x in ['fatal:', 'panic:', 'Traceback'])
    write(run / 'extra-useful-validation.json', dict(passed=True, rows=rows))


def run(root, tasks, args):
    if list((root / 'results').rglob('gem5.log')):
        raise ValueError('Refusing to overwrite an existing run')
    commands = {x['workload']: x['command'] for x in tasks}
    common.command_for_paper = lambda output, workload, config, *a, **kw: commands[workload]
    common._stop_event.clear()
    signal.signal(signal.SIGINT, common._stop_all)
    signal.signal(signal.SIGTERM, common._stop_all)
    status = dict(state='running', started_at=datetime.now().astimezone().isoformat(),
                  expected=11, complete=0, failed=[], failure_reasons={},
                  jobs=args.jobs, timeout=args.timeout)
    write(root / 'run-status.json', status)
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        pending = {pool.submit(common._run_paper_job, root / 'results', x['workload'],
            'hbe_extra64', Path('/data2'), Path('/data2'), 512, 8, 8192,
            'lru', False, args.timeout, False, 'simpoint', 0, args.warmup_insts,
            args.measurement_insts, x['sid']): x['workload'] for x in tasks}
        for future in as_completed(pending):
            try:
                ok = future.result()
                if ok:
                    task = next(x for x in tasks if x['workload'] == pending[future])
                    check_run(Path(task['run']))
            except Exception as error:
                ok = False
                status['failure_reasons'][pending[future]] = repr(error)
            if ok:
                status['complete'] += 1
            else:
                status['failed'].append(pending[future])
                common._stop_all(signal.SIGTERM, None)
            write(root / 'run-status.json', status)
    status.update(state='complete' if status['complete'] == 11 else 'failed',
                  ended_at=datetime.now().astimezone().isoformat())
    write(root / 'run-status.json', status)
    if status['state'] != 'complete':
        raise RuntimeError(status)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['prepare', 'dry-run', 'run'])
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--reference', type=Path, default=REFERENCE)
    parser.add_argument('--extra-policy', '--pdip-overflow-extra-policy', dest='extra_policy', choices=['original', 'useful2'], default='original')
    parser.add_argument('--collect-training-db', action='store_true',
                        help='Record accepted HBE and overflow-extra training relations in pdip.sqlite.')
    parser.add_argument('--shared-base', action='store_true',
                        help='Use shared-base encoding in the same fixed 80-bit row.')
    parser.add_argument('--jobs', type=int, default=16)
    parser.add_argument('--timeout', type=int, default=12000)
    parser.add_argument('--warmup-insts', type=int, default=10_000_000)
    parser.add_argument('--measurement-insts', type=int, default=100_000_000)
    args = parser.parse_args()
    if not 1 <= args.jobs <= 16 or min(args.timeout, args.warmup_insts, args.measurement_insts) <= 0:
        parser.error('jobs must be 1..16 and timeout/instruction counts must be positive')
    root = args.out.resolve()
    if args.action == 'prepare':
        prepare(args, root)
    tasks = verify(root, args)
    if args.action == 'run':
        run(root, tasks, args)
    else:
        print(json.dumps(dict(passed=True, formal_started=False, output=str(root),
            tasks=len(tasks), scope=[(x['workload'], x['sid']) for x in tasks],
            jobs=args.jobs, timeout=args.timeout), indent=2))


if __name__ == '__main__':
    main()
