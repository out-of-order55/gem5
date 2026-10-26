#!/usr/bin/env python3
"""Replay only bounded handoff correctness tests, with overflow DB on/off."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shlex
import subprocess


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--reference', type=Path, required=True)
    p.add_argument('--mode', choices=('trace', 'no-db', 'reset'), required=True)
    p.add_argument('--jobs', type=int, default=3)
    a = p.parse_args()
    if not 1 <= a.jobs <= 3:
        p.error('correctness smoke uses at most three jobs')
    root, reference = a.root.resolve(), a.reference.resolve()
    binary = root / 'binary/gem5.fast'
    manifest = json.loads((root / 'binary/manifest.json').read_text())
    sha = hashlib.sha256(binary.read_bytes()).hexdigest()
    if manifest['sha256'] != sha:
        raise ValueError('binary changed after manifest')
    out = root / a.mode
    out.mkdir(exist_ok=False)
    commands = []
    for arm in ('direct', 'hier_compressed', 'hier_buffered'):
        run = out / arm
        run.mkdir()
        source = reference / 'smoke/benchbase-twitter' / arm / 'simpoint-3'
        command = json.loads((source / 'command.json').read_text())
        command[0] = str(binary)
        command[1] = '--outdir=' + str(run)
        command[2] = str(root / 'configuration/svr-simpoint-run-x86.py')
        if a.mode == 'reset':
            i = command.index('--test-insts')
            del command[i:i + 2]
            command += ['--warmup-insts', '100000', '--measurement-insts', '100000']
        if a.mode != 'no-db':
            command += ['--pdip-debug-db', str(run / 'pdip.sqlite'),
                        '--pdip-debug-mode', 'full']
        (run / 'command.json').write_text(json.dumps(command, indent=2) + '\n')
        (run / 'launch-command.sh').write_text(shlex.join(command) + '\n')
        commands.append((run, command))

    def execute(task):
        run, command = task
        start = datetime.now().astimezone().isoformat()
        try:
            with (run / 'gem5.log').open('w') as log:
                rc = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT,
                                    timeout=600, start_new_session=True).returncode
        except subprocess.TimeoutExpired:
            # subprocess.run terminates/waits for this gem5 process on timeout.
            rc = 124
        record = dict(arm=run.name, mode=a.mode, workload='benchbase-twitter',
                      sid=3, started=start, ended=datetime.now().astimezone().isoformat(),
                      exit_code=rc, binary_sha256=sha)
        (run / 'exit.json').write_text(json.dumps(record, indent=2) + '\n')
        print(json.dumps(record), flush=True)
        return rc

    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        codes = list(pool.map(execute, commands))
    if any(codes):
        raise SystemExit('smoke failed; inspect exit.json and gem5.log')


if __name__ == '__main__':
    main()
