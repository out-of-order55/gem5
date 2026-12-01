#!/usr/bin/env python3
"""Compare accepted direct-L2 PGO IPC with a registered PDIP reference descriptively."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import subprocess

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--baseline', type=Path, required=True)
    p.add_argument('--registry', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    status = json.loads((a.root / 'run-status.json').read_text())
    accepted = json.loads((a.root / 'analysis-review-20261111-172537/validation.json').read_text())
    assert status['state'] == 'complete' and status['complete'] == status['total'] == 11
    assert not status['failed'] and not status['residual_processes']
    assert accepted['binary_and_frozen_inputs_verified']
    assert len(accepted['roi_and_counter_closures_verified']) == 11
    registry = json.loads(a.registry.read_text())
    assert hashlib.sha256(a.baseline.read_bytes()).hexdigest() == registry['baseline_csv_sha256']
    baseline = {r['workload']: r for r in csv.DictReader(a.baseline.open())}
    rows = []
    evidence = []
    commands = json.loads((a.root / 'commands.json').read_text())
    for command in commands:
        run = Path(command['run'])
        workload = command['workload']
        assert int(baseline[workload]['sid']) == int(command['sid'])
        assert (run / 'gem5.log').read_text().count('end of SimPoint interval') == 1
        raw = (run / 'stats.txt').read_bytes()
        block = raw.decode().split('---------- Begin Simulation Statistics ----------')[-1]
        assert '---------- End Simulation Statistics' in block
        stats = {}
        for line in block.splitlines():
            fields = line.split()
            if len(fields) > 1:
                try:
                    stats[fields[0]] = float(fields[1])
                except ValueError:
                    pass
        instructions = stats['board.processor.cores1.core.commitStats0.numInsts']
        cycles = stats['board.processor.cores1.core.numCycles']
        assert 100000000 <= instructions < 100001000 and cycles > 0
        ipc = instructions / cycles
        assert abs(ipc - stats['board.processor.cores1.core.ipc']) < 0.000001
        ref = float(baseline[workload]['ipc'])
        config = json.loads((run / 'config.json').read_text())
        hierarchy = config['board']['cache_hierarchy']
        l1i = hierarchy.get('l1icaches1')
        if l1i is None:
            l1i = hierarchy['l1icaches'][1]
        prefetchers = l1i['prefetcher']['prefetchers']
        pdip = next(x for x in prefetchers if x.get('source_virtualization'))
        assert pdip['local_entries'] == 0 and pdip['backing_size'] == 327680
        assert pdip['shared_base_target_encoding'] and pdip['pgo_enabled']
        rows.append(dict(workload=workload, sid=command['sid'], base_ipc=ref,
                         direct_ipc=ipc, ipc_ratio=ipc/ref, ipc_change_pct=100*(ipc/ref-1)))
        evidence.append(dict(workload=workload, run=str(run), roi_instructions=instructions,
                             roi_cycles=cycles, stats_sha256=hashlib.sha256(raw).hexdigest()))
    assert len(rows) == len(baseline) == 11 and {r['workload'] for r in rows} == set(baseline)
    order = {w: i for i, w in enumerate(baseline)}
    rows.sort(key=lambda r: order[r['workload']])
    ratio = math.exp(sum(math.log(r['ipc_ratio']) for r in rows)/len(rows))
    rows.append(dict(workload='GeoMean', sid='', base_ipc='', direct_ipc='',
                     ipc_ratio=ratio, ipc_change_pct=100*(ratio-1)))
    processes = subprocess.check_output(['ps', '-eo', 'pid=,comm=,args='], text=True)
    residual = [line.strip() for line in processes.splitlines()
                if str(a.root.resolve()) in line and
                ('gem5.fast' in line.split()[1] or 'run_pdip_pgo.py' in line)
                and 'ps -eo' not in line and 'report_direct_pgo_vs_base.py' not in line]
    assert not residual, residual
    a.out.mkdir(parents=True, exist_ok=False)
    with (a.out / 'ipc-vs-base.csv').open('w') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    labels = [r['workload'].replace('benchbase-', '').replace('.no_security_features', '')
              .replace('kafka.final', 'kafka').replace('tomcat.dacapo-new', 'tomcat') for r in rows]
    fig, ax = plt.subplots(figsize=(12, 5))
    values = [r['ipc_change_pct'] for r in rows]
    bars = ax.bar(labels, values, color=['#587fa4']*11 + ['#c57d35'])
    ax.bar_label(bars, labels=[f'{v:+.2f}%' for v in values], padding=3, fontsize=9)
    ax.axhline(0, color='black', lw=.8)
    ax.set_ylim(min(values)-3.5, 2)
    ax.set_ylabel('Core1 IPC change vs archived Base PDIP (%)')
    ax.set_title('Direct L2, local=0, 320 KiB, buf + shared-base + PGO (2026-11-11)')
    ax.tick_params(axis='x', rotation=35)
    fig.text(.5, .015, 'Descriptive comparison: different binaries and PDIP-enabled cores; not an isolated virtualization effect.',
             ha='center', fontsize=9)
    fig.tight_layout(rect=(0, .055, 1, 1))
    for ext in ('png', 'pdf'):
        fig.savefig(a.out / ('ipc-vs-base.'+ext), dpi=160)
    plt.close(fig)
    summary = dict(source_status=status, reference_version=registry['measurement_version'],
                   reference_binary_sha256=registry['binary_sha256'],
                   measured_binary_sha256=json.loads((a.root / 'provenance.json').read_text())['binary_sha256'],
                   measured_pdip_cores=[0, 1, 2], reference_pdip_cores=[1],
                   comparison='Descriptive, not controlled; different binaries, cores, table sizes and predictor modes.',
                   definition='Final core1 ROI committed instructions / cycles; equal-weight GeoMean of workload IPC ratios.',
                   geomean_ratio=ratio, geomean_change_pct=100*(ratio-1),
                   live_residual_processes=residual, evidence=evidence)
    (a.out / 'comparison-validation.json').write_text(json.dumps(summary, indent=2)+'\n')
    print(json.dumps(rows, indent=2))


if __name__ == '__main__':
    main()
