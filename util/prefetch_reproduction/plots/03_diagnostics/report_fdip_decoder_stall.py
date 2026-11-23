#!/usr/bin/env python3
"""Report D/L/F ratios and FDIP FEC-stall subtraction estimates after all runs pass."""
import argparse
import csv
from datetime import datetime
import json
import math
from pathlib import Path


def report(root):
    validation = json.loads((root / 'validation.json').read_text())
    manifest = json.loads((root / 'manifest.json').read_text())
    assert validation['passed'] and manifest['statistics_version'] in ('decoder-dlf-v1', 'decoder-dlf-cp-v2')
    correct_path = manifest['statistics_version'] == 'decoder-dlf-cp-v2'
    assert len(validation['workload_checks']) == len(manifest['workloads']) == 22
    rows = []
    for name in manifest['workloads']:
        check = validation['workload_checks'][name]
        assert check['passed']
        counts = check['decoder_stall']
        total, lines, fec = [counts[key] for key in ('D', 'L', 'F')]
        cycles, instructions = check['cycles'], check['instructions']
        assert 0 <= fec <= lines <= total <= cycles and fec < cycles
        rows.append(dict(workload=name, instructions=instructions, cycles=cycles,
            fdip_ipc=instructions / cycles, D=total, L=lines, F=fec,
            F_over_D=fec / total if total else None,
            L_over_D=lines / total if total else None,
            F_over_L=fec / lines if lines else None,
            line_cycles_not_finalized_as_FEC=lines - fec,
            discarded_cycles=counts.get('pathDiscardedCycles', ''),
            pending_cycles=counts.get('pathPendingCycles', ''),
            ideal_ipc_estimate=instructions / (cycles - fec),
            ideal_speedup_estimate=cycles / (cycles - fec)))
    out = root / 'analysis-decoder-dlf'
    out.mkdir(exist_ok=False)
    with (out / 'per-workload.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    sums = {key: sum(r[key] for r in rows) for key in ('D', 'L', 'F')}
    geo = math.exp(sum(math.log(r['ideal_speedup_estimate']) for r in rows) / len(rows))
    summary = dict(passed=True, checked_at=datetime.now().astimezone().isoformat(), workloads=22,
        counter_sums=sums, pooled_F_over_D=sums['F'] / sums['D'],
        pooled_L_over_D=sums['L'] / sums['D'], pooled_F_over_L=sums['F'] / sums['L'],
        ideal_speedup_geomean_estimate=geo,
        statistics_version=manifest['statistics_version'],
        definitions=dict(D=('No-output cycles whose next decoded owner actually commits; squash/pending excluded.' if correct_path else
                             'Active decode tick with zero output to rename; CPU sleeping excluded.'),
            L=('D line waits with committed-use proof of the exact fetch request.' if correct_path else
               'D cycle with ready empty input waiting for an instruction-cache request.'),
            F=('L waits for confirmed demand misses; before training filters.' if correct_path else
               'L cycle associated with a finalized correct-path dynamic FEC miss; before training filters.')),
        limitations=['Correct-path D uses subsequent decoded owner commit, not a causal critical-path decomposition.' if correct_path else
                     'L-F includes speculative/pending/hit/unassociated requests; not a non-FEC-line partition.',
                     'Subtracting F from CPU cycles is an offline estimate, not a strict performance upper bound.',
                     'No historical-address FEC tag table or all-run retrospective address classification is added.'])
    (out / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.ticker import FuncFormatter
    plt.rcParams.update({'font.size': 10, 'pdf.fonttype': 42,
                         'axes.spines.top': False, 'axes.spines.right': False})
    labels = [r['workload'].split('-', 1)[1] for r in rows]
    fig, ax = plt.subplots(figsize=(17, 6), layout='constrained')
    x = np.arange(len(rows) + 1)
    for offset, key, color, legend in (
        (-.18, 'F_over_D', '#EE7733', 'FEC-attributed decoder stall / total decoder stall (F/D)'),
        (.18, 'L_over_D', '#4477AA', 'All instruction-line waits / total decoder stall (L/D)')):
        values = [r[key] * 100 if r[key] is not None else float('nan') for r in rows]
        values.append(summary['pooled_' + key] * 100)
        bars = ax.bar(x + offset, values, width=.34, color=color, label=legend)
        ax.bar_label(bars, fmt='%.1f', rotation=90, padding=3, fontsize=8)
    ax.set_xticks(x, labels + ['Pooled cycles'], rotation=50, ha='right')
    ax.set_ylim(0, 112)
    ax.set_ylabel('Share of total decoder stall (%)')
    ax.legend(frameon=False)
    ax.set_title('FDIP | ' + ('commit-confirmed' if correct_path else 'common') + ' decoder-stall denominator | core1 | 22 functional workloads')
    ax.grid(axis='y', alpha=.18)
    ax.set_axisbelow(True)
    fig.supxlabel(('D requires next decoded owner commit; L/F also require committed fetch-request use. Squashed/pending excluded.'
                   if correct_path else 'D includes backend/recovery/other no-output cycles; sleeping excluded.') +
                  ' Pooled = sum counters.', fontsize=9)
    for extension in ('png', 'pdf'):
        fig.savefig(out / f'decoder-stall-shares.{extension}', dpi=180)
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(17, 6), layout='constrained')
    values = [r['ideal_speedup_estimate'] for r in rows] + [geo]
    bars = ax.bar(x, np.array(values) - 1, bottom=1, color=['#4477AA'] * len(rows) + ['#EE7733'])
    ax.bar_label(bars, labels=[f'{(v-1)*100:+.2f}%' for v in values], rotation=90, padding=4, fontsize=8)
    ax.set_xticks(x, labels + ['GeoMean'], rotation=50, ha='right')
    ax.set_ylim(.99, 1 + max(v - 1 for v in values) * 1.3 + .01)
    ax.axhline(1, color='#444444', linewidth=.8)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f'{value:.2f}x'))
    ax.set_ylabel('Estimated IPC speedup vs measured FDIP')
    ax.set_title('FDIP FEC-attributed no-output cycle subtraction estimate | C / (C - F)')
    ax.grid(axis='y', alpha=.18)
    ax.set_axisbelow(True)
    fig.supxlabel('Offline model; not an Ideal simulation or a strict performance upper bound.', fontsize=9)
    for extension in ('png', 'pdf'):
        fig.savefig(out / f'ideal-ipc-estimate.{extension}', dpi=180)
    plt.close(fig)
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(report(args.experiment.resolve()), indent=2))
