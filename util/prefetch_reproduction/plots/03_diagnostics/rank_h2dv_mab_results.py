#!/usr/bin/env python3
"""Rank complete historical MAB profiles against explicit archived references."""
import argparse
import csv
from datetime import datetime
import json
import math
from pathlib import Path

from analyze_h2dv_ducb import residual
from h2dv_ducb_metrics import digest, read_metrics


def load(path):
    return json.loads(Path(path).read_text())


def csv_rows(path):
    return list(csv.DictReader(Path(path).open()))


def write_csv(path, rows):
    with path.open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def geo(values):
    values = list(values)
    return math.exp(sum(math.log(x) for x in values)/len(values))


def label(name):
    s = name.removeprefix('benchbase-').split('.')[0]
    return s.upper() if s in ('tatp', 'tpcc2', 'ycsb') else s.capitalize()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--running-root', type=Path, required=True)
    p.add_argument('--fixed-registry', type=Path, required=True)
    p.add_argument('--base-registry', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    assert not a.out.exists()
    fixed, base = load(a.fixed_registry), load(a.base_registry)
    assert fixed['status'] == base['status'] == 'validated'
    fixed_csv = Path(fixed['csv'])
    acceptance = load(fixed['acceptance'])
    assert acceptance['passed'] and acceptance['completed'] == acceptance['total'] == 352
    assert digest(fixed_csv) == acceptance['artifact_sha256'][str(fixed_csv.relative_to(fixed['experiment_root']))]
    assert digest(base['csv']['pdip']) == base['baseline_csv_sha256']
    bases = {r['workload']:r['ipc'] for r in base['runs']}
    names = list(bases)
    grid = {(r['workload'],r['configuration']):r for r in csv_rows(fixed_csv)}
    groups, evidence = [], []

    def add(root, variant, selected, policy, core_only, binary, kind):
        assert len(selected) == 11 and {r['workload'] for r in selected} == set(names)
        assert not residual(root)
        rows = []
        for item in selected:
            n, conf = item['workload'], item['configuration']
            point = grid[n, conf]
            rows.append(dict(experiment=str(root), variant=variant, workload=n,
                selected_configuration=conf, selected_archived_fixed_ipc=float(point['ipc']),
                base_pdip_ipc=bases[n],
                selected_fixed_ratio=float(point['ipc'])/bases[n],
                selected_fixed_change_pct=100*(float(point['ipc'])/bases[n]-1),
                online_ipc=float(item['online_ipc']), online_ratio=float(item['online_ipc'])/bases[n],
                online_change_pct=100*(float(item['online_ipc'])/bases[n]-1),
                online_binary_sha256=binary, core1_only_pdip=core_only,
                same_binary_as_base=binary==base['binary_sha256'],
                selection_kind=kind, online_run=item['run']))
        groups.append(dict(experiment=str(root), variant=variant, policy=policy,
            rows=rows, core1_only_pdip=core_only, kind=kind))

    # Accepted scalar and tuning suites (P0-P11, IPC I0-I12, 16-arm and
    # retest/nearby/combined). Exclude incomplete runs and short smoke tests.
    for root in sorted(a.running_root.glob('h2dv-*')):
        if not root.is_dir() or not (root/'manifest.json').exists() or not (root/'status.json').exists():
            continue
        m, s = load(root/'manifest.json'), load(root/'status.json')
        if (m.get('workload') != 'all' or m.get('warmup_insts') != 10_000_000 or
                m.get('measurement_insts') != 100_000_000 or
                s['completed'] != s['total'] or s['failed']):
            continue
        policies = m.get('online_parameters', {})
        if not policies and root.name == 'h2dv-ducb-all-nobw-10m100m-20261113-225454':
            policies = {'online': {k:m[k] for k in ('step_accesses','switch_warmup_accesses',
                'gamma','exploration','reward_weights','bandwidth_penalty')}}
        for variant, policy in policies.items():
            selected, accepted_paths = [], []
            for name in names:
                paths = [root/'analysis'/variant/name/'acceptance.json']
                if len(policies)==1:
                    paths.append(root/'analysis'/name/'acceptance.json')
                ap = next((p for p in paths if p.exists()), None)
                if ap is None:
                    break
                d = load(ap)
                assert d['validation']['passed'] and d['failures']==0
                assert not d['residual_runner_or_gem5_processes']
                arm = d['learned_best']
                conf = f"S{arm['sets']}W{arm['ways']}" if arm['sets'] else 'L1-only'
                selected.append(dict(workload=name, configuration=conf,
                    online_ipc=d['online']['ipc'], run=d['online']['run']))
                accepted_paths.append(dict(path=str(ap),sha256=digest(ap)))
            if len(selected)==11:
                add(root,variant,selected,policy,m.get('pdip_measurement_core_only',False),
                    m['binary_sha256'],'learned best mean')
                evidence.extend(accepted_paths)

    # Complete recent profiles have dedicated accepted analysis layouts.
    extra = [
        ('h2dv-legacy-I5I7-15arm-core1-10m100m-20261117-123949',
         'analysis-I5-20261117-v2', 'online_ipc', 'selected_configuration', 'run', 'legacy'),
        ('h2dv-continuous-I5I7-15arm-core1-10m100m-20261116-225351',
         'analysis-online-20261117', 'ipc', 'last_round_winner', 'run', 'last completed round winner'),
        ('h2dv-softreset-I5I7-50-100-core1-10m100m-20261117-135253',
         'analysis-20261118', 'ipc', 'final_incumbent_configuration', None, 'final incumbent'),
    ]
    for experiment, analysis, ipc_col, conf_col, run_col, kind in extra:
        root = a.running_root/experiment
        ap = root/analysis/'validation.json'
        validation = load(ap)
        if kind=='final incumbent':
            assert validation['independently_validated_runs']==22
        else:
            assert validation['passed']
        evidence.append(dict(path=str(ap),sha256=digest(ap)))
        table = csv_rows(root/analysis/'per-workload.csv')
        for profile in dict.fromkeys(r['profile'] for r in table):
            m = load(root/profile/'manifest.json')
            selected=[]
            for r in table:
                if r['profile']!=profile:
                    continue
                run = r[run_col] if run_col else str(next((root/profile/r['workload']).glob('online-hierarchical/*/simpoint-*')))
                selected.append(dict(workload=r['workload'],configuration=r[conf_col],
                    online_ipc=r[ipc_col],run=run))
            add(root,profile,selected,{k:m.get(k) for k in ('gamma','exploration',
                'step_accesses','switch_warmup_accesses','ipc_bandwidth_penalty',
                'calibration_epochs','sets_epochs','ways_epochs','soft_reset_epochs')},
                True,m['binary_sha256'],kind)

    summaries=[]
    for group in groups:
        rows=group['rows']
        summaries.append(dict(experiment=group['experiment'],variant=group['variant'],
            workloads=11,core1_only_pdip=group['core1_only_pdip'],selection_kind=group['kind'],
            selected_fixed_geomean_change_pct=100*(geo(r['selected_fixed_ratio'] for r in rows)-1),
            online_geomean_change_pct=100*(geo(r['online_ratio'] for r in rows)-1),
            policy_json=json.dumps(group['policy'],sort_keys=True)))
    summaries.sort(key=lambda r:r['selected_fixed_geomean_change_pct'],reverse=True)
    winners=summaries[:3]
    online_top=sorted(summaries,key=lambda r:r['online_geomean_change_pct'],reverse=True)[:3]
    selected_ids={(r['experiment'],r['variant']) for r in winners+online_top}
    # Refresh raw top-profile measurements, closure and accepted file hashes.
    raw_checks=[]
    for group in groups:
        if (group['experiment'],group['variant']) not in selected_ids:
            continue
        manifest=load(Path(group['experiment'])/'manifest.json')
        assert digest(Path(group['experiment'])/'binary/gem5.fast')==manifest['binary_sha256']
        for row in group['rows']:
            run=Path(row['online_run']);d=read_metrics(run,10_000_000,100_000_000)
            assert math.isclose(d['ipc'],row['online_ipc'],rel_tol=1e-12)
            e=load(run/'exit-status.json');assert e['complete'] and e['returncode']==0
            ap=Path(group['experiment'])/'analysis'/group['variant']/row['workload']/'acceptance.json'
            accepted=load(ap)['online']
            assert d['stats_sha256']==accepted['stats_sha256']
            assert d['config_sha256']==accepted['config_sha256']
            point=grid[row['workload'],row['selected_configuration']]
            assert digest(Path(point['run'])/'stats.txt')==point['stats_sha256']
            assert digest(Path(point['run'])/'config.json')==point['config_sha256']
            raw_checks.append(dict(profile=group['variant'],run=str(run),
                stats_sha256=d['stats_sha256'],config_sha256=d['config_sha256']))
    rows=[r for g in groups for r in g['rows']]
    a.out.mkdir(parents=True)
    write_csv(a.out/'all-profile-ranking.csv',summaries)
    write_csv(a.out/'all-profile-workloads.csv',rows)
    write_csv(a.out/'top3-selected-fixed.csv',[r for r in rows if
        (r['experiment'],r['variant']) in {(x['experiment'],x['variant']) for x in winners}])
    (a.out/'validation.json').write_text(json.dumps(dict(
        passed=True,checked_at=datetime.now().astimezone().isoformat(),
        profiles=len(groups),profile_workloads=len(rows),top_raw_checks=raw_checks,
        accepted_evidence=evidence,fixed_registry=str(a.fixed_registry.resolve()),
        base_registry=str(a.base_registry.resolve()),top3_selected=winners,top3_online=online_top,
        limitations=['All selected configurations evaluated using one current core1-only fixed archive; no new fixed replay.',
            'Historical online profiles differ in binaries and other-core PDIP; descriptive online ranking only.',
            'Continuous hierarchy last-round winner is not a locked policy.',
            'Failed I7 runs, absent soft-reset I7 profiles and active functional matrix are excluded.',
            'One SimPoint per workload, no repeated trials; small ranking differences lack uncertainty estimates.',
            'Existing complete acceptance gates reused for nonwinning historical profiles; top four distinct profiles refreshed.'],
        command_argv=__import__('sys').argv),indent=2)+'\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    plt.rcParams.update({'pdf.fonttype':42,'axes.spines.top':False,'axes.spines.right':False})
    fig,axes=plt.subplots(2,1,figsize=(16,9),layout='constrained')
    x=np.arange(12)
    for i,item in enumerate(winners):
        group=next(g for g in groups if g['experiment']==item['experiment'] and g['variant']==item['variant'])
        for ax,key,summary_key in zip(axes,('selected_fixed_change_pct','online_change_pct'),
                ('selected_fixed_geomean_change_pct','online_geomean_change_pct')):
            values=[next(r[key] for r in group['rows'] if r['workload']==n) for n in names]+[item[summary_key]]
            ax.bar(x+(i-1)*.25,values,.25,label=item['variant'].removeprefix('online-'))
    for ax,title in zip(axes,('Selected geometry: archived fixed IPC vs Base PDIP (common current archive)',
                            'Historical online ROI IPC vs current Base PDIP (different binary and other-core PDIP)')):
        ax.set_xticks(x,[label(n) for n in names]+['GeoMean'],rotation=30,ha='right')
        ax.axhline(0,color='gray',lw=.8);ax.grid(axis='y',alpha=.2);ax.set_axisbelow(True)
        ax.set_ylabel('IPC change (%)');ax.set_title(title);ax.legend(frameon=False)
    fig.suptitle('Top three MAB profiles ranked by selected fixed IPC | 11 workloads | I4 / I5 / I7',fontsize=16)
    for ext in ('png','pdf'):
        fig.savefig(a.out/f'top3.{ext}',dpi=180)
    plt.close(fig)
    print(json.dumps(dict(profiles=len(groups),top3_selected=winners,top3_online=online_top),indent=2))


if __name__=='__main__':
    main()
