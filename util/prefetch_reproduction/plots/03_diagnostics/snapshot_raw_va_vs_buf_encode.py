#!/usr/bin/env python3
"""Snapshot completed raw-VA points against an accepted encoded/buffered arm.

Partial snapshots contain raw per-workload values only: no normalized ratios,
aggregate metrics, or acceptance of the unfinished experiment.
"""
import argparse
import csv
from datetime import datetime
from decimal import Decimal
import hashlib
import importlib.util
import json
from pathlib import Path
import sys


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            value.update(chunk)
    return value.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--treatment', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    baseline, treatment, out = (p.resolve() for p in
                                (args.baseline, args.treatment, args.out))
    require(not out.exists(), 'choose a new snapshot directory')
    analyzer = baseline / 'analysis-runtime-v2/util/prefetch_reproduction/plots/01_baseline/analyze_pdip_raw_va.py'
    sys.path.insert(0, str(analyzer.parent))
    spec = importlib.util.spec_from_file_location('frozen_raw_validator', analyzer)
    raw = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(raw)
    manifest = raw.verify(baseline)
    other_manifest = json.loads((treatment / 'provenance.json').read_text())
    require(manifest['external_inputs'] == other_manifest['external_inputs'],
            'external input hashes/identities differ')
    require(digest(baseline / 'inputs/quick-points.csv') ==
            digest(treatment / 'inputs/quick-points.csv'), 'SimPoint scope differs')
    require(digest(treatment / 'binary/gem5.fast') == other_manifest['binary_sha256'],
            'treatment binary changed')
    accepted = json.loads((treatment / 'analysis/validation.json').read_text())
    require(accepted['ready'] and accepted.get('completed', accepted.get('runs')) == 11 and
            accepted['binary_sha256'] == other_manifest['binary_sha256'],
            'treatment acceptance missing')
    source_hashes = {}
    for name, sha in accepted['raw_artifacts'].items():
        require(digest(treatment / name) == sha, 'accepted treatment artifact changed: ' + name)
        source_hashes[str(treatment / name)] = sha
    state = json.loads((baseline / 'formal/run-status.json').read_text())
    other_state = json.loads((treatment / 'formal/run-status.json').read_text())
    require(other_state['state'] == 'complete' and other_state['exit_code'] == 0,
            'treatment wrapper not complete')
    require(not raw.owned_processes(treatment), 'treatment process remains')
    points = list(csv.DictReader((baseline / 'inputs/quick-points.csv').open()))
    require(len(points) == 11, 'unexpected point scope')
    rows, metrics = [], []
    from common import stats_blocks
    for point in points:
        workload, sid = point['workload'], point['sid']
        suffix = Path('formal/results') / workload / 'pdip' / ('simpoint-' + sid)
        br, tr = baseline / suffix, treatment / suffix
        tc = json.loads((tr / 'config.json').read_text())
        core = tc['board']['processor']['cores'][1]['core']['path']
        ts = stats_blocks(tr / 'stats.txt')
        argv = json.loads((tr / 'command.json').read_text())
        require(len(ts) == 2 and argv[argv.index('--warmup-insts') + 1] == '10000000'
                and argv[argv.index('--measurement-insts') + 1] == '100000000',
                'treatment ROI differs')
        tinst, tcycles = (int(ts[-1][core + '.' + k]) for k in
                         ('commitStats0.numInsts', 'numCycles'))
        tp = tc['board']['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1]
        require(tp['source_relative_target_encoding'] and tp['buffered_trigger_training']
                and tp['target_encoding_usefulness_feedback'], 'treatment switches wrong')
        completed = False
        if (br / 'exit-status.json').exists():
            exit_status = json.loads((br / 'exit-status.json').read_text())
            completed = exit_status.get('complete') and exit_status.get('exit_code') == 0
        row = dict(workload=workload, sid=sid, baseline_status='pending',
                   baseline_instructions='', baseline_cycles='', baseline_ipc='',
                   treatment_instructions=tinst, treatment_cycles=tcycles,
                   treatment_ipc=str(Decimal(tinst) / Decimal(tcycles)))
        if completed:
            result = raw.check_run(br, 'formal', baseline / 'binary/gem5.fast')
            bs = stats_blocks(br / 'stats.txt')[-1]
            binst, bcycles = (int(bs[core + '.' + k]) for k in
                             ('commitStats0.numInsts', 'numCycles'))
            row.update(baseline_status='point-validated', baseline_instructions=binst,
                       baseline_cycles=bcycles, baseline_ipc=str(Decimal(binst) / Decimal(bcycles)))
            metrics.append(dict(workload=workload, sid=sid, **result))
            for name in ('config.json', 'stats.txt', 'gem5.log', 'command.json', 'exit-status.json'):
                source_hashes[str(br / name)] = digest(br / name)
        rows.append(row)
    out.mkdir(parents=True)
    for name, data in (('per-workload-ipc.csv', rows), ('baseline-point-metrics.csv', metrics)):
        if data:
            with (out / name).open('w') as handle:
                writer = csv.DictWriter(handle, fieldnames=list(data[0]), lineterminator='\n')
                writer.writeheader()
                writer.writerows(data)
    record = dict(snapshot_at=datetime.now().astimezone().isoformat(),
                  baseline_completed_points=len(metrics), expected=11,
                  baseline_wrapper_state=state['state'], baseline_wrapper_updated_at=state['updated_at'],
                  baseline_experiment_accepted=False, treatment_accepted=11,
                  binary_sha256=dict(baseline=manifest['binary_sha256'],
                                     treatment=other_manifest['binary_sha256']),
                  identical_external_inputs=True, frozen_baseline_artifacts_verified=True,
                  baseline_remaining_processes=raw.owned_processes(baseline),
                  limits='Raw per-workload snapshot; no aggregate/speedup. Different binaries; buffer, encoding, feedback and target capacity differ.',
                  source_hashes=source_hashes)
    (out / 'snapshot-validation.json').write_text(json.dumps(record, indent=2) + '\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    y = np.arange(len(rows))
    fig, ax = plt.subplots(figsize=(10, 7))
    labels = [r['workload'].replace('benchbase-', '').replace('.no_security_features', '')
              .replace('.dacapo-new', '').replace('.final', '') for r in rows]
    ax.barh(y + .18, [float(r['treatment_ipc']) for r in rows], .34,
            label='Buf + VA encoding + feedback ON; PTW 32KiB', color='#e68a2e')
    for i, row in enumerate(rows):
        ax.text(float(row['treatment_ipc']) + .012, i + .18,
                f"{float(row['treatment_ipc']):.4f}", va='center', fontsize=9)
        if row['baseline_ipc']:
            value = float(row['baseline_ipc'])
            ax.barh(i - .18, value, .34, color='#3978b3',
                    label='Raw VA baseline; buf/encoding/feedback OFF' if i == 0 else None)
            ax.text(value + .012, i - .18, f'{value:.4f}', va='center', fontsize=9)
        else:
            ax.text(.02, i - .18, 'Pending; final ROI unavailable', va='center', fontsize=9)
    ax.set_yticks(y, labels)
    ax.invert_yaxis()
    ax.set_xlim(0, 1.2 * max(float(r['treatment_ipc']) for r in rows))
    ax.set_xlabel('IPC = final ROI committed instructions / core1 cycles')
    ax.set_title(f'Raw per-point snapshot: baseline {len(metrics)}/11; all-on 11/11\n'
                 '10M warmup / 100M measurement; different binaries; no aggregate')
    ax.legend(loc='lower right', fontsize=8)
    fig.tight_layout()
    for ext in ('png', 'pdf'):
        fig.savefig(out / ('ipc.' + ext), dpi=180)
    plt.close(fig)
    print(json.dumps({k: v for k, v in record.items() if k != 'source_hashes'}, indent=2))
    for row in rows:
        print(row['workload'], row['baseline_status'], row['baseline_ipc'], row['treatment_ipc'])


if __name__ == '__main__':
    main()
