#!/usr/bin/env python3
"""Compare accepted per-workload fixed optima with the online DUCB trajectory.

Reward ranks use whole-ROI fixed runs; online learning uses discounted windows.
Their difference is descriptive and does not isolate the cost of switching.
"""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path
from h2dv_trace import read_windows


def load_csv(path):
    with path.open() as stream:
        return list(csv.DictReader(stream))


def geometry(row):
    return f"S{row['sets']}W{row['ways']}"


def compare(root):
    manifest = json.loads((root / 'manifest.json').read_text())
    status = json.loads((root / 'status.json').read_text())
    assert status['completed'] == status['total'] == manifest['runs']
    assert status['failed'] == 0 and manifest['workload'] == 'all'
    comparisons, details = [], []
    for name in manifest['workloads']:
        analysis = root / 'analysis' / name
        accepted = json.loads((analysis / 'acceptance.json').read_text())
        assert accepted['validation']['passed']
        assert not accepted['residual_runner_or_gem5_processes']
        metrics = load_csv(analysis / 'metrics.csv')
        fixed = [r for r in metrics if r['configuration'] != 'online']
        assert len(fixed) == 15
        ranked = sorted(fixed, key=lambda r: float(r['roi_reward']), reverse=True)
        by_name = {r['configuration']: r for r in fixed}
        best = ranked[0]
        best_ipc = max(fixed, key=lambda r: float(r['ipc']))
        baseline = by_name[manifest['reference_arm']]
        online = accepted['online']
        arms = load_csv(analysis / 'arm-learning.csv')
        learned = geometry(accepted['learned_best'])
        dominant = geometry(arms[accepted['last100_dominant_arm']])
        windows = read_windows(online['run'])
        assert len(windows) == accepted['total_windows']
        whole_mode, whole_count = Counter(geometry(r) for r in windows).most_common(1)[0]
        row = dict(workload=name, windows=len(windows),
                   reward_best=best['configuration'], reward_best_score=float(best['roi_reward']),
                   learned_best=learned, learned_fixed_rank=ranked.index(by_name[learned]) + 1,
                   learned_fixed_score=float(by_name[learned]['roi_reward']),
                   last100_dominant=dominant, last100_count=accepted['last100_dominant_windows'],
                   last100_fixed_rank=ranked.index(by_name[dominant]) + 1,
                   last100_fixed_score=float(by_name[dominant]['roi_reward']),
                   last100_fixed_reward_gap=float(best['roi_reward']) - float(by_name[dominant]['roi_reward']),
                   full_run_dominant=whole_mode, full_run_dominant_count=whole_count,
                   switched_windows=sum(int(r['switched']) for r in windows),
                   ipc_best=best_ipc['configuration'], ipc_best_value=float(best_ipc['ipc']),
                   reward_best_ipc=float(best['ipc']), reference_ipc=float(baseline['ipc']),
                   online_ipc=online['ipc'], online_roi_reward=online['roi_reward'],
                   online_vs_ipc_best_pct=100 * (online['ipc'] / float(best_ipc['ipc']) - 1),
                   online_vs_reference_pct=100 * (online['ipc'] / float(baseline['ipc']) - 1))
        comparisons.append(row)
        roles = [('reference', baseline), ('reward_best', best), ('ipc_best', best_ipc),
                 ('learned_fixed', by_name[learned]), ('last100_fixed', by_name[dominant]),
                 ('online', online)]
        for role, source in roles:
            details.append(dict(workload=name, role=role, **{
                key: source[key] for key in ('configuration', 'fec_mpki', 'l2_mpki',
                    'l2_l3_GB_s', 'dram_GB_s', 'ipc', 'roi_reward', 'instructions',
                    'cpu_cycles', 'fec_misses', 'l2_misses', 'l2_l3_bytes', 'dram_bytes')}))
    return comparisons, details


def write_csv(path, rows):
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def plot(out, rows):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    labels = [r['workload'].removeprefix('benchbase-').replace('.no_security_features', '')
              for r in rows]
    fig, axes = plt.subplots(1, 2, figsize=(14, 6), constrained_layout=True)
    y = range(len(rows))
    axes[0].barh(y, [r['online_vs_ipc_best_pct'] for r in rows], color='steelblue')
    axes[0].set_yticks(list(y), labels)
    axes[0].set_xlabel('Online whole-ROI IPC change vs best fixed IPC (%)')
    axes[0].axvline(0, color='black', lw=.7)
    axes[0].set_title('Includes all online exploration and transition costs')
    axes[1].barh(y, [r['last100_fixed_rank'] for r in rows], color='darkorange')
    axes[1].set_yticks(list(y), labels)
    axes[1].set_xticks([1, 3, 5, 7, 9, 11, 13, 15])
    axes[1].set_xlim(0, 15.5)
    axes[1].set_xlabel('Whole-ROI fixed reward rank of last-100 dominant arm')
    axes[1].set_title('Rank 1 is best; online and fixed windows differ')
    for ax in axes: ax.invert_yaxis()
    for ext in ('png', 'pdf'):
        fig.savefig(out / ('best-vs-online.' + ext), dpi=180)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    rows, details = compare(args.experiment.resolve())
    args.out.mkdir(parents=True, exist_ok=False)
    write_csv(args.out / 'best-comparison.csv', rows)
    write_csv(args.out / 'selected-metrics.csv', details)
    plot(args.out, rows)
    print(json.dumps(rows, indent=2))


if __name__ == '__main__':
    main()
