#!/usr/bin/env python3
"""Run seven functional-checkpoint arms, at most three arms x sixteen jobs.

Reuse common.run_configs in isolated child runners. Missing checkpoints are
fatal; --dry-run only prints a plan and never stages inputs or launches gem5.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import threading

import common
from pdip_baseline import RAW34_BASELINE_PROFILE

ARMS = ('fdip', 'pdip', 'direct', 'hier', 'hbe', 'hbe-extra-old',
        'hbe-extra-shared')
# User-selected functional scope; these three have no available checkpoints.
DEFAULT_WORKLOADS = tuple(w for w in common.WORKLOADS
                          if w not in ('xalan-final', 'dotty', 'speedometer2.0'))
REPO = Path(__file__).resolve().parents[2]


def arm_options(arm):
    profile = list(RAW34_BASELINE_PROFILE[2])
    i = profile.index('--ptw-cache-size')
    del profile[i:i + 2]
    profile += ['--disable-ptw-cache', '--l2-tlb-entries', '1536',
                '--l2-tlb-latency', '8', '--pdip-key-mode', 'unified-trigger']
    if arm in ('direct', 'hier', 'hbe', 'hbe-extra-old', 'hbe-extra-shared'):
        profile += ['--pdip-source-virtualization', '--pdip-local-entries',
                    '0' if arm == 'direct' else '512', '--pdip-local-assoc', '8',
                    '--pdip-backing-size', '44KiB' if arm in ('direct', 'hier') else '40KiB',
                    '--pdip-mmio-base', '0x100000000000']
    if arm in ('hbe', 'hbe-extra-old', 'hbe-extra-shared'):
        # Preserve the seven historical arm definitions: buffered training
        # replaces event training; the new encoding also changes confidence/NRU.
        profile.remove('--pdip-event-trigger-training')
        profile[profile.index('--pdip-row-replacement') + 1] = (
            'nru' if arm == 'hbe-extra-shared' else 'max-confidence')
        profile += ['--pdip-buffered-trigger-training',
                    '--pdip-buffered-trigger-entries', '6',
                    '--pdip-buffered-trigger-queue-margin', '10',
                    '--pdip-source-relative-target-encoding',
                    '--pdip-target-encoding-payload-bits', '60',
                    '--pdip-target-encoding-confidence-bits',
                    '0' if arm == 'hbe-extra-shared' else '2']
    if arm in ('hbe-extra-old', 'hbe-extra-shared'):
        profile += ['--pdip-overflow-extra-entries', '64',
                    '--pdip-overflow-extra-policy', 'original']
    if arm == 'hbe-extra-shared':
        profile.append('--pdip-shared-base-target-encoding')
    return tuple(profile)


def write_json(path, value):
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, indent=2) + '\n')
    temporary.replace(path)


def configure_sources(mapping):
    original = common._checkpoint_source

    def resolve(workload, kind='simpoint'):
        if kind == 'functional' and workload in mapping:
            return Path(mapping[workload]).resolve()
        return original(workload, kind)

    common._checkpoint_source = resolve


def inspect_inputs(workloads, mapping):
    records, errors = {}, []
    for workload in workloads:
        source = Path(mapping.get(workload, common.checkpoint_directory(workload, 'functional'))).resolve()
        files = [source / 'm5.cpt', source / 'board.pc.south_bridge.ide.disks.image.cow']
        pmem = sorted(source.glob('board.physmem.store*.pmem'))
        missing = [str(p) for p in files if not p.is_file()]
        if not pmem:
            missing.append(str(source / 'board.physmem.store*.pmem'))
        for filename in ('vmlinux-final', 'ubuntu-image-new_x86_octane.img'):
            try:
                files.append(common._workload_input(workload, filename))
            except (RuntimeError, FileNotFoundError) as error:
                missing.append(str(error))
        records[workload] = dict(checkpoint=str(source), missing=missing)
        if missing:
            errors.append(workload + ': ' + ', '.join(missing))
        else:
            records[workload]['files'] = [dict(path=str(p), size=p.stat().st_size,
                                              mtime_ns=p.stat().st_mtime_ns)
                                          for p in files + pmem]
    return records, errors


def worker(args):
    settings = json.loads((args.out / 'settings.json').read_text())
    configure_sources(settings['checkpoint_map'])
    common.GEM5_BIN = args.out / 'binary/gem5.fast'
    arm = args.worker_arm
    common.run_configs(args.out / arm, ['fdip' if arm == 'fdip' else 'pdip'],
                       jobs=settings['jobs'], timeout=settings['timeout'],
                       workloads=settings['workloads'], checkpoint_kind='functional',
                       pdip_sets=512, pdip_assoc=8, btb_entries=8192,
                       warmup_insts=settings['warmup_insts'],
                       measurement_insts=settings['measurement_insts'],
                       pdip_options=arm_options(arm))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--config', action='append', choices=ARMS)
    parser.add_argument('--workload', action='append', choices=common.WORKLOADS,
                        help='Override the default 13 functional workloads; repeat to select a subset.')
    parser.add_argument('--config-jobs', type=int, default=3)
    parser.add_argument('--jobs', type=int, default=16)
    parser.add_argument('--timeout', type=int, default=12000)
    parser.add_argument('--warmup-insts', type=int, default=10_000_000)
    parser.add_argument('--measurement-insts', type=int, default=100_000_000)
    parser.add_argument('--gem5-bin', type=Path, default=common.GEM5_BIN)
    parser.add_argument('--checkpoint-map', type=Path,
                        help='JSON object mapping workload names to functional checkpoint directories.')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--worker-arm', choices=ARMS, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker_arm:
        return worker(args)
    if not 1 <= args.config_jobs <= 3 or not 1 <= args.jobs <= 16:
        parser.error('config-jobs must be 1..3; jobs must be 1..16')
    if min(args.timeout, args.warmup_insts, args.measurement_insts) < 1:
        parser.error('timeout, warmup and measurement must be positive')
    arms, workloads = list(args.config or ARMS), list(args.workload or DEFAULT_WORKLOADS)
    if len(set(arms)) != len(arms) or len(set(workloads)) != len(workloads):
        parser.error('duplicate configurations/workloads are not allowed')
    mapping = json.loads(args.checkpoint_map.read_text()) if args.checkpoint_map else {}
    if not isinstance(mapping, dict) or any(k not in common.WORKLOADS or not isinstance(v, str)
                                           for k, v in mapping.items()):
        parser.error('checkpoint-map must map known workloads to directory strings')
    mapping = {k: str(Path(v).resolve()) for k, v in mapping.items()}
    args.out = (args.out or REPO / 'results/prefetch_reproduction/06_running' /
                ('pdip-functional-seven-10m100m-' + datetime.now().strftime('%Y%m%d-%H%M%S'))).resolve()
    records, errors = inspect_inputs(workloads, mapping)
    if not args.gem5_bin.is_file():
        errors.append('gem5 binary not found: ' + str(args.gem5_bin))
    settings = dict(arms=arms, workloads=workloads, expected=len(arms) * len(workloads),
                    jobs=args.jobs, config_jobs=args.config_jobs,
                    max_gem5_processes=args.jobs * args.config_jobs,
                    timeout=args.timeout, warmup_insts=args.warmup_insts,
                    measurement_insts=args.measurement_insts, checkpoint_map=mapping,
                    checkpoint_kind='functional', ptw_cache=False, sql=False,
                    options={arm: arm_options(arm) for arm in arms})
    if args.dry_run:
        print(json.dumps(dict(output=str(args.out), settings=settings,
                              inputs=records, errors=errors, ready=not errors), indent=2))
        return 2 if errors else 0
    if errors:
        parser.error('No experiment launched. Missing inputs:\n' + '\n'.join(errors))
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / 'binary').mkdir()
    binary = args.out / 'binary/gem5.fast'
    shutil.copy2(args.gem5_bin, binary)
    digest = hashlib.sha256()
    with binary.open('rb') as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            digest.update(block)
    settings['binary_sha256'] = digest.hexdigest()
    settings['source_commit'] = subprocess.check_output(
        ['git', 'rev-parse', 'HEAD'], cwd=REPO, text=True).strip()
    write_json(args.out / 'settings.json', settings)
    write_json(args.out / 'inputs.json', records)
    write_json(args.out / 'launch-command.json', sys.argv)
    status = dict(state='running', expected=settings['expected'],
                  started_at=datetime.now().astimezone().isoformat(),
                  configs={arm: dict(state='pending') for arm in arms})
    write_json(args.out / 'run-status.json', status)
    stopped = threading.Event()
    lock = threading.RLock()
    active = {}

    def stop(signum, frame):
        stopped.set()
        with lock:
            children = list(active.values())
        # Workers relay SIGTERM to the separate gem5 process groups using
        # the existing common._stop_all handler; do not kill only the wrapper.
        for process in children:
            if process.poll() is None:
                try:
                    process.send_signal(signal.SIGTERM)
                except ProcessLookupError:
                    pass

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    def execute(arm):
        with lock:
            if stopped.is_set():
                return 130
            status['configs'][arm] = dict(state='running', started_at=datetime.now().astimezone().isoformat())
            write_json(args.out / 'run-status.json', status)
        command = [sys.executable, str(Path(__file__).resolve()), '--out', str(args.out),
                   '--worker-arm', arm]
        with (args.out / (arm + '.log')).open('w') as log:
            with lock:
                if stopped.is_set():
                    return 130
                process = subprocess.Popen(command, cwd=REPO, stdout=log,
                                           stderr=subprocess.STDOUT, start_new_session=True)
                active[arm] = process
            result = process.wait()
            with lock:
                active.pop(arm, None)
        return result

    print('Output: ' + str(args.out), flush=True)
    with ThreadPoolExecutor(max_workers=args.config_jobs) as pool:
        futures = {pool.submit(execute, arm): arm for arm in arms}
        for future in as_completed(futures):
            arm = futures[future]
            try:
                result = future.result()
                record = dict(state='complete' if result == 0 else 'failed', exit_code=result)
            except Exception as error:
                record = dict(state='failed', error=repr(error))
            with lock:
                status['configs'][arm].update(record, ended_at=datetime.now().astimezone().isoformat())
                write_json(args.out / 'run-status.json', status)
            print(arm + ': ' + record['state'], flush=True)
    status.update(state='cancelled' if stopped.is_set() else
                  'complete' if all(v['state'] == 'complete' for v in status['configs'].values()) else 'failed',
                  ended_at=datetime.now().astimezone().isoformat())
    write_json(args.out / 'run-status.json', status)
    return 0 if status['state'] == 'complete' else 1


if __name__ == '__main__':
    raise SystemExit(main())
