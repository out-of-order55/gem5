#!/usr/bin/env python3
"""Plot a user-selected subset of the archived functional IPC measurements."""
import argparse
import csv
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import sys


def read_csv(path):
    with path.open(newline='') as stream:
        return list(csv.DictReader(stream))


def geomean(values):
    values = list(values)
    assert values and all(v > 0 for v in values)
    return math.exp(sum(map(math.log, values)) / len(values))


def label(name):
    name = name.split('-', 1)[1]
    return name.upper() if name in ('tatp', 'tpcc', 'ycsb', 'http', 'h2o') else name.capitalize()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--exclude-workloads', nargs='*', default=[])
    parser.add_argument('--orientation', choices=('horizontal', 'vertical'), default='horizontal')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    baseline = args.baseline.resolve()
    acceptance = json.loads((baseline / 'archive-validation.json').read_text())
    assert acceptance['passed']
    filenames = ('all-configurations.csv', 'workload-summary.csv')
    for name in filenames:
        assert hashlib.sha256((baseline / name).read_bytes()).hexdigest() == acceptance['artifact_sha256'][name]
    points = read_csv(baseline / filenames[0])
    summaries = read_csv(baseline / filenames[1])
    excluded = set(args.exclude_workloads)
    assert excluded <= {r['workload'] for r in summaries}
    rows = []
    for summary in summaries:
        name = summary['workload']
        if name in excluded:
            continue
        group = [r for r in points if r['workload'] == name]
        by = {r['configuration']: r for r in group}
        assert len(group) == len(by) == 33
        best = max((r for r in group if not r['configuration'].startswith('Base-')),
                   key=lambda r: float(r['ipc']))
        assert best['configuration'] == summary['best_configuration']
        fdip, pdip, ipc = [float(r['ipc']) for r in (by['Base-FDIP'], by['Base-PDIP'], best)]
        row = dict(workload=name, best_configuration=best['configuration'], fdip_ipc=fdip,
                   pdip_ipc=pdip, best_ipc=ipc, pdip_vs_fdip=pdip / fdip,
                   best_vs_fdip=ipc / fdip, best_vs_pdip=ipc / pdip)
        for reference in ('fdip', 'pdip'):
            assert math.isclose(row['best_vs_' + reference],
                                float(best['speedup_vs_' + reference]), rel_tol=1e-12)
        rows.append(row)
    assert rows
    keys = ('pdip_vs_fdip', 'best_vs_fdip', 'best_vs_pdip')
    geo = dict(workload='GeoMean', best_configuration='per-workload offline best',
               fdip_ipc='', pdip_ipc='', best_ipc='',
               **{key: geomean(r[key] for r in rows) for key in keys})
    data = rows + [geo]
    args.out.mkdir(parents=True, exist_ok=False)
    with (args.out / 'ipc-speedup.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(data[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(data)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FuncFormatter
    import numpy as np
    plt.rcParams.update({'font.size': 10, 'axes.spines.top': False,
                         'axes.spines.right': False, 'pdf.fonttype': 42})
    labels = [label(r['workload']) + ' | ' + r['best_configuration'] for r in rows] + ['GeoMean']
    for filename, series in (
        ('best-fixed-ipc-speedup', [('best_vs_fdip', '#4477AA', 'Best fixed / Base FDIP'),
                                    ('best_vs_pdip', '#EE7733', 'Best fixed / Base PDIP')]),
        ('base-pdip-vs-fdip-ipc-speedup', [('pdip_vs_fdip', '#228833', 'Base PDIP / Base FDIP')])):
        vertical = args.orientation == 'vertical'
        size = (max(15, len(data) * .8), 7.5) if vertical else (12, max(7, len(data) * .44 + 1.5))
        fig, ax = plt.subplots(figsize=size, layout='constrained')
        y = np.arange(len(data))
        values = []
        for index, (key, color, legend) in enumerate(series):
            ratios = [r[key] for r in data]
            values.extend(ratios)
            positions = y + (index - (len(series) - 1) / 2) * .35
            if vertical:
                bars = ax.bar(positions, np.array(ratios) - 1, bottom=1, width=.31,
                              color=color, label=legend)
            else:
                bars = ax.barh(positions, np.array(ratios) - 1, left=1, height=.31,
                               color=color, label=legend)
            for bar, ratio in zip(bars, ratios):
                if vertical:
                    ax.annotate(f'{100 * (ratio - 1):+.2f}%',
                                (bar.get_x() + bar.get_width() / 2, ratio),
                                xytext=(0, 4 if ratio >= 1 else -4), textcoords='offset points',
                                ha='center', va='bottom' if ratio >= 1 else 'top', rotation=90, fontsize=8)
                else:
                    ax.annotate(f'{ratio:.4f}x ({100 * (ratio - 1):+.2f}%)',
                                (ratio, bar.get_y() + bar.get_height() / 2),
                                xytext=(4 if ratio >= 1 else -4, 0), textcoords='offset points',
                                ha='left' if ratio >= 1 else 'right', va='center', fontsize=8)
        ticks = labels if len(series) == 2 else [label(r['workload']) for r in rows] + ['GeoMean']
        limits = (min(.98, min(values)) - .065, max(1.02, max(values)) + .105)
        if vertical:
            ax.set_xticks(y, [t.replace(' | ', '\n') for t in ticks], rotation=45, ha='right', fontsize=9)
            ax.axvspan(len(data) - 1.5, len(data) - .5, color='#e7edf3', zorder=0)
            ax.axhline(1, color='#333333', linewidth=.9)
            ax.axvline(len(data) - 1.5, color='#888888', linewidth=.7)
            ax.set_ylim(*limits)
            ax.set_xlim(-.65, len(data) - .35)
            ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f'{v:.2f}x'))
            ax.set_ylabel('IPC speedup (reference = 1.0x)')
        else:
            ax.set_yticks(y, ticks)
            ax.axhspan(len(data) - 1.5, len(data) - .5, color='#e7edf3', zorder=0)
            ax.axvline(1, color='#333333', linewidth=.9)
            ax.axhline(len(data) - 1.5, color='#888888', linewidth=.7)
            ax.set_xlim(*limits)
            ax.invert_yaxis()
            ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f'{v:.2f}x'))
            ax.set_xlabel('IPC speedup (reference = 1.0x)')
        ax.grid(axis='y' if vertical else 'x', alpha=.18)
        ax.set_axisbelow(True)
        ax.legend(loc='upper left' if vertical else 'lower right', frameon=False)
        ax.set_title(('Best fixed H2DV IPC speedup' if len(series) == 2 else 'Base PDIP IPC speedup vs Base FDIP') +
                     f' | {len(rows)} functional workloads\nCore1 | 10M warmup / 100M ROI | matched controls')
        fig.supxlabel('Excluded: Otmetrics, Templated, H2. Offline fixed selection; Lusearch phase mismatch retained.', fontsize=9)
        for ext in ('png', 'pdf'):
            fig.savefig(args.out / f'{filename}.{ext}', dpi=180)
        plt.close(fig)
    report = dict(passed=True, checked_at=datetime.now().astimezone().isoformat(),
        baseline=str(baseline), workloads=[r['workload'] for r in rows], count=len(rows),
        excluded_workloads=sorted(excluded), orientation=args.orientation, fixed_points_checked=len(rows) * 31,
        geomeans={key: dict(speedup=geo[key], gain_pct=(geo[key] - 1) * 100) for key in keys},
        command_argv=sys.argv, scope='User-requested filtered view; original 25-workload archive preserved.',
        caveats=['Offline per-workload best among 31 fixed configurations; single measurement per arm.',
                 'Lusearch execution-phase mismatch and Java scheduling/elapsed-time caveats retained.'])
    (args.out / 'plot-validation.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
