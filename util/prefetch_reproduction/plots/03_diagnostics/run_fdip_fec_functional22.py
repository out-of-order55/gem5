#!/usr/bin/env python3
"""Replay the selected 22 functional FDIP controls with passive FEC observers.

Reuses run_pdip_e2dv_matrix.run_one; does not launch a fixed sweep or PDIP arm.
--decoder-stall-metrics requires a smoke-validated binary and reports D/L/F.
No historical line-tag table or per-miss stall concentration curve is added.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import signal
import sys
import threading

from analyze_h2dv_ducb import residual
from analyze_pdip_e2dv_matched import read_run
from common import stats_blocks
from h2dv_ducb_metrics import ROOT, digest
from run_pdip_e2dv_matrix import run_one, set_option
from decoder_stall_metrics import decoder_stall_metrics

EXCLUDED = {'benchbase-otmetrics', 'benchbase-templated', 'dacapo-h2'}
DEFAULT_BASELINE = ROOT / 'results/prefetch_reproduction/01_baseline/latest-h2dv-functional'


def now():
    return datetime.now().astimezone().isoformat()


def save(path, value):
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, indent=2) + '\n')
    temporary.replace(path)


def validate(run, warmup, measurement, decoder_metrics=False, correct_path=False):
    config, metrics = read_run(run, warmup, measurement, False)
    assert not list(run.glob('*.sqlite*')) and not list(run.glob('*.db'))
    hierarchy = config['board']['cache_hierarchy']
    blocks = stats_blocks(run / 'stats.txt')
    for index, cache in enumerate(hierarchy['l1icaches']):
        prefetchers = cache['prefetcher']['prefetchers']
        assert [p['type'] for p in prefetchers] == ['FetchDirectedPrefetcher', 'PriorityDirectedPrefetcher']
        observer = prefetchers[1]
        assert observer['monitor_only'] and not observer['source_virtualization']
        assert not observer['e2dv_enabled']
        prefix = observer['path'] + '.'
        for block in blocks:
            assert block[prefix + 'issued'] == 0
            metadata = hierarchy['l2caches'][index]['path'] + '.pdipMetadata.'
            assert all(block[metadata + key] == 0 for key in ('reads', 'writes', 'reservedBytes'))
    prefix = hierarchy['l1icaches'][1]['prefetcher']['prefetchers'][1]['path'] + '.'
    roi = blocks[-1]
    counts = {key: int(roi[prefix + key]) for key in (
        'retiredMisses', 'filteredNoDecodeStall', 'finalizedFECs',
        'fecDecodeStallCycles', 'decodeStallEvents')}
    assert counts['retiredMisses'] == counts['filteredNoDecodeStall'] + counts['finalizedFECs']
    assert 0 <= counts['fecDecodeStallCycles'] <= metrics['cycles']
    if decoder_metrics:
        cpu = config['board']['processor']['cores'][1]['core']['path']
        observer = prefix[:-1]
        for block in blocks:
            decoder_stall_metrics(block, cpu, observer, correct_path)
        counts['decoder_stall'] = decoder_stall_metrics(roi, cpu, observer, correct_path)
    assert not residual(run)
    return dict(passed=True, ipc=metrics['ipc'], instructions=metrics['instructions'],
                cycles=metrics['cycles'], **counts, stats_sha256=digest(run / 'stats.txt'),
                config_sha256=digest(run / 'config.json'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, default=DEFAULT_BASELINE)
    parser.add_argument('--binary', type=Path, help='Use a newly validated statistics binary')
    parser.add_argument('--decoder-stall-metrics', action='store_true',
                        help='Require D/L/F counters and enforce their closure in both stats blocks')
    parser.add_argument('--correct-path-metrics', action='store_true',
                        help='Require commit-confirmed decoder/path/request ownership (v2)')
    parser.add_argument('--smoke-validation', type=Path,
                        help='Passed decoder-counter smoke validation for the supplied binary')
    parser.add_argument('--jobs', type=int, choices=range(1, 49), default=16)
    parser.add_argument('--timeout', type=int, default=72000)
    parser.add_argument('--warmup-insts', type=int, default=10_000_000)
    parser.add_argument('--measurement-insts', type=int, default=100_000_000)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--dry-run', action='store_true', help='Prepare and check all commands without running gem5')
    parser.add_argument('--status', action='store_true', help='Show saved progress for --out and exit')
    args = parser.parse_args()
    if args.correct_path_metrics and not args.decoder_stall_metrics:
        parser.error('--correct-path-metrics requires --decoder-stall-metrics')
    if args.status:
        if not args.out:
            parser.error('--status requires --out')
        print((args.out / 'status.json').read_text(), end='')
        return
    if min(args.timeout, args.warmup_insts, args.measurement_insts) <= 0:
        parser.error('timeout and instruction counts must be positive')
    baseline = args.baseline.resolve()
    registration = json.loads((baseline / 'registration.json').read_text())
    names = [name for name in registration['workloads'] if name not in EXCLUDED]
    assert len(names) == len(set(names)) == 22
    assert EXCLUDED <= set(registration['workloads'])
    commands = [entry for entry in json.loads((baseline / 'commands.json').read_text())
                if entry['arm'] == 'Base-FDIP' and entry['workload'] in names]
    assert len(commands) == 22 and {c['workload'] for c in commands} == set(names)
    binary_source = (args.binary or baseline / 'binary/gem5.fast').resolve()
    binary_hash = digest(binary_source)
    if not args.binary:
        assert binary_hash == registration['binary_sha256']
    if args.decoder_stall_metrics:
        if not args.binary or not args.smoke_validation:
            parser.error('--decoder-stall-metrics requires --binary and --smoke-validation')
        smoke = json.loads(args.smoke_validation.read_text())
        assert smoke['passed'] and smoke['binary_sha256'] == binary_hash
        expected_version = 'decoder-dlf-cp-v2' if args.correct_path_metrics else 'decoder-dlf-v1'
        assert smoke['statistics_version'] == expected_version
    running = ROOT / 'results/prefetch_reproduction/06_running'
    out = (args.out or running / ('fdip-fec-functional22-10m100m-' +
                                 datetime.now().strftime('%Y%m%d-%H%M%S-%f'))).resolve()
    assert out.is_relative_to(running) and out != running and not out.exists()
    planned = []
    for entry in commands:
        name = entry['workload']
        run = out / name / 'simpoint-0'
        argv = list(entry['argv'])
        argv[0] = str(out / 'binary/gem5.fast')
        if args.correct_path_metrics:
            argv.insert(1, '--listener-mode=off')
        assert sum(arg.startswith('--outdir=') for arg in argv) == 1
        argv = [f'--outdir={run}' if arg.startswith('--outdir=') else arg for arg in argv]
        set_option(argv, '--warmup-insts', str(args.warmup_insts))
        set_option(argv, '--measurement-insts', str(args.measurement_insts))
        for flag in ('--fdp', '--fec-monitor', '--disable-ptw-cache'):
            if flag not in argv:
                argv.append(flag)
        assert not {'--pdip', '--pdip-monitor-only', '--pdip-debug-db', '--mshr-trace-db'} & set(argv)
        for flag in ('--kernel', '--disk', '--checkpoint-dir', '--simpoint-dir'):
            assert Path(argv[argv.index(flag) + 1]).exists(), (name, flag)
        planned.append(dict(workload=name, run=str(run), argv=argv))
    (out / 'binary').mkdir(parents=True)
    shutil.copy2(binary_source, out / 'binary/gem5.fast')
    (out / 'runtime').mkdir()
    for source in (Path(__file__), Path(__file__).with_name('run_pdip_e2dv_matrix.py'),
                   Path(__file__).with_name('decoder_stall_metrics.py'),
                   Path(__file__).with_name('report_fdip_decoder_stall.py'),
                   ROOT / 'gem5-configs/svr-simpoint-run-x86.py'):
        shutil.copy2(source, out / 'runtime' / source.name)
    save(out / 'commands.json', planned)
    inputs = json.loads((baseline / 'inputs.json').read_text())
    save(out / 'inputs.json', {name: inputs[name] for name in names})
    save(out / 'manifest.json', dict(created_at=now(), baseline=str(baseline), workloads=names,
        excluded_workloads=sorted(EXCLUDED), runs=22, jobs=args.jobs, timeout=args.timeout,
        warmup_insts=args.warmup_insts, measurement_insts=args.measurement_insts,
        binary_sha256=binary_hash, baseline_binary_sha256=registration['binary_sha256'],
        statistics_version=('decoder-dlf-cp-v2' if args.correct_path_metrics else
                            'decoder-dlf-v1' if args.decoder_stall_metrics else 'legacy-fec'),
        path_confirmation=('D: next decoded owner actually commits; L/F also require exact fetch-request committed use. '
                           'Squashed and unresolved observations excluded.' if args.correct_path_metrics else None),
        smoke_validation=str(args.smoke_validation.resolve()) if args.smoke_validation else None,
        measurement_core=1,
        prefetcher='FDIP only; passive FEC observer on every core; analyze core1',
        ptw_cache_enabled=False, database_enabled=False, launch_argv=sys.argv,
        unavailable_metrics=(['per-miss stall concentration'] if args.decoder_stall_metrics else
                             ['all-frontend stall attribution', 'per-miss stall concentration'])))
    states = {name: 'prepared' if args.dry_run else 'queued' for name in names}
    lock, stop = threading.Lock(), threading.Event()
    checks = {}
    def progress():
        save(out / 'status.json', dict(updated_at=now(), total=22, dry_run=args.dry_run,
            completed=list(states.values()).count('complete'),
            failed=list(states.values()).count('failed'),
            running=list(states.values()).count('running'), workloads=states))
    progress()
    print(f'Output: {out}\n22 FDIP runs; concurrency={args.jobs}; timeout={args.timeout}', flush=True)
    if args.dry_run:
        print('Dry-run passed; no gem5 process launched.', flush=True)
        return
    def cancel(signum, frame):
        stop.set()
        for pid in residual(out):
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
    signal.signal(signal.SIGINT, cancel)
    signal.signal(signal.SIGTERM, cancel)
    def worker(entry):
        name, run = entry['workload'], Path(entry['run'])
        with lock:
            if stop.is_set():
                states[name] = 'cancelled'
                progress()
                return
            states[name] = 'running'
            progress()
        try:
            result = run_one((run, entry['argv']), args.timeout)
            assert result['complete'], result
            check = validate(run, args.warmup_insts, args.measurement_insts,
                             args.decoder_stall_metrics, args.correct_path_metrics)
        except Exception as error:
            check = dict(passed=False, error=repr(error))
        with lock:
            checks[name] = check
            states[name] = 'complete' if check['passed'] else 'failed'
            save(out / 'validation.json', dict(passed=False, workload_checks=checks))
            progress()
            print(now(), name, states[name], f"{list(states.values()).count('complete')}/22", flush=True)
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(worker, entry) for entry in planned]
        for future in as_completed(futures):
            future.result()
    leftovers = residual(out)
    passed = all(state == 'complete' for state in states.values()) and not leftovers
    save(out / 'validation.json', dict(passed=passed, checked_at=now(), workload_checks=checks,
        residual_processes=leftovers, retries=0, scope='FDIP passive FEC counters; no Ideal simulation'))
    if not passed:
        raise SystemExit('Incomplete FDIP FEC validation; inspect status.json and validation.json')
    print('22/22 complete; existing counter/configuration checks passed; no residual gem5.', flush=True)
    if args.decoder_stall_metrics:
        from report_fdip_decoder_stall import report
        report(out)
        print('D/L/F CSV and plots: ' + str(out / 'analysis-decoder-dlf'), flush=True)


if __name__ == '__main__':
    main()
