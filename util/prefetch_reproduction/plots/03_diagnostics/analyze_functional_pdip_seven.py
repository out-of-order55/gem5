#!/usr/bin/env python3
"""Validate and summarize the seven-arm functional PDIP experiment."""
import argparse
import csv
import json
import math
from pathlib import Path


ARMS = ('fdip', 'pdip', 'direct', 'hier', 'hbe', 'hbe-extra-old',
        'hbe-extra-shared')
NAMES = {
    'pdip': 'PDIP', 'direct': 'PDIP direct virtualization',
    'hier': 'PDIP hierarchical virtualization', 'hbe': 'HBE',
    'hbe-extra-old': 'HBE + extra, target encode',
    'hbe-extra-shared': 'HBE + extra, shared-base encode',
}


def blocks(path):
    result, current = [], None
    for line in path.read_text(errors='replace').splitlines():
        if 'Begin Simulation Statistics' in line:
            current = {}
        elif 'End Simulation Statistics' in line:
            if current is not None:
                result.append(current)
            current = None
        elif current is not None:
            fields = line.split()
            if len(fields) >= 2:
                try:
                    current[fields[0]] = float(fields[1])
                except ValueError:
                    pass
    return result


def pdip_object(config):
    prefetchers = config['board']['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers']
    return next((p for p in prefetchers
                 if p.get('type') == 'PriorityDirectedPrefetcher'), None)


