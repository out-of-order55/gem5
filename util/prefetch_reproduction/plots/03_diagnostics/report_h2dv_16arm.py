#!/usr/bin/env python3
"""Report accepted 16-action runs, historical 15-action policies and Base PDIP.

Missing fixed L1-only measurements remain null. Window observations are
descriptive and cannot isolate action effects from workload phase or history.
"""
import argparse
import csv
from datetime import datetime
import json
import math
from pathlib import Path

from analyze_h2dv_ducb import residual, write_csv
from analyze_pdip_e2dv_matched import differences
from h2dv_ducb_metrics import digest
from h2dv_trace import read_windows, read_summary
from report_h2dv_ipc_results import accepted, checked_base, METRICS, change, geo


def label(arm):
    return 'L1-only' if not arm['sets'] else f"S{arm['sets']}W{arm['ways']}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment', type=Path, required=True)
    parser.add_argument('--previous', type=Path, required=True)
    parser.add_argument('--base-registry', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    root, previous = args.experiment.resolve(), args.previous.resolve()
    manifest = json.loads((root / 'manifest.json').read_text())
    prior_manifest = json.loads((previous / 'manifest.json').read_text())
    registry = json.loads(args.base_registry.read_text())
    assert manifest['include_l1_only'] and manifest['action_count'] == 16
    names, policies = manifest['workloads'], manifest['online_parameters']
    assert registry['status'] == 'validated' and not registry['ptw_cache_enabled']
    assert registry['warmup'] == manifest['warmup_insts'] == prior_manifest['warmup_insts']
    assert registry['measurement'] == manifest['measurement_insts'] == prior_manifest['measurement_insts']
    for experiment, m in ((root, manifest), (previous, prior_manifest)):
        status = json.loads((experiment / 'status.json').read_text())
        assert status['completed'] == status['total'] == m['runs'] and not status['failed']
        assert not residual(experiment)
        assert digest(experiment / 'binary/gem5.fast') == m['binary_sha256']
    assert digest(Path(registry['binary_path'])) == registry['binary_sha256']
    assert manifest['reused_fixed']['binary_sha256'] == prior_manifest['reused_fixed']['binary_sha256']
    bases = {n: checked_base(registry, n, manifest['warmup_insts'], manifest['measurement_insts']) for n in names}
    rows, actions, times, config_diffs = [], [], [], {}
    checked = set()
    for variant, policy in policies.items():
        assert policy == prior_manifest['online_parameters'][variant]
        for name in names:
            a = accepted(root / 'analysis' / variant / name / 'acceptance.json')
            old = accepted(previous / 'analysis' / variant / name / 'acceptance.json')
            assert a['validation']['arms_explored'] == 16 and a['validation']['include_l1_only']
            online, fixed, base = a['online'], a['learned_best_fixed_replay'], bases[name][2]
            run = Path(online['run'])
            for measured in (online, fixed, old['online'], old['learned_best_fixed_replay']):
                if measured is None: continue
                path = Path(measured['run'])
                if path in checked: continue
                assert digest(path / 'stats.txt') == measured['stats_sha256']
                assert digest(path / 'config.json') == measured['config_sha256']
                checked.add(path)
            assert run.name == 'simpoint-' + str(bases[name][0]['sid'])
            cfg = json.loads((run / 'config.json').read_text())
            config_diffs[name] = differences(bases[name][1], cfg)
            for experiment in (root, previous):
                with (experiment / 'analysis' / variant / name / 'metrics.csv').open() as stream:
                    hashes = {r['configuration']: r['stats_sha256'] for r in csv.DictReader(stream)
                              if r['configuration'] != 'online'}
                if experiment == root: fixed_hashes = hashes
                else: assert hashes == fixed_hashes
            windows, summary = read_windows(run), read_summary(run)
            old_windows = read_windows(old['online']['run'])
            prefix_keys = ['arm', 'instructions', 'cpu_cycles', 'fec_misses', 'l2_misses',
                           'start_tick', 'end_tick', 'l2_l3_bytes', 'dram_bytes']
            same_initial_prefix = all(all(x[k] == y[k] for k in prefix_keys)
                                      for x, y in zip(windows[:15], old_windows[:15]))
            off = [r for r in windows if r['arm'] == 15]
            assert off
            assert all(r['backing_enabled'] == r['backing_bytes'] == r['reserved_bytes'] ==
                       r['backing_read_hits'] == r['backing_read_misses'] == r['backing_writes'] == 0 for r in off)
            best = summary['best_arm']
            row = dict(workload=name, policy=policy['label'], selected_configuration=label(a['learned_best']),
                       previous_configuration=label(old['learned_best']), fixed_replay_available=fixed is not None,
                       initial15_counter_snapshots_identical=same_initial_prefix,
                       previous_window16_arm=old_windows[15]['arm'], new_window16_arm=windows[15]['arm'],
                       fixed_reward_rank=a['learned_fixed_reward_rank'], online_ipc=online['ipc'],
                       online_ipc_vs_base_pct=change(online['ipc'], base['ipc']),
                       previous_online_ipc=old['online']['ipc'],
                       previous_online_ipc_vs_base_pct=change(old['online']['ipc'], base['ipc']),
                       online_ipc_vs_previous_pct=change(online['ipc'], old['online']['ipc']),
                       windows=len(windows), switches=summary['switches'],
                       previous_switches=old['validation']['switched_windows'],
                       off_windows=len(off), off_window_pct=100 * len(off) / len(windows),
                       off_measured_instruction_pct=100 * sum(r['instructions'] for r in off) / online['instructions'],
                       off_measured_time_pct=100 * sum(r['end_tick']-r['start_tick'] for r in off) / online['ticks'],
                       off_final_mean=summary['arms'][15]['mean'], selected_final_mean=summary['arms'][best]['mean'],
                       selected_last100_pct=100 * sum(r['arm'] == best for r in windows[-100:]) / len(windows[-100:]),
                       violation_window_pct=100 * summary['violations'] / len(windows),
                       off_violations=sum(r['violation'] for r in off),
                       excluded_time_pct=100 * summary['excluded_delta'][0] / online['ticks'],
                       excluded_instruction_pct=100 * summary['excluded_delta'][6] / online['instructions'],
                       off_training_events=sum(r['training_events'] for r in off),
                       off_local_lookups=sum(r['pdip_table_lookups'] for r in off),
                       off_local_replacements=sum(r['local_replacements'] for r in off))
            for key in METRICS:
                row['base_' + key] = base[key]
                row['online_' + key] = online[key]
                row['online_' + key + '_vs_base_pct'] = change(online[key], base[key])
                row['selected_' + key] = fixed[key] if fixed else None
                row['selected_' + key + '_vs_base_pct'] = change(fixed[key], base[key]) if fixed else None
            rows.append(row)
            times.append(a['completion_time'])
            for arm in summary['arms']:
                group = [r for r in windows if r['arm'] == arm['arm']]
                inst, cycles = sum(r['instructions'] for r in group), sum(r['cpu_cycles'] for r in group)
                ticks = sum(r['end_tick']-r['start_tick'] for r in group)
                actions.append(dict(workload=name, policy=policy['label'], arm=arm['arm'],
                    configuration=label(arm), samples=arm['samples'], final_mean=arm['mean'],
                    measured_instructions=inst, measured_ticks=ticks,
                    measured_ipc=inst/cycles, measured_ipc_vs_reference_pct=change(inst/cycles, cfg['board']['h2dv_bandit']['reference_ipc']),
                    mean_ipc_gain=sum(r['ipc_improvement'] for r in group)/len(group),
                    violation_windows=sum(r['violation'] for r in group),
                    mean_reward=sum(r['reward'] for r in group)/len(group),
                    fec_mpki=1000*sum(r['fec_misses'] for r in group)/inst,
                    l2_mpki=1000*sum(r['l2_misses'] for r in group)/inst))
    summaries = []
    for policy in policies.values():
        group = [r for r in rows if r['policy'] == policy['label']]
        item = dict(policy=policy['label'], workloads=len(group),
            online_ipc_vs_base_geomean_pct=100*(geo(r['online_ipc']/r['base_ipc'] for r in group)-1),
            previous_online_ipc_vs_base_geomean_pct=100*(geo(r['previous_online_ipc']/r['base_ipc'] for r in group)-1),
            online_ipc_vs_previous_geomean_pct=100*(geo(r['online_ipc']/r['previous_online_ipc'] for r in group)-1),
            selected_fixed_complete=all(r['fixed_replay_available'] for r in group),
            selected_fixed_ipc_vs_base_geomean_pct=(100*(geo(r['selected_ipc']/r['base_ipc'] for r in group)-1)
                if all(r['fixed_replay_available'] for r in group) else None),
            online_wins_vs_base=sum(r['online_ipc'] > r['base_ipc'] for r in group),
            online_wins_vs_previous=sum(r['online_ipc'] > r['previous_online_ipc'] for r in group),
            off_selected_workloads=sum(r['selected_configuration']=='L1-only' for r in group))
        summaries.append(item)
    args.out.mkdir(parents=True, exist_ok=False)
    write_csv(args.out/'workload-metrics.csv', rows)
    write_csv(args.out/'action-observations.csv', actions)
    write_csv(args.out/'policy-summary.csv', summaries)
    evidence = dict(passed=True, accepted_at=datetime.now().astimezone().isoformat(),
        completed=manifest['runs'], total=manifest['runs'], failures=0, retries=0,
        completion_time=max(times), residual_processes=residual(root),
        source_commit=manifest['source_commit'], binary_sha256=manifest['binary_sha256'],
        previous_binary_sha256=prior_manifest['binary_sha256'],
        base_version=registry['measurement_version'], base_binary_sha256=registry['binary_sha256'],
        base_configuration_differences=config_diffs,
        limitations=['Historical comparison across different binaries and prefetch architectures.',
            'Selected fixed metrics reuse the accepted historical 15-point sweep; L1-only has no fixed measurement.',
            'No selected-fixed GeoMean when any workload lacks a fixed measurement.',
            'Per-action window metrics have phase and history bias; they are not fixed-action performance.',
            'One SimPoint per workload, no repetitions; excluded transition time remains part of full-ROI IPC.'])
    (args.out/'validation.json').write_text(json.dumps(evidence, indent=2)+'\n')
    plot(args.out, rows, summaries, names)
    print(json.dumps(summaries, indent=2))


def plot(out, rows, summaries, names):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    labels = [n.removeprefix('benchbase-').replace('.no_security_features','').replace('.dacapo-new','').replace('.final','') for n in names]
    fig, axes = plt.subplots(2, 2, figsize=(17, 10), constrained_layout=True)
    for ax, summary in zip(axes[0], summaries):
        group = [r for r in rows if r['policy']==summary['policy']]
        x = np.arange(len(names)+1)
        new = [r['online_ipc_vs_base_pct'] for r in group]+[summary['online_ipc_vs_base_geomean_pct']]
        old = [r['previous_online_ipc_vs_base_pct'] for r in group]+[summary['previous_online_ipc_vs_base_geomean_pct']]
        ax.bar(x-.19, old, .38, label='15 actions')
        ax.bar(x+.19, new, .38, label='16 actions')
        ax.axhline(0,color='gray',lw=.7)
        ax.set_xticks(x, labels+['GeoMean'], rotation=45, ha='right')
        ax.set_title(summary['policy']+' online IPC vs Base PDIP (%)'); ax.legend()
    for ax, key, title in zip(axes[1], ['off_window_pct','online_ipc_vs_previous_pct'],
                             ['L1-only share of scored windows (%)', '16 vs 15 actions: online IPC change (%)']):
        x = np.arange(len(names))
        for i, summary in enumerate(summaries):
            group = [r for r in rows if r['policy']==summary['policy']]
            ax.bar(x+(-.19 if i==0 else .19), [r[key] for r in group], .38, label=summary['policy'])
        ax.set_xticks(x,labels,rotation=45,ha='right'); ax.set_title(title); ax.legend()
        ax.axhline(0,color='gray',lw=.7)
    for ext in ('png','pdf'): fig.savefig(out/('online-and-l1-only.'+ext),dpi=180)
    plt.close(fig)


if __name__ == '__main__':
    main()
