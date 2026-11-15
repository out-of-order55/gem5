#!/usr/bin/env python3
"""Report an accepted IPC suite against archived Base PDIP and accepted P2.

Selected configurations use independent historical fixed measurements. Online
metrics use the new rollout. Cross-binary comparisons are descriptive.
"""
import argparse
import csv
from datetime import datetime
import html
import json
import math
from pathlib import Path

from analyze_h2dv_ducb import residual, write_csv
from analyze_pdip_e2dv_matched import differences, read_run
from h2dv_ducb_metrics import digest
from h2dv_trace import read_windows
from common import stats_blocks


METRICS = ('ipc', 'fec_mpki', 'l2_mpki', 'l2_l3_GB_s', 'dram_GB_s')


def checked_base(registry, name, warmup, measurement):
    entry = next(r for r in registry['runs'] if r['workload'] == name)
    run = Path(registry['experiment_root']) / entry['path']
    assert digest(run / 'stats.txt') == entry['stats_sha256']
    assert digest(run / 'config.json') == entry['config_sha256']
    cfg, result = read_run(run, warmup, measurement, False)
    assert math.isclose(result['ipc'], entry['ipc'], rel_tol=1e-12)
    board = cfg['board']; h = board['cache_hierarchy']
    s = stats_blocks(run / 'stats.txt')[-1]
    pf = h['l1icaches'][1]['prefetcher']['prefetchers'][1]['path']
    l2 = h['l2caches'][1]['path']
    fec = s[pf + '.finalizedFECs']
    assert fec == s[pf + '.fecLinesByCause::total']
    seconds = s['simTicks'] / s['simFreq']
    controllers = board['memory']['mem_ctrl']
    if isinstance(controllers, dict): controllers = [controllers]
    dram = 0
    for controller in controllers:
        d = controller['dram']; prefix = d['path'] + '.'
        burst = d['device_bus_width'] * d['devices_per_rank'] * d['burst_length'] // 8
        for bk, nk in (('dramBytesRead', 'readBursts'), ('dramBytesWritten', 'writeBursts')):
            assert s[prefix + bk] == s[prefix + nk] * burst
            dram += s[prefix + bk]
    traffic = s[h['l3bus']['path'] + '.pktSize_' + l2 + '.mem_side_port::' +
                h['l3cache']['path'] + '.cpu_side_port']
    result.update(fec_mpki=1000 * fec / result['instructions'],
        l2_mpki=1000 * s[l2 + '.demandMisses::total'] / result['instructions'],
        l2_l3_GB_s=traffic / seconds / 1e9, dram_GB_s=dram / seconds / 1e9)
    return entry, cfg, result


def accepted(path):
    a = json.loads(path.read_text())
    assert a['validation']['passed'] and a['failures'] == a['retries'] == 0
    assert not a['residual_runner_or_gem5_processes']
    return a


def change(a, b):
    return 100 * (a / b - 1) if b else None


