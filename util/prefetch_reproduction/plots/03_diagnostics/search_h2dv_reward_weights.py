#!/usr/bin/env python3
"""Search reward weights on fixed recorded histories, without changing policy data.

The primary search fixes L2 at .25 and transfers bandwidth weight to FEC.
The broader sensitivity search permits L2 .10..40 and each bandwidth .00..20.
Both original-objective and reweighted-objective ranks are reported. These are
in-sample diagnostics, not predictions of new online trajectories.
"""
import argparse
import csv
import json
from pathlib import Path

import numpy as np

OLD = np.array([.35, .25, .20, .20])
KEYS = ['fec_contribution', 'l2_contribution', 'bw23_contribution', 'dram_contribution']
LABELS = [f'S{s}W{w}' for s in (64, 128, 256, 512, 1024) for w in (6, 12, 18)]


def read_csv(path):
    with path.open() as stream: return list(csv.DictReader(stream))


def write_csv(path, rows):
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader(); writer.writerows(rows)


def load(root):
    manifest = json.loads((root / 'manifest.json').read_text())
    directory = root / 'analysis/bandwidth-diagnosis-v2'
    online, fixed = read_csv(directory / 'arm-components.csv'), read_csv(directory / 'fixed-components.csv')
    names = manifest['workloads']
    arrays = []
    for source in (online, fixed):
        blocks = []
        for name in names:
            rows = [r for r in source if r['workload'] == name]
            assert [r['configuration'] for r in rows] == LABELS
            blocks.append([[float(r[k]) for k in KEYS] for r in rows])
        arrays.append(np.array(blocks) / OLD)
    for name in names:
        a = json.loads((root / 'analysis' / name / 'acceptance.json').read_text())
        assert a['validation']['passed']
        index = names.index(name)
        assert np.argmax(arrays[0][index] @ OLD) == a['learned_best']['arm']
        assert LABELS[np.argmax(arrays[1][index] @ OLD)] == a['best_fixed']['configuration']
    return names, *arrays


def evaluate(weights, online, fixed):
    scores = np.einsum('naf,kf->kna', online, weights)
    choices = np.argmax(scores, axis=2)
    k, n = np.arange(len(weights))[:, None], np.arange(len(online))[None, :]
    original_scores = fixed @ OLD
    original_selected = original_scores[n, choices]
    original_rank = 1 + (original_scores[None, :, :] > original_selected[:, :, None] + 1e-12).sum(axis=2)
    reweighted = np.einsum('naf,kf->kna', fixed, weights)
    selected = reweighted[k, n, choices]
    new_rank = 1 + (reweighted > selected[:, :, None] + 1e-12).sum(axis=2)
    original_gap = original_scores.max(axis=1)[None, :] - original_selected
    new_gap = reweighted.max(axis=2) - selected
    rows = []
    for i, w in enumerate(weights):
        rows.append(dict(fec_weight=w[0], l2_weight=w[1], bw23_weight=w[2], dram_weight=w[3],
            original_top2_workloads=int((original_rank[i] <= 2).sum()),
            original_mean_rank=float(original_rank[i].mean()),
            original_mean_reward_gap=float(original_gap[i].mean()),
            reweighted_top2_workloads=int((new_rank[i] <= 2).sum()),
            reweighted_mean_rank=float(new_rank[i].mean()),
            reweighted_mean_reward_gap=float(new_gap[i].mean())))
    return rows, choices, original_rank, new_rank


def plot(out, primary_rows):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    bw = [r['bw23_weight'] + r['dram_weight'] for r in primary_rows]
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5), constrained_layout=True)
    for key, label in [('original_top2_workloads', 'Original objective'),
                       ('reweighted_top2_workloads', 'Reweighted objective')]:
        axes[0].plot(bw, [r[key] for r in primary_rows], label=label)
    axes[0].set_ylim(-.2, 11.2); axes[0].set_yticks(range(12))
    axes[0].set_ylabel('Workloads selecting a fixed top-2 arm (of 11)'); axes[0].legend()
    axes[1].plot(bw, [r['original_mean_rank'] for r in primary_rows])
    axes[1].set_ylabel('Mean fixed rank under original objective (lower is better)')
    for ax in axes:
        ax.set_xlabel('Combined bandwidth weight (L2 fixed at .25; FEC = .75 - BW)')
        ax.axvline(.05, color='gray', linestyle='--', lw=.8)
        ax.grid(alpha=.2)
    fig.suptitle('Fixed-history weight search: no new actions or simulator runs')
    for extension in ('png', 'pdf'): fig.savefig(out / ('weight-search.' + extension), dpi=180)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    names, online, fixed = load(args.experiment.resolve())
    primary = np.array([[.75 - b, .25, b / 2, b / 2] for b in np.linspace(0, .4, 801)])
    broad = np.array([[f / 100, l / 100, b / 100, (100 - f - l - b) / 100]
        for f in range(35, 91) for l in range(10, 41) for b in range(21)
        if 0 <= 100 - f - l - b <= 20])
    assert np.allclose(primary.sum(1), 1) and np.allclose(broad.sum(1), 1)
    primary_rows, *_ = evaluate(primary, online, fixed)
    broad_rows, *_ = evaluate(broad, online, fixed)
    candidates = np.array([OLD, [.55, .25, .10, .10], [.65, .25, .05, .05],
                            [.70, .25, .025, .025], [.75, .25, 0, 0]])
    candidate_rows, choices, old_rank, new_rank = evaluate(candidates, online, fixed)
    details, dominated = [], []
    for i, w in enumerate(candidates):
        for n, name in enumerate(names):
            target = int(np.argmax(fixed[n] @ w))
            details.append(dict(workload=name, fec_weight=w[0], l2_weight=w[1], bw23_weight=w[2],
                dram_weight=w[3], fixed_history_selected=LABELS[choices[i, n]],
                original_fixed_rank=int(old_rank[i, n]), reweighted_fixed_rank=int(new_rank[i, n]),
                reweighted_fixed_best=LABELS[target]))
    for n, name in enumerate(names):
        order = np.argsort(-(fixed[n] @ OLD), kind='stable')
        for rank, target in enumerate(order[:2], 1):
            competitors = [j for j in range(15) if np.all(online[n, j] > online[n, target] + 1e-9)]
            dominated.append(dict(workload=name, original_fixed_rank=rank, configuration=LABELS[target],
                strictly_dominated_in_all_four_online_features=bool(competitors),
                dominating_arms=';'.join(LABELS[j] for j in competitors)))
    impossible = [name for name in names if all(r['strictly_dominated_in_all_four_online_features']
        for r in dominated if r['workload'] == name)]
    summary = dict(scope='same recorded windows and discounted counts; in-sample analysis; no new policy rollout',
        primary_candidates=len(primary), broad_candidates=len(broad),
        primary_max_original_top2=max(r['original_top2_workloads'] for r in primary_rows),
        primary_max_reweighted_top2=max(r['reweighted_top2_workloads'] for r in primary_rows),
        broad_max_original_top2=max(r['original_top2_workloads'] for r in broad_rows),
        original_top2_unreachable_with_any_nonnegative_weights_on_recorded_features=impossible,
        candidates=candidate_rows)
    args.out.mkdir(parents=True, exist_ok=False)
    for filename, rows in [('primary-grid.csv', primary_rows), ('broad-grid.csv', broad_rows),
                           ('candidate-workloads.csv', details), ('dominated-targets.csv', dominated)]:
        write_csv(args.out / filename, rows)
    (args.out / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    plot(args.out, primary_rows)
    print(json.dumps(summary, indent=2))


if __name__ == '__main__': main()
