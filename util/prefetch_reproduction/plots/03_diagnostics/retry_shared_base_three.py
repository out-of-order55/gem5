#!/usr/bin/env python3
"""Retry three fixed points using the original frozen shared-base binary."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import json
from pathlib import Path
import shutil
import signal

import run_pdip_extra_useful as runner

DEFAULT_SOURCE = runner.REPO / 'results/prefetch_reproduction/06_running/pdip-shared-base-noconf-extra64-all11-10m100m-20261102-114947'
WORKLOADS = {'benchbase-smallbank', 'benchbase-tatp', 'benchbase-sibench'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=DEFAULT_SOURCE)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--jobs', type=int, default=3)
    parser.add_argument('--timeout', type=int, default=24000)
    parser.add_argument('--dry-run', action='store_true', help='Check and print commands without creating output or launching gem5.')
    args = parser.parse_args()
    if not 1 <= args.jobs <= 3 or args.timeout <= 0:
        parser.error('jobs must be 1..3 and timeout positive')
    source = args.source.resolve()
    root = (args.out or source.parent / ('pdip-shared-base-noconf-retry3-10m100m-' + datetime.now().strftime('%Y%m%d-%H%M%S'))).resolve()
    if root.exists():
        raise ValueError('Fresh output directory required: ' + str(root))
    provenance = json.loads((source/'provenance.json').read_text())
    frozen = source/'binary/gem5.fast'
    assert runner.digest(frozen) == provenance['binary_sha256'], 'frozen binary hash mismatch'
    tasks = [t for t in json.loads((source/'commands.json').read_text()) if t['workload'] in WORKLOADS]
    assert len(tasks) == 3 and {t['workload'] for t in tasks} == WORKLOADS
    for task in tasks:
        run = root/'results'/task['workload']/'hbe_extra64'/('simpoint-%s' % task['sid'])
        task['run'] = str(run)
        command = task['command']
        command[0], command[1] = str(root/'binary/gem5.fast'), '--outdir='+str(run)
        command[command.index('--pdip-debug-db')+1] = str(run/'pdip.sqlite')
        assert '--disable-ptw-cache' in command and '--ptw-cache-size' not in command
        assert '--pdip-shared-base-target-encoding' in command
        for flag, expected in [('--pdip-target-encoding-confidence-bits','0'), ('--warmup-insts','10000000'), ('--measurement-insts','100000000')]:
            assert command[command.index(flag)+1] == expected
    print('Output:', root, flush=True)
    if args.dry_run:
        print(json.dumps(tasks, indent=2))
        return
    root.mkdir(parents=True)
    (root/'binary').mkdir()
    shutil.copy2(frozen, root/'binary/gem5.fast')
    runner.write(root/'commands.json', tasks)
    runner.write(root/'provenance.json', dict(source=str(source), binary_sha256=provenance['binary_sha256'], jobs=args.jobs, timeout=args.timeout, warmup_insts=10000000, measurement_insts=100000000))
    common = runner.common
    commands = {t['workload']: t['command'] for t in tasks}
    common.command_for_paper = lambda output, workload, config, *a, **kw: commands[workload]
    common._stop_event.clear()
    signal.signal(signal.SIGINT, common._stop_all)
    signal.signal(signal.SIGTERM, common._stop_all)
    status = dict(state='running', expected=3, complete=0, failed=[], failure_reasons={}, jobs=args.jobs, timeout=args.timeout, started_at=datetime.now().astimezone().isoformat())
    runner.write(root/'run-status.json', status)

    def execute(task):
        ok = common._run_paper_job(root/'results', task['workload'], 'hbe_extra64', Path('/data2'), Path('/data2'), 512, 8, 8192, 'lru', False, args.timeout, False, 'simpoint', 0, 10000000, 100000000, task['sid'])
        if ok:
            runner.check_run(Path(task['run']))
        return ok

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        pending = {pool.submit(execute, t): t['workload'] for t in tasks}
        for future in as_completed(pending):
            workload = pending[future]
            try:
                ok = future.result()
            except Exception as error:
                ok = False
                status['failure_reasons'][workload] = repr(error)
            if ok:
                status['complete'] += 1
            else:
                status['failed'].append(workload)
            runner.write(root/'run-status.json', status)
            print(workload, 'complete' if ok else 'failed', flush=True)
    status.update(state='complete' if status['complete'] == 3 else 'failed', ended_at=datetime.now().astimezone().isoformat())
    runner.write(root/'run-status.json', status)
    if status['complete'] != 3:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
