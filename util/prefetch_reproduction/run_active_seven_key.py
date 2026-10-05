#!/usr/bin/env python3
"""Run and validate seven active PDIP arms, preserving smoke and formal evidence."""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
import threading

SOURCE_ROOT = Path(__file__).resolve().parents[2]
ROOT = Path(os.environ.get('PDIP_REPO_ROOT', SOURCE_ROOT))
RUNNER = SOURCE_ROOT / 'util/prefetch_reproduction/run_prefetchers.py'
DIAGNOSTICS = SOURCE_ROOT / 'util/prefetch_reproduction/plots/03_diagnostics'
sys.path.insert(0, str(DIAGNOSTICS))
from active_seven_key_common import WORKLOADS, load_points, validate_run
from pdip_baseline import ARMS, BATCHES, BASELINE_VERSION, sha256_file

ACTIVE = {}
LOCK = threading.Lock()
STOP = threading.Event()


def now():
    return datetime.now().astimezone().isoformat()


def terminate(_signal=None, _frame=None):
    STOP.set()
    with LOCK:
        children = list(ACTIVE.values())
    for child in children:
        if child.poll() is None:
            try:
                os.killpg(child.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass


def command_for(output: Path, mode: str, workloads: list[str], jobs: int = 16,
                timeout: int = 24_000, warmup: int = 10_000_000,
                measurement: int = 100_000_000, test_insts: int = 0,
                quick_points: Path | None = None) -> list[str]:
    command = [sys.executable, str(RUNNER), '--checkpoint-kind', 'simpoint',
               '--config', 'pdip', '--pdip-profile', 'baseline',
               '--pdip-key-mode', mode, '--jobs', str(jobs), '--timeout', str(timeout),
               '--out', str(output)]
    for workload in workloads:
        command.extend(('--workload', workload))
    if test_insts:
        command.extend(('--test-insts', str(test_insts)))
    else:
        command.extend(('--warmup-insts', str(warmup),
                        '--measurement-insts', str(measurement),
                        '--quick-points', str(quick_points)))
    return command


def run_arm(args, directory: str, label: str, mode: str, smoke: bool) -> bool:
    phase = 'smoke' if smoke else 'formal'
    output = args.out / phase / directory
    workloads = (['benchbase-noop', 'benchbase-sibench'] if directory == 'baseline' else ['benchbase-noop']) if smoke else list(WORKLOADS)
    points = {'benchbase-noop': 0, 'benchbase-sibench': 0} if smoke else load_points(args.out / 'quick-points.csv')
    command = command_for(output, mode, workloads, args.jobs, args.timeout,
                          args.warmup_insts, args.measurement_insts,
                          500_000 if smoke else 0, args.out / 'quick-points.csv')
    print(f'[{phase}/{label}] {shlex.join(command)}', flush=True)
    if args.dry_run:
        return True
    if STOP.is_set():
        return False
    output.mkdir(parents=True, exist_ok=False)
    (output / 'command.sh').write_text(shlex.join(command) + '\n')
    env = os.environ.copy()
    env['PDIP_GEM5_BIN'] = str(args.binary)
    env['PDIP_REPO_ROOT'] = str(ROOT)
    env['PDIP_GEM5_CONFIG'] = str(args.out / 'configuration/svr-simpoint-run-x86.py')
    status = {'phase': phase, 'key_mode': mode, 'start': now(), 'completed': 0,
              'total': len(workloads), 'return_code': None, 'failures': []}
    try:
        verify_manifest(args.out)
        with (output / 'launch.log').open('w') as log:
            with LOCK:
                if STOP.is_set():
                    return False
                process = subprocess.Popen(command, cwd=ROOT, env=env, stdout=log,
                                           stderr=subprocess.STDOUT, start_new_session=True)
                ACTIVE[process.pid] = process
            (output / 'runner.pid').write_text(f'{process.pid}\n')
            status['return_code'] = process.wait()
            with LOCK:
                ACTIVE.pop(process.pid, None)
        for workload in workloads:
            try:
                run = output / workload / 'pdip' / f'simpoint-{points[workload]}'
                validate_run(run, mode, points[workload], test_insts=500_000 if smoke else 0,
                             warmup=args.warmup_insts, measurement=args.measurement_insts)
                status['completed'] += 1
            except (ValueError, OSError) as error:
                status['failures'].append(str(error))
    except Exception as error:
        status['failures'].append(str(error))
    status['end'] = now()
    passed = status['return_code'] == 0 and not status['failures']
    status['status'] = 'passed' if passed else 'failed'
    (output / 'status.json').write_text(json.dumps(status, indent=2) + '\n')
    print(f'[{phase}/{label}] {status["status"]} {status["completed"]}/{len(workloads)}', flush=True)
    if not passed:
        terminate()
    return passed


def check_processes(root: Path):
    residual = []
    for proc in Path('/proc').glob('[0-9]*'):
        if int(proc.name) == os.getpid():
            continue
        try:
            args = (proc / 'cmdline').read_bytes().split(b'\0')
        except OSError:
            continue
        if any(root.name.encode() in a for a in args) and any(
                a.endswith((b'gem5.fast', b'run_prefetchers.py', b'run_active_seven_key.py'))
                for a in args):
            residual.append(int(proc.name))
    if residual:
        raise ValueError(f'experiment residual processes: {residual}')


def verify_manifest(root):
    manifest = json.loads((root / 'provenance.json').read_text())
    for item in manifest['inputs']:
        path = Path(item['path'])
        stat = path.stat()
        if stat.st_size != item['size'] or stat.st_mtime_ns != item['mtime_ns']:
            raise ValueError(f'frozen input changed: {path}')
    for item in manifest['runtime_files']:
        path = root / item['path']
        digest = sha256_file(path)
        if digest != item['sha256']:
            raise ValueError(f'frozen runtime changed: {path}')


def preflight(args):
    args.out = args.out.resolve()
    args.binary = args.binary.resolve()
    record = args.out / 'EXPERIMENT.md'
    if not record.is_file():
        raise ValueError('EXPERIMENT.md must exist before launch')
    text = record.read_text()
    for field in ('Experiment ID:', 'Purpose:', 'Hypothesis or question:', 'Start time (ISO 8601 with timezone):',
                  'Source commit:', 'Binary path:', 'Binary SHA256:', 'Smoke command:', 'Concurrency:',
                  'Warmup instructions:', 'Measurement instructions:', 'Validation relation',
                  'Required completed/total count:'):
        if field not in text or (field.endswith(':') and not text.split(field, 1)[1].splitlines()[0].strip()):
            raise ValueError(f'incomplete experiment record: {field}')
    digest = sha256_file(args.binary)
    if digest not in text:
        raise ValueError('binary SHA256 differs from EXPERIMENT.md')
    verify_manifest(args.out)
    points = load_points(args.out / 'quick-points.csv')
    sys.path.insert(0, str(ROOT / 'util/prefetch_reproduction'))
    import common
    for workload, sid in points.items():
        source = common.checkpoint_source(workload)
        if source is None or not (source.parent / f'cpt.SimPoint{sid}' / 'm5.cpt').is_file():
            raise ValueError(f'{workload}: quick checkpoint sid={sid} missing')
    if args.phase == 'formal':
        from validate_active_key_smoke import validate
        validate(args.out / 'smoke')
        for directory, label, mode in ARMS:
            command = (args.out / 'smoke' / directory / 'benchbase-noop/pdip/simpoint-0/command.sh').read_text()
            if str(args.binary) not in command:
                raise ValueError('smoke did not use the pinned formal binary')
    if not args.dry_run:
        phase_root = args.out / args.phase
        if phase_root.exists():
            raise ValueError(f'output exists: {phase_root}; use a fresh experiment')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--phase', choices=('smoke', 'formal'), required=True)
    parser.add_argument('--binary', type=Path, required=True)
    parser.add_argument('--jobs', type=int, default=16)
    parser.add_argument('--timeout', type=int, default=24_000)
    parser.add_argument('--warmup-insts', type=int, default=10_000_000)
    parser.add_argument('--measurement-insts', type=int, default=100_000_000)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    if args.jobs != 16 or args.timeout != 24_000 or args.warmup_insts != 10_000_000 or args.measurement_insts != 100_000_000:
        parser.error('this approved matrix requires jobs=16, timeout=24000, warmup=10M, measurement=100M')
    preflight(args)
    signal.signal(signal.SIGINT, terminate)
    signal.signal(signal.SIGTERM, terminate)
    for index, batch in enumerate(BATCHES):
        print(f'[{args.phase}/B{index}] start {now()}', flush=True)
        with ThreadPoolExecutor(max_workers=len(batch)) as pool:
            futures = [pool.submit(run_arm, args, directory, label, mode, args.phase == 'smoke')
                       for directory, label, mode in batch]
            results = [future.result() for future in futures]
        if not all(results):
            if not args.dry_run:
                (args.out / f'{args.phase}-failed.json').write_text(json.dumps(
                    {'status': 'failed', 'end': now(), 'batch': index,
                     'later_batches': 'paused', 'reason': 'see per-arm status.json'}, indent=2))
            print(f'B{index} failed; later batches stopped', flush=True)
            return 2
        if not args.dry_run and args.phase == 'formal' and index == 0:
            import csv
            rows = []
            for directory, label, mode in ARMS[:4]:
                for workload, sid in load_points(args.out / 'quick-points.csv').items():
                    run = args.out / 'formal' / directory / workload / 'pdip' / f'simpoint-{sid}'
                    rows.append({'variant': label, 'workload': workload, **validate_run(run, mode, sid)})
            with (args.out / 'batch-one-raw.csv').open('w') as handle:
                writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
                writer.writeheader(); writer.writerows(rows)
            (args.out / 'batch-one-complete.json').write_text(json.dumps(
                {'completed': 44, 'status': 'passed', 'end': now(),
                 'normalized_metrics': 'withheld until 77/77'}, indent=2))
    if not args.dry_run:
        check_processes(args.out)
        if args.phase == 'formal':
            subprocess.run([sys.executable, str(DIAGNOSTICS / 'analyze_insight1_active_intervention.py'),
                            '--root', str(args.out / 'formal'), '--out', str(args.out / 'analysis'),
                            '--quick-points', str(args.out / 'quick-points.csv'), '--allow-missing-db'],
                           cwd=ROOT, check=True)
        else:
            subprocess.run([sys.executable, str(DIAGNOSTICS / 'validate_active_key_smoke.py'),
                            '--root', str(args.out / 'smoke')], cwd=ROOT, check=True)
        (args.out / f'{args.phase}-complete.json').write_text(json.dumps(
            {'status': 'complete', 'end': now(), 'completed': 77 if args.phase == 'formal' else 8,
             'residual_processes': [], 'analysis': args.phase == 'formal'}, indent=2) + '\n')
    if not args.dry_run and args.phase == 'formal':
        with (args.out / 'finalization.log').open('w') as log:
            subprocess.Popen([sys.executable, str(DIAGNOSTICS / 'finalize_active_seven_key.py'),
                              '--root', str(args.out), '--wait-pid', str(os.getpid())],
                             cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                             start_new_session=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
