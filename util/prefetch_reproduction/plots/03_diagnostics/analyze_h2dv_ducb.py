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

from h2dv_ducb_metrics import ROOT, digest, read_metrics, reward, ipc_reward
from h2dv_trace import read_windows, read_summary, connect
from analyze_pdip_e2dv_matched import differences

sys.path.insert(0, str(ROOT / 'util/prefetch_reproduction/plots/05_smoke_setup'))
from validate_h2dv_ducb import validate


def write_csv(path, rows):
    with path.open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)


def compare_variants(out, manifest, variants):
    if manifest.get('reward_mode', 'mpki') == 'ipc':
        return compare_ipc_variants(out, manifest, variants)
    # Compare selected fixed configurations against one common miss-only
    # objective, so changing bandwidth weights does not redefine success.
    names = manifest.get('workloads', [manifest['workload']])
    rows = []
    for name in names:
        reference_fixed = None
        for variant in variants:
            directory = out / variant / name if manifest['workload'] == 'all' else out / variant
            accepted = json.loads((directory / 'acceptance.json').read_text())
            with (directory / 'metrics.csv').open() as stream:
                fixed = {r['configuration']: r['stats_sha256'] for r in csv.DictReader(stream)
                         if r['configuration'] != 'online'}
            if reference_fixed is None: reference_fixed = fixed
            assert fixed == reference_fixed, 'variants must use identical fixed measurements'
            selected = accepted['learned_best_fixed_replay']
            if selected is None:
                selected = dict.fromkeys(['miss_only_reward', 'fec_mpki', 'l2_mpki',
                    'l2_l3_GB_s', 'dram_GB_s', 'ipc'])
                selected['configuration'] = 'L1-only'
            best = accepted['best_fixed_miss_only']
            row = dict(workload=name, variant=variant, reward_weights=variants[variant],
                selected_configuration=selected['configuration'],
                selected_rank_by_miss_only=accepted['learned_fixed_miss_only_rank'],
                selected_miss_only_reward=selected['miss_only_reward'],
                best_miss_only_configuration=best['configuration'],
                best_miss_only_reward=best['miss_only_reward'],
                miss_only_reward_gap=None if selected['miss_only_reward'] is None else best['miss_only_reward'] - selected['miss_only_reward'],
                online_ipc=accepted['online']['ipc'],
                switched_windows=accepted['validation']['switched_windows'],
                retained_windows=accepted['validation']['retained_windows'],
                total_windows=accepted['total_windows'])
            for key in ('step_accesses', 'switch_warmup_accesses', 'gamma', 'exploration'):
                row[key] = accepted['validation'][key]
            for key in ('fec_mpki', 'l2_mpki', 'l2_l3_GB_s', 'dram_GB_s', 'ipc'):
                row['selected_fixed_' + key] = selected[key]
                row['best_fixed_' + key] = best[key]
            rows.append(row)
    write_csv(out / 'selection-comparison.csv', rows)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    if len(variants) > 4:
        fig, axes = plt.subplots(1, 2, figsize=(18, 8), constrained_layout=True)
        for ax, key, title in zip(axes,
                ('selected_rank_by_miss_only', 'miss_only_reward_gap'),
                ('Selected fixed rank (lower is better)', 'Gap to best fixed miss-only reward (lower is better)')):
            values = np.array([[next(r[key] for r in rows if r['workload'] == name and r['variant'] == variant)
                                for name in names] for variant in variants], dtype=float)
            im = ax.imshow(values, aspect='auto', cmap='YlOrRd', vmin=1 if 'rank' in key else 0,
                           vmax=15 if 'rank' in key else None)
            ax.set_xticks(range(len(names)), [n.removeprefix('benchbase-').replace('.no_security_features', '')
                                             for n in names], rotation=45, ha='right')
            ax.set_yticks(range(len(variants)), [v.removeprefix('online-') for v in variants])
            ax.set_title(title)
            for i in range(len(variants)):
                for j in range(len(names)):
                    ax.text(j, i, 'N/A' if np.isnan(values[i,j]) else (f'{values[i,j]:.0f}' if 'rank' in key else f'{values[i,j]:.3f}'),
                            ha='center', va='center', fontsize=7)
            fig.colorbar(im, ax=ax)
        for extension in ('png', 'pdf'): fig.savefig(out / ('selection-comparison.' + extension), dpi=180)
        plt.close(fig)
        return
    fig, ax = plt.subplots(figsize=(14, 5), constrained_layout=True)
    width = .8 / len(variants)
    for i, variant in enumerate(variants):
        ax.bar(np.arange(len(names)) - .4 + width * (i + .5),
               np.array([r['selected_rank_by_miss_only'] for r in rows if r['variant'] == variant], dtype=float),
               width, label=variant + ' ' + str(variants[variant]))
    ax.set_xticks(range(len(names)), [n.removeprefix('benchbase-').replace('.no_security_features', '')
                                   for n in names], rotation=35, ha='right')
    ax.set_ylabel('Selected fixed-configuration rank under FEC .60 / L2 .40')
    ax.set_yticks([1, 2, 5, 10, 15]); ax.axhline(2, linestyle='--', color='gray', lw=.8)
    ax.set_title('Selection quality: fixed replay of the learned configuration; lower is better')
    ax.legend()
    for extension in ('png', 'pdf'): fig.savefig(out / ('selection-comparison.' + extension), dpi=180)
    plt.close(fig)


