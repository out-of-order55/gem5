#!/usr/bin/env python3
"""Accept a complete matched H2DV validation and plot all four metrics."""
import argparse
import csv
from datetime import datetime
import json
import math
from pathlib import Path
import re
import subprocess
import sys

from h2dv_ducb_metrics import ROOT, digest, read_metrics, reward
from analyze_pdip_e2dv_matched import differences

sys.path.insert(0, str(ROOT / 'util/prefetch_reproduction/plots/05_smoke_setup'))
from validate_h2dv_ducb import validate


def write_csv(path, rows):
    with path.open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)


def residual(root):
    found = []
    root = root.resolve()
    for p in Path('/proc').glob('[0-9]*/cmdline'):
        try:
            argv = p.read_bytes().split(b'\0')
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue
        # Resolve the preserved launch-path symlink after result archiving.
        active = False
        for arg in argv:
            if not arg.startswith(b'--outdir='): continue
            try:
                Path(arg.decode().split('=', 1)[1]).resolve().relative_to(root)
                active = True
            except ValueError:
                pass
        if any(arg.endswith(b'run_h2dv_ducb.py') for arg in argv) and b'--out' in argv:
            index = argv.index(b'--out')
            active |= Path(argv[index + 1].decode()).resolve() == root
        if active: found.append(int(p.parent.name))
    return found


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--experiment', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args(); root = a.experiment.resolve()
    status = json.loads((root / 'status.json').read_text())
    assert not residual(root), 'experiment runner or gem5 processes still running'
    manifest = json.loads((root / 'manifest.json').read_text())
    assert status['completed'] == status['total'] == manifest['runs'] and status['failed'] == 0
    assert digest(root / 'binary/gem5.fast') == manifest['binary_sha256']
    commands = json.loads((root / 'commands.json').read_text())
    if manifest['workload'] == 'all':
        # Each workload has its own reference and independent acceptance gates.
        # Do not publish cross-workload aggregates before every child passes.
        for name in manifest['workloads']:
            subprocess.run([sys.executable, str(Path(__file__).resolve()),
                            '--experiment', str(root / name),
                            '--out', str(a.out.resolve() / name)], check=True)
        print(f"Accepted {len(manifest['workloads'])} workloads independently")
        return
    reference = json.loads((root / 'reference.json').read_text())
    ref = reference['metrics']; scale = reference['mpki_scale']
    result, configs, times = [], {}, []
    for entry in commands:
        run = Path(entry['run'])
        status_path = run / 'exit-status.json'
        e = json.loads(status_path.read_text())
        assert e['complete'] and e['returncode'] == 0
        assert e['argv'] == entry['argv']
        assert Path(entry['argv'][0]).resolve() == (root / 'binary/gem5.fast').resolve()
        measured = read_metrics(run, manifest['warmup_insts'], manifest['measurement_insts'])
        values = measured['metrics']
        row = dict(workload=manifest['workload'], configuration=entry['arm'],
                   sets=entry.get('sets', ''), ways=entry.get('ways', ''),
                   fec_misses=measured['fec_misses'], l2_misses=measured['l2_misses'],
                   fec_mpki=values[0], l2_mpki=values[1],
                   l2_l3_bytes=measured['l2_l3_bytes'], dram_bytes=measured['dram_bytes'],
                   l2_l3_GB_s=values[2] * measured['sim_freq'] / 1e9,
                   dram_GB_s=values[3] * measured['sim_freq'] / 1e9,
                   fec_mpki_change_pct=100 * (values[0] / ref[0] - 1) if ref[0] else None,
                   l2_mpki_change_pct=100 * (values[1] / ref[1] - 1) if ref[1] else None,
                   l2_l3_bw_change_pct=100 * (values[2] / ref[2] - 1) if ref[2] else None,
                   dram_bw_change_pct=100 * (values[3] / ref[3] - 1) if ref[3] else None,
                   bandwidth_feasible=values[2] <= 1.05 * ref[2] and values[3] <= 1.05 * ref[3],
                   roi_reward=reward(values, ref, scale, manifest.get('bandwidth_penalty', True)),
                   instructions=measured['instructions'], cpu_cycles=measured['cpu_cycles'],
                   ipc=measured['ipc'],
                   ticks=measured['ticks'], stats_sha256=measured['stats_sha256'],
                   config_sha256=measured['config_sha256'], run=str(run))
        result.append(row)
        configs[entry['arm']] = json.loads((run / 'config.json').read_text())
        times.append(status_path.stat().st_mtime)
    base = configs[manifest['reference_arm']]
    allowed = re.compile(r'^\.board\.cache_hierarchy\.l1icaches\[1\]\.prefetcher\.prefetchers\[1\]\.(e2dv_sets|e2dv_ways|backing_size)$')
    config_diffs = {}
    for arm, cfg in configs.items():
        diff = differences(base, cfg)
        for path, before, after in diff:
            if arm == 'online' and path == '.board.h2dv_bandit': continue
            if allowed.match(path): continue
            if path == '.board.readfile':
                assert digest(before) == digest(after)
                continue
            raise AssertionError((arm, path, before, after))
        config_diffs[arm] = diff
        # Validate initial geometry and isolation on every core.
        for i, ic in enumerate(cfg['board']['cache_hierarchy']['l1icaches']):
            pf = ic['prefetcher']['prefetchers'][1]
            row = next(r for r in result if r['configuration'] == arm)
            base_pf = base['board']['cache_hierarchy']['l1icaches'][i]['prefetcher']['prefetchers'][1]
            expected = ((row['sets'], row['ways']) if i == 1 and arm != 'online'
                        else (base_pf['e2dv_sets'], base_pf['e2dv_ways']))
            assert (pf['e2dv_sets'], pf['e2dv_ways']) == expected
    online_entry = next(x for x in commands if x['arm'] == 'online')
    validation = validate(Path(online_entry['run']), root / 'reference.json',
                          manifest['warmup_insts'], manifest['measurement_insts'])
    assert validation['bandwidth_penalty'] == manifest.get('bandwidth_penalty', True)
    summary = json.loads((Path(online_entry['run']) / 'h2dv-summary.json').read_text())
    windows = list(csv.DictReader((Path(online_entry['run']) / 'h2dv-windows.csv').open()))
    best_fixed = max((r for r in result if r['configuration'] != 'online'), key=lambda r: r['roi_reward'])
    learned = summary['arms'][summary['best_arm']]
    learned_fixed = next(r for r in result if r['configuration'] == f"S{learned['sets']}W{learned['ways']}")
    last = windows[-100:]
    counts = {i: sum(int(r['arm']) == i for r in last) for i in range(len(summary['arms']))}
    dominant = max(counts, key=counts.get)
    accepted = dict(accepted_at=datetime.now().astimezone().isoformat(),
                    completion_time=datetime.fromtimestamp(max(times)).astimezone().isoformat(),
                    workloads=1, runs_complete=len(commands), runs_total=len(commands), failures=0, retries=0,
                    residual_runner_or_gem5_processes=residual(root), binary_sha256=manifest['binary_sha256'],
                    validation=validation, best_fixed=best_fixed,
                    learned_best=learned, learned_best_fixed_replay=learned_fixed,
                    online=next(r for r in result if r['configuration'] == 'online'),
                    window_mean_reward=sum(float(r['reward']) for r in windows) / len(windows),
                    last100_dominant_arm=dominant, last100_dominant_windows=counts[dominant],
                    total_windows=len(windows), bandwidth_violation_windows=summary['violations'],
                    scope='single workload, one SimPoint, one run per configuration',
                    limitations=['offline measured fixed reference (not autonomous reference acquisition)',
                                 'zero simulated-cycle DUCB arithmetic',
                                 ('window-end bandwidth penalty is not a real-time cap'
                                  if manifest.get('bandwidth_penalty', True) else
                                  'bandwidth hard penalty disabled; weighted bandwidth terms retained'),
                                 'best fixed configuration is not an optimal dynamic sequence'])
    out = a.out.resolve(); out.mkdir(parents=True, exist_ok=True)
    write_csv(out / 'metrics.csv', result)
    write_csv(out / 'arm-learning.csv', summary['arms'])
    (out / 'acceptance.json').write_text(json.dumps(accepted, indent=2) + '\n')
    (out / 'configuration-differences.json').write_text(json.dumps(config_diffs, indent=2) + '\n')
    plot(out, result, windows, summary, manifest)
    print(json.dumps(accepted, indent=2))


