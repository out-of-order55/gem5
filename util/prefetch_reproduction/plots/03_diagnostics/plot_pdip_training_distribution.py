#!/usr/bin/env python3
"""Plot per-workload accepted-training distributions; no performance claims."""
import argparse
import csv
from collections import Counter, defaultdict
from pathlib import Path
import math

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


def summarize(directory):
    groups = defaultdict(lambda: defaultdict(Counter))
    with (directory / 'trigger-target-pairs.csv').open() as stream:
        for row in csv.DictReader(stream):
            groups[(row['workload'], row['simpoint'], row['tier'])][
                int(row['trigger_line_va'])][int(row['target_line_va'])] += int(row['accepted_events'])
    summaries = []
    for (workload, simpoint, tier), triggers in sorted(groups.items()):
        counts = sorted(len(targets) for targets in triggers.values())
        pairs = sum(counts)
        events = sum(sum(targets.values()) for targets in triggers.values())
        oracle_pairs = oracle_events = outside = 0
        for targets in triggers.values():
            keys = sorted(targets)
            outside += keys[-1] - keys[0] >= 8
            oracle_pairs += max(sum(start <= key < start + 8 for key in keys) for start in keys)
            oracle_events += max(sum(targets[key] for key in keys if start <= key < start + 8) for start in keys)
        summaries.append(dict(workload=workload, simpoint=simpoint, tier=tier,
            triggers=len(counts), unique_pairs=pairs, accepted_events=events,
            single_target_triggers=counts.count(1), mean_targets=pairs / len(counts),
            p90_targets=counts[math.ceil(.9 * len(counts)) - 1],
            p99_targets=counts[math.ceil(.99 * len(counts)) - 1], max_targets=max(counts),
            triggers_outside_single_8line_window=outside,
            offline_best_8line_unique_coverage=oracle_pairs / pairs,
            offline_best_8line_event_coverage=oracle_events / events,
            top2_event_coverage=sum(sum(sorted(t.values(), reverse=True)[:2]) for t in triggers.values()) / events))
    return summaries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('analysis_dir', type=Path)
    args = parser.parse_args()
    rows = summarize(args.analysis_dir)
    if not rows:
        parser.error('no accepted training pairs')
    with (args.analysis_dir / 'distribution-summary.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    fig, ax = plt.subplots(figsize=(9, 4.8))
    for row in rows:
        x, y = [], []
        selected = []
        with (args.analysis_dir / 'per-trigger.csv').open() as stream:
            selected = [int(r['distinct_target_lines_va']) for r in csv.DictReader(stream)
                        if (r['workload'], r['simpoint'], r['tier']) == (row['workload'], row['simpoint'], row['tier'])]
        running = 0
        for count, frequency in sorted(Counter(selected).items()):
            running += frequency
            x.append(count)
            y.append(100 * running / len(selected))
        ax.step(x, y, where='post', label=row['workload'] + ' / ' + row['tier'])
    ax.set(xlabel='Distinct target VA lines per trigger', ylabel='Triggers CDF (%)', ylim=(0, 101))
    ax.grid(alpha=.25)
    ax.legend(fontsize=8)
    fig.tight_layout()
    for extension in ('png', 'pdf'):
        fig.savefig(args.analysis_dir / ('target-count-cdf.' + extension), dpi=180)
    plt.close(fig)
    for row in rows:
        print(row)


if __name__ == '__main__':
    main()