def check_arm(arm, config):
    p = pdip_object(config)
    if arm == 'fdip':
        if p and p.get('enabled'):
            raise ValueError('FDIP arm unexpectedly has enabled PDIP')
        return
    if p is None or not p.get('enabled'):
        raise ValueError('enabled PDIP object missing')
    expected = {
        'pdip': (False, False, False, 0, 0, False, True, 512, 44 * 1024),
        'direct': (True, False, False, 0, 0, False, True, 0, 44 * 1024),
        'hier': (True, False, False, 0, 0, False, True, 512, 44 * 1024),
        'hbe': (True, True, False, 2, 0, True, False, 512, 40 * 1024),
        'hbe-extra-old': (True, True, False, 2, 64, True, False, 512, 40 * 1024),
        'hbe-extra-shared': (True, True, True, 0, 64, True, False, 512, 40 * 1024),
    }[arm]
    actual = (bool(p['source_virtualization']), bool(p['source_relative_target_encoding']),
              bool(p['shared_base_target_encoding']), int(p['target_encoding_confidence_bits']),
              int(p['overflow_extra_entries']), bool(p['buffered_trigger_training']),
              bool(p['event_trigger_training']), int(p['local_entries']), int(p['backing_size']))
    if actual != expected:
        raise ValueError(f'PDIP config mismatch: actual={actual}, expected={expected}')
    if int(p['table_sets']) != 512 or int(p['table_assoc']) != 8:
        raise ValueError('PDIP table geometry mismatch')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    settings = json.loads((root / 'settings.json').read_text())
    arms, workloads = settings['arms'], settings['workloads']
    if tuple(arms) != ARMS or len(workloads) != 13 or settings['expected'] != 91:
        raise ValueError('unexpected arm/workload scope')
    if settings['warmup_insts'] != 10_000_000 or settings['measurement_insts'] != 100_000_000:
        raise ValueError('unexpected measurement interval')
    run_status = json.loads((root / 'run-status.json').read_text())
    if run_status['state'] != 'complete':
        raise ValueError('top-level runner not complete')

    rows = []
    for workload in workloads:
        row = {'workload': workload}
        for arm in arms:
            run = root / arm / workload / ('fdip' if arm == 'fdip' else 'pdip') / 'simpoint-0'
            status_path, log_path = run / 'exit-status.json', run / 'gem5.log'
            config_path, stats_path = run / 'config.json', run / 'stats.txt'
            for path in (status_path, log_path, config_path, stats_path):
                if not path.is_file() or path.stat().st_size == 0:
                    raise ValueError(f'{run}: missing/empty {path.name}')
            status = json.loads(status_path.read_text())
            log = log_path.read_text(errors='replace')
            if status.get('exit_code') != 0 or not status.get('complete'):
                raise ValueError(f'{run}: bad exit status {status}')
            if log.count('end of SimPoint interval') != 1:
                raise ValueError(f'{run}: completion marker count != 1')
            config = json.loads(config_path.read_text())
            check_arm(arm, config)
            core = config['board']['processor']['cores'][1]['core']['path']
            stat_blocks = blocks(stats_path)
            if len(stat_blocks) < 2:
                raise ValueError(f'{run}: expected warmup and ROI stats blocks')
            roi = stat_blocks[-1]
            insts = roi[core + '.thread_0.numInsts']
            if not 100_000_000 <= insts <= 100_000_012:
                raise ValueError(f'{run}: ROI instruction count {insts}')
            row[arm + '_ipc'] = roi[core + '.ipc']
            row[arm + '_roi_instructions'] = int(insts)
        baseline = row['fdip_ipc']
        for arm in arms[1:]:
            ratio = row[arm + '_ipc'] / baseline
            row[arm + '_speedup_vs_fdip'] = ratio
            row[arm + '_improvement_pct'] = (ratio - 1) * 100
        rows.append(row)

    geomeans = {arm: math.exp(sum(math.log(row[arm + '_speedup_vs_fdip'])
                                  for row in rows) / len(rows))
                for arm in arms[1:]}
    out = (args.out or root / 'analysis-speedup').resolve()
    out.mkdir(parents=True, exist_ok=False)
    with (out / 'per-workload-speedup.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    with (out / 'geomean-speedup.csv').open('w', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['arm', 'geomean_ratio_vs_fdip', 'improvement_percent'])
        for arm, ratio in geomeans.items():
            writer.writerow([arm, f'{ratio:.10f}', f'{(ratio-1)*100:.6f}'])

    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    plotted = arms[1:]
    colors = ['#d17b49', '#579283', '#c7a747', '#956c8c', '#6681b4', '#ba6258']
    fig, ax = plt.subplots(figsize=(19, 8))
    x = np.arange(len(workloads) + 1)
    width = .12
    offsets = (np.arange(len(plotted)) - (len(plotted) - 1) / 2) * width
    ax.axvspan(len(workloads) - .48, len(workloads) + .48, color='#eeeeee', zorder=0)
    for i, (arm, color) in enumerate(zip(plotted, colors)):
        vals = [row[arm + '_improvement_pct'] for row in rows]
        vals.append((geomeans[arm] - 1) * 100)
        ax.bar(x + offsets[i], vals, width, label=NAMES[arm], color=color, zorder=2)
    ax.axhline(0, color='#333333', linewidth=.9)
    ax.axvline(len(workloads) - .5, color='#777777', linestyle=':', linewidth=.8)
    ax.set_xticks(x, [w.replace('benchbase-', '').replace('.no_security_features', '')
                      for w in workloads] + ['GeoMean'], rotation=30, ha='right')
    ax.set_ylabel('IPC improvement over FDIP (%)')
    ax.set_title('Functional-checkpoint IPC speedup over FDIP')
    ax.grid(axis='y', alpha=.25, zorder=0)
    ax.legend(frameon=False, ncol=2, loc='upper left')
    fig.tight_layout()
    for suffix in ('.png', '.pdf'):
        fig.savefig(out / ('ipc-speedup' + suffix), dpi=200, bbox_inches='tight')
    plt.close(fig)
    print(f'accepted_points={len(rows) * len(arms)}/91')
    for arm, ratio in geomeans.items():
        print(f'{NAMES[arm]}: {ratio:.8f}x ({(ratio-1)*100:+.4f}%)')
    for row in rows:
        print(row['workload'] + ''.join(
            f" | {NAMES[arm]} {row[arm + '_speedup_vs_fdip']:.4f}x"
            f" ({row[arm + '_improvement_pct']:+.2f}%)" for arm in plotted))
    print('output=' + str(out))


if __name__ == '__main__':
    main()
