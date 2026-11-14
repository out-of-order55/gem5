#!/usr/bin/env python3
"""Decompose accepted H2DV rewards on the recorded trajectory.

Zero-bandwidth rankings reuse the same sampled windows and discounted counts.
They do not simulate actions or observations under a changed online policy.
"""
import argparse
import csv
import json
from pathlib import Path

import numpy as np

LABELS = [f'S{s}W{w}' for s in (64, 128, 256, 512, 1024) for w in (6, 12, 18)]
COMPONENTS = ['fec_contribution', 'l2_contribution', 'bw23_contribution', 'dram_contribution']


def read_csv(path):
    with path.open() as stream:
        return list(csv.DictReader(stream))


def contributions(values, reference, scale):
    result = np.zeros_like(values)
    result[:, :2] = np.clip((reference[:2] - values[:, :2]) / scale, -1, 1)
    for j in (2, 3):
        if reference[j] > 0:
            result[:, j] = np.clip(1 - values[:, j] / reference[j], -1, 1)
    return result * [.35, .25, .20, .20]


def write_csv(path, rows):
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader(); writer.writerows(rows)


def analyze(root):
    manifest = json.loads((root / 'manifest.json').read_text())
    summary_rows, arm_rows, fixed_rows, window_rows = [], [], [], []
    for name in manifest['workloads']:
        analysis = root / 'analysis' / name
        accepted = json.loads((analysis / 'acceptance.json').read_text())
        assert accepted['validation']['passed'] and not accepted['validation']['bandwidth_penalty']
        reference = json.loads((root / name / 'reference.json').read_text())
        ref, scale = np.array(reference['metrics']), np.array(reference['mpki_scale'])
        run = Path(accepted['online']['run'])
        config = json.loads((run / 'config.json').read_text())['board']
        assert not config['h2dv_bandit']['bandwidth_penalty']
        assert config['processor']['cores'][1]['core']['clk_domain'] == config['clk_domain']['path']
        clock = config['clk_domain']['clock'][0]
        gamma, exploration = config['h2dv_bandit']['gamma'], config['h2dv_bandit']['exploration']
        rows = read_csv(run / 'h2dv-windows.csv')
        assert len(rows) == accepted['total_windows'] and all(int(r['valid']) for r in rows)
        values = np.array([[float(r[k]) for k in ('fec_mpki', 'l2_mpki',
            'l2_l3_bytes_per_tick', 'dram_bytes_per_tick')] for r in rows])
        components = contributions(values, ref, scale)
        assert np.allclose(components.sum(axis=1), [float(r['reward']) for r in rows],
                           atol=1e-12, rtol=0)
        counts, means, last, samples = np.zeros(15), np.zeros((15, 4)), np.zeros(15, int), np.zeros(15, int)
        frozen_decision_changes = 0
        for i, row in enumerate(rows):
            arm = int(row['arm'])
            counts *= gamma; counts[arm] += 1
            means[arm] += (components[i] - means[arm]) / counts[arm]
            last[arm] = i + 1; samples[arm] += 1
            if np.all(samples):
                bonus = exploration * np.sqrt(np.log(max(1, sum(counts))) / np.maximum(1e-12, counts))
                assert int(np.argmax(means.sum(axis=1) + bonus)) == int(row['next_arm'])
                frozen_decision_changes += int(np.argmax(means[:, :2].sum(axis=1) + bonus)) != int(row['next_arm'])
            window_rows.append(dict(workload=name, window=int(row['window']), configuration=LABELS[arm],
                **dict(zip(COMPONENTS, components[i])), original_reward=components[i].sum(),
                reward_without_bandwidth=components[i, :2].sum()))
        saved = json.loads((run / 'h2dv-summary.json').read_text())['arms']
        assert np.allclose(means.sum(axis=1), [a['mean'] for a in saved], atol=1e-12, rtol=0)
        actual = int(np.argmax(means.sum(axis=1)))
        no_bw = int(np.argmax(means[:, :2].sum(axis=1)))
        for arm in range(15):
            arm_rows.append(dict(workload=name, configuration=LABELS[arm], samples=int(samples[arm]),
                discounted_count=counts[arm], windows_since_last_sample=int(len(rows) - last[arm]),
                **dict(zip(COMPONENTS, means[arm])), original_mean=means[arm].sum(),
                mean_without_bandwidth=means[arm, :2].sum(), original_selected=arm == actual,
                frozen_history_no_bw_selected=arm == no_bw))
        fixed = [r for r in read_csv(analysis / 'metrics.csv') if r['configuration'] != 'online']
        assert [r['configuration'] for r in fixed] == LABELS
        fixed_values = np.array([[float(r[k]) for k in ('fec_mpki', 'l2_mpki',
            'l2_l3_GB_s', 'dram_GB_s')] for r in fixed])
        freq = reference['raw']['sim_freq']
        fixed_values[:, 2:] *= 1e9 / freq
        fixed_components = contributions(fixed_values, ref, scale)
        assert np.allclose(fixed_components.sum(axis=1), [float(r['roi_reward']) for r in fixed], atol=1e-12, rtol=0)
        for arm in range(15):
            fixed_rows.append(dict(workload=name, configuration=LABELS[arm],
                **dict(zip(COMPONENTS, fixed_components[arm])), original_reward=fixed_components[arm].sum(),
                reward_without_bandwidth=fixed_components[arm, :2].sum()))
        ratios = values[:, 2:] / ref[2:]
        ticks = np.array([float(r['end_tick']) - float(r['start_tick']) for r in rows])
        cycles = np.array([float(r['cpu_cycles']) for r in rows])
        l2_per_instruction = np.array([float(r['l2_misses']) / float(r['instructions']) for r in rows])
        bytes_per_instruction = np.array([float(r['l2_l3_bytes']) / float(r['instructions']) for r in rows])
        item = dict(workload=name, windows=len(rows), original_selected=LABELS[actual],
            frozen_history_no_bw_selected=LABELS[no_bw],
            fixed_original_best=LABELS[int(np.argmax(fixed_components.sum(axis=1)))],
            fixed_no_bw_best=LABELS[int(np.argmax(fixed_components[:, :2].sum(axis=1)))],
            frozen_history_decision_changes=frozen_decision_changes,
            frozen_history_decisions_checked=len(rows) - 14,
            bw23_median_ratio=float(np.median(ratios[:, 0])), dram_median_ratio=float(np.median(ratios[:, 1])),
            bw23_arithmetic_mean_ratio=float(np.mean(ratios[:, 0])),
            bw23_time_weighted_mean_ratio=float(np.average(ratios[:, 0], weights=ticks)),
            dram_arithmetic_mean_ratio=float(np.mean(ratios[:, 1])),
            dram_time_weighted_mean_ratio=float(np.average(ratios[:, 1], weights=ticks)),
            bw23_negative_saturation_pct=float(100 * np.mean(ratios[:, 0] >= 2)),
            dram_negative_saturation_pct=float(100 * np.mean(ratios[:, 1] >= 2)),
            fec_negative_saturation_pct=float(100 * np.mean(values[:, 0] >= ref[0] + scale[0])),
            bandwidth_correlation=float(np.corrcoef(values[:, 2], values[:, 3])[0, 1]),
            l2_miss_to_bytes_per_instruction_correlation=float(np.corrcoef(l2_per_instruction, bytes_per_instruction)[0, 1]),
            max_to_median_window_duration=float(max(ticks) / np.median(ticks)),
            fixed_elapsed_to_cpu_time=reference['raw']['ticks'] / (reference['raw']['cpu_cycles'] * clock),
            window_median_elapsed_to_cpu_time=float(np.median(ticks / (cycles * clock))))
        for j, key in enumerate(COMPONENTS): item['window_average_' + key] = float(components[:, j].mean())
        summary_rows.append(item)
    return summary_rows, arm_rows, fixed_rows, window_rows


