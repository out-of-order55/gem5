#!/usr/bin/env python3
"""Plot a frozen functional fixed-configuration reference and its GeoMeans."""
import argparse
import csv
import json
import math
from pathlib import Path
import re


def records(path):
    with path.open(newline='') as stream:
        return list(csv.DictReader(stream))


def write_csv(path, rows):
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def geomean(values):
    values = list(values)
    assert values and all(v > 0 for v in values)
    return math.exp(sum(map(math.log, values)) / len(values))


def label(name):
    text = name.split('-', 1)[1]
    return text.upper() if text in ('tatp', 'tpcc', 'ycsb', 'http') else text.capitalize()


def plot(archive, out):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    import numpy as np

    points = records(archive / 'fixed-configurations.csv')
    summary = records(archive / 'workload-summary.csv')
    names = [r['workload'] for r in summary]
    assert len(points) == len(names) * 31
    out.mkdir(parents=True, exist_ok=False)
    expanded, best, geometry_geo = [], [], []
    for name in names:
        group = [r for r in points if r['workload'] == name]
        assert len(group) == len({r['configuration'] for r in group}) == 31
        for row in group:
            match = re.fullmatch(r'S(\d+)W(\d+)', row['configuration'])
            sets, ways = map(int, match.groups()) if match else (0, 0)
            full, tail = divmod(ways, 6)
            size = (sets * full + (sets * tail + 5) // 6) * 64
            expanded.append(dict(workload=name, configuration=row['configuration'],
                sets=sets, ways=ways, backing_bytes=size, backing_KiB=size / 1024,
                ipc=float(row['ipc']), speedup_vs_pdip=float(row['speedup_vs_pdip']),
                speedup_vs_fdip=float(row['speedup_vs_fdip']),
                ipc_change_pct=(float(row['speedup_vs_pdip']) - 1) * 100))
        best.append(max(expanded[-31:], key=lambda r: r['ipc']))
    for config in dict.fromkeys(r['configuration'] for r in expanded):
        group = [r for r in expanded if r['configuration'] == config]
        assert len(group) == len(names)
        ratio = geomean(r['speedup_vs_pdip'] for r in group)
        geometry_geo.append(dict(configuration=config, backing_KiB=group[0]['backing_KiB'],
            ways=group[0]['ways'], speedup_vs_pdip=ratio, ipc_change_pct=(ratio - 1) * 100))
    metrics = [dict(comparison='Base PDIP / Base FDIP',
                    speedup=geomean(float(r['pdip_ipc']) / float(r['fdip_ipc']) for r in summary)),
               dict(comparison='Per-workload best / Base PDIP',
                    speedup=geomean(r['speedup_vs_pdip'] for r in best)),
               dict(comparison='Per-workload best / Base FDIP',
                    speedup=geomean(r['speedup_vs_fdip'] for r in best))]
    for row in metrics:
        row['gain_pct'] = (row['speedup'] - 1) * 100
        row['workloads'] = len(names)
    write_csv(out / 'all-fixed-points.csv', expanded)
    write_csv(out / 'best-per-workload.csv', best)
    write_csv(out / 'geomean-per-configuration.csv', geometry_geo)
    write_csv(out / 'geomean-summary.csv', metrics)
    plt.rcParams.update({'font.size': 10, 'axes.spines.top': False,
                         'axes.spines.right': False, 'pdf.fonttype': 42})
    colors = dict(zip((4, 6, 8, 12, 16, 18),
                      ('#4477AA', '#228833', '#66CCEE', '#AA3377', '#CCBB44', '#EE6677')))
    ncols = 4
    nrows = math.ceil((len(names) + 3) / ncols)
    fig, axes = plt.subplots(nrows, ncols, figsize=(21, nrows * 3.65), layout='constrained')

    def panel(ax, group, winner):
        for ways, color in colors.items():
            pts = [r for r in group if r['ways'] == ways]
            ax.scatter([r['backing_KiB'] for r in pts], [r['ipc_change_pct'] for r in pts],
                       color=color, s=32, alpha=.88)
        local = next(r for r in group if r['configuration'] == 'L1-only')
        ax.scatter([0], [local['ipc_change_pct']], marker='x', color='#666666', s=48)
        ax.scatter([winner['backing_KiB']], [winner['ipc_change_pct']],
                   marker='*', s=200, color='#111111', zorder=5)
        ax.set_xscale('symlog', base=2, linthresh=4)
        ax.set_xticks([0, 8, 32, 128], ['0', '8', '32', '128'])
        ax.axhline(0, color='#555555', linewidth=.7, linestyle='--')
        ax.grid(alpha=.15)
        ax.margins(y=.20)
        ax.set_xlabel('Backing reservation (KiB)')
        ax.set_ylabel('IPC change vs Base PDIP (%)')

    for ax, name, winner in zip(axes.flat, names, best):
        panel(ax, [r for r in expanded if r['workload'] == name], winner)
        ax.set_title(f"{label(name)} | best {winner['configuration']}\n"
                     f"{winner['backing_KiB']:.2f} KiB, {winner['ipc_change_pct']:+.3f}%", fontsize=11)
        if name == 'dacapo-lusearch':
            ax.text(.03, .03, 'Execution-phase mismatch; descriptive IPC',
                    transform=ax.transAxes, fontsize=8, color='#a33b28')
    geo_ax = axes.flat[len(names)]
    winner = max(geometry_geo, key=lambda r: r['speedup_vs_pdip'])
    panel(geo_ax, geometry_geo, winner)
    geo_ax.set_title(f"GeoMean | one geometry for {len(names)} workloads\n"
                     f"best {winner['configuration']}, {winner['ipc_change_pct']:+.3f}%", fontsize=11)
    legend_ax = axes.flat[len(names) + 1]
    legend_ax.axis('off')
    handles = [Line2D([0], [0], marker='o', linestyle='', color=c,
                      label=f'W{w} (5 sets choices)') for w, c in colors.items()]
    handles += [Line2D([0], [0], marker='*', linestyle='', color='black', markersize=13,
                       label='Best measured point'),
                Line2D([0], [0], marker='x', linestyle='', color='#666666', label='L1-only')]
    legend_ax.legend(handles=handles, loc='upper left', frameon=False, fontsize=10)
    notes = axes.flat[len(names) + 2]
    notes.axis('off')
    notes.text(.02, .98,
        f"Completed {len(names)}-workload functional subset\n"
        f"31 fixed configurations each; {len(points)} points\n"
        "Local table: 256 entries / 8 ways\n"
        "10M warmup / 100M core1 instructions\n"
        "Panel y-axis scales differ\n\n"
        f"Per-workload best GeoMean vs PDIP:\n{metrics[1]['gain_pct']:+.3f}%\n"
        f"Per-workload best GeoMean vs FDIP:\n{metrics[2]['gain_pct']:+.3f}%\n\n"
        "Offline best, not an online controller.\n"
        "Java scheduling/phase effects retained.\n"
        "Hyadapt / TPCH not included.", va='top', fontsize=10, linespacing=1.45)
    for ax in list(axes.flat)[len(names) + 3:]:
        ax.axis('off')
    fig.suptitle(f'Functional workload capacity sensitivity | {len(points)} accepted fixed measurements',
                 fontsize=21, weight='bold')
    for ext in ('png', 'pdf'):
        fig.savefig(out / f'per-workload-capacity-sensitivity.{ext}', dpi=170)
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(9, 4.4), layout='constrained')
    bars = ax.bar(np.arange(3), [r['gain_pct'] for r in metrics],
                  color=['#4477AA', '#228833', '#66CCEE'], width=.6)
    ax.bar_label(bars, fmt='%+.3f%%', padding=5)
    ax.set_xticks(np.arange(3), [r['comparison'].replace(' / ', '\nvs ') for r in metrics])
    ax.set_ylabel('IPC GeoMean change (%)')
    ax.set_ylim(0, max(r['gain_pct'] for r in metrics) * 1.22)
    ax.set_title(f'Completed {len(names)}-workload functional subset | measured IPC')
    ax.grid(axis='y', alpha=.18)
    ax.set_axisbelow(True)
    fig.supxlabel('Offline per-workload best; phase/scheduling caveats retained.', fontsize=9)
    for ext in ('png', 'pdf'):
        fig.savefig(out / f'geomean-summary.{ext}', dpi=180)
    plt.close(fig)
    (out / 'plot-validation.json').write_text(json.dumps(dict(passed=True, workloads=len(names),
        fixed_points=len(points), geomeans=metrics, per_geometry_geomean_points=len(geometry_geo),
        source_archive=str(archive.resolve())), indent=2) + '\n')
    return metrics


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(plot(args.archive, args.out), indent=2))
