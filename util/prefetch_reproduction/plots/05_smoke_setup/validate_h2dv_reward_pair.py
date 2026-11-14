#!/usr/bin/env python3
"""Smoke-test both tuned rewards with one fixed reference and two real rollouts."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'util/prefetch_reproduction/plots/03_diagnostics'))
from run_h2dv_ducb import prepare, execute, save_status
from h2dv_ducb_metrics import digest
from validate_h2dv_ducb import validate
from analyze_h2dv_ducb import residual


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference-commands', type=Path, required=True)
    parser.add_argument('--binary', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--workload', default='verilator')
    parser.add_argument('--reuse-reference', type=Path,
                        help='Reuse an existing reference.json; skip the fixed reference task')
    parser.add_argument('--measurement-insts', type=int, default=8_000_000)
    parser.add_argument('--step-accesses', type=int, default=20000)
    args = parser.parse_args()
    root = args.out.resolve()
    if root.exists(): parser.error('refusing to reuse output')
    source = json.loads(args.reference_commands.read_text())
    candidate = next(r for r in source if Path(r['run']).parts[-2] == args.workload)
    root.mkdir(parents=True)
    binary = root / 'binary/gem5.fast'
    binary.parent.mkdir(); shutil.copy2(args.binary, binary)
    options = SimpleNamespace(warmup_insts=100_000, measurement_insts=args.measurement_insts,
        step_accesses=args.step_accesses, switch_warmup_accesses=1000, gamma=.995, exploration=.10,
        reward_weights=[.60, .40, 0, 0], no_bandwidth_penalty=True,
        jobs=2, timeout=1200, reference_commands=args.reference_commands)
    context = prepare(options, candidate, root, args.workload, binary,
                      dict(binary_sha256=digest(binary)))
    # Only the reference and the two online variants are smoke-test tasks.
    no_bw = context['online']
    no_bw['arm'] = 'online-no-bw'
    no_bw['run'] = str(root / 'online-no-bw' / args.workload / Path(candidate['run']).name)
    no_bw['argv'][1] = '--outdir=' + no_bw['run']
    with_bw = deepcopy(no_bw)
    with_bw['arm'] = 'online-with-bw'
    with_bw['run'] = str(root / 'online-with-bw' / args.workload / Path(candidate['run']).name)
    with_bw['argv'][1] = '--outdir=' + with_bw['run']
    index = with_bw['argv'].index('--h2dv-ducb-weights') + 1
    with_bw['argv'][index:index + 4] = ['.54', '.36', '.05', '.05']
    context['commands'] = [context['baseline'], no_bw, with_bw]
    if args.reuse_reference:
        reference = json.loads(args.reuse_reference.read_text())
        reference['controller_binary_sha256'] = digest(binary)
        (root / 'reference.json').write_text(json.dumps(reference, indent=2) + '\n')
        context['baseline'] = None
        context['commands'] = [no_bw, with_bw]
    context['states'] = {r['arm']: 'pending' for r in context['commands']}
    context['manifest'].update(runs=len(context['commands']), scope='paired reward smoke, not a fixed-configuration sweep',
        variant_weights={'online-no-bw': [.60, .40, 0, 0], 'online-with-bw': [.54, .36, .05, .05]})
    (root / 'commands.json').write_text(json.dumps(context['commands'], indent=2) + '\n')
    (root / 'manifest.json').write_text(json.dumps(context['manifest'], indent=2) + '\n')
    def status(): save_status(root, context['states'])
    execute([context], options, status)
    assert not residual(root)
    results = {}
    for row in (no_bw, with_bw):
        result = validate(row['run'], root / 'reference.json', options.warmup_insts,
                          options.measurement_insts)
        assert result['reward_weights'] == context['manifest']['variant_weights'][row['arm']]
        assert result['gamma'] == .995 and result['exploration'] == .10
        assert result['step_accesses'] == args.step_accesses and not result['bandwidth_penalty']
        results[row['arm']] = result
    (root / 'validation.json').write_text(json.dumps(results, indent=2) + '\n')
    print(json.dumps(results, indent=2))


if __name__ == '__main__': main()
