#!/usr/bin/env python3
"""Plot correct-path FEC miss frequency and committed instruction-line stall share."""
import argparse
import csv
from datetime import datetime
import json
import math
from pathlib import Path

from run_fdip_fec_functional22 import validate
from analyze_h2dv_ducb import residual
from h2dv_ducb_metrics import digest
from common import stats_blocks


def geomean(values):
    values = list(values)
    assert values and all(0 <= v <= 1 for v in values)
    return 0.0 if 0 in values else math.exp(sum(math.log(v) for v in values) / len(values))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    root = args.experiment.resolve()
    manifest = json.loads((root / 'manifest.json').read_text())
    status = json.loads((root / 'status.json').read_text())
    validation = json.loads((root / 'validation.json').read_text())
    assert manifest['statistics_version'] == 'decoder-dlf-cp-v2'
    assert digest(root / 'binary/gem5.fast') == manifest['binary_sha256']
    names = manifest['workloads']
    rows = []
    for name in names:
        row = dict(workload=name, status=status['workloads'][name],
                   all_demand_misses_including_speculation='', correct_path_misses='',
                   finalized_fec_misses='', high_cost_fec_misses='', high_cost_miss_share='',
                   committed_line_wait_cycles='', fec_line_wait_cycles='', fec_stall_share='')
        if row['status'] == 'complete':
            check = validate(root / name / 'simpoint-0', manifest['warmup_insts'],
                             manifest['measurement_insts'], True, True)
            assert check == validation['workload_checks'][name]
            counts = check['decoder_stall']
            misses, fec = check['retiredMisses'], check['finalizedFECs']
            block = stats_blocks(root / name / 'simpoint-0' / 'stats.txt')[-1]
            prefix = 'board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.'
            low_cost = int(block[prefix + 'filteredLowCost'])
            high_cost = fec - low_cost
            raw_demand_misses = int(block['board.cache_hierarchy.l1icaches1.demandMisses::total'])
            assert misses > 0 and counts['L'] > 0 and raw_demand_misses >= misses
            assert 0 <= high_cost <= fec <= misses <= raw_demand_misses
            row.update(all_demand_misses_including_speculation=raw_demand_misses,
                       correct_path_misses=misses, finalized_fec_misses=fec,
                       high_cost_fec_misses=high_cost,
                       high_cost_miss_share=high_cost / raw_demand_misses,
                       committed_line_wait_cycles=counts['L'], fec_line_wait_cycles=counts['F'],
                       fec_stall_share=counts['F'] / counts['L'])
        rows.append(row)
    complete = all(r['status'] == 'complete' for r in rows)
    if complete:
        assert validation['passed'] and not residual(root)
        geo = dict(workload='GeoMean', status='complete',
                   all_demand_misses_including_speculation='', correct_path_misses='',
                   finalized_fec_misses='', high_cost_fec_misses='',
                   high_cost_miss_share=geomean(r['high_cost_miss_share'] for r in rows),
                   committed_line_wait_cycles='', fec_line_wait_cycles='',
                   fec_stall_share=geomean(r['fec_stall_share'] for r in rows))
    else:
        geo = {key: '' for key in rows[0]}
        geo.update(workload='GeoMean', status='withheld_until_all_requested_workloads_complete')
    plotted = rows + [geo]
    args.out.mkdir(parents=True, exist_ok=False)
    with (args.out / 'fec-frequency-stall.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(plotted[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(plotted)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    plt.rcParams.update({'font.size': 10, 'pdf.fonttype': 42,
                         'axes.spines.top': False, 'axes.spines.right': False})
    fig, ax = plt.subplots(figsize=(18, 6.5), layout='constrained')
    x = np.arange(len(plotted))
    for offset, key, color, legend in (
        (-.18, 'high_cost_miss_share', '#4477AA', 'High-cost FEC misses (>10 decoder-stall cycles) / all L1-I demand misses'),
        (.18, 'fec_stall_share', '#EE7733', 'All FEC stall / all committed-use instruction-line waits')):
        values = [r[key] * 100 if r[key] != '' else float('nan') for r in plotted]
        bars = ax.bar(x + offset, values, width=.34, color=color, label=legend)
        for bar, value in zip(bars, values):
            if math.isfinite(value):
                ax.annotate(f'{value:.2f}%', (bar.get_x() + bar.get_width() / 2, value),
                            xytext=(0, 3), textcoords='offset points', ha='center', va='bottom',
                            rotation=90, fontsize=8)
    for i, row in enumerate(plotted):
        if row['status'] != 'complete':
            ax.axvspan(i - .45, i + .45, color='#eeeeee', zorder=0)
            ax.text(i, 20, 'Pending' if row['workload'] != 'GeoMean' else 'Await all 22',
                    rotation=90, ha='center', va='bottom', color='#777777', fontsize=9)
    labels = [r['workload'].split('-', 1)[1] if '-' in r['workload'] else r['workload'] for r in plotted]
    ax.set_xticks(x, labels, rotation=45, ha='right')
    ax.set_ylim(0, 119)
    ax.set_ylabel('Share (%)')
    ax.set_xlim(-.7, len(plotted) - .3)
    ax.axvline(len(plotted) - 1.5, color='#999999', linewidth=.7)
    ax.legend(loc='upper center', bbox_to_anchor=(.5, 1), ncol=2, frameon=False)
    ax.grid(axis='y', alpha=.18)
    ax.set_axisbelow(True)
    done = sum(r['status'] == 'complete' for r in rows)
    ax.set_title(f'FDIP | High-cost FEC rarity and all-FEC stall contribution | {done}/{len(rows)} validated workloads\n'
                 'Core1 | 10M warmup / 100M ROI | commit-confirmed paths and exact fetch requests')
    fig.supxlabel('Blue denominator includes speculative L1-I demand misses; numerator is committed FEC with >10 stall cycles. '
                  'Orange includes all FECs, not only high-cost FECs. Different populations; no historical unique-line set.', fontsize=9)
    for ext in ('png', 'pdf'):
        fig.savefig(args.out / f'fec-frequency-stall.{ext}', dpi=180)
    plt.close(fig)
    report = dict(passed=True, checked_at=datetime.now().astimezone().isoformat(),
                  source_experiment=str(root), statistics_version=manifest['statistics_version'],
                  complete_workloads=done, requested_workloads=len(names), aggregate_published=complete,
                  pending_workloads=[r['workload'] for r in rows if r['status'] != 'complete'],
                  definitions=dict(high_cost_miss_share='(finalizedFECs - filteredLowCost) / all L1-I demandMisses; threshold >10 cycles; denominator includes speculation',
                                   fec_stall_share='cpFecLineWaitCycles / cpLineWaitCycles; all FEC stall, not high-cost-only; committed-use request waits'),
                  geomean=geo if complete else None,
        caveats=['Blue numerator is the strict >10-cycle FEC subset; blue denominator includes speculative demand misses.',
                 'Orange includes all confirmed FEC stall cycles; high-cost-only FEC stall cycles are not separately accumulated.',
                           'Miss and stall ratios use separately defined dynamic event and cycle populations.',
                           'No partial GeoMean; pending observations are not zero-valued data.'])
    (args.out / 'plot-validation.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
