#!/usr/bin/env python3
"""Plot accepted fixed workload rows against their matched FDIP/PDIP controls."""
import argparse
import csv
from pathlib import Path
import json
import math

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
import numpy as np


def plot_base_reference(rows, out):
    """Compare measured baseline arms, without any fixed-configuration selection."""
    from matplotlib.ticker import FuncFormatter
    values = []
    for row in rows:
        fdip, pdip = float(row['fdip_ipc']), float(row['pdip_ipc'])
        ratio = pdip / fdip
        assert math.isclose((ratio - 1) * 100, float(row['pdip_vs_fdip_pct']), abs_tol=1e-10)
        values.append(dict(workload=row['workload'], fdip_ipc=fdip, pdip_ipc=pdip,
                           speedup=ratio, ipc_change_pct=(ratio - 1) * 100))
    x = np.arange(len(values))
    ratios = np.array([row['speedup'] for row in values])
    fig, ax = plt.subplots(figsize=(14, 6), layout='constrained')
    ax.bar(x, ratios - 1, bottom=1, width=.65,
           color=['#4477AA' if ratio >= 1 else '#CC6677' for ratio in ratios])
    for i, row in enumerate(values):
        positive = row['speedup'] >= 1
        ax.annotate(f"{row['speedup']:.4f}x\n{row['ipc_change_pct']:+.2f}%",
                    (i, row['speedup']), xytext=(0, 5 if positive else -5),
                    textcoords='offset points', ha='center',
                    va='bottom' if positive else 'top', fontsize=8)
    ax.axhline(1, color='#333333', linewidth=1, label='Base FDIP = 1.0x')
    ax.set_ylim(min(.98, min(ratios)) - .035, max(1.02, max(ratios)) + .035)
    ax.set_xticks(x, [row['workload'].removeprefix('benchbase-').removeprefix('dacapo-').removeprefix('renaissance-')
                     for row in values], rotation=50, ha='right')
    ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f'{value:.2f}x'))
    ax.set_ylabel('IPC speedup: Base PDIP / Base FDIP')
    ax.set_axisbelow(True)
    ax.grid(axis='y', alpha=.2)
    ax.legend(frameon=False)
    ax.set_title('Base PDIP vs Base FDIP, by workload\n'
                 f'Same binary and inputs | core1 | functional 10M warmup + 100M ROI | {len(rows)} accepted rows | no GeoMean')
    for extension in ('png', 'pdf'):
        fig.savefig(out / ('base-pdip-vs-base-fdip-speedup.' + extension), dpi=180)
    plt.close(fig)
    with (out / 'base-pdip-vs-base-fdip-speedup.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(values[0]))
        writer.writeheader()
        writer.writerows(values)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--analysis', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--base-only', action='store_true',
                        help='Plot measured Base PDIP / Base FDIP speedup only')
    a = parser.parse_args()
    summaries = list(csv.DictReader((a.analysis / 'workload-summary.csv').open()))
    points = list(csv.DictReader((a.analysis / 'per-configuration.csv').open()))
    validation = json.loads((a.analysis / 'validation.json').read_text())
    accepted = {r['workload'] for r in validation['workload_checks'] if r['passed']}
    rows = [r for r in summaries if r['status'] == 'validated_complete']
    assert {r['workload'] for r in rows} == accepted
    by = {(r['workload'], r['configuration']): r for r in points}
    labels = ['L1-only'] + [f'S{s}W{w}' for s in (64, 128, 256, 512, 1024)
                           for w in (4, 6, 8, 12, 16, 18)]
    for row in rows:
        name = row['workload']
        for arm in labels:
            p = by[name, arm]
            for ref in ('fdip', 'pdip'):
                ratio = float(p['ipc']) / float(by[name, 'Base-' + ref.upper()]['ipc'])
                assert math.isclose(ratio, float(p['speedup_vs_' + ref]), rel_tol=1e-12)
        best = max(labels, key=lambda arm: float(by[name, arm]['ipc']))
        assert best == row['best_configuration']
    a.out.mkdir(parents=True, exist_ok=False)
    plot_base_reference(rows, a.out)
    if a.base_only:
        print(f'Plotted {len(rows)} accepted Base PDIP / Base FDIP pairs; no aggregate')
        return
    styles = [('fdip', '#4477AA', 'vs Base FDIP'), ('pdip', '#EE7733', 'vs Base PDIP')]
    x = np.arange(len(rows))
    fig, ax = plt.subplots(figsize=(11, 11), layout='constrained')
    for index, (ref, color, label) in enumerate(styles):
        gains = [float(r['best_vs_' + ref + '_pct']) for r in rows]
        bars = ax.barh(x + (index - .5) * .34, gains, height=.31, color=color, label=label)
        ax.bar_label(bars, labels=[f'{v:+.2f}%' for v in gains], padding=4, fontsize=8)
    ax.set_yticks(x, [r['workload'].removeprefix('benchbase-').removeprefix('dacapo-').removeprefix('renaissance-') +
                       '  |  ' + r['best_configuration'] for r in rows])
    ax.invert_yaxis()
    ax.axvline(0, color='#333333', linewidth=.9)
    all_gains = [float(r['best_vs_' + ref + '_pct']) for r in rows for ref in ('fdip', 'pdip')]
    ax.set_xlim(min(-2.5, min(all_gains) - 2), max(25, max(all_gains) + 7))
    ax.set_xlabel('IPC change (%)')
    ax.grid(axis='x', alpha=.2)
    ax.set_axisbelow(True)
    ax.legend(loc='lower right', frameon=False)
    ax.set_title('Best fixed H2DV configuration for each workload\n'
                 'Matched FDIP / PDIP | functional 10M warmup + 100M ROI | complete rows only | no GeoMean')
    for ext in ('png', 'pdf'):
        fig.savefig(a.out / ('best-per-workload-vs-fdip-pdip.' + ext), dpi=180)
    plt.close(fig)
    plotted = []
    with PdfPages(a.out / 'all-workloads-fixed31-vs-fdip-pdip.pdf') as book:
        for row in rows:
            name = row['workload']
            fig, ax = plt.subplots(figsize=(14, 5), layout='constrained')
            x = np.arange(len(labels))
            values = []
            for index, (ref, color, label) in enumerate(styles):
                gains = [(float(by[name, arm]['speedup_vs_' + ref]) - 1) * 100 for arm in labels]
                values += gains
                ax.bar(x + (index - .5) * .38, gains, width=.36, color=color, label=label)
                for arm, gain in zip(labels, gains):
                    plotted.append(dict(workload=name, configuration=arm, reference=ref, ipc_change_pct=gain))
            best_index = labels.index(row['best_configuration'])
            ax.axvspan(best_index - .48, best_index + .48, color='#ffdc73', alpha=.45, zorder=0)
            ax.axhline(0, color='#333333', linewidth=.9)
            ax.set_xticks(x, labels, rotation=65, ha='right', fontsize=8)
            ax.set_ylabel('IPC change (%)')
            ax.grid(axis='y', alpha=.2)
            ax.set_axisbelow(True)
            ax.set_xlim(-.7, len(labels) - .3)
            spread = max(values) - min(values)
            ax.set_ylim(min(0, min(values)) - max(1, spread * .07), max(0, max(values)) + max(2, spread * .16))
            for edge in (.5, 6.5, 12.5, 18.5, 24.5):
                ax.axvline(edge, color='#bbbbbb', linewidth=.6)
            ax.legend(frameon=False)
            ax.set_title(f"{name} | 31 fixed configurations | best: {row['best_configuration']}\n"
                         f"Best vs FDIP: {float(row['best_vs_fdip_pct']):+.3f}% | "
                         f"vs PDIP: {float(row['best_vs_pdip_pct']):+.3f}% | functional 10M/100M | single run per arm")
            for ext in ('png', 'pdf'):
                fig.savefig(a.out / (name + '-fixed31.' + ext), dpi=180)
            book.savefig(fig)
            plt.close(fig)
    with (a.out / 'plotted-values.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(plotted[0]))
        writer.writeheader()
        writer.writerows(plotted)
    (a.out / 'plot-provenance.json').write_text(json.dumps(dict(
        source_analysis=str(a.analysis.resolve()), source_validated_workloads=len(rows),
        unplotted_workloads=[r['workload'] for r in summaries if r['status'] != 'validated_complete'],
        points_checked=len(rows) * 31, plotted_values=len(plotted), aggregate_published=False,
        scope='Previously accepted snapshot; no new simulator runs or performance acceptance'), indent=2) + '\n')
    print(f'Plotted {len(rows)} accepted workloads, {len(rows) * 31} fixed points, two matched references')


if __name__ == '__main__':
    main()
