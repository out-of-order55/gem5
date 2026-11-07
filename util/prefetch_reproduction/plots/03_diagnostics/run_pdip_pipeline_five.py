#!/usr/bin/env python3
"""Run five PDIP arms on eleven fixed SimPoints in one shared worker pool."""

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
    parser.add_argument('--jobs', type=int, default=48,
                        help='Global concurrency across all five arms (1..48).')
    parser.add_argument('--timeout', type=int, default=24000)
    parser.add_argument('--warmup-insts', type=int, default=10000000)
    parser.add_argument('--measurement-insts', type=int, default=100000000)
    parser.add_argument('--dry-run', action='store_true',
                        help='Print all commands without writing outputs or launching gem5.')
    args = parser.parse_args()
    if not 1 <= args.jobs <= 48 or min(args.timeout, args.warmup_insts,
                                     args.measurement_insts) <= 0:
        parser.error('jobs must be 1..48; timeout and instruction counts must be positive')
    root = (args.out or REPO / 'results/prefetch_reproduction/06_running' /
            ('pdip-pipeline-five-10m100m-' +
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
    for arm in ARMS:
        opts = list(arm_options(arm))
        opts[opts.index('--pdip-local-entries') + 1] = '0' if arm == 'direct' else '256'
        opts += ['--pdip-backing-assoc', '16']
        assert '--disable-ptw-cache' in opts and '--ptw-cache-size' not in opts
        options[arm] = tuple(opts)
    settings = dict(points=points, arms=ARMS, expected_runs=55,
                    options=options, jobs=args.jobs, scheduling='global-shared-pool',
                    timeout=args.timeout,
                    warmup_insts=args.warmup_insts,
                    measurement_insts=args.measurement_insts,
                    binary_source=str(args.binary.resolve()), template=str(args.template.resolve()))
    task_list = [(workload, arm, sid)
                 for workload, sid in points.items() for arm in ARMS]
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
