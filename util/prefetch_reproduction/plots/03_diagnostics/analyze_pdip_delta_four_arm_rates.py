#!/usr/bin/env python3
"""Derive per-workload speedup and prefetch quality for the signed-delta matrix."""
import argparse
import csv
import json
import math
from pathlib import Path


ARMS = ('base', 'direct', 'hier', 'hier_buffer_encode')


def ratio(numerator, denominator):
    return 100 * numerator / denominator if denominator else None


OUTCOMES = ('timelyUseful', 'lateUseful', 'unused', 'otherClosed', 'unknown', 'pending')


def raw_roi(run, columns):
    blocks = []
    current = None
    with (run / 'stats.txt').open() as stream:
        for line in stream:
            if 'Begin Simulation Statistics' in line:
                current = {}
            elif 'End Simulation Statistics' in line:
                blocks.append(current)
                current = None
            elif current is not None:
                words = line.split()
                if len(words) >= 2 and words[0] in columns:
                    current[words[0]] = int(words[1])
    if len(blocks) != 2 or set(blocks[-1]) != set(columns):
        raise ValueError(f'expected warmup and complete ROI blocks: {run}')
    return blocks[-1]


def render(rows, summary, out):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt

    workloads = list(dict.fromkeys(row['workload'] for row in rows))
    labels = [w.removeprefix('benchbase-').replace('.no_security_features', '')
              .replace('.dacapo-new', '') for w in workloads]
    metrics = [
        ('speedup_vs_base', 'IPC / Base IPC', False),
        ('pdip_accuracy_pct', 'PDIP accuracy (%)', True),
        ('pdip_timely_rate_pct', 'PDIP timely rate (%)', True),
        ('system_accuracy_pct', 'FDIP + PDIP accuracy (%)', True),
        ('system_timely_rate_pct', 'FDIP + PDIP timely rate (%)', True),
    ]
    fig, axes = plt.subplots(5, 1, figsize=(15, 17), constrained_layout=True)
    for ax, (metric, title, rate) in zip(axes, metrics):
        for index, arm in enumerate(ARMS):
            values = [next(r[metric] for r in rows
                           if r['workload'] == w and r['arm'] == arm) for w in workloads]
            aggregate = summary['arms'][arm]
            values.append(aggregate[metric if rate else 'speedup_geomean'])
            ax.bar([i + (index - 1.5) * .2 for i in range(len(values))],
                   [float('nan') if v is None else v for v in values],
                   width=.2, label=arm)
        ax.set_xticks(range(len(workloads) + 1),
                      labels + ['Pooled counts' if rate else 'GeoMean'], rotation=20)
        ax.set_ylabel(title)
        ax.grid(axis='y', alpha=.2)
        ax.set_axisbelow(True)
        if rate:
            ax.set_ylim(0, 100)
        else:
            ax.axhline(1, color='black', linewidth=.7)
            ax.set_ylim(.85, 1.06)
    axes[0].legend(ncol=4)
    fig.suptitle('Signed-delta34 four-arm matrix: 11 points, 10M warmup / 100M ROI')
    for extension in ('png', 'pdf'):
        fig.savefig(out / f'performance-quality.{extension}', dpi=180)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source-root', type=Path, required=True)
    parser.add_argument('--baseline-csv', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    analysis = args.source_root.resolve() / 'analysis-carryover-v1'
    report = json.loads((analysis / 'validation.json').read_text())
    if report.get('passed') is not True or report.get('completed') != 44:
        raise SystemExit('source matrix has not passed 44/44 analysis')

    baseline_rows = list(csv.DictReader(args.baseline_csv.open()))
    baseline = {(row['workload'], row['sid']): float(row['ipc']) for row in baseline_rows}
    source_rows = list(csv.DictReader((analysis / 'per-workload.csv').open()))
    if len(source_rows) != 44 or {row['arm'] for row in source_rows} != set(ARMS):
        raise SystemExit('expected all 44 rows and four arms')
    if len(baseline) != 11 or len(baseline_rows) != 11:
        raise SystemExit('expected 11 unique workload/SimPoint baseline keys')
    keys = [(r['workload'], r['sid'], r['arm']) for r in source_rows]
    if len(set(keys)) != 44 or set(keys) != {
            (w, sid, arm) for w, sid in baseline for arm in ARMS}:
        raise SystemExit('matrix keys do not match baseline x four arms')
    if args.out.parent.exists():
        raise SystemExit('output directory must not exist; preserve earlier artifacts')

    fields = (
        'workload', 'sid', 'arm', 'instructions', 'ipc', 'base_ipc',
        'speedup_vs_base', 'pdip_accepted', 'pdip_timelyUseful',
        'pdip_lateUseful', 'pdip_accuracy_pct', 'pdip_timely_rate_pct',
        'system_accepted', 'system_timelyUseful', 'system_lateUseful',
        'system_accuracy_pct', 'system_timely_rate_pct',
    )
    rows = []
    for source in source_rows:
        workload = source['workload']
        base_ipc = baseline[(workload, source['sid'])]
        ipc = float(source['ipc'])
        if source['arm'] == 'base' and not math.isclose(ipc, base_ipc, abs_tol=1e-12):
            raise SystemExit(f'base IPC differs from registered PDIP baseline: {workload}')

        run = (args.source_root / 'formal/results' / workload / source['arm'] /
               ('simpoint-' + source['sid']))
        board = json.loads((run / 'config.json').read_text())['board']
        multi = board['cache_hierarchy']['l1icaches'][1]['prefetcher']
        pdip = [p for p in multi['prefetchers'] if
                p['type'] == 'PriorityDirectedPrefetcher']
        if multi['type'] != 'MultiPrefetcher' or len(pdip) != 1:
            raise ValueError(f'wrong prefetcher configuration: {run}')
        cpu = board['processor']['cores'][1]['core']['path']
        columns = {cpu + '.commitStats0.numInsts': 'instructions',
                   cpu + '.numCycles': 'cycles'}
        for owner, obj in (('', pdip[0]), ('all.', multi)):
            for counter in ('accepted',) + OUTCOMES:
                columns[obj['path'] + '.prefetchMetricsV2.' + counter] = owner + counter
        raw = raw_roi(run, columns)
        for key, column in columns.items():
            if raw[key] != int(source[column]):
                raise ValueError(f'raw/CSV mismatch: {run}: {column}')
        if not math.isclose(ipc, int(source['instructions']) / int(source['cycles']),
                            rel_tol=1e-13):
            raise ValueError(f'IPC differs from instructions/cycles: {run}')
        for owner in ('', 'all.'):
            counts = [int(source[owner + c]) for c in ('accepted',) + OUTCOMES]
            if min(counts) < 0 or counts[0] != sum(counts[1:]):
                raise ValueError(f'accepted-outcome closure failed: {run}: {owner}')

        accepted = int(source['accepted'])
        timely = int(source['timelyUseful'])
        late = int(source['lateUseful'])
        useful = timely + late
        all_accepted = int(source['all.accepted'])
        all_timely = int(source['all.timelyUseful'])
        all_late = int(source['all.lateUseful'])
        all_useful = all_timely + all_late
        rows.append({
            'workload': workload, 'sid': source['sid'], 'arm': source['arm'],
            'instructions': source['instructions'], 'ipc': ipc,
            'base_ipc': base_ipc, 'speedup_vs_base': ipc / base_ipc,
            'pdip_accepted': accepted, 'pdip_timelyUseful': timely,
            'pdip_lateUseful': late,
            'pdip_accuracy_pct': ratio(useful, accepted),
            'pdip_timely_rate_pct': ratio(timely, useful),
            'system_accepted': all_accepted,
            'system_timelyUseful': all_timely, 'system_lateUseful': all_late,
            'system_accuracy_pct': ratio(all_useful, all_accepted),
            'system_timely_rate_pct': ratio(all_timely, all_useful),
        })

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    summary = {
        'passed': True,
        'rows': len(rows), 'workloads': len(baseline), 'arms': list(ARMS),
        'baseline_csv': str(args.baseline_csv.resolve()),
        'output': str(args.out.resolve()),
        'accuracy': '(timelyUseful + lateUseful) / accepted',
        'timely_rate': 'timelyUseful / (timelyUseful + lateUseful)',
        'pending': 'retained in accepted denominator; ROI observed/censored rate',
        'owners': ['PDIP child', 'MultiPrefetcher FDIP+PDIP aggregate'],
        'validation': '44 raw ROI IPC/count matches; 88 accepted-outcome closures; baseline keys and IPC matched',
    }
    summary['arms'] = {}
    for arm in ARMS:
        selected = [row for row in rows if row['arm'] == arm]
        aggregate = {'speedup_geomean': math.exp(sum(
            math.log(r['speedup_vs_base']) for r in selected) / len(selected))}
        for owner in ('pdip', 'system'):
            a, t, l = (sum(r[f'{owner}_{c}'] for r in selected)
                       for c in ('accepted', 'timelyUseful', 'lateUseful'))
            aggregate.update({f'{owner}_accepted': a, f'{owner}_timelyUseful': t,
                              f'{owner}_lateUseful': l,
                              f'{owner}_accuracy_pct': ratio(t + l, a),
                              f'{owner}_timely_rate_pct': ratio(t, t + l)})
        summary['arms'][arm] = aggregate
    (args.out.parent / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    render(rows, summary, args.out.parent)
    table = ['| workload | arm | IPC | SpeedUp | PDIP acc % | PDIP timely % | System acc % | System timely % |',
             '|---|---|---:|---:|---:|---:|---:|---:|']
    def display(value, digits):
        return 'N/A' if value is None else f'{value:.{digits}f}'
    for row in rows:
        table.append('| ' + ' | '.join([row['workload'], row['arm'],
            display(row['ipc'], 6), display(row['speedup_vs_base'], 5)] +
            [display(row[k], 2) for k in (
                'pdip_accuracy_pct', 'pdip_timely_rate_pct',
                'system_accuracy_pct', 'system_timely_rate_pct')]) + ' |')
    (args.out.parent / 'per-workload.md').write_text('\n'.join(table) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
