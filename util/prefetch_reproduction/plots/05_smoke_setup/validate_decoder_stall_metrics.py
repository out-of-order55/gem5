#!/usr/bin/env python3
"""Validate new decoder counters on core1 using short matched functional runs."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import math
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[4]
DIAG = ROOT / 'util/prefetch_reproduction/plots/03_diagnostics'
sys.path.insert(0, str(DIAG))
from run_pdip_e2dv_matrix import run_one, set_option
from run_fdip_fec_functional22 import validate
from decoder_stall_metrics import decoder_stall_metrics
from analyze_h2dv_ducb import residual
from analyze_pdip_e2dv_matched import read_run
from h2dv_ducb_metrics import digest
from common import stats_blocks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', type=Path, required=True)
    parser.add_argument('--correct-path', action='store_true')
    parser.add_argument('--baseline', type=Path, default=ROOT / 'results/prefetch_reproduction/01_baseline/latest-h2dv-functional')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    (out / 'binary').mkdir()
    binary = out / 'binary/gem5.fast'
    shutil.copy2(args.binary.resolve(), binary)
    reference = json.loads((args.baseline / 'commands.json').read_text())
    cases = []
    for name in ('benchbase-noop', 'dacapo-luindex'):
        entry = next(r for r in reference if r['workload'] == name and r['arm'] == 'Base-FDIP')
        for arm in ('old-monitor', 'new-monitor', 'new-no-monitor'):
            run = out / name / arm
            argv = list(entry['argv'])
            argv[0] = str(args.baseline.resolve() / 'binary/gem5.fast') if arm == 'old-monitor' else str(binary)
            argv.insert(1, '--listener-mode=off')
            argv = [f'--outdir={run}' if a.startswith('--outdir=') else a for a in argv]
            set_option(argv, '--warmup-insts', '10000')
            set_option(argv, '--measurement-insts', '500000')
            if arm != 'new-no-monitor':
                argv.append('--fec-monitor')
            cases.append(dict(workload=name, arm=arm, run=str(run), argv=argv))
    (out / 'commands.json').write_text(json.dumps(cases, indent=2) + '\n')
    def execute(case):
        result = run_one((Path(case['run']), case['argv']), 300)
        assert result['complete'], (case, result)
        return case
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(execute, cases))
    checks = []
    for name in ('benchbase-noop', 'dacapo-luindex'):
        data = {}
        for arm in ('old-monitor', 'new-monitor', 'new-no-monitor'):
            run = out / name / arm
            cfg, m = read_run(run, 10000, 500000, False)
            blocks = stats_blocks(run / 'stats.txt')
            data[arm] = dict(metrics=m, blocks=blocks)
            if arm != 'old-monitor':
                cpu = cfg['board']['processor']['cores'][1]['core']['path']
                observer = (cfg['board']['cache_hierarchy']['l1icaches'][1]
                            ['prefetcher']['prefetchers'][1]['path']) if arm == 'new-monitor' else None
                for block in blocks:
                    counts = decoder_stall_metrics(block, cpu, observer, args.correct_path)
                    assert counts['D'] > 0 and counts['L'] > 0 and counts['productiveCycles'] > 0
                if arm == 'new-monitor':
                    checked = validate(run, 10000, 500000, True, args.correct_path)
                    assert checked['decoder_stall']['F'] > 0
                    if args.correct_path:
                        assert checked['decoder_stall']['pathDiscardedCycles'] > 0
                    checks.append(dict(workload=name, **checked))
        reference_metrics = data['old-monitor']['metrics']
        for arm in ('new-monitor', 'new-no-monitor'):
            for key in ('instructions', 'cycles', 'ipc'):
                assert data[arm]['metrics'][key] == reference_metrics[key], (name, arm, key)
        for old, new in zip(data['old-monitor']['blocks'], data['new-monitor']['blocks']):
            for suffix in ('finalizedFECs', 'fecDecodeStallCycles', 'decodeStallEvents'):
                key = 'board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.' + suffix
                assert old[key] == new[key], (name, suffix)
        cpu = 'board.processor.cores1.core.decode.'
        for monitored, bare in zip(data['new-monitor']['blocks'], data['new-no-monitor']['blocks']):
            for suffix in ('measuredActiveCycles', 'productiveCycles', 'noOutputCycles', 'icacheNoOutputCycles'):
                assert monitored[cpu + suffix] == bare[cpu + suffix]
    assert not residual(out)
    report = dict(passed=True, statistics_version='decoder-dlf-cp-v2' if args.correct_path else 'decoder-dlf-v1', binary_path=str(binary),
        binary_sha256=digest(binary), checked_at=datetime.now().astimezone().isoformat(),
        completed=len(cases), total=len(cases), residual_processes=[], workload_checks=checks,
        checks=['core1 configured observer; both warmup and ROI blocks',
                'D and all five categories close; active=productive+D',
                'L=matched+unmatched; F<=matched<=L<=D',
                'nonzero D/L/F and productive cycles',
                'no PDIP issuance, metadata transactions or DB',
                'exact IPC/instruction/cycle equivalence to old binary and unmonitored FDIP',
                'legacy FEC event/cycle counters unchanged; reset handled in both blocks'] +
                (['CP D requires actual owner commit; CP L/F additionally require exact fetch committed use',
                  'raw D = committed-owner D + discarded + pending + unsupported',
                  'CP D = confirmed L + unconfirmed request waits + four other committed-owner categories',
                  'nonzero discarded speculative observations; F<=L<=D'] if args.correct_path else []),
        limitations=['Short functional validation, not formal performance results.',
                     'F is finalized correct-path dynamic FEC request attribution, not a historical line-tag partition.',
                     'D owner rule: next decoded instruction; cycle association is observational, not causal.',
                     'L/F exclude waiting requests without committed-use proof; pending observations are excluded.'])
    (out / 'validation.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