def compare_ipc_variants(out, manifest, variants):
    """Report policy reward optimum, common I0 optimum and pure IPC optimum."""
    names = manifest.get('workloads', [manifest['workload']])
    rows = []
    for name in names:
        fixed_hashes = None
        for variant in variants:
            directory = out / variant / name if manifest['workload'] == 'all' else out / variant
            accepted = json.loads((directory / 'acceptance.json').read_text())
            assert accepted['validation']['passed'] and accepted['failures'] == 0
            with (directory / 'metrics.csv').open() as stream:
                fixed = {r['configuration']: r['stats_sha256'] for r in csv.DictReader(stream)
                         if r['configuration'] != 'online'}
            if fixed_hashes is None: fixed_hashes = fixed
            assert fixed == fixed_hashes, 'variants must use identical fixed measurements'
            selected = accepted['learned_best_fixed_replay']
            if selected is None:
                selected = dict.fromkeys(['roi_reward', 'common_ipc_reward', 'ipc', 'ipc_vs_reference',
                                         'fec_mpki', 'l2_mpki', 'l2_l3_GB_s', 'dram_GB_s'])
                selected['configuration'] = 'L1-only'
            policy_best, ipc_best = accepted['best_fixed'], accepted['best_fixed_ipc']
            common_best = accepted['best_fixed_common_ipc_reward']
            row = dict(workload=name, variant=variant,
                ipc_bandwidth_penalty=accepted['validation']['ipc_bandwidth_penalty'],
                selected_configuration=selected['configuration'],
                selected_rank_by_policy_reward=accepted['learned_fixed_reward_rank'],
                selected_policy_reward=selected['roi_reward'],
                best_policy_configuration=policy_best['configuration'],
                best_policy_reward=policy_best['roi_reward'],
                policy_reward_gap=None if selected['roi_reward'] is None else policy_best['roi_reward'] - selected['roi_reward'],
                common_i0_reward_gap=None if selected['common_ipc_reward'] is None else common_best['common_ipc_reward'] - selected['common_ipc_reward'],
                best_ipc_configuration=ipc_best['configuration'], best_fixed_ipc=ipc_best['ipc'],
                selected_fixed_ipc=selected['ipc'], online_ipc=accepted['online']['ipc'],
                selected_ipc_vs_best_fixed=None if selected['ipc'] is None else selected['ipc'] / ipc_best['ipc'],
                selected_ipc_vs_reference=selected['ipc_vs_reference'],
                online_ipc_vs_reference=accepted['online']['ipc_vs_reference'],
                switched_windows=accepted['validation']['switched_windows'],
                retained_windows=accepted['validation']['retained_windows'],
                total_windows=accepted['total_windows'])
            for key in ('step_accesses', 'switch_warmup_accesses', 'gamma', 'exploration'):
                row[key] = accepted['validation'][key]
            for key in ('fec_mpki', 'l2_mpki', 'l2_l3_GB_s', 'dram_GB_s'):
                row['selected_fixed_' + key] = selected[key]
            rows.append(row)
    write_csv(out / 'selection-comparison.csv', rows)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    fig, axes = plt.subplots(1, 3, figsize=(23, 8), constrained_layout=True)
    keys = ('policy_reward_gap', 'selected_ipc_vs_reference', 'online_ipc_vs_reference')
    titles = ('Gap to policy best fixed reward', 'Selected fixed IPC / S256W12 IPC',
              'Online IPC / S256W12 IPC')
    for ax, key, title in zip(axes, keys, titles):
        data = [[next(r[key] for r in rows if r['workload'] == n and r['variant'] == v)
                 for n in names] for v in variants]
        labels = [n.removeprefix('benchbase-').replace('.no_security_features', '') for n in names]
        if key != 'policy_reward_gap':
            data = [values + [math.exp(sum(math.log(x) for x in values) / len(values))
                               if all(x is not None for x in values) else None]
                    for values in data]
            labels += ['GeoMean']
        values = np.array(data, dtype=float)
        image = ax.imshow(values, aspect='auto', cmap='YlOrRd' if key == 'policy_reward_gap' else 'RdYlGn')
        ax.set_xticks(range(len(labels)), labels, rotation=45, ha='right')
        ax.set_yticks(range(len(variants)), [v.removeprefix('online-') for v in variants])
        ax.set_title(title)
        for i in range(len(variants)):
            for j in range(len(labels)):
                ax.text(j, i, 'N/A' if np.isnan(values[i,j]) else f'{values[i,j]:.3f}', ha='center', va='center', fontsize=7)
        fig.colorbar(image, ax=ax)
    for extension in ('png', 'pdf'): fig.savefig(out / ('selection-comparison.' + extension), dpi=180)
    plt.close(fig)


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
    p.add_argument('--online-arm', help='Select one online variant; default accepts every variant')
    a = p.parse_args(); root = a.experiment.resolve()
    status = json.loads((root / 'status.json').read_text())
    assert not residual(root), 'experiment runner or gem5 processes still running'
    manifest = json.loads((root / 'manifest.json').read_text())
    assert status['completed'] == status['total'] == manifest['runs'] and status['failed'] == 0
    assert digest(root / 'binary/gem5.fast') == manifest['binary_sha256']
    commands = json.loads((root / 'commands.json').read_text())
    variants = manifest.get('online_variants', {'online': manifest['reward_weights']})
    if a.online_arm is None and len(variants) > 1:
        for arm in variants:
            subprocess.run([sys.executable, str(Path(__file__).resolve()),
                            '--experiment', str(root), '--out', str(a.out.resolve() / arm),
                            '--online-arm', arm], check=True)
        compare_variants(a.out.resolve(), manifest, variants)
        print(f'Accepted {len(variants)} online variants independently')
        return
    online_arm = a.online_arm or 'online'
    assert online_arm in variants
    manifest['reward_weights'] = variants[online_arm]
    manifest.update(manifest.get('online_parameters', {}).get(online_arm, {}))
    if manifest['workload'] == 'all':
        # Each workload has its own reference and independent acceptance gates.
        # Do not publish cross-workload aggregates before every child passes.
        for name in manifest['workloads']:
            subprocess.run([sys.executable, str(Path(__file__).resolve()),
                            '--experiment', str(root / name),
                            '--out', str(a.out.resolve() / name),
                            '--online-arm', online_arm], check=True)
        print(f"Accepted {len(manifest['workloads'])} workloads independently")
        return
    commands = [dict(row, arm='online') if row['arm'] == online_arm else row
                for row in commands if 'sets' in row or row['arm'] == online_arm]
    reused_fixed = manifest.get('reused_fixed')
    if reused_fixed:
        fixed_commands = json.loads((root / 'reused-fixed-commands.json').read_text())
        assert len(fixed_commands) == 15 and all('sets' in row for row in fixed_commands)
        assert digest(Path(fixed_commands[0]['argv'][0])) == reused_fixed['binary_sha256']
        commands = fixed_commands + commands
    reference = json.loads((root / 'reference.json').read_text())
    ref = reference['metrics']; scale = reference['mpki_scale']
    ipc_mode = manifest.get('reward_mode', 'mpki') == 'ipc'
    result, configs, times = [], {}, []
    for entry in commands:
        run = Path(entry['run'])
        status_path = run / 'exit-status.json'
        e = json.loads(status_path.read_text())
        assert e['complete'] and e['returncode'] == 0
        assert e['argv'] == entry['argv']
        if not (reused_fixed and 'sets' in entry):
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
                   roi_reward=reward(values, ref, scale, manifest.get('bandwidth_penalty', True),
                                     manifest.get('reward_weights', [.35, .25, .20, .20])),
                   miss_only_reward=reward(values, ref, scale, False, [.60, .40, 0, 0]),
                   instructions=measured['instructions'], cpu_cycles=measured['cpu_cycles'],
                   ipc=measured['ipc'],
                   ticks=measured['ticks'], stats_sha256=measured['stats_sha256'],
                   config_sha256=measured['config_sha256'], run=str(run))
        result.append(row)
        if ipc_mode:
            row['roi_reward'] = ipc_reward(measured['ipc'], reference['raw']['ipc'], values, ref,
                                            manifest['ipc_bandwidth_penalty'])
            row['common_ipc_reward'] = ipc_reward(measured['ipc'], reference['raw']['ipc'], values, ref, .05)
            row['ipc_vs_reference'] = measured['ipc'] / reference['raw']['ipc']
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
    assert validation['reward_weights'] == manifest.get('reward_weights', [.35, .25, .20, .20])
    assert validation['gamma'] == manifest['gamma']
    assert validation['exploration'] == manifest['exploration']
    assert validation['step_accesses'] == manifest['step_accesses']
    assert validation['switch_warmup_accesses'] == manifest.get('switch_warmup_accesses', 0)
    assert validation['reward_mode'] == manifest.get('reward_mode', 'mpki')
    if ipc_mode: assert validation['ipc_bandwidth_penalty'] == manifest['ipc_bandwidth_penalty']
    summary = read_summary(online_entry['run'])
    windows = read_windows(online_entry['run'])
    best_fixed = max((r for r in result if r['configuration'] != 'online'), key=lambda r: r['roi_reward'])
    learned = summary['arms'][summary['best_arm']]
    learned_label = 'L1-only' if not learned['sets'] else f"S{learned['sets']}W{learned['ways']}"
    learned_fixed = next((r for r in result if r['configuration'] == learned_label), None)
    miss_ranking = sorted((r for r in result if r['configuration'] != 'online'),
                          key=lambda r: r['miss_only_reward'], reverse=True)
    last = windows[-100:]
    counts = {i: sum(int(r['arm']) == i for r in last) for i in range(len(summary['arms']))}
    dominant = max(counts, key=counts.get)
    accepted = dict(accepted_at=datetime.now().astimezone().isoformat(),
                    completion_time=datetime.fromtimestamp(max(times)).astimezone().isoformat(),
                    workloads=1, runs_complete=status['completed'], runs_total=status['total'], failures=0, retries=0,
                    reused_fixed_runs=15 if reused_fixed else 0,
                    evaluated_configurations=len(commands), reused_fixed=reused_fixed,
                    residual_runner_or_gem5_processes=residual(root), binary_sha256=manifest['binary_sha256'],
                    validation=validation, best_fixed=best_fixed,
                    learned_best=learned, learned_best_fixed_replay=learned_fixed,
                    best_fixed_miss_only=miss_ranking[0],
                    learned_fixed_miss_only_rank=None if learned_fixed is None else 1 + sum(
                        r['miss_only_reward'] > learned_fixed['miss_only_reward'] + 1e-12
                        for r in miss_ranking),
                    online=next(r for r in result if r['configuration'] == 'online'),
                    window_mean_reward=sum(float(r['reward']) for r in windows) / len(windows),
                    last100_dominant_arm=dominant, last100_dominant_windows=counts[dominant],
                    total_windows=len(windows), bandwidth_violation_windows=summary['violations'],
                    scope='single workload, one SimPoint, one run per configuration',
                    reward_weights=manifest.get('reward_weights', [.35, .25, .20, .20]),
                    online_variant=online_arm,
                    limitations=['offline measured fixed reference (not autonomous reference acquisition)',
                                 'zero simulated-cycle DUCB arithmetic',
                                 ('window-end bandwidth penalty is not a real-time cap'
                                  if manifest.get('bandwidth_penalty', True) else
                                  ('bandwidth hard penalty disabled; weighted bandwidth terms retained'
                                   if any(manifest['reward_weights'][2:]) else
                                   'bandwidth hard penalty and reward weights disabled; traffic still recorded')),
                                 'best fixed configuration is not an optimal dynamic sequence'])
    if manifest.get('include_l1_only'):
        accepted['fixed_sweep_scope'] = '15 historical enabled-backing configurations; no fixed L1-only measurement'
        accepted['limitations'].append('L1-only has no fixed replay; best fixed and ranks cover only the 15 measured configurations')
    if reused_fixed and not reused_fixed['binary_matches_controller']:
        accepted['limitations'].append('fixed measurements reused by user request from a different binary; selection ranking is a cross-version comparison')
    if ipc_mode:
        fixed = [r for r in result if r['configuration'] != 'online']
        accepted.update(reward_mode='ipc', ipc_bandwidth_penalty=manifest['ipc_bandwidth_penalty'],
            best_fixed_ipc=max(fixed, key=lambda r: r['ipc']),
            best_fixed_common_ipc_reward=max(fixed, key=lambda r: r['common_ipc_reward']),
            learned_fixed_reward_rank=None if learned_fixed is None else 1 + sum(r['roi_reward'] > learned_fixed['roi_reward'] + 1e-12 for r in fixed))
        accepted['limitations'][2] = 'either bandwidth exceeding 105% deducts lambda once; no bandwidth bonus; lambda zero disables deduction'
    out = a.out.resolve(); out.mkdir(parents=True, exist_ok=True)
    accepted['selection_mode'] = manifest.get('selection_mode', 'legacy')
    if accepted['selection_mode'] != 'legacy':
        with connect(online_entry['run']) as conn:
            updates = [dict(r) for r in conn.execute('SELECT * FROM policy_updates ORDER BY window')]
        write_csv(out / 'policy-updates.csv', updates)
        learned_rewards = [r['learning_reward'] for r in updates if r['learning_update']]
        accepted['learning_updates'] = len(learned_rewards)
        accepted['learning_mean_reward'] = sum(learned_rewards) / len(learned_rewards)
        accepted['retest_interval'] = manifest['retest_interval']
        accepted['limitations'].append('window_mean_reward uses the fixed reference; actual learner updates are in policy-updates.csv')
        if accepted['selection_mode'] in ('nearby', 'combined'):
            accepted['limitations'].extend([
                'nearby IPC uses arithmetic bracketing, not identical-phase replay; bandwidth references remain fixed',
                'fixed reward rankings use whole-ROI fixed-reference reward and do not reproduce the local online objective',
                'reference arm receives one neutral self-comparison; a final unbracketed candidate is not learned'])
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
    labels = ['L1-only' if not r['sets'] else f"S{r['sets']}W{r['ways']}" for r in summary['arms']]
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
    axes[1].set_ylabel('Discounted mean reward')
    axes[1].set_title(('IPC objective (' + manifest.get('selection_mode', 'legacy') +
                      '); bandwidth deduction ' + str(manifest['ipc_bandwidth_penalty']))
                     if manifest.get('reward_mode') == 'ipc' else 'Final learned means; weights ' + str(manifest['reward_weights']))
    axes[2].bar([r['configuration'] for r in fixed], [r['roi_reward'] for r in fixed],
                color=['steelblue' if r['bandwidth_feasible'] else 'salmon' for r in fixed])
    axes[2].tick_params(axis='x', rotation=60); axes[2].set_ylabel('Whole-ROI reward')
    axes[2].set_title('Independent fixed configurations; red = bandwidth violation')
    for ext in ['png', 'pdf']: fig.savefig(out / ('selection-and-reward.' + ext), dpi=180)
    plt.close(fig)


if __name__ == '__main__': main()
