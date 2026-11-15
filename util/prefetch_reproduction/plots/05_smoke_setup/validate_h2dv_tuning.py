#!/usr/bin/env python3
"""Short real-workload validation of a named DUCB suite; no fixed runs."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'util/prefetch_reproduction/plots/03_diagnostics'))
from run_h2dv_ducb import prepare, execute, save_status, tuning_profiles
from h2dv_ducb_metrics import digest
from validate_h2dv_ducb import validate
from analyze_h2dv_ducb import residual


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--reference-commands', type=Path, required=True)
    p.add_argument('--reuse-reference', type=Path, required=True)
    p.add_argument('--binary', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--workload', default='verilator')
    p.add_argument('--jobs', type=int, default=12)
    p.add_argument('--timeout', type=int, default=3600)
    p.add_argument('--measurement-insts', type=int, default=12_000_000)
    p.add_argument('--tuning-suite', choices=['p0-p11', 'ipc-i0-i12', 'ipc-i4-i5'], default='p0-p11')
    p.add_argument('--include-l1-only', action='store_true')
    a = p.parse_args()
    if not 1 <= a.jobs <= 48 or a.timeout <= 0: p.error('jobs 1..48 and positive timeout required')
    root = a.out.resolve()
    if root.exists(): p.error('refusing to reuse output')
    source = json.loads(a.reference_commands.read_text())
    candidate = next(r for r in source if Path(r['run']).parts[-2] == a.workload)
    root.mkdir(parents=True)
    binary = root / 'binary/gem5.fast'
    binary.parent.mkdir(); shutil.copy2(a.binary, binary)
    options = SimpleNamespace(warmup_insts=100_000, measurement_insts=a.measurement_insts,
        step_accesses=20000, switch_warmup_accesses=1000, gamma=.995, exploration=.10,
        reward_weights=[.60, .40, 0, 0], no_bandwidth_penalty=True, tuning_suite=a.tuning_suite,
        jobs=a.jobs, timeout=a.timeout, reference_commands=a.reference_commands,
        include_l1_only=a.include_l1_only)
    profiles = tuning_profiles(a.tuning_suite)
    for key, value in next(iter(profiles.values())).items():
        if key not in ('bandwidth_penalty', 'label', 'description'): setattr(options, key, value)
    context = prepare(options, candidate, root, a.workload, binary, dict(binary_sha256=digest(binary)))
    context['commands'] = [r for r in context['commands'] if r['arm'].startswith('online-')]
    context['baseline'] = None
    context['states'] = {r['arm']: 'pending' for r in context['commands']}
    total = len(profiles)
    context['manifest'].update(runs=total, scope='policy smoke; reused reference, no fixed runs')
    reference = json.loads(a.reuse_reference.read_text())
    reference['controller_binary_sha256'] = digest(binary)
    (root / 'reference.json').write_text(json.dumps(reference, indent=2) + '\n')
    (root / 'commands.json').write_text(json.dumps(context['commands'], indent=2) + '\n')
    (root / 'manifest.json').write_text(json.dumps(context['manifest'], indent=2) + '\n')
    execute([context], options, lambda: save_status(root, context['states']))
    results = {}
    for row in context['commands']:
        result = validate(row['run'], root / 'reference.json', options.warmup_insts,
                          options.measurement_insts)
        for key in ('gamma', 'exploration', 'step_accesses', 'switch_warmup_accesses',
                    'reward_weights', 'bandwidth_penalty'):
            assert result[key] == profiles[row['arm']][key], (row['arm'], key)
        assert result['sqlite_trace'] and result['arms_explored'] == (16 if a.include_l1_only else 15)
        if a.include_l1_only:
            assert result['l1_only_windows'] > 0
            assert result['l1_only_training_events'] > 0
            assert result['l1_only_lookups'] > 0
            assert result['l1_only_exits'] > 0
        if a.tuning_suite.startswith('ipc-'):
            for key in ('reward_mode', 'ipc_bandwidth_penalty'):
                assert result[key] == profiles[row['arm']][key]
        results[row['arm']] = result
    remaining = residual(root)
    assert not remaining
    accepted = dict(passed=True, completed_at=datetime.now().astimezone().isoformat(),
                    completed=total, total=total, failures=0, retries=0, fixed_runs=0,
                    residual_processes=remaining, policies=results)
    (root / 'validation.json').write_text(json.dumps(accepted, indent=2) + '\n')
    print(json.dumps(accepted, indent=2))


if __name__ == '__main__': main()
