#!/usr/bin/env python3
"""Report accepted I4/I5 policy modes with archived fixed and Base references."""
import argparse
import csv
from datetime import datetime
import json
import math
from pathlib import Path

from analyze_h2dv_ducb import residual
from analyze_pdip_e2dv_matched import differences
from h2dv_ducb_metrics import digest, ipc_reward, read_metrics
from h2dv_trace import read_summary, read_windows
from report_h2dv_ipc_results import accepted, checked_base, change, geo, METRICS
from common import stats_blocks


def load(path):
    return json.loads(path.read_text())


def csv_rows(path):
    with path.open(newline='') as stream:
        return list(csv.DictReader(stream))


def write_csv(path, rows):
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader(); writer.writerows(rows)


def label(arm):
    return f"S{arm['sets']}W{arm['ways']}" if arm['sets'] else 'L1-only'


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--experiment', type=Path, required=True)
    p.add_argument('--previous', type=Path, required=True)
    p.add_argument('--fixed-registry', type=Path,
                   help='Archived fixed dataset; omitted uses the accepted fixed sweep reused by this experiment')
    p.add_argument('--base-registry', type=Path, required=True)
    p.add_argument('--analysis', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    root, previous = a.experiment.resolve(), a.previous.resolve()
    m, oldm = load(root / 'manifest.json'), load(previous / 'manifest.json')
    fixed_registry = load(a.fixed_registry) if a.fixed_registry else None
    registry = load(a.base_registry)
    assert registry['status'] == 'validated' and not registry['ptw_cache_enabled']
    action_count = m['action_count']
    assert action_count in (15, 16)
    names, policies = m['workloads'], m['online_parameters']
    for experiment, manifest in ((root, m), (previous, oldm)):
        status = load(experiment / 'status.json')
        assert status['completed'] == status['total'] == manifest['runs'] and status['failed'] == 0
        assert not residual(experiment)
        assert digest(experiment / 'binary/gem5.fast') == manifest['binary_sha256']
        assert manifest['warmup_insts'] == registry['warmup'] == 10_000_000
        assert manifest['measurement_insts'] == registry['measurement'] == 100_000_000
        actual_count = manifest.get('action_count')
        if actual_count is None:
            actual_count = len(manifest['arm_sets']) * len(manifest['arm_ways']) + int(manifest.get('include_l1_only', False))
        assert actual_count == action_count
        assert bool(manifest.get('include_l1_only')) == (action_count == 16)
    assert m['runs'] == 66 and set(names) == set(oldm['workloads'])
    assert digest(Path(registry['binary_path'])) == registry['binary_sha256']
    if fixed_registry:
        fixed_root = Path(fixed_registry['experiment_root'])
        fixed_validation = load(fixed_root / 'archive-validation.json')
        assert fixed_validation['passed'] and fixed_registry['complete_points'] == 339
        for path in (fixed_registry['csv'], fixed_registry['overlapping_12way_csv']):
            assert digest(Path(path)) == fixed_validation['artifact_sha256'][str(Path(path).relative_to(fixed_root))]
        fixed_rows = {(r['workload'], r['configuration']): r for r in csv_rows(Path(fixed_registry['csv']))}
        fixed_source = fixed_registry['dataset_version']
    else:
        assert action_count == 15, 'L1-only needs an explicitly archived fixed measurement'
        first_variant = next(iter(policies))
        fixed_rows = {(name, r['configuration']): r for name in names
            for r in csv_rows(a.analysis / first_variant / name / 'metrics.csv')
            if r['configuration'] != 'online'}
        assert len(fixed_rows) == 15 * len(names)
        fixed_source = m['reused_fixed']['source_experiment']
    bases = {n: checked_base(registry, n, registry['warmup'], registry['measurement']) for n in names}
    fixed_cache = {}

    def fixed(name, config):
        key = name, config
        if key not in fixed_cache:
            r = fixed_rows[key]; run = Path(r['run'])
            if fixed_registry: assert r['status'] == 'complete'
            d = read_metrics(run, registry['warmup'], registry['measurement'])
            assert d['stats_sha256'] == r['stats_sha256'] and d['config_sha256'] == r['config_sha256']
            assert math.isclose(d['ipc'], float(r['fixed_ipc'] if fixed_registry else r['ipc']), rel_tol=1e-12)
            d.update(configuration=config, run=str(run), fec_mpki=d['metrics'][0], l2_mpki=d['metrics'][1],
                     l2_l3_GB_s=d['metrics'][2] * d['sim_freq'] / 1e9,
                     dram_GB_s=d['metrics'][3] * d['sim_freq'] / 1e9)
            fixed_cache[key] = d
        return fixed_cache[key]

    rows, times, config_diffs = [], [], {}
    arms = m['action_labels']
    assert len(arms) == action_count
    for variant, policy in policies.items():
        prior_variant = 'online-' + policy['label'].split('-')[0]
        for name in names:
            evidence = accepted(a.analysis / variant / name / 'acceptance.json')
            old = accepted(previous / 'analysis' / prior_variant / name / 'acceptance.json')
            if not fixed_registry:
                hashes = lambda rows: {r['configuration']: r['stats_sha256']
                    for r in rows if r['configuration'] != 'online'}
                assert hashes(csv_rows(a.analysis / variant / name / 'metrics.csv')) == hashes(
                    csv_rows(previous / 'analysis' / prior_variant / name / 'metrics.csv'))
            old_run = Path(old['online']['run'])
            assert digest(old_run / 'stats.txt') == old['online']['stats_sha256']
            assert digest(old_run / 'config.json') == old['online']['config_sha256']
            old_cfg = load(old_run / 'config.json')['board']['h2dv_bandit']
            assert not old_cfg['auto_start']
            assert stats_blocks(old_run / 'stats.txt')[0][old_cfg['path']+'.windows'] == 0
            v = evidence['validation']
            assert v['arms_explored'] == action_count and v['global_warmup_selection_steps'] == 0
            assert evidence['selection_mode'] == policy['selection_mode']
            online, base = evidence['online'], bases[name][2]
            run = Path(online['run'])
            assert digest(run / 'stats.txt') == online['stats_sha256']
            assert digest(run / 'config.json') == online['config_sha256']
            assert run.name == 'simpoint-' + str(bases[name][0]['sid'])
            cfg = load(run / 'config.json')
            config_diffs.setdefault(name, differences(bases[name][1], cfg))
            current, old_config = label(evidence['learned_best']), label(old['learned_best'])
            chosen, prior_chosen = fixed(name, current), fixed(name, old_config)
            group = [fixed(name, arm) for arm in arms]
            ipc_best = max(group, key=lambda r: r['ipc'])
            ref = load(root / name / 'reference.json')
            objective = lambda d: ipc_reward(d['ipc'], ref['raw']['ipc'], d['metrics'], ref['metrics'], .05)
            reward_best = max(group, key=objective)
            if evidence['learned_best_fixed_replay']:
                assert evidence['learned_best_fixed_replay']['stats_sha256'] == chosen['stats_sha256']
            windows, summary = read_windows(run), read_summary(run)
            updates = csv_rows(a.analysis / variant / name / 'policy-updates.csv')
            learns = [u for u in updates if int(u['learning_update'])]
            forced = sum(int(u['forced']) for u in learns)
            ref_windows = [w for w in windows if int(w['arm']) == 7]
            row = dict(workload=name, policy=policy['label'], selection_mode=policy['selection_mode'],
                selected_configuration=current, previous_configuration=old_config,
                best_fixed_ipc_configuration=ipc_best['configuration'],
                best_fixed_reward_configuration=reward_best['configuration'],
                selected_fixed_ipc_rank=1+sum(d['ipc'] > chosen['ipc']+1e-12 for d in group),
                selected_fixed_reward_rank=1+sum(objective(d) > objective(chosen)+1e-12 for d in group),
                selected_fixed_bandwidth_violation=any(chosen['metrics'][j] > 1.05*ref['metrics'][j] for j in (2,3)),
                selected_vs_best_fixed_ipc_pct=change(chosen['ipc'], ipc_best['ipc']),
                selected_vs_previous_selected_ipc_pct=change(chosen['ipc'], prior_chosen['ipc']),
                online_vs_previous_online_ipc_pct=change(online['ipc'], old['online']['ipc']),
                previous_online_ipc=old['online']['ipc'], previous_selected_ipc=prior_chosen['ipc'],
                previous_online_ipc_vs_base_pct=change(old['online']['ipc'], base['ipc']),
                previous_selected_ipc_vs_base_pct=change(prior_chosen['ipc'], base['ipc']),
                windows=len(windows), learning_updates=len(learns), forced_learning_updates=forced,
                reference_window_pct=100*len(ref_windows)/len(windows),
                reference_measured_time_pct=100*sum(w['end_tick']-w['start_tick'] for w in ref_windows)/online['ticks'],
                switches=summary['switches'], switched_windows=v['switched_windows'],
                transition_time_pct=100*summary['excluded_delta'][0]/online['ticks'],
                transition_instruction_pct=100*summary['excluded_delta'][6]/online['instructions'],
                violation_window_pct=100*summary['violations']/len(windows),
                learning_mean_reward=evidence['learning_mean_reward'],
                selected_samples=evidence['learned_best']['samples'],
                selected_last100_window_pct=100*sum(int(w['arm'])==summary['best_arm'] for w in windows[-100:])/len(windows[-100:]),
                online_run=str(run), selected_fixed_run=chosen['run'])
            for key in METRICS:
                for role, values in (('base', base), ('online', online), ('selected', chosen)):
                    row[role+'_'+key] = values[key]
                for role in ('online', 'selected'):
                    row[role+'_'+key+'_vs_base_pct'] = change(row[role+'_'+key], base[key])
            rows.append(row); times.append(evidence['completion_time'])
    summaries = []
    for policy in policies.values():
        group = [r for r in rows if r['policy'] == policy['label']]
        s = dict(policy=policy['label'], **{k: policy[k] for k in (
            'step_accesses', 'switch_warmup_accesses', 'gamma', 'exploration', 'ipc_bandwidth_penalty')})
        for role in ('online', 'selected'):
            s[role+'_ipc_vs_base_geomean_pct'] = 100*(geo(r[role+'_ipc']/r['base_ipc'] for r in group)-1)
            s[role+'_ipc_vs_previous_geomean_pct'] = 100*(geo(1+r[
                'online_vs_previous_online_ipc_pct' if role=='online' else 'selected_vs_previous_selected_ipc_pct']/100 for r in group)-1)
            s[role+'_wins_vs_base'] = sum(r[role+'_ipc'] > r['base_ipc'] for r in group)
        s['selected_gap_to_fixed_ipc_best_geomean_pct'] = 100*(geo(1+r['selected_vs_best_fixed_ipc_pct']/100 for r in group)-1)
        s['fixed_ipc_optimal_selections'] = sum(r['selected_fixed_ipc_rank']==1 for r in group)
        s['mean_transition_time_pct'] = sum(r['transition_time_pct'] for r in group)/len(group)
        summaries.append(s)
    assert len(rows) == 66 and not residual(root) and not residual(previous)
    a.out.mkdir(parents=True, exist_ok=False)
    write_csv(a.out / 'workload-metrics.csv', rows)
    write_csv(a.out / 'policy-summary.csv', summaries)
    for role in ('online', 'selected'):
        write_csv(a.out / f'{role}-ipc-vs-base-matrix.csv', [dict(workload=n, **{
            p['label']: next(r[role+'_ipc_vs_base_pct'] for r in rows if r['policy']==p['label'] and r['workload']==n)
            for p in policies.values()}) for n in names])
    write_csv(a.out / 'selected-configurations.csv', [dict(workload=n, **{
        p['label']: next(r['selected_configuration'] for r in rows if r['policy']==p['label'] and r['workload']==n)
        for p in policies.values()}) for n in names])
    validation = dict(passed=True, completed=66, total=66, failures=0, retries=0,
        completed_at=max(times), checked_at=datetime.now().astimezone().isoformat(),
        residual_processes=residual(root), controller_binary_sha256=m['binary_sha256'],
        previous_binary_sha256=oldm['binary_sha256'], fixed_reference=fixed_source, action_count=action_count,
        base_version=registry['measurement_version'], base_configuration_differences=config_diffs,
        limitations=['Historical cross-binary Base PDIP and fixed reference comparisons.',
            f'Fixed IPC/reward ranks cover this experiment’s {action_count} actions.',
            'Nearby learning uses local brackets; fixed reward ranks use a different whole-ROI reference.',
            'Prior legacy uses a different binary; both suites have zero controller windows during global warmup.',
            'Selected results are archived fixed measurements, not fresh replays. One SimPoint, no repetitions.',
            'Full-ROI online IPC includes reference windows, switching, drain and switch warmup.'])
    (a.out / 'validation.json').write_text(json.dumps(validation, indent=2)+'\n')
    plot(a.out, rows, summaries, names, policies, action_count, bool(fixed_registry))
    print(json.dumps(summaries, indent=2))


def plot(out, rows, summaries, names, policies, action_count=16, archived_fixed=True):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    labels = [n.removeprefix('benchbase-').replace('.no_security_features','').replace('.dacapo-new','').replace('.final','') for n in names]
    for role in ('online', 'selected'):
        fig, axes = plt.subplots(2, 3, figsize=(23, 12), constrained_layout=True)
        for ax, metric in zip(axes.flat, METRICS):
            values = [[next(r[role+'_'+metric+'_vs_base_pct'] for r in rows if r['policy']==p['label'] and r['workload']==n)
                       for n in names] for p in policies.values()]
            xticks = labels[:]
            if metric == 'ipc':
                for v, summary in zip(values, summaries): v.append(summary[role+'_ipc_vs_base_geomean_pct'])
                xticks += ['GeoMean']
            data = np.array(values); limit = max(1, abs(data).max())
            im = ax.imshow(data, aspect='auto', cmap='RdYlGn' if metric=='ipc' else 'RdYlGn_r', vmin=-limit, vmax=limit)
            ax.set_xticks(range(len(xticks)),xticks,rotation=45,ha='right')
            ax.set_yticks(range(6),[p['label'] for p in policies.values()])
            ax.set_title(metric+' change vs Base PDIP (%)')
            for i in range(len(values)):
                for j in range(len(xticks)):ax.text(j,i,f'{data[i,j]:+.2f}',ha='center',va='center',fontsize=7)
            fig.colorbar(im,ax=ax)
        note = axes.flat[-1];note.axis('off')
        note.text(0,.95,'66/66 accepted; 10M warmup / 100M ROI\n\n'
                  'I4: step 50k, switch warmup 3k, gamma .995\n'
                  'I5: step 50k, switch warmup 1k, gamma .990\n'
                  'Both: exploration .01, bandwidth penalty .05\n'
                  'Retest interval: every 4 candidate choices\n\n'
                  f'Fixed data: {"latest-h2dv-fixed archive" if archived_fixed else "original reused fixed sweep"}.\n'
                  f'Actions: {action_count}; ranks restricted to these actions.\n\n'
                  'Different binaries/training: historical comparison.\n'
                  'Both new and old: no selection during global warmup.\n'
                  'No isolated causal claim for policy changes.',va='top',fontsize=12,linespacing=1.5)
        fig.suptitle(('Full-ROI online measurements' if role=='online' else 'Selected archived FIXED measurements')+' | I4/I5 three policy modes',fontsize=18)
        for ext in ('png','pdf'):fig.savefig(out/f'{role}-metrics-vs-base.{ext}',dpi=180)
        plt.close(fig)


if __name__ == '__main__':
    main()