def plot(out, result, windows, summary, manifest):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    fixed = [r for r in result if r['configuration'] != 'online']
    sets = sorted({r['sets'] for r in fixed})
    ways = sorted({r['ways'] for r in fixed})
    labels = [f"S{r['sets']}W{r['ways']}" for r in summary['arms']]
    fig, axes = plt.subplots(2, 2, figsize=(13, 8), constrained_layout=True)
    for ax, key, title in zip(axes.flat,
            ['fec_mpki_change_pct', 'l2_mpki_change_pct', 'l2_l3_bw_change_pct', 'dram_bw_change_pct'],
            ['FEC MPKI', 'L2 demand MPKI', 'L2-L3 payload bandwidth', 'DRAM burst bandwidth']):
        image = np.array([r[key] for r in fixed], dtype=float).reshape(len(sets), len(ways))
        limit = max(1, np.nanmax(abs(image)))
        im = ax.imshow(image, cmap='RdBu_r', vmin=-limit, vmax=limit, aspect='auto')
        ax.set_xticks(range(len(ways)), ways); ax.set_yticks(range(len(sets)), sets)
        ax.set_xlabel('Ways'); ax.set_ylabel('Sets'); ax.set_title(title + ' change vs ' + manifest['reference_arm'] + ' (%)')
        for i in range(len(sets)):
            for j in range(len(ways)): ax.text(j, i, f'{image[i,j]:+.2f}', ha='center', va='center', fontsize=9)
        fig.colorbar(im, ax=ax)
    fig.suptitle(manifest['workload'] + f': all {len(fixed)} fixed configurations; lower is better')
    for ext in ['png', 'pdf']: fig.savefig(out / ('four-metrics.' + ext), dpi=180)
    plt.close(fig)
    fig, axes = plt.subplots(3, 1, figsize=(14, 11), constrained_layout=True)
    x = np.array([float(r['end_tick']) for r in windows]); x = (x - x[0]) / 1e12
    axes[0].step(x, [int(r['arm']) for r in windows], where='post', lw=.7)
    axes[0].set_yticks(range(len(labels)), labels, fontsize=7)
    axes[0].set_xlabel('Simulated ROI time (s)'); axes[0].set_title('Online DUCB selected arm')
    means = [r['mean'] for r in summary['arms']]
    axes[1].bar(labels, means); axes[1].tick_params(axis='x', rotation=60)
    axes[1].set_ylabel('Discounted mean reward'); axes[1].set_title('Final learned means (four metrics only)')
    axes[2].bar(labels, [r['roi_reward'] for r in fixed],
                color=['steelblue' if r['bandwidth_feasible'] else 'salmon' for r in fixed])
    axes[2].tick_params(axis='x', rotation=60); axes[2].set_ylabel('Whole-ROI reward')
    axes[2].set_title('Independent fixed configurations; red = bandwidth violation')
    for ext in ['png', 'pdf']: fig.savefig(out / ('selection-and-reward.' + ext), dpi=180)
    plt.close(fig)


if __name__ == '__main__': main()
