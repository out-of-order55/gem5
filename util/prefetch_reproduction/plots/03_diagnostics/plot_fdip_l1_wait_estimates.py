#!/usr/bin/env python3
"""Compare offline FEC and all-L1I wait subtraction, using accepted CP counters."""
import argparse
import csv
from datetime import datetime
import json
import math
from pathlib import Path


def geomean(values):
    values = list(values)
    return math.exp(sum(math.log(v) for v in values) / len(values))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    root = args.experiment.resolve()
    manifest = json.loads((root / 'manifest.json').read_text())
    accepted = json.loads((root / 'validation.json').read_text())
    assert accepted['passed'] and not accepted['residual_processes']
    assert manifest['statistics_version'] == 'decoder-dlf-cp-v2'
    with (root / 'analysis-decoder-dlf/per-workload.csv').open(newline='') as stream:
        source = list(csv.DictReader(stream))
    assert len(source) == len(manifest['workloads']) == 22
    rows = []
    for row in source:
        check = accepted['workload_checks'][row['workload']]
        assert check['passed']
        instructions, cycles, fec, lines = [int(row[k]) for k in ('instructions', 'cycles', 'F', 'L')]
        assert instructions == check['instructions'] and cycles == check['cycles']
        assert (fec, lines) == (check['decoder_stall']['F'], check['decoder_stall']['L'])
        assert 0 <= fec <= lines < cycles
        rows.append(dict(workload=row['workload'], instructions=instructions, cycles=cycles,
            F=fec, L=lines, base_fdip_ipc=instructions / cycles,
            fec_zero_wait_ipc_estimate=instructions / (cycles - fec),
            l1i_zero_wait_ipc_estimate=instructions / (cycles - lines),
            fec_speedup_estimate=cycles / (cycles - fec),
            l1i_speedup_estimate=cycles / (cycles - lines)))
    geo = {k: '' for k in rows[0]}
    geo.update(workload='GeoMean',
        fec_speedup_estimate=geomean(r['fec_speedup_estimate'] for r in rows),
        l1i_speedup_estimate=geomean(r['l1i_speedup_estimate'] for r in rows))
    args.out.mkdir(parents=True, exist_ok=False)
    with (args.out / 'ipc-estimates.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows + [geo])
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.ticker import FuncFormatter
    plt.rcParams.update({'font.size': 11, 'pdf.fonttype': 42,
                         'axes.spines.top': False, 'axes.spines.right': False})
    data = rows + [geo]
    x = np.arange(len(data))
    fig, ax = plt.subplots(figsize=(18, 6.5), layout='constrained')
    ax.axvspan(len(rows) - .5, len(rows) + .5, color='#e7edf3', zorder=0)
    maximum = 1
    for offset, key, color, legend in (
        (-.18, 'fec_speedup_estimate', '#4477AA', 'Remove confirmed FEC waits: C / (C - F)'),
        (.18, 'l1i_speedup_estimate', '#EE7733', 'Remove all confirmed L1-I waits: C / (C - L)')):
        values = [r[key] for r in data]
        maximum = max(maximum, max(values))
        bars = ax.bar(x + offset, np.array(values) - 1, bottom=1, width=.34, color=color, label=legend)
        ax.bar_label(bars, labels=[f'{(v-1)*100:+.2f}%' for v in values],
                     rotation=90, padding=4, fontsize=8)
    labels = [r['workload'].split('-', 1)[1] for r in rows] + ['GeoMean']
    ax.set_xticks(x, labels, rotation=45, ha='right')
    ax.set_ylim(.99, maximum + .045)
    ax.set_xlim(-.7, len(rows) + .6)
    ax.axhline(1, color='#444444', linewidth=.9)
    ax.axvline(len(rows) - .5, color='#999999', linewidth=.7)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f'{value:.2f}x'))
    ax.set_ylabel('Estimated IPC speedup vs Base FDIP')
    ax.set_title('FDIP | FEC and L1-I zero-wait IPC estimates | 22 functional workloads\n'
                 'Core1 | 10M warmup / 100M ROI | commit-confirmed cycle attribution')
    ax.legend(loc='upper left', frameon=False)
    ax.grid(axis='y', alpha=.18)
    ax.set_axisbelow(True)
    fig.supxlabel('Offline cycle-subtraction estimates, not simulated Ideal IPC or strict upper bounds. '
                  'All-L1-I waits include hit response waits; this is not a 100%-hit cache with normal hit latency.', fontsize=9)
    for ext in ('png', 'pdf'):
        fig.savefig(args.out / f'fec-vs-l1i-zero-wait-speedup.{ext}', dpi=180)
    plt.close(fig)
    report = dict(passed=True, checked_at=datetime.now().astimezone().isoformat(),
        source_experiment=str(root), workloads=22, statistics_version=manifest['statistics_version'],
        geomean_fec_speedup_estimate=geo['fec_speedup_estimate'],
        geomean_l1i_speedup_estimate=geo['l1i_speedup_estimate'],
        arithmetic_mean_ipc={key: sum(r[key] for r in rows) / len(rows) for key in (
            'base_fdip_ipc', 'fec_zero_wait_ipc_estimate', 'l1i_zero_wait_ipc_estimate')},
        limitations=['Offline subtraction does not reproduce changed execution/cache/scheduling timing.',
                     'L includes confirmed hit response waits; not an ideal-hit-rate experiment.'])
    (args.out / 'plot-validation.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
