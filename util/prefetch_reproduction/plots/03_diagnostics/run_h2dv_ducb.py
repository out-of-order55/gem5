#!/usr/bin/env python3
"""Matched one-workload H2DV DUCB validation using the existing E2DV runner.

Run a fixed S256W12 reference, then online DUCB and 14 other fixed geometries.
Only the measurement core changes geometry. Other cores retain S256W12.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import json
from pathlib import Path
import shutil
import sys

from h2dv_ducb_metrics import ROOT, digest, read_metrics
from run_pdip_e2dv_matrix import run_one, set_option, backing_bytes


def now(): return datetime.now().astimezone().isoformat()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--reference-commands', type=Path, required=True)
    p.add_argument('--workload', required=True)
    p.add_argument('--binary', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--jobs', type=int, default=16)
    p.add_argument('--timeout', type=int, default=12000)
    p.add_argument('--warmup-insts', type=int, default=10_000_000)
    p.add_argument('--measurement-insts', type=int, default=100_000_000)
    p.add_argument('--step-accesses', type=int, default=5000)
    p.add_argument('--switch-warmup-accesses', type=int, default=1000)
    a = p.parse_args()
    if not 1 <= a.jobs <= 16 or a.timeout < 1:
        p.error('jobs must be 1..16; timeout must be positive')
    if not 0 <= a.switch_warmup_accesses < a.step_accesses:
        p.error('window must exceed its nonnegative switch warmup')
    if a.out.exists(): p.error('refusing to reuse an output directory')
    rows = json.loads(a.reference_commands.read_text())
    candidates = [r for r in rows if Path(r['run']).parts[-2] == a.workload]
    if not candidates: p.error('workload absent from reference commands')
    argv = list(candidates[0]['argv'])
    for flag in ('--pdip', '--pdip-source-virtualization', '--disable-ptw-cache',
                 '--pdip-e2dv-shared-tail', '--pdip-buffered-trigger-training'):
        if flag not in argv: p.error('missing required reference option ' + flag)
    if argv[argv.index('--pdip-e2dv-mapping') + 1] != 'bit-reverse':
        p.error('bit-reverse reference required')
    root = a.out.resolve(); root.mkdir(parents=True)
    (root / 'binary').mkdir()
    binary = root / 'binary/gem5.fast'
    shutil.copy2(a.binary, binary)
    argv[0] = str(binary)
    for flag, value in [('--pdip-e2dv-sets', 256), ('--pdip-e2dv-ways', 12),
                        ('--pdip-backing-size', str(backing_bytes(256, 12, True)) + 'B'),
                        ('--warmup-insts', a.warmup_insts),
                        ('--measurement-insts', a.measurement_insts)]:
        set_option(argv, flag, value)
    commands = []
    for ns in (64, 128, 256, 512, 1024):
        for nw in (6, 12, 18):
            run = root / f'fixed-S{ns}W{nw}' / a.workload / Path(candidates[0]['run']).name
            cmd = list(argv); cmd[1] = '--outdir=' + str(run)
            cmd += ['--h2dv-fixed-sets', str(ns), '--h2dv-fixed-ways', str(nw)]
            commands.append(dict(arm=f'S{ns}W{nw}', sets=ns, ways=nw,
                                 run=str(run), argv=cmd))
    baseline = next(row for row in commands if row['sets'] == 256 and row['ways'] == 12)
    run = root / 'online' / a.workload / Path(candidates[0]['run']).name
    cmd = list(argv); cmd[1] = '--outdir=' + str(run)
    cmd += ['--h2dv-ducb-reference', str(root / 'reference.json')]
    set_option(cmd, '--h2dv-ducb-step', a.step_accesses)
    set_option(cmd, '--h2dv-ducb-switch-warmup', a.switch_warmup_accesses)
    online = dict(arm='online', run=str(run), argv=cmd)
    commands.append(online)
    (root / 'commands.json').write_text(json.dumps(commands, indent=2) + '\n')
    manifest = dict(created_at=now(), workload=a.workload, runs=len(commands),
                    warmup_insts=a.warmup_insts, measurement_insts=a.measurement_insts,
                    jobs=a.jobs, timeout=a.timeout, reference_arm='S256W12',
                    reference_commands=str(a.reference_commands.resolve()),
                    binary_sha256=digest(binary), source_commit=__import__('subprocess').check_output(
                        ['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
                    launch_argv=sys.argv, changed_core=1, other_cores='fixed S256W12',
                    arm_sets=[64, 128, 256, 512, 1024], arm_ways=[6, 12, 18],
                    step_accesses=a.step_accesses,
                    switch_warmup_accesses=a.switch_warmup_accesses,
                    gamma=.99, exploration=.05,
                    reward_weights=[.35, .25, .20, .20], bandwidth_limit=1.05,
                    arithmetic_model='zero simulated-cycle; existing reconfiguration costs retained')
    (root / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    states = {r['arm']: 'pending' for r in commands}
    def status():
        result = dict(updated_at=now(), completed=sum(v == 'complete' for v in states.values()),
                      total=len(states), failed=sum(v == 'failed' for v in states.values()),
                      arms=states)
        temp = root / 'status.tmp'
        temp.write_text(json.dumps(result, indent=2) + '\n')
        temp.replace(root / 'status.json')
    def execute(row):
        return run_one((Path(row['run']), row['argv']), a.timeout)
    states[baseline['arm']] = 'running'; status()
    result = execute(baseline)
    states[baseline['arm']] = 'complete' if result['complete'] else 'failed'; status()
    if not result['complete']: raise SystemExit('reference failed; no online run launched')
    measured = read_metrics(Path(baseline['run']), a.warmup_insts, a.measurement_insts)
    reference = dict(metrics=measured['metrics'],
                     mpki_scale=[max(v, 1.0) for v in measured['metrics'][:2]],
                     source_run=baseline['run'], binary_sha256=manifest['binary_sha256'],
                     definitions=['measurement-core finalizedFECs MPKI',
                                  'measurement-core L2 demandMisses MPKI',
                                  'measurement-core L2/L3 bidirectional payload B/tick',
                                  'system DRAM issued burst B/tick'],
                     raw=measured)
    (root / 'reference.json').write_text(json.dumps(reference, indent=2) + '\n')
    # Prioritize online admission so it does not queue behind the fixed sweep.
    pending = [online] + [r for r in commands if r is not baseline and r is not online]
    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        futures = {pool.submit(execute, row): row for row in pending}
        for row in pending: states[row['arm']] = 'submitted'
        status()
        for f in as_completed(futures):
            row = futures[f]
            try:
                result = f.result()
                states[row['arm']] = 'complete' if result['complete'] else 'failed'
            except Exception as error:
                states[row['arm']] = 'failed'
                (Path(row['run']) / 'runner-error.txt').write_text(repr(error))
            status()
            print(now(), row['arm'], states[row['arm']], flush=True)
    if any(v != 'complete' for v in states.values()):
        raise SystemExit('incomplete H2DV validation; no aggregate accepted')
    print(now(), f'all {len(commands)} runs complete; analysis/acceptance still required', flush=True)


if __name__ == '__main__': main()
