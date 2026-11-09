#!/usr/bin/env python3
"""Run five PDIP arms or a shared-base backing sweep in one shared worker pool."""

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / 'util/prefetch_reproduction'))
import common
from run_functional_pdip_seven import arm_options, write_json

ARMS = ('direct', 'hier', 'hbe', 'hbe-extra-old', 'hbe-extra-shared')
TEMPLATE = REPO / ('results/prefetch_reproduction/06_running/'
                   'pdip-base-vs-hbe-extra-window-p99-100k-20261106-154113/tasks.json')


def stamp():
    return datetime.now().astimezone().isoformat()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--binary', type=Path, default=common.GEM5_BIN)
    parser.add_argument('--template', type=Path, default=TEMPLATE)
    parser.add_argument('--resume-incomplete', type=Path,
                        help='Rerun only tasks not accepted in an earlier matrix output.')
    parser.add_argument('--jobs', type=int, default=48,
                        help='Global concurrency across all five arms (1..48).')
    parser.add_argument('--timeout', type=int, default=24000)
    parser.add_argument('--warmup-insts', type=int, default=10000000)
    parser.add_argument('--measurement-insts', type=int, default=100000000)
    parser.add_argument('--sizes-kib', type=int, nargs='+',
                        help='Sweep HBE shared-base/extra64 backing sizes with --ways.')
    parser.add_argument('--ways', type=int, nargs='+',
                        help='Backing associativities for --sizes-kib; local table stays 256/8.')
    parser.add_argument('--dry-run', action='store_true',
                        help='Print all commands without writing outputs or launching gem5.')
    args = parser.parse_args()
    if not 1 <= args.jobs <= 48 or min(args.timeout, args.warmup_insts,
                                     args.measurement_insts) <= 0:
        parser.error('jobs must be 1..48; timeout and instruction counts must be positive')
    if bool(args.sizes_kib) != bool(args.ways):
        parser.error('--sizes-kib and --ways must be provided together')
    geometries = {}
    if args.sizes_kib:
        if (any(size < 4 or size > 256 for size in args.sizes_kib) or
                any(way not in (4, 8, 16) for way in args.ways)):
            parser.error('backing sizes must be 4..256 KiB and ways must be 4, 8 or 16')
        geometries = {f'l2-{size}k-w{way}': (size, way)
                      for size in sorted(set(args.sizes_kib))
                      for way in sorted(set(args.ways))}
    arms = tuple(geometries) if geometries else ARMS
    prefix = 'pdip-shared-backing-' if geometries else 'pdip-pipeline-five-'
    root = (args.out or REPO / 'results/prefetch_reproduction/06_running' /
            (prefix + '10m100m-' +
             datetime.now().strftime('%Y%m%d-%H%M%S-%f'))).resolve()
    if root.exists():
        parser.error('output already exists; choose a fresh directory: ' + str(root))
    tasks = json.loads(args.template.read_text())['tasks']
    selected = [t for t in tasks if t['kind'] == 'base']
    points = {t['workload']: t['sid'] for t in selected}
    if len(points) != len(selected) or len(points) != 11:
        parser.error('template must contain eleven distinct base workload/SimPoint pairs')
    if not args.binary.is_file() or not Path(common.GEM5_CONFIG).is_file():
        parser.error('gem5 binary or configuration script is missing')
    options = {}
    for arm in arms:
        opts = list(arm_options('hbe-extra-shared' if geometries else arm))
        opts[opts.index('--pdip-local-entries') + 1] = '0' if arm == 'direct' else '256'
        size, ways = geometries.get(arm, (None, 16))
        if size is not None:
            opts[opts.index('--pdip-backing-size') + 1] = f'{size}KiB'
        opts += ['--pdip-backing-assoc', str(ways)]
        assert '--disable-ptw-cache' in opts and '--ptw-cache-size' not in opts
        options[arm] = tuple(opts)
    settings = dict(points=points, arms=arms, expected_runs=len(points)*len(arms),
                    backing_geometries_kib_ways=geometries,
                    options=options, jobs=args.jobs, scheduling='global-shared-pool',
                    timeout=args.timeout,
                    warmup_insts=args.warmup_insts,
                    measurement_insts=args.measurement_insts,
                    binary_source=str(args.binary.resolve()), template=str(args.template.resolve()))
    task_list = [(workload, arm, sid)
                 for workload, sid in points.items() for arm in arms]
    skipped = 0
    if args.resume_incomplete:
        source = args.resume_incomplete.resolve()
        source_settings = json.loads((source / 'settings.json').read_text())
        if source_settings.get('points') != points or tuple(source_settings.get('arms', ())) != arms:
            parser.error('resume source workload points or backing geometries do not match')
        for key in ('options', 'warmup_insts', 'measurement_insts'):
            previous = source_settings.get(key)
            current = settings[key]
            if key == 'options':
                current = {arm: list(opts) for arm, opts in current.items()}
            if previous != current:
                parser.error('resume source configuration mismatch: ' + key)
        if source_settings.get('binary_sha256') != hashlib.sha256(args.binary.read_bytes()).hexdigest():
            parser.error('resume binary does not match the previous experiment binary')
        pending = []
        for workload, arm, sid in task_list:
            run = source / workload / arm / f'simpoint-{sid}'
            try:
                status = json.loads((run / 'exit-status.json').read_text())
                accepted = (status.get('complete') and status.get('exit_code') == 0
                            and not status.get('timed_out') and not status.get('cancelled')
                            and 'end of SimPoint interval' in
                            (run / 'gem5.log').read_text(errors='replace')
                            and (run / 'stats.txt').is_file()
                            and (run / 'stats.txt').stat().st_size > 0)
            except (OSError, ValueError):
                accepted = False
            if accepted:
                skipped += 1
            else:
                pending.append((workload, arm, sid))
        task_list = pending
        settings.update(resume_source=str(source), skipped_completed=skipped,
                        original_expected_runs=settings['expected_runs'],
                        expected_runs=len(task_list))
    original_command = common.command_for_paper

    def command_for_arm(output, workload, arm, checkpoint_root, simpoint_root,
                        *unused, simpoint_id=0, **kwargs):
        command = original_command(
            output, workload, 'pdip', checkpoint_root, simpoint_root,
            512, 8, 8192, 'lru', False, 'simpoint', 0,
            args.warmup_insts, args.measurement_insts,
            simpoint_id=simpoint_id, pdip_options=options[arm])
        old_output = str(output / workload / 'pdip' / f'simpoint-{simpoint_id}')
        run_output = str(output / workload / arm / f'simpoint-{simpoint_id}')
        return [part.replace(old_output, run_output) for part in command]

    if args.dry_run:
        common.GEM5_BIN = args.binary.resolve()
        commands = [command_for_arm(root, workload, arm, Path('/data2'),
                                   Path('/data2'), simpoint_id=sid)
                    for workload, arm, sid in task_list]
        print(json.dumps(dict(output=str(root), settings=settings,
                              resume_source=str(args.resume_incomplete.resolve())
                              if args.resume_incomplete else None,
                              skipped_accepted=skipped, scheduled_runs=len(task_list),
                              commands=commands, launched=False), indent=2))
        return 0
    root.mkdir(parents=True, exist_ok=False)
    (root / 'binary').mkdir()
    common.GEM5_BIN = root / 'binary/gem5.fast'
    shutil.copy2(args.binary, common.GEM5_BIN)
    hasher = hashlib.sha256()
    with common.GEM5_BIN.open('rb') as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            hasher.update(block)
    settings.update(binary_sha256=hasher.hexdigest(), source_commit=subprocess.check_output(
        ['git', 'rev-parse', 'HEAD'], cwd=REPO, text=True).strip())
    write_json(root / 'settings.json', settings)
    write_json(root / 'launch-command.json', sys.argv)
    status = dict(state='running', started_at=stamp(), expected_runs=len(task_list),
                  jobs=args.jobs)
    write_json(root / 'run-status.json', status)
    print('Output: ' + str(root), flush=True)
    try:
        checkpoint_root, simpoint_root = common.prepare_paper_inputs(
            root, list(points), 'simpoint')
        # Arm names identify output directories; the underlying prefetcher is PDIP.
        common.command_for_paper = command_for_arm
        failures = common.run_paper_tasks(
            root, task_list, checkpoint_root, simpoint_root,
            512, 8, 8192, 'lru', False,
            jobs_limit=args.jobs, timeout=args.timeout, force=False,
            warmup_insts=args.warmup_insts,
            measurement_insts=args.measurement_insts)
        status.update(failed_runs=failures)
        if failures:
            raise RuntimeError(f'{failures}/{len(task_list)} tasks failed or cancelled')
    except BaseException as error:
        status.update(state='failed', error=repr(error), ended_at=stamp())
        write_json(root / 'run-status.json', status)
        raise
    finally:
        common.command_for_paper = original_command
    status.update(state='finished', ended_at=stamp(),
                  acceptance='Runner finished; result analysis and acceptance remain separate.')
    write_json(root / 'run-status.json', status)
    print('Runner finished: ' + str(root), flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