def geo(values):
    values = list(values)
    return math.exp(sum(math.log(x) for x in values) / len(values))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--experiment', type=Path, required=True)
    p.add_argument('--base-registry', type=Path, required=True)
    p.add_argument('--p2-experiment', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args(); root = args.experiment.resolve()
    m = json.loads((root / 'manifest.json').read_text())
    status = json.loads((root / 'status.json').read_text())
    assert status['completed'] == status['total'] == m['runs'] == 143 and status['failed'] == 0
    assert m['reward_mode'] == 'ipc' and not residual(root)
    assert digest(root / 'binary/gem5.fast') == m['binary_sha256']
    # The suite comparison is written only after all 143 independent gates.
    selections = list(csv.DictReader((root / 'analysis/selection-comparison.csv').open()))
    assert len(selections) == 143
    registry = json.loads(args.base_registry.read_text())
    assert registry['status'] == 'validated' and not registry['ptw_cache_enabled']
    assert registry['warmup'] == m['warmup_insts'] and registry['measurement'] == m['measurement_insts']
    assert digest(Path(registry['binary_path'])) == registry['binary_sha256']
    oldm = json.loads((args.p2_experiment / 'manifest.json').read_text())
    olds = json.loads((args.p2_experiment / 'status.json').read_text())
    assert olds['completed'] == olds['total'] == oldm['runs'] and olds['failed'] == 0
    assert not residual(args.p2_experiment)
    assert oldm['warmup_insts'] == m['warmup_insts'] and oldm['measurement_insts'] == m['measurement_insts']
    names = m['workloads']; policies = m['online_parameters']
    bases = {n: checked_base(registry, n, m['warmup_insts'], m['measurement_insts']) for n in names}
    old = {n: accepted(args.p2_experiment / 'analysis/online-P2' / n / 'acceptance.json') for n in names}
    rows = []; times = []; checked_hashes = set(); config_diffs = {}
    for variant, policy in policies.items():
        for name in names:
            a = accepted(root / 'analysis' / variant / name / 'acceptance.json')
            assert a['reward_mode'] == 'ipc'
            selected, online = a['learned_best_fixed_replay'], a['online']
            entry, base_cfg, base = bases[name]
            assert Path(selected['run']).name == Path(online['run']).name == 'simpoint-' + str(entry['sid'])
            # Prove that P2 selection comparisons use the same fixed sweep.
            prior = list(csv.DictReader((args.p2_experiment / 'analysis/online-P2' / name / 'metrics.csv').open()))
            current = list(csv.DictReader((root / 'analysis' / variant / name / 'metrics.csv').open()))
            hashes = lambda rs: {r['configuration']: r['stats_sha256'] for r in rs if r['configuration'] != 'online'}
            assert hashes(prior) == hashes(current)
            for measured in (selected, online):
                run = Path(measured['run'])
                if run not in checked_hashes:
                    assert digest(run / 'stats.txt') == measured['stats_sha256']
                    assert digest(run / 'config.json') == measured['config_sha256']
                    checked_hashes.add(run)
            if name not in config_diffs:
                cfg = json.loads((Path(selected['run']) / 'config.json').read_text())
                config_diffs[name] = differences(base_cfg, cfg)
            windows = read_windows(online['run'])
            last = windows[-100:]
            chosen = int(a['learned_best']['arm'])
            gains = [float(r['ipc_improvement']) for r in windows]
            row = dict(workload=name, policy=policy['label'],
                selected_configuration=selected['configuration'],
                policy_best_configuration=a['best_fixed']['configuration'],
                ipc_best_configuration=a['best_fixed_ipc']['configuration'],
                selected_policy_reward_rank=a['learned_fixed_reward_rank'],
                selected_ipc_rank=1 + sum(float(r['ipc']) > selected['ipc'] + 1e-12
                                         for r in current if r['configuration'] != 'online'),
                policy_reward_gap=a['best_fixed']['roi_reward'] - selected['roi_reward'],
                selected_ipc_vs_fixed_best_pct=change(selected['ipc'], a['best_fixed_ipc']['ipc']),
                p2_configuration=old[name]['learned_best_fixed_replay']['configuration'],
                selected_ipc_vs_p2_pct=change(selected['ipc'], old[name]['learned_best_fixed_replay']['ipc']),
                online_ipc_vs_p2_pct=change(online['ipc'], old[name]['online']['ipc']),
                selected_bandwidth_feasible=selected['bandwidth_feasible'],
                windows=len(windows), switches=a['validation']['switched_windows'],
                switch_window_fraction=a['validation']['switched_windows'] / len(windows),
                violation_window_fraction=a['bandwidth_violation_windows'] / len(windows),
                selected_last100_fraction=sum(int(r['arm']) == chosen for r in last) / len(last),
                ipc_gain_clipped_fraction=sum(abs(g) > 1 for g in gains) / len(gains),
                excluded_instruction_fraction=sum(float(r['excluded_instructions']) for r in windows) / online['instructions'],
                selected_run=selected['run'], online_run=online['run'])
            for key in ('step_accesses', 'switch_warmup_accesses', 'gamma', 'exploration', 'ipc_bandwidth_penalty'):
                row[key] = policy[key]
            for key in METRICS:
                row['base_' + key] = base[key]
                row['selected_' + key] = selected[key]
                row['selected_' + key + '_vs_base_pct'] = change(selected[key], base[key])
                row['online_' + key] = online[key]
                row['online_' + key + '_vs_base_pct'] = change(online[key], base[key])
            rows.append(row); times.append(a['completion_time'])
    summary = []
    for variant, policy in policies.items():
        group = [r for r in rows if r['policy'] == policy['label']]
        item = dict(policy=policy['label'], **{k: policy[k] for k in (
            'step_accesses', 'switch_warmup_accesses', 'gamma', 'exploration', 'ipc_bandwidth_penalty')})
        for role in ('selected', 'online'):
            item[role + '_ipc_vs_base_geomean_pct'] = 100 * (geo(r[role+'_ipc']/r['base_ipc'] for r in group)-1)
            item[role + '_ipc_vs_p2_geomean_pct'] = 100 * (geo(1+r[role+'_ipc_vs_p2_pct']/100 for r in group)-1)
        item.update(selected_ipc_gap_to_fixed_best_geomean_pct=100*(geo(1+r['selected_ipc_vs_fixed_best_pct']/100 for r in group)-1),
            ipc_optimal_selections=sum(r['selected_ipc_rank']==1 for r in group),
            reward_optimal_selections=sum(r['selected_policy_reward_rank']==1 for r in group),
            bandwidth_feasible_selections=sum(r['selected_bandwidth_feasible'] for r in group),
            selected_ipc_wins_vs_p2=sum(r['selected_ipc_vs_p2_pct']>1e-9 for r in group),
            selected_ipc_losses_vs_p2=sum(r['selected_ipc_vs_p2_pct']<-1e-9 for r in group))
        summary.append(item)
    # Materialize only after every input has passed, with no partial aggregate.
    args.out.mkdir(parents=True, exist_ok=False)
    write_csv(args.out / 'all-policy-workload-metrics.csv', rows)
    write_csv(args.out / 'policy-summary.csv', summary)
    write_csv(args.out / 'selected-configurations.csv', [dict(policy=policy['label'], **{
        n: next(r['selected_configuration'] for r in rows if r['workload']==n and r['policy']==policy['label'])
        for n in names}) for policy in policies.values()])
    evidence = dict(accepted_at=datetime.now().astimezone().isoformat(),
        simulation_completed_at=max(times), completed=143, total=143, failures=0, retries=0,
        residual_processes=residual(root), controller_binary_sha256=m['binary_sha256'],
        fixed_binary_sha256=m['reused_fixed']['binary_sha256'],
        base_version=registry['measurement_version'], base_binary_sha256=registry['binary_sha256'],
        p2_binary_sha256=oldm['binary_sha256'], base_configuration_differences=config_diffs,
        limitation='Different binaries and training architectures; descriptive historical comparison. '
                   'Selected fixed results are reused measurements, not new fixed replays. One SimPoint per workload; no replication.',
        aggregation='Geometric mean only for per-workload IPC ratios; no aggregate MPKI or bandwidth claim.')
    (args.out / 'validation.json').write_text(json.dumps(evidence, indent=2)+'\n')
    plot(args.out, rows, summary, names, policies)
    page = ['<!doctype html><meta charset="utf-8"><title>H2DV IPC suite</title>',
        '<style>body{font:14px sans-serif;margin:24px}table{border-collapse:collapse;margin-bottom:25px}td,th{padding:7px;border:1px solid #ccc;text-align:right}</style>',
        '<h1>H2DV IPC suite: selected fixed measurements vs Base PDIP</h1>',
        '<p>'+html.escape(evidence['limitation'])+'</p>']
    for policy in policies.values():
        page += ['<h2>'+policy['label']+'</h2><table><tr><th>Workload</th><th>Selected</th>'+''.join(
            '<th>'+k+' change %</th>' for k in METRICS)+'<th>Online IPC change %</th></tr>']
        for r in rows:
            if r['policy'] != policy['label']: continue
            page += ['<tr><td>'+html.escape(r['workload'])+'</td><td>'+r['selected_configuration']+'</td>'+''.join(
                '<td>'+('N/A' if r['selected_'+k+'_vs_base_pct'] is None else f"{r['selected_'+k+'_vs_base_pct']:+.3f}")+'</td>'
                for k in METRICS)+f"<td>{r['online_ipc_vs_base_pct']:+.3f}</td></tr>"]
        page += ['</table>']
    (args.out / 'results.html').write_text('\n'.join(page))
    print(json.dumps(summary, indent=2))


def plot(out, rows, summary, names, policies):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    fig, axes = plt.subplots(2, 3, figsize=(24, 13), constrained_layout=True)
    for ax, key in zip(axes.flat, list(METRICS)+['online_ipc']):
        field = key+'_vs_base_pct' if key=='online_ipc' else 'selected_'+key+'_vs_base_pct'
        values = [[next(r[field] for r in rows if r['workload']==n and r['policy']==p['label'])
                   for n in names] for p in policies.values()]
        labels = [n.removeprefix('benchbase-').replace('.no_security_features','') for n in names]
        if key in ('ipc','online_ipc'):
            for v, s in zip(values, summary):
                v.append(s[('online' if key=='online_ipc' else 'selected')+'_ipc_vs_base_geomean_pct'])
            labels += ['GeoMean']
        data = np.array(values, dtype=float); limit = max(1,np.nanmax(abs(data)))
        im = ax.imshow(data, aspect='auto', cmap='RdYlGn' if 'ipc' in key else 'RdYlGn_r', vmin=-limit, vmax=limit)
        ax.set_xticks(range(len(labels)),labels,rotation=45,ha='right')
        ax.set_yticks(range(len(policies)),[p['label'] for p in policies.values()])
        ax.set_title(('Online IPC' if key=='online_ipc' else 'Selected fixed '+key)+' vs Base PDIP (%)')
        for i in range(len(data)):
            for j in range(len(labels)): ax.text(j,i,f'{data[i,j]:+.1f}',ha='center',va='center',fontsize=7)
        fig.colorbar(im,ax=ax)
    fig.suptitle('143/143 accepted; historical comparisons across binaries / architectures')
    for ext in ('png','pdf'): fig.savefig(out/('all-policies-vs-base.'+ext),dpi=180)
    plt.close(fig)


if __name__ == '__main__': main()
