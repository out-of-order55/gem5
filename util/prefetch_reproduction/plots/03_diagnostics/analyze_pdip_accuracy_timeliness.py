#!/usr/bin/env python3
"""Compare prefetch accuracy and timeliness in accepted 10M+100M runs."""
import argparse
import csv
import json
import math
from pathlib import Path
from analyze_pdip_virtual_pair import stats_blocks, require

COUNTERS = ['accepted', 'timelyUseful', 'lateUseful', 'unused', 'otherClosed', 'unknown', 'pending']
ARMS = ['fdip', 'pdip', 'virtual-pdip']


def ratios(row):
    useful = row['timelyUseful'] + row['lateUseful']
    row['accuracy_pct'] = 100 * useful / row['accepted'] if row['accepted'] else math.nan
    row['timely_rate_pct'] = 100 * row['timelyUseful'] / useful if useful else math.nan
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--baseline', type=Path, required=True)
    args = parser.parse_args()
    root, baseline = args.root.resolve(), args.baseline.resolve()
    out = root / 'analysis'
    accepted = json.loads((out / 'validation.json').read_text())
    require(accepted['accepted'] == accepted['total'] == 11, 'accept virtual suite first')
    manifest = json.loads((root / 'manifest.json').read_text())
    workloads = [e['workload'] for e in manifest['runs']]
    require(len(workloads) == len(set(workloads)) == 11, 'wrong scope')
    rows = []
    for entry in manifest['runs']:
        for arm in ARMS:
            parent = root if arm == 'virtual-pdip' else baseline
            run = parent / 'formal' / entry['workload'] / arm / ('simpoint-' + str(entry['sid']))
            require((run / 'gem5.log').read_text().count('end of SimPoint interval') == 1, 'missing completion')
            board = json.loads((run / 'config.json').read_text())['board']
            core = board['processor']['cores'][1]['core']['path']
            blocks = stats_blocks(run / 'stats.txt')
            require(len(blocks) >= 2, 'missing warmup/ROI blocks')
            stats = blocks[-1]
            require(abs(stats[core + '.thread_0.numInsts'] - 100000000) <= 100, 'wrong ROI')
            pf = board['cache_hierarchy']['l1icaches'][1]['prefetcher']
            children = pf['prefetchers']
            expected = ['FetchDirectedPrefetcher'] + ([] if arm == 'fdip' else ['PriorityDirectedPrefetcher'])
            require([x['type'] for x in children] == expected, 'wrong prefetchers')
            owners = [('all', pf['path'])] + [('fdip' if x['type'] == 'FetchDirectedPrefetcher' else 'pdip', x['path']) for x in children]
            per_run = {}
            for owner, path in owners:
                prefix = path + '.prefetchMetricsV2.'
                counts = {k: int(stats[prefix + k]) for k in COUNTERS}
                require(counts['accepted'] == sum(counts[k] for k in COUNTERS[1:]), 'lifecycle closure')
                row = ratios(dict(workload=entry['workload'], sid=entry['sid'], arm=arm, owner=owner, **counts,
                                  stats_path=str(run / 'stats.txt'), stat_prefix=prefix))
                for key, emitted in [('accuracy_pct', 'accuracy'), ('timely_rate_pct', 'timelyRate')]:
                    value = row[key] / 100
                    require((math.isnan(value) and math.isnan(stats[prefix + emitted])) or
                            math.isclose(value, stats[prefix + emitted], abs_tol=1e-6), 'emitted formula mismatch')
                rows.append(row)
                per_run[owner] = row
            for key in COUNTERS:
                require(per_run['all'][key] == sum(per_run[o][key] for o in per_run if o != 'all'), 'owner sum mismatch')
    for arm in ARMS:
        for owner in (['all', 'fdip'] if arm == 'fdip' else ['all', 'fdip', 'pdip']):
            group = [r for r in rows if r['arm'] == arm and r['owner'] == owner]
            require(len(group) == 11, 'owner scope mismatch')
            counts = {k: sum(r[k] for r in group) for k in COUNTERS}
            rows.append(ratios(dict(workload='EventWeighted', sid='', arm=arm, owner=owner, **counts, stats_path='', stat_prefix='')))
    with (out / 'accuracy-timeliness.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    lookup = {(r['workload'], r['arm'], r['owner']): r for r in rows}
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    labels = [w.replace('benchbase-', '').replace('.no_security_features', '').replace('.dacapo-new', '').replace('.final', '') for w in workloads] + ['Event weighted']
    tables = []
    for scope in ['primary', 'all']:
        title = 'Predictor owner: FDIP / PDIP / virtual PDIP' if scope == 'primary' else 'Whole scheme: FDIP / FDIP+PDIP / FDIP+virtual PDIP'
        table = ['### ' + title, '', '| Workload | FDIP accuracy | FDIP timely | PDIP accuracy | PDIP timely | Virtual accuracy | Virtual timely |',
                 '| --- | ---: | ---: | ---: | ---: | ---: | ---: |']
        for workload in workloads + ['EventWeighted']:
            values = []
            for arm in ARMS:
                owner = 'all' if scope == 'all' else ('fdip' if arm == 'fdip' else 'pdip')
                row = lookup[workload, arm, owner]
                values.extend(f'{row[k]:.2f}%' for k in ['accuracy_pct', 'timely_rate_pct'])
            table.append('| ' + ' | '.join([workload] + values) + ' |')
        tables.append('\n'.join(table))
        fig, axes = plt.subplots(2, 1, figsize=(13, 8), sharex=True)
        for ax, metric, ylabel in zip(axes, ['accuracy_pct', 'timely_rate_pct'], ['Accuracy (%)', 'Timely / useful (%)']):
            for i, arm in enumerate(ARMS):
                owner = 'all' if scope == 'all' else ('fdip' if arm == 'fdip' else 'pdip')
                values = [lookup[w, arm, owner][metric] for w in workloads + ['EventWeighted']]
                ax.bar([j + (i - 1) * .25 for j in range(12)], values, .25, label=arm)
            ax.set_ylabel(ylabel)
            ax.set_ylim(0, 105)
            ax.grid(axis='y', alpha=.2)
        axes[0].legend()
        axes[1].set_xticks(range(12), labels, rotation=40, ha='right')
        fig.suptitle(title + '\n10M warmup +100M ROI; cross-version binary/PTW/config differences')
        fig.tight_layout()
        for ext in ['png', 'pdf']:
            fig.savefig(out / ('accuracy-timeliness-' + scope + '.' + ext), dpi=160)
        plt.close(fig)
    (out / 'accuracy-timeliness-tables.md').write_text('\n\n'.join(tables) + '\n')
    (out / 'accuracy-timeliness-validation.json').write_text(json.dumps(dict(
        passed=True, rows=len(rows), workloads=11, arms=ARMS,
        accuracy='(timelyUseful+lateUseful)/accepted', timely_rate='timelyUseful/(timelyUseful+lateUseful)',
        checks=['last complete 100M ROI', 'completion marker', 'configured owner', 'outcome closure', 'emitted formula', 'owner sum'],
        aggregation='sum raw counters before division; no GeoMean',
        pending='included in accepted denominator; not classified as unused',
        limits='Same cross-version limitations as IPC. Owner outcomes are attribution, not isolated causal benefit.'
    ), indent=2) + '\n')
    print('\n\n'.join(tables))
    print(f'PASS: 33 ROI blocks, {len(rows)} owner/aggregate rows, closures, formulas and four plots')


if __name__ == '__main__':
    main()