def plot(out, rows):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    names = [r['workload'].removeprefix('benchbase-').replace('.no_security_features', '') for r in rows]
    x = np.arange(len(rows))
    fig, axes = plt.subplots(2, 2, figsize=(17, 10), constrained_layout=True)
    for ax, keys, title, ylabel, log in [
        (axes[0, 0], ('bw23_median_ratio', 'dram_median_ratio'), 'Median short-window bandwidth / whole-ROI reference', 'Ratio', True),
        (axes[0, 1], ('bw23_negative_saturation_pct', 'dram_negative_saturation_pct'), 'Bandwidth reward stuck at its negative limit', 'Windows (%)', False),
        (axes[1, 0], ('fixed_elapsed_to_cpu_time', 'window_median_elapsed_to_cpu_time'), 'Elapsed simulation time / counted CPU-cycle time', 'Ratio', True)]:
        labels = ('L2-L3', 'DRAM') if ax is not axes[1, 0] else ('Fixed reference ROI', 'Online window median')
        for offset, key, label in zip((-.19, .19), keys, labels):
            ax.bar(x + offset, [r[key] for r in rows], .38, label=label)
        if log: ax.set_yscale('log')
        ax.set_xticks(x, names, rotation=45, ha='right'); ax.set_title(title); ax.set_ylabel(ylabel); ax.legend()
    ax = axes[1, 1]
    positive, negative = np.zeros(len(rows)), np.zeros(len(rows))
    for key, label in zip(COMPONENTS, ('FEC', 'L2', 'L2-L3 BW', 'DRAM BW')):
        v = np.array([r['window_average_' + key] for r in rows])
        ax.bar(x, v, bottom=np.where(v >= 0, positive, negative), label=label)
        positive += np.maximum(v, 0); negative += np.minimum(v, 0)
    ax.set_xticks(x, names, rotation=45, ha='right'); ax.set_title('Mean component contributions on the recorded online windows')
    ax.set_ylabel('Reward contribution'); ax.axhline(0, color='black', lw=.6); ax.legend(ncol=2)
    for extension in ('png', 'pdf'): fig.savefig(out / ('bandwidth-diagnosis.' + extension), dpi=180)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    summaries, arms, fixed, windows = analyze(args.experiment.resolve())
    args.out.mkdir(parents=True, exist_ok=False)
    for filename, rows in [('workload-summary.csv', summaries), ('arm-components.csv', arms),
                           ('fixed-components.csv', fixed), ('window-components.csv', windows)]:
        write_csv(args.out / filename, rows)
    plot(args.out, summaries)
    print(json.dumps(summaries, indent=2))


if __name__ == '__main__': main()
