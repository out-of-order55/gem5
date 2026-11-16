#!/usr/bin/env python3
"""Bounded FS tests for hierarchical UCB and ROI termination in each stage."""
import argparse
import json
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '03_diagnostics'))
import run_h2dv_ducb as runner
from analyze_h2dv_ducb import residual
from h2dv_ducb_metrics import digest
from validate_h2dv_hierarchical import validate


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--reference-commands', type=Path, required=True)
    p.add_argument('--binary', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=False)
    root = a.out.resolve(); (root / 'binary').mkdir()
    binary = root / 'binary/gem5.fast'; shutil.copy2(a.binary, binary)
    refs = {}
    for row in json.loads(a.reference_commands.read_text()):
        refs.setdefault(Path(row['run']).parent.name, row)
    # Short intervals are correctness tests, never published performance data.
    cases = [
        ('full-verilator', 'verilator', 100000, 1000000, 1000, 3, 15, 9, 3),
        ('full-kafka', 'kafka.final', 100000, 1000000, 1000, 3, 15, 9, 3),
        ('partial-calibration', 'verilator', 10000, 1000, 500000, 3, 15, 9, 0),
        ('partial-sets', 'verilator', 10000, 200000, 1000, 1, 10000, 9, 1),
        ('partial-ways', 'verilator', 10000, 200000, 1000, 1, 5, 10000, 2),
    ]
    cases += [
        ('continuous-verilator', 'verilator', 100000, 1000000, 1000, 3, 15, 9, None),
        ('continuous-kafka', 'kafka.final', 100000, 2000000, 500, 3, 15, 9, None),
    ]
    contexts, options = [], {}
    for label, name, warmup, measurement, step, calibration, sets, ways, stage in cases:
        args = SimpleNamespace(reference_commands=a.reference_commands,
            hierarchical_ucb=True, hierarchical_continuous=stage is None, pdip_measurement_core_only=True,
            warmup_insts=warmup, measurement_insts=measurement,
            step_accesses=step, switch_warmup_accesses=100,
            calibration_epochs=calibration, sets_epochs=sets, ways_epochs=ways,
            gamma=.99 if label == 'continuous-verilator' else .995,
            exploration=.005 if label == 'continuous-kafka' else .01,
            ipc_bandwidth_penalty=.05, jobs=4, timeout=300)
        ctx = runner.prepare(args, refs[name], root / label, name, binary,
                             dict(binary_sha256=digest(binary)))
        contexts.append(ctx); options[label] = (args, stage)
    (root / 'commands.json').write_text(json.dumps(
        [dict(r, test=c['root'].name) for c in contexts for r in c['commands']], indent=2) + '\n')

    def status():
        runner.save_status(root, {c['root'].name + '/' + arm: state
            for c in contexts for arm, state in c['states'].items()})
    runner.execute(contexts, SimpleNamespace(jobs=4, timeout=300), status)
    accepted = []
    for ctx in contexts:
        args, stage = options[ctx['root'].name]
        run = Path(ctx['commands'][0]['run'])
        result = validate(run, args.warmup_insts, args.measurement_insts, stage == 3, min_rounds=2 if stage is None else 0)
        from h2dv_trace import read_summary
        if stage is not None:
            assert read_summary(run)['hierarchy']['stage'] == stage
        (ctx['root'] / 'validation.json').write_text(json.dumps(result, indent=2) + '\n')
        accepted.append(dict(test=ctx['root'].name, **result))
    assert not residual(root)
    report = dict(passed=True, completed=len(accepted), total=len(cases),
        binary_sha256=digest(binary), tests=accepted, residual_processes=[],
        source_sha256={str(path): digest(path) for path in map(Path, (
            'gem5-configs/svr-simpoint-run-x86.py', 'gem5-configs/util/arguments.py',
            'gem5-configs/util/cache_configs.py', 'src/mem/cache/prefetch/H2dvBandit.py',
            'src/mem/cache/prefetch/h2dv_bandit.cc', 'src/mem/cache/prefetch/h2dv_hierarchical.hh',
            'src/mem/cache/prefetch/h2dv_ducb.hh', 'src/mem/cache/prefetch/h2dv_trace.cc',
            'util/prefetch_reproduction/plots/03_diagnostics/run_h2dv_ducb.py'))},
        scope='Bounded configuration and controller correctness; no formal performance claim')
    (root / 'validation.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
