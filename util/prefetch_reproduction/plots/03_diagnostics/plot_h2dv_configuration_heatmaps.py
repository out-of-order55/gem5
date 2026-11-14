#!/usr/bin/env python3
"""Plot accepted fixed-configuration metrics with the DUCB-selected arm marked."""
import argparse
import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.colors import Normalize
from matplotlib.lines import Line2D
from matplotlib.patches import Patch, Rectangle
import numpy as np


METRICS = [
    ('roi_reward', 'Four-metric reward (higher is better)', True, '.4f'),
    ('ipc', 'IPC (higher is better)', True, '.4f'),
    ('fec_mpki', 'FEC MPKI (lower is better)', False, '.3f'),
    ('l2_mpki', 'L2 demand MPKI (lower is better)', False, '.3f'),
    ('l2_l3_GB_s', 'L2-L3 bandwidth, GB/s (lower is better)', False, '.3f'),
    ('dram_GB_s', 'DRAM bandwidth, GB/s (lower is better)', False, '.3f'),
]


def short_name(name):
    return name.removeprefix('benchbase-').replace('.no_security_features', '')


def load(root):
    manifest = json.loads((root / 'manifest.json').read_text())
    status = json.loads((root / 'status.json').read_text())
    assert status['completed'] == status['total'] == manifest['runs']
    assert status['failed'] == 0 and manifest['workload'] == 'all'
    data = []
    for name in manifest['workloads']:
        directory = root / 'analysis' / name
        accepted = json.loads((directory / 'acceptance.json').read_text())
        assert accepted['validation']['passed']
        assert not accepted['residual_runner_or_gem5_processes']
        with (directory / 'metrics.csv').open() as stream:
            rows = [r for r in csv.DictReader(stream) if r['configuration'] != 'online']
        assert len(rows) == 15
        chosen = accepted['learned_best']
        chosen = (int(chosen['sets']), int(chosen['ways']))
        indexed = {(int(r['sets']), int(r['ways'])): r for r in rows}
        assert set(indexed) == {(s, w) for s in (64, 128, 256, 512, 1024)
                                for w in (6, 12, 18)}
        data.append((name, indexed, chosen))
    return data


def panel(fig, ax, indexed, chosen, metric, title=None):
    key, description, higher, fmt = metric
    sets, ways = [64, 128, 256, 512, 1024], [6, 12, 18]
    values = np.array([[float(indexed[s, w][key]) for w in ways] for s in sets])
    assert np.isfinite(values).all()
    low, high = values.min(), values.max()
    if low == high:
        low -= .0001; high += .0001
    norm = Normalize(low, high)
    cmap = plt.get_cmap('YlGnBu' if higher else 'YlGnBu_r')
    im = ax.imshow(values, cmap=cmap, norm=norm, aspect='auto')
    optimum = np.max(values) if higher else np.min(values)
    for i, s in enumerate(sets):
        for j, w in enumerate(ways):
            rgb = cmap(norm(values[i, j]))[:3]
            luminance = sum(c * weight for c, weight in zip(rgb, (.2126, .7152, .0722)))
            ax.text(j, i, format(values[i, j], fmt), ha='center', va='center',
                    fontsize=10, color='white' if luminance < .47 else '#101010')
            if values[i, j] == optimum:
                ax.plot(j - .33, i - .27, '*', ms=11, color='#e64b35',
                        markeredgecolor='white', markeredgewidth=.5)
            if (s, w) == chosen:
                ax.add_patch(Rectangle((j - .46, i - .46), .92, .92,
                                       fill=False, edgecolor='#00c8ff', lw=3))
    ax.set_xticks(range(3), ways)
    ax.set_yticks(range(5), sets)
    ax.set_xlabel('Ways'); ax.set_ylabel('Sets')
    ax.set_title(title or description, fontsize=11)
    ax.set_xticks(np.arange(-.5, 3, 1), minor=True)
    ax.set_yticks(np.arange(-.5, 5, 1), minor=True)
    ax.grid(which='minor', color='white', lw=1)
    ax.tick_params(which='minor', bottom=False, left=False)
    fig.colorbar(im, ax=ax, fraction=.045, pad=.03)


def legend(fig):
    fig.legend(handles=[
        Line2D([], [], marker='*', linestyle='', color='#e64b35', markersize=12,
               label='Best fixed configuration for this panel metric'),
        Patch(facecolor='none', edgecolor='#00c8ff', linewidth=3,
              label='Final DUCB-selected configuration (fixed-run metrics shown)'),
    ], loc='lower center', ncol=2, frameon=False, bbox_to_anchor=(.5, .005))


def save(fig, path):
    for extension in ('png', 'pdf'):
        fig.savefig(str(path) + '.' + extension, dpi=180, bbox_inches='tight')
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    data = load(args.experiment.resolve())
    args.out.mkdir(parents=True, exist_ok=False)
    plt.rcParams.update({'font.family': 'DejaVu Sans', 'axes.spines.top': False,
                         'axes.spines.right': False})
    csv_rows = []
    for name, indexed, chosen in data:
        fig, axes = plt.subplots(2, 3, figsize=(16, 10))
        for ax, metric in zip(axes.flat, METRICS):
            panel(fig, ax, indexed, chosen, metric)
        fig.suptitle(f'{short_name(name)}: all 15 fixed H2DV configurations\n'
                     '10M warmup + 100M ROI; bandwidth hard penalty disabled; '
                     'each panel has its own color scale', fontsize=14)
        fig.subplots_adjust(left=.06, right=.97, top=.87, bottom=.12, hspace=.35, wspace=.35)
        legend(fig)
        save(fig, args.out / name)
        for (s, w), source in sorted(indexed.items()):
            csv_rows.append(dict(workload=name, sets=s, ways=w,
                ducb_selected=(s, w) == chosen,
                **{key: float(source[key]) for key, *_ in METRICS}))
    for metric in METRICS[:2]:
        fig, axes = plt.subplots(3, 4, figsize=(19, 16))
        for ax, (name, indexed, chosen) in zip(axes.flat, data):
            panel(fig, ax, indexed, chosen, metric, short_name(name))
        for ax in list(axes.flat)[len(data):]: ax.set_visible(False)
        fig.suptitle(metric[1] + '\nAll values are from fixed runs; '
                     'each workload has its own color scale', fontsize=16)
        fig.subplots_adjust(left=.05, right=.97, top=.93, bottom=.08, hspace=.35, wspace=.42)
        legend(fig)
        save(fig, args.out / ('all-workloads-' + metric[0]))
    with (args.out / 'configuration-metrics.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(csv_rows[0]))
        writer.writeheader(); writer.writerows(csv_rows)
    print(f'Generated {len(data)} workload plots, 2 overview plots, PNG/PDF and {len(csv_rows)} CSV rows')


if __name__ == '__main__':
    main()
