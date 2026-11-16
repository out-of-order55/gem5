#!/usr/bin/env python3
"""Describe accepted policy traces without treating windows as matched replays."""
import argparse
import csv
from datetime import datetime
import json
from pathlib import Path
import statistics

from analyze_h2dv_ducb import residual
from h2dv_trace import connect, read_summary, read_windows
from h2dv_ducb_metrics import digest
from report_h2dv_ipc_results import accepted
from common import stats_blocks


def load(path):
    return json.loads(path.read_text())


def write_csv(path, rows):
    with path.open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator='\n')
        w.writeheader(); w.writerows(rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--experiment', required=True, type=Path)
    p.add_argument('--previous', required=True, type=Path)
    p.add_argument('--out', required=True, type=Path)
    args = p.parse_args()
    root, previous = args.experiment.resolve(), args.previous.resolve()
    m, oldm = load(root/'manifest.json'), load(previous/'manifest.json')
    assert not args.out.exists()
    for r, manifest in ((root,m),(previous,oldm)):
        s=load(r/'status.json')
        assert s['completed']==s['total']==manifest['runs'] and s['failed']==0
        assert not residual(r)
    rows, pairs = [], []
    prior_variants = list(dict.fromkeys('online-' + p['label'].split('-')[0] for p in m['online_parameters'].values()))
    assert all(v in oldm['online_parameters'] for v in prior_variants)
    variants = [(previous,v) for v in prior_variants]
    variants += [(root,v) for v in m['online_parameters']]
    for experiment, variant in variants:
        for name in m['workloads']:
            a=accepted(experiment/'analysis'/variant/name/'acceptance.json')
            run=Path(a['online']['run']); w=read_windows(run); summary=read_summary(run)
            assert digest(run/'stats.txt')==a['online']['stats_sha256']
            assert digest(run/'config.json')==a['online']['config_sha256']
            cfg=load(run/'config.json')['board']; stats=stats_blocks(run/'stats.txt')[-1]
            l2=cfg['cache_hierarchy']['l2caches'][1]['path']; best=a['learned_best']['arm']
            selected=[r for r in w if r['arm']==best]
            updates=[]
            if experiment==root:
                with connect(run) as c:
                    updates=[dict(r) for r in c.execute('SELECT * FROM policy_updates ORDER BY window')]
            learns=[u for u in updates if u['learning_update']]
            forced=[u for u in learns if u['forced']]
            reference=[r for r in w if r['arm']==7]
            ws={r['window']:r for r in w}; group=[]
            for u in learns:
                if not u['candidate_window']:continue
                left,candidate,right=[ws[u[k]] for k in ('left_window','candidate_window','right_window')]
                pair=dict(workload=name,policy=variant.removeprefix('online-'),
                    left_window=left['window'],candidate_window=candidate['window'],right_window=right['window'],
                    candidate_configuration='L1-only' if not candidate['sets'] else f"S{candidate['sets']}W{candidate['ways']}",
                    left_ipc=left['ipc'],candidate_ipc=candidate['ipc'],right_ipc=right['ipc'],
                    local_reference_ipc=u['local_reference_ipc'],learning_reward=u['learning_reward'],
                    forced=u['forced'],selected_finally=candidate['arm']==best,
                    left_instructions=left['instructions'],candidate_instructions=candidate['instructions'],
                    right_instructions=right['instructions'],
                    reference_difference_pct=100*abs(left['ipc']-right['ipc'])/u['local_reference_ipc'])
                pairs.append(pair);group.append(pair)
            forced_windows=[ws[u['candidate_window'] or u['window']] for u in forced]
            excluded=summary['excluded_delta']
            row=dict(workload=name,policy=variant.removeprefix('online-'),windows=len(w),
                switched_windows=a['validation']['switched_windows'],
                switch_window_pct=100*a['validation']['switched_windows']/len(w),
                learning_updates=len(learns) if updates else len(w),
                forced_updates=len(forced),
                forced_time_pct=100*sum(r['end_tick']-r['window_start_tick'] for r in forced_windows)/a['online']['ticks'],
                reference_window_pct=100*len(reference)/len(w),
                transition_time_pct=100*excluded[0]/a['online']['ticks'],
                full_roi_ipc=a['online']['ipc'],
                scored_intervals_ipc=sum(r['instructions'] for r in w)/sum(r['cpu_cycles'] for r in w),
                transition_intervals_ipc=excluded[6]/excluded[7] if excluded[7] else '',
                roi_fec_misses=a['online']['fec_misses'],roi_l2_misses=a['online']['l2_misses'],
                resize_dirty_writebacks=int(stats[l2+'.pdipMetadata.resizeWritebacks']),
                sets64_scored_instruction_pct=100*sum(r['instructions'] for r in w if r['sets']==64)/a['online']['instructions'],
                selected_configuration='L1-only' if not selected[0]['sets'] else f"S{selected[0]['sets']}W{selected[0]['ways']}",
                selected_physical_windows=len(selected),selected_learning_samples=a['learned_best']['samples'],
                selected_learned_mean=a['learned_best']['mean'],
                selected_scored_ipc=sum(r['instructions'] for r in selected)/sum(r['cpu_cycles'] for r in selected),
                selected_arithmetic_window_ipc=statistics.mean(r['ipc'] for r in selected),
                bracket_pairs=len(group),reference_difference_median_pct=statistics.median(r['reference_difference_pct'] for r in group) if group else '',
                reference_difference_over20_pairs=sum(r['reference_difference_pct']>20 for r in group),
                selected_positive_saturated_pairs=sum(r['selected_finally'] and r['learning_reward']>=1-1e-12 for r in group),
                run=str(run))
            rows.append(row)
    assert len(rows) == (len(prior_variants) + len(m['online_parameters'])) * len(m['workloads'])
    assert all(not residual(r) for r in (root,previous))
    args.out.mkdir(parents=True)
    write_csv(args.out/'all-workload-policy-diagnostics.csv',rows)
    write_csv(args.out/'all-nearby-reference-pairs.csv',pairs)
    (args.out/'validation.json').write_text(json.dumps(dict(passed=True,
        checked_at=datetime.now().astimezone().isoformat(),accepted_new_runs=66,accepted_prior_runs=len(prior_variants)*len(m['workloads']),
        residual_processes=[],record_count=len(rows),pair_count=len(pairs),
        limitations=['No same-phase or same-state counterfactual replay.',
            'Scored interval IPC is descriptive, not hypothetical IPC with switching costs removed.',
            'Reference differences include phase, history and configuration-transition effects.',
            'Prior and new online runs use different binaries. No isolated causal effect.']),indent=2)+'\n')
    plot(args.out, rows, m)
    print(f'Wrote {len(rows)} policy/workload rows and {len(pairs)} reference triples: {args.out}')


def plot(out,rows,m):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    names=m['workloads']; labels=[n.removeprefix('benchbase-').replace('.no_security_features','').replace('.final','').replace('.dacapo-new','') for n in names]
    policies=[v['label'] for v in m['online_parameters'].values()]
    fig,axes=plt.subplots(2,2,figsize=(20,11),constrained_layout=True)
    for ax,key,title in zip(axes.flat,
        ['switch_window_pct','transition_time_pct','forced_time_pct','reference_difference_median_pct'],
        ['Switched physical windows (%)','Drain + switch warmup share of ROI time (%)',
         'Forced candidate windows: share of ROI time (%)','Left/right reference IPC difference: median (%)']):
        values=np.array([[float(value) if value != '' else np.nan for n in names
                          for value in [next(r[key] for r in rows if r['policy']==p and r['workload']==n)]] for p in policies])
        im=ax.imshow(values,aspect='auto',cmap='YlOrRd',vmin=0)
        ax.set_xticks(range(len(names)),labels,rotation=45,ha='right');ax.set_yticks(range(len(policies)),policies)
        for i in range(len(policies)):
            for j in range(len(names)):
                ax.text(j,i,f'{values[i,j]:.1f}' if np.isfinite(values[i,j]) else '-',ha='center',va='center',fontsize=8)
        ax.set_title(title);fig.colorbar(im,ax=ax)
    fig.suptitle(f"Accepted {m['action_count']}-action policy diagnostics | descriptive intervals, no counterfactual speedup",fontsize=16)
    for ext in ('png','pdf'):fig.savefig(out/f'policy-diagnostics.{ext}',dpi=180)
    plt.close(fig)


if __name__=='__main__':main()
