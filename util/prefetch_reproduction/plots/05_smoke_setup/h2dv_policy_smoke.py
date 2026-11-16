#!/usr/bin/env python3
"""Short matched-reference smoke of legacy and all three optional policies."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'util/prefetch_reproduction/plots/03_diagnostics'))
import run_h2dv_ducb as runner
from analyze_h2dv_ducb import residual
from h2dv_ducb_metrics import digest
from validate_h2dv_ducb import validate


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--reference-commands', type=Path, required=True)
    p.add_argument('--binary', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    root = a.out.resolve(); root.mkdir(parents=True, exist_ok=False)
    (root / 'binary').mkdir()
    binary = root / 'binary/gem5.fast'; shutil.copy2(a.binary, binary)
    commands = json.loads(a.reference_commands.read_text())
    candidate = next(r for r in commands if Path(r['run']).parts[-2] == 'verilator')
    args = SimpleNamespace(warmup_insts=100_000, measurement_insts=1_000_000,
        step_accesses=1000, switch_warmup_accesses=100, gamma=.995, exploration=.010,
        reward_weights=[.6,.4,0,0], no_bandwidth_penalty=True, reward_mode='ipc',
        ipc_bandwidth_penalty=.05, jobs=4, timeout=3600, include_l1_only=True,
        selection_modes=['legacy','retest','nearby','combined'], retest_interval=4,
        reference_commands=a.reference_commands)
    common = dict(binary_sha256=digest(binary), source_commit=subprocess.check_output(
        ['git','rev-parse','HEAD'], cwd=ROOT, text=True).strip())
    ctx = runner.prepare(args, candidate, root, 'verilator', binary, common)
    ctx['commands'] = [r for r in ctx['commands'] if r is ctx['baseline'] or r['arm'].startswith('online')]
    ctx['states'] = {r['arm']: 'pending' for r in ctx['commands']}
    ctx['manifest'].update(runs=5, scope='short validation only; 100K warmup / 1M ROI')
    (root/'commands.json').write_text(json.dumps(ctx['commands'],indent=2)+'\n')
    (root/'manifest.json').write_text(json.dumps(ctx['manifest'],indent=2)+'\n')
    status = lambda: runner.save_status(root, ctx['states'])
    status(); runner.execute([ctx], args, status)
    results = {}
    for row in ctx['commands']:
        if not row['arm'].startswith('online'): continue
        results[row['arm']] = validate(row['run'], root/'reference.json', 100_000, 1_000_000)
    assert not residual(root)
    result = dict(passed=True, completed=5, total=5, failures=0, retries=0,
        completed_at=datetime.now().astimezone().isoformat(), residual_processes=[],
        binary_sha256=digest(binary), validation_scope='short workload only; formal matrix not launched',
        policies=results)
    (root/'validation.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))


if __name__ == '__main__': main()
