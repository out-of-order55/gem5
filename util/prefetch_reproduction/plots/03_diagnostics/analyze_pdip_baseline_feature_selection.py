#!/usr/bin/env python3
"""Baseline-only PDIP configuration selection; grouped, leave-one-workload-out."""

import argparse
import csv
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys

import numpy as np


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_csv(path, rows):
    with path.open('x', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def stats_blocks(text):
    blocks, current = [], None
    for line in text.splitlines():
        if 'Begin Simulation Statistics' in line:
            assert current is None
            current = {}
        elif 'End Simulation Statistics' in line:
            assert current is not None
            blocks.append(current)
            current = None
        elif current is not None:
            fields = line.split()
            if len(fields) >= 2:
                try:
                    current[fields[0]] = float(fields[1])
                except ValueError:
                    pass
    assert current is None and len(blocks) == 2
    return blocks


def read_run(run, evidence, expected_hashes=None):
    for name in ('stats.txt', 'config.json', 'gem5.log'):
        path = run / name
        value = digest(path)
        evidence[str(path)] = value
        if expected_hashes:
            key = {'stats.txt': 'stats_sha256', 'config.json': 'config_sha256',
                   'gem5.log': 'gem5_log_sha256'}[name]
            assert value == expected_hashes[key], str(path)
    status = json.loads((run / 'exit-status.json').read_text())
    assert status['complete'] and status['exit_code'] == 0
    assert not status.get('timed_out') and not status.get('cancelled')
    log = (run / 'gem5.log').read_text(errors='replace')
    assert log.count('end of SimPoint interval') == 1
    assert not any(x in log for x in ('fatal:', 'panic:', 'Traceback'))
    board = json.loads((run / 'config.json').read_text())['board']
    core = board['processor']['cores'][1]['core']['path']
    hierarchy = board['cache_hierarchy']
    assert not hierarchy.get('mmucaches') and not hierarchy.get('mmubuses')
    blocks = stats_blocks((run / 'stats.txt').read_text(errors='replace'))
    for block, expected in zip(blocks, (10_000_000, 100_000_000)):
        assert expected <= block[core + '.thread_0.numInsts'] <= expected + 12
    stats = blocks[-1]
    n = stats[core + '.thread_0.numInsts']
    owner = core.removeprefix('board.')
    l1i = hierarchy['l1icaches'][1]['path']
    l2 = hierarchy['l2caches'][1]['path']
    inst = stats.get(l2 + '.demandMisses::' + owner + '.inst', 0)
    data = stats.get(l2 + '.demandMisses::' + owner + '.data', 0)
    return dict(
        instructions=int(n), ipc=n / stats[core + '.numCycles'],
        l1i_mpki=1000 * stats[l1i + '.demandMisses::' + owner + '.inst'] / n,
        l2_cpu_mpki=1000 * (inst + data) / n,
        l2_inst_mpki=1000 * inst / n, l2_data_mpki=1000 * data / n,
        l2_all_mpki=1000 * stats[l2 + '.demandMisses::total'] / n,
    )


def fit_tree(x, y, depth=2, minimum_leaf=2):
    """Small squared-error tree predicting all candidate utility values jointly."""
    value = y.mean(axis=0)
    parent_loss = float(np.square(y - value).sum())
    node = dict(value=value.tolist(), samples=len(x))
    best = None
    if depth and len(x) >= 2 * minimum_leaf:
        for feature in range(x.shape[1]):
            unique = np.unique(x[:, feature])
            for threshold in (unique[:-1] + unique[1:]) / 2:
                left = x[:, feature] <= threshold
                if min(int(left.sum()), int((~left).sum())) < minimum_leaf:
                    continue
                loss = sum(float(np.square(z - z.mean(axis=0)).sum())
                           for z in (y[left], y[~left]))
                if loss < parent_loss - 1e-12 and (best is None or loss < best[0]):
                    best = (loss, feature, float(threshold), left)
    if best:
        _, feature, threshold, left = best
        node.update(feature=feature, threshold=threshold,
                    left=fit_tree(x[left], y[left], depth - 1, minimum_leaf),
                    right=fit_tree(x[~left], y[~left], depth - 1, minimum_leaf))
    return node


def predict_tree(node, features):
    while 'feature' in node:
        node = node['left'] if features[node['feature']] <= node['threshold'] else node['right']
    return np.asarray(node['value'])


def short(workload):
    return workload.removeprefix('benchbase-').removesuffix(
        '.no_security_features').removesuffix('.dacapo-new').removesuffix('.final')


def label(arm):
    return arm.removeprefix('l2-').replace('k-w', 'K/') + 'w'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sweep-analysis', type=Path, required=True)
    parser.add_argument('--baseline-registry', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    analysis = args.sweep_analysis.resolve()
    out = args.out.resolve()
    assert not out.exists(), 'use a fresh output directory'
    validation = json.loads((analysis / 'validation.json').read_text())
    assert validation['passed'] and validation['complete'] == validation['total'] == 231
    source = analysis / 'per-workload.csv'
    rows = list(csv.DictReader(source.open()))
    workloads = list(dict.fromkeys(r['workload'] for r in rows))
    arms = sorted({r['arm'] for r in rows}, key=lambda a: tuple(
        int(x) for x in a.removeprefix('l2-').replace('k-w', ' ').split()))
    assert len(workloads) == 11 and len(arms) == 21
    by = {(r['workload'], r['arm']): r for r in rows}
    assert len(by) == len(rows) == 231
    registry = json.loads(args.baseline_registry.read_text())
    assert registry['status'] == 'validated'
    base_runs = {r['workload']: r for r in registry['runs']}
    assert set(base_runs) == set(workloads)
    evidence, features, profiles = {}, [], []
    for workload in workloads:
        history = base_runs[workload]
        entry = dict(workload=workload)
        prior = read_run(Path(registry['experiment_root']) / history['path'],
                         evidence, history)
        reference = by[workload, 'l2-40k-w16']
        current = None
        profile = []
        for arm in arms:
            r = by[workload, arm]
            assert int(r['simpoint']) == int(history['sid'])
            stats = read_run(Path(r['run']), evidence)
            assert np.isclose(stats['ipc'], float(r['ipc']), rtol=1e-12)
            profile.append(stats['ipc'] / float(reference['ipc']))
            if arm == 'l2-40k-w16':
                current = stats
        for prefix, values in (('base_pdip', prior), ('hbe_default', current)):
            entry.update({prefix + '_' + k: v for k, v in values.items()})
        peak = int(np.argmax(profile))
        entry.update(oracle_config=arms[peak], oracle_ipc=float(by[workload, arms[peak]]['ipc']),
                     oracle_gain_vs_hbe_default_pct=100 * (profile[peak] - 1))
        features.append(entry)
        profiles.append(profile)
    profiles = np.asarray(profiles)
    assert np.isfinite(profiles).all()
    fixed_index = int(np.argmax(np.log(profiles).mean(axis=0)))
    predictions, summary, trees = [], [], {}
    for feature_source in ('base_pdip', 'hbe_default'):
        raw = np.asarray([[f[feature_source + '_l1i_mpki'],
                           f[feature_source + '_l2_cpu_mpki']] for f in features])
        x = np.log1p(raw)
        for held, workload in enumerate(workloads):
            train = np.asarray([i for i in range(len(workloads)) if i != held])
            assert held not in train and len(train) == 10
            mean, scale = x[train].mean(axis=0), x[train].std(axis=0)
            scale = np.where(scale > 0, scale, 1)
            distances = np.square((x[train] - mean) / scale - (x[held] - mean) / scale).sum(axis=1)
            neighbor = int(train[int(np.argmin(distances))])
            tree = fit_tree(x[train], profiles[train], depth=2, minimum_leaf=2)
            predicted = predict_tree(tree, x[held])
            trees[feature_source + '/' + workload] = tree
            selections = {
                'one_nearest_workload': int(np.argmax(profiles[neighbor])),
                'depth2_utility_tree': int(np.argmax(predicted)),
                'training_best_fixed': int(np.argmax(np.log(profiles[train]).mean(axis=0))),
                'default_40k16': arms.index('l2-40k-w16'),
            }
            for method, selected in selections.items():
                ratio = float(profiles[held, selected])
                oracle = float(profiles[held].max())
                predictions.append(dict(
                    feature_source=feature_source, method=method, workload=workload,
                    training_workloads=10, selected_config=arms[selected],
                    nearest_workload=workloads[neighbor] if method == 'one_nearest_workload' else '',
                    oracle_config=arms[int(np.argmax(profiles[held]))],
                    selected_ratio_vs_hbe_default=ratio,
                    selected_gain_vs_hbe_default_pct=100 * (ratio - 1),
                    loss_vs_oracle_pct=100 * (1 - ratio / oracle),
                    exact_best=selected == int(np.argmax(profiles[held])),
                    within_1pct_of_best=ratio >= .99 * oracle,
                ))
        for method in selections:
            g = [p for p in predictions if p['feature_source'] == feature_source and p['method'] == method]
            assert len(g) == 11
            gm = float(np.exp(np.log([p['selected_ratio_vs_hbe_default'] for p in g]).mean()))
            summary.append(dict(
                feature_source=feature_source, method=method, test_workloads=11,
                geomean_gain_vs_hbe_default_pct=100 * (gm - 1),
                mean_loss_vs_oracle_pct=float(np.mean([p['loss_vs_oracle_pct'] for p in g])),
                worst_loss_vs_oracle_pct=max(p['loss_vs_oracle_pct'] for p in g),
                exact_best=sum(p['exact_best'] for p in g),
                within_1pct_of_best=sum(p['within_1pct_of_best'] for p in g),
            ))
    out.mkdir(parents=True)
    write_csv(out / 'features-and-best-config.csv', features)
    write_csv(out / 'leave-one-workload-out.csv', predictions)
    write_csv(out / 'model-summary.csv', summary)
    (out / 'fold-trees.json').write_text(json.dumps(trees, indent=2) + '\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.colors import ListedColormap, BoundaryNorm
    sizes = [4, 8, 16, 24, 32, 40, 80]
    markers = {4: 'o', 8: 's', 16: '^'}
    cmap = ListedColormap(plt.get_cmap('viridis')(np.linspace(.1, .95, 7)))
    norm = BoundaryNorm(np.arange(-.5, 7.5), 7)
    for source_name in ('base_pdip', 'hbe_default'):
        fig, ax = plt.subplots(figsize=(12, 7), layout='constrained')
        for entry in features:
            r = by[entry['workload'], entry['oracle_config']]
            color = sizes.index(int(r['backing_kib']))
            x = entry[source_name + '_l1i_mpki']
            y = entry[source_name + '_l2_cpu_mpki']
            im = ax.scatter(x, y, c=[color], cmap=cmap, norm=norm,
                            marker=markers[int(r['ways'])], s=160,
                            edgecolors='black', linewidths=.7)
            offsets = {
                'voter': (-65, 40), 'ycsb': (45, 12), 'twitter': (45, -42),
                'tatp': (12, 15), 'sibench': (12, -42), 'tpcc2': (12, -40),
            }
            offset = offsets.get(short(entry['workload']), (10, 12))
            ax.annotate(short(entry['workload']) + '\n' + label(entry['oracle_config']),
                        (x, y), xytext=offset, textcoords='offset points', fontsize=10,
                        arrowprops=dict(arrowstyle='-', color='gray', linewidth=.7),
                        bbox=dict(facecolor='white', edgecolor='none', alpha=.8, pad=1))
        ax.margins(x=.14, y=.15)
        ax.set_xlabel('L1-I CPU demand MPKI')
        ax.set_ylabel('L2 CPU instruction + data demand MPKI (excludes prefetch / PTW)')
        title = 'Archived Base PDIP features' if source_name == 'base_pdip' else 'Same-binary default HBE features (40KiB / 16-way)'
        ax.set_title(title + '\nLabels: measured best of 21 HBE configurations; one fixed SimPoint per workload')
        ax.grid(alpha=.2)
        ax.legend(handles=[Line2D([], [], marker=m, color='none', markerfacecolor='gray',
                                 markeredgecolor='black', markersize=9, label=f'{w}-way')
                           for w, m in markers.items()], loc='upper left')
        fig.colorbar(im, ax=ax, ticks=range(7), label='Measured best backing capacity (KiB)').ax.set_yticklabels(sizes)
        for ext in ('png', 'pdf'):
            fig.savefig(out / (source_name + '-features.' + ext), dpi=180)
        plt.close(fig)
    fig, ax = plt.subplots(figsize=(15, 5), layout='constrained')
    xpos = np.arange(12)
    oracle = profiles.max(axis=1)
    curves = [('Measured best (oracle)', oracle)]
    for method, title in [('training_best_fixed', 'Training-fold best fixed'),
                          ('one_nearest_workload', 'Baseline-only 1NN'),
                          ('depth2_utility_tree', 'Baseline-only depth-2 tree')]:
        values = [p['selected_ratio_vs_hbe_default'] for p in predictions
                  if p['feature_source'] == 'base_pdip' and p['method'] == method]
        curves.append((title, np.asarray(values)))
    for i, (title, values) in enumerate(curves):
        ratios = np.append(values, np.exp(np.log(values).mean()))
        ax.bar(xpos + (i - 1.5) * .2, 100 * (ratios - 1), width=.2, label=title)
    ax.set_xticks(xpos, [short(w) for w in workloads] + ['GeoMean'], rotation=25, ha='right')
    ax.set_ylabel('IPC change vs same-binary HBE 40KiB / 16-way (%)')
    ax.set_title('Leave-one-workload-out: target workload excluded from all training choices\nBaseline features only; same-slice retrospective evaluation, no online deployment validation')
    ax.axhline(0, color='black', linewidth=.7)
    ax.legend(fontsize=9)
    for ext in ('png', 'pdf'):
        fig.savefig(out / ('selection-performance.' + ext), dpi=180)
    plt.close(fig)
    record = dict(
        passed=True, sweep_runs=231, baseline_runs=11, workloads=11, configurations=21,
        completed_at=datetime.now().astimezone().isoformat(),
        experiment_completed_at=validation['completion_time'],
        features=['L1-I CPU demand MPKI', 'L2 CPU instruction+data demand MPKI'],
        feature_transform='log1p; 1NN standardization fitted on training workloads only',
        training='Leave one workload out; 10 training workloads, 1 untouched workload per fold',
        models='Fixed 1NN; fixed depth-2 multioutput utility tree, minimum leaf 2; no hyperparameter search',
        target='21 same-binary HBE IPC ratios vs per-workload HBE 40KiB/16-way',
        oracle_geomean_gain_pct=float(100 * (np.exp(np.log(oracle).mean()) - 1)),
        full_dataset_best_fixed=arms[fixed_index],
        full_dataset_best_fixed_geomean_gain_pct=float(100 * (np.exp(np.log(profiles[:, fixed_index]).mean()) - 1)),
        baseline_version=registry['measurement_version'],
        baseline_binary_sha256=registry['binary_sha256'],
        sweep_binary_sha256=validation['binary_sha256'],
        limitations=[
            'Archived Base PDIP has a different binary and prefetch settings; feature-label transfer is descriptive.',
            'Alternative same-binary features require default HBE enabled, not prefetch-off baseline.',
            'Only 11 workload/SimPoint states; 231 rows are not 231 independent states.',
            'Features and configuration outcomes use the same ROI; no disjoint profiling/test interval validation.',
            'One run per configuration; no repeatability or confidence intervals.',
            'MPKI is not cache capacity sensitivity; active code footprint not available as a validated counter.',
            'Candidate runtime counters and held-out workload labels are never model inputs.',
            'Best point labels reflect measured maxima, not statistically established unique optima.',
        ],
        artifact_sha256=evidence,
        inputs_sha256={str(source): digest(source), str(args.baseline_registry): digest(args.baseline_registry)},
        command=sys.argv, script_sha256=digest(Path(__file__)),
    )
    (out / 'validation.json').write_text(json.dumps(record, indent=2) + '\n')
    print(json.dumps(dict(out=str(out), models=summary,
                          oracle_geomean_gain_pct=record['oracle_geomean_gain_pct'],
                          fixed_best=record['full_dataset_best_fixed'],
                          fixed_best_gain_pct=record['full_dataset_best_fixed_geomean_gain_pct']), indent=2))


if __name__ == '__main__':
    main()
