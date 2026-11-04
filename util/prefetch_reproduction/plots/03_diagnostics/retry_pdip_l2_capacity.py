#!/usr/bin/env python3
"""Retry unaccepted L2 capacity runs without cancelling peers on failure."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import copy
import json
import os
from pathlib import Path
import signal
import subprocess
import threading
import time

import run_pdip_l2_capacity as runner

DEFAULT_SOURCE = runner.REPO / 'results/prefetch_reproduction/06_running/pdip-l2-capacity-20261104-103154'


def stamp():
    return datetime.now().astimezone().isoformat()


def write(path, value):
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, indent=2) + '\n')
    temporary.replace(path)


def terminate_group(proc):
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()


def execute(task, provenance, timeout, stopping):
    if stopping.is_set():
        return False, 'cancelled before launch'
    run = Path(task['run'])
    run.mkdir(parents=True, exist_ok=False)
    write(run / 'command.json', task['command'])
    started = stamp()
    timed_out = cancelled = False
    with (run / 'gem5.log').open('w') as log:
        proc = subprocess.Popen(task['command'], stdout=log,
                                stderr=subprocess.STDOUT, start_new_session=True)
        write(run / 'process.json', dict(pid=proc.pid, pgid=proc.pid))
        deadline = time.monotonic() + timeout
        while proc.poll() is None:
            cancelled = stopping.is_set()
            timed_out = time.monotonic() >= deadline
            if cancelled or timed_out:
                terminate_group(proc)
                break
            stopping.wait(0.25)
    record = dict(exit_code=proc.returncode, timed_out=timed_out,
                  cancelled=cancelled, complete=False, started_at=started,
                  ended_at=stamp())
    reason = ''
    if proc.returncode == 0 and not timed_out and not cancelled:
        record['complete'] = True
        write(run / 'exit-status.json', record)
        try:
            runner.check(task, provenance)
        except Exception as error:
            record['complete'] = False
            reason = repr(error)
    else:
        reason = f'exit={proc.returncode}, timeout={timed_out}, cancelled={cancelled}'
    record['validation_error'] = reason
    write(run / 'exit-status.json', record)
    return record['complete'], reason


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=DEFAULT_SOURCE)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--jobs', type=int, default=48)
    parser.add_argument('--timeout', type=float, default=12000)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    if not 1 <= args.jobs <= 48 or args.timeout <= 0:
        parser.error('jobs must be 1..48; timeout must be positive')
    source = args.source.resolve()
    root = (args.out or source.parent / (
        'pdip-l2-missing-retry-' + datetime.now().strftime('%Y%m%d-%H%M%S'))).resolve()
    if root.exists():
        raise ValueError('Fresh output directory required: ' + str(root))
    provenance = json.loads((source / 'provenance.json').read_text())
    binary = source / 'binary/gem5.fast'
    assert runner.base.digest(binary) == provenance['binary_sha256'], 'binary changed'
    for item in json.loads((source / 'external-inputs.json').read_text()):
        s = Path(item['path']).stat()
        assert [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns] == item['identity'], item['path']
    # Check files interpreted by gem5 now; historical runner edits do not alter simulation.
    for name, digest in provenance['file_hashes'].items():
        if Path(name).is_relative_to(runner.REPO / 'gem5-configs'):
            assert runner.base.digest(name) == digest, 'runtime configuration changed: ' + name
    tasks, accepted = [], 0
    from collections import Counter
    for original in json.loads((source / 'commands.json').read_text()):
        try:
            runner.check(original, provenance)
            accepted += 1
            continue
        except (OSError, AssertionError, ValueError, KeyError):
            pass
        task = copy.deepcopy(original)
        run = root / 'results' / task['workload'] / task['arm'] / f"simpoint-{task['sid']}"
        task['run'] = str(run)
        command = task['command']
        command[0], command[1] = str(binary), '--outdir=' + str(run)
        assert '--disable-ptw-cache' in command
        for flag, value in [('--warmup-insts', '10000000'),
                            ('--measurement-insts', '100000000')]:
            assert command[command.index(flag) + 1] == value
        tasks.append(task)
    print(json.dumps(dict(output=str(root), accepted_original=accepted,
        retry=len(tasks), workloads=dict(Counter(t['workload'] for t in tasks)),
        jobs=args.jobs, timeout=args.timeout, dry_run=args.dry_run), indent=2), flush=True)
    if args.dry_run or not tasks:
        return
    root.mkdir()
    write(root / 'commands.json', tasks)
    write(root / 'provenance.json', dict(source=str(source), binary=str(binary),
        binary_sha256=provenance['binary_sha256'], jobs=args.jobs,
        timeout=args.timeout, warmup=provenance['warmup'], measurement=provenance['measurement']))
    stopping = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stopping.set())
    status = dict(state='running', total=len(tasks), complete=0, failed=[],
                  started_at=stamp(), jobs=args.jobs, timeout=args.timeout)
    write(root / 'run-status.json', status)
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        pending = {pool.submit(execute, t, provenance, args.timeout, stopping): t for t in tasks}
        for future in as_completed(pending):
            task = pending[future]
            name = task['workload'] + '/' + task['arm']
            try:
                ok, reason = future.result()
            except Exception as error:
                ok, reason = False, repr(error)
            if ok:
                status['complete'] += 1
            else:
                status['failed'].append(dict(configuration=name, reason=reason))
            write(root / 'run-status.json', status)
            print(name, 'PASS' if ok else 'FAIL: ' + reason, flush=True)
    status.update(ended_at=stamp(), residual_processes=runner.live_processes(root))
    status['state'] = 'complete' if not status['failed'] and not status['residual_processes'] else 'failed'
    write(root / 'run-status.json', status)
    print(json.dumps(status, indent=2), flush=True)
    raise SystemExit(0 if status['state'] == 'complete' else 1)


if __name__ == '__main__':
    main()
