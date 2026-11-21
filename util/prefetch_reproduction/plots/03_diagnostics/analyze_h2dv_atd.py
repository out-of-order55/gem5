#!/usr/bin/env python3
"""Validate shared-ATD points; incomplete matrices never produce aggregates."""
import argparse
from collections import Counter
import csv
from datetime import datetime
import json
import math
import itertools
from pathlib import Path
import sys

from h2dv_ducb_metrics import digest, read_metrics
from h2dv_trace import connect, read_summary, read_windows
from analyze_h2dv_ducb import residual
from analyze_pdip_e2dv_matched import read_run, differences
from common import stats_blocks
ROOT=Path(__file__).resolve().parents[4]
sys.path.insert(0,str(ROOT/'util/prefetch_reproduction/plots/05_smoke_setup'))
from validate_h2dv_atd import validate


def label(a): return f'S{[64,128,256,512,1024][a//3]}W{[6,12,18][a%3]}'
def csv_write(p,rows):
    with p.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
def gm(rs,key): return math.exp(sum(math.log(r[key]) for r in rs)/len(rs))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--experiment',type=Path,required=True)
    p.add_argument('--base-registry',type=Path,required=True)
    p.add_argument('--fixed-registry',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--allow-incomplete',action='store_true',
                   help='Report accepted points and failures without partial aggregates')
    a=p.parse_args();root=a.experiment.resolve()
    manifest=json.loads((root/'manifest.json').read_text());status=json.loads((root/'status.json').read_text())
    commands=json.loads((root/'commands.json').read_text())
    assert status['total']==len(commands)
    complete=status['completed']==status['total'] and status['failed']==0
    assert complete or a.allow_incomplete
    weights=manifest['atd_weights']
    assert not residual(root)
    assert digest(root/'binary/gem5.fast')==manifest['binary_sha256']
    base_reg=json.loads(a.base_registry.read_text());fixed_reg=json.loads(a.fixed_registry.read_text())
    assert base_reg['status']==fixed_reg['status']=='validated'
    base_root=Path(base_reg['experiment_root']);base={};configs={};checks=[];config_diffs={}
    for r in base_reg['runs']:
        run=base_root/r['path']
        assert digest(run/'stats.txt')==r['stats_sha256'] and digest(run/'config.json')==r['config_sha256']
        configs[r['workload']],base[r['workload']]=read_run(run,10000000,100000000,False)
    fixed={(r['workload'],r['configuration']):r for r in csv.DictReader(Path(fixed_reg['csv']).open())}
    names=manifest['workloads'];points=[];occupancy=[];margins=[];traces={};seen_fixed=set();failures=[]
    for command in commands:
        run=Path(command['run']);name=command['workload'];weight=command['atd_weight']
        e=json.loads((run/'exit-status.json').read_text());assert e['argv']==command['argv']
        if not e['complete'] or e['returncode']!=0:
            assert a.allow_incomplete
            log=(run/'gem5.log').read_text(errors='replace')
            dm=run/'board.workload.dmesg'
            failures.append(dict(workload=name,weight=weight,returncode=e['returncode'],
                completion_markers=log.count('end of SimPoint interval'),
                kernel_panic='Kernel panic in simulated system' in log,
                dmesg=str(dm) if dm.exists() else None,run=str(run)))
            continue
        checked=validate(run,10000000,100000000);checks.append(dict(workload=name,**checked))
        m=read_metrics(run,10000000,100000000);cfg=json.loads((run/'config.json').read_text())
        cpu_diffs=differences(configs[name]['board']['processor'],cfg['board']['processor'])
        assert all('.interrupts[0].' in path and path.endswith('.peer') and
                   str(old).split('[')[0]==str(new).split('[')[0] for path,old,new in cpu_diffs)
        assert not differences(configs[name]['board']['memory'],cfg['board']['memory'])
        base_cmd=json.loads((Path(base[name]['run'])/'command.json').read_text())
        for flag in ('--workload','--sid','--kernel','--disk','--checkpoint-dir','--simpoint-dir'):
            assert base_cmd[base_cmd.index(flag)+1]==command['argv'][command['argv'].index(flag)+1]
        config_diffs[f'{name}/hit{weight}']=differences(configs[name],cfg)
        ws=read_windows(run);s=read_summary(run);best=label(s['best_arm']);f=fixed[name,best]
        if (name,best) not in seen_fixed:
            assert digest(Path(f['run'])/'stats.txt')==f['stats_sha256']
            assert digest(Path(f['run'])/'config.json')==f['config_sha256']
            seen_fixed.add((name,best))
        blocks=stats_blocks(run/'stats.txt');st=blocks[-1];h=cfg['board']['cache_hierarchy'];pf=h['l1icaches'][1]['prefetcher']['prefetchers'][1]['path'];pre=h['l2caches'][1]['path']+'.pdipMetadata.'
        counts=Counter(w['arm'] for w in ws);cycles=Counter()
        for w in ws:cycles[w['arm']]+=w['cpu_cycles']+w['excluded_cpu_cycles']
        traces[name,weight]=[(w['arm'],w['next_arm']) for w in ws]
        exn=s['excluded_delta'][6];excy=s['excluded_delta'][7]
        row=dict(workload=name,weight=weight,base_ipc=base[name]['ipc'],online_ipc=m['ipc'],
            speedup_vs_base=m['ipc']/base[name]['ipc'],change_pct=100*(m['ipc']/base[name]['ipc']-1),
            selected=best,selected_fixed_ipc=float(f['ipc']),selected_fixed_speedup=float(f['ipc'])/base[name]['ipc'],
            selected_fixed_change_pct=100*(float(f['ipc'])/base[name]['ipc']-1),windows=len(ws),switches=s['switches'],
            dominant=label(counts.most_common(1)[0][0]),max18_windows=counts[14],max18_window_pct=100*counts[14]/len(ws),
            max18_closed_cycle_pct=100*cycles[14]/sum(cycles.values()),
            sampled_data_queries=checked['closed_scored_data_queries'],sampled_meta_queries=checked['closed_scored_meta_queries'],
            fec_mpki=m['metrics'][0],l2_mpki=m['metrics'][1],bw23_GB_s=m['metrics'][2]*m['sim_freq']/1e9,
            dram_GB_s=m['metrics'][3]*m['sim_freq']/1e9,resize_writebacks=st[pre+'resizeWritebacks'],
            lazy_claims=st[pre+'lazyClaims'],lazy_claim_writebacks=st[pre+'lazyClaimWritebacks'],
            excluded_cycle_pct=100*excy/m['cpu_cycles'],
            ipc_without_closed_exclusions=(m['instructions']-exn)/(m['cpu_cycles']-excy),
            stats_sha256=m['stats_sha256'],db_sha256=digest(run/'h2dv.sqlite'),run=str(run))
        row.update({f'feedback_{k}': v for k,v in checked.get('feedback_event_totals', {}).items()})
        points.append(row)
        for arm in range(15):
            occupancy.append(dict(workload=name,weight=weight,configuration=label(arm),windows=counts[arm],
                window_pct=100*counts[arm]/len(ws),closed_cycles=cycles[arm]))
        with connect(run) as c:
            scores=[dict(r) for r in c.execute('select * from atd_scores order by window,arm')]
        for w in ws:
            ss=scores[(w['window']-1)*15:w['window']*15]
            for other in (12,13):
                gain=ss[14]['meta_hits']-ss[other]['meta_hits'];loss=ss[other]['data_hits']-ss[14]['data_hits']
                margins.append(dict(workload=name,weight=weight,window=w['window'],current=label(w['arm']),
                    next=label(w['next_arm']),comparison='S1024W18-minus-'+label(other),
                    extra_meta_hits=gain,lost_data_hits=loss,net_score=ss[14]['score']-ss[other]['score'],
                    max18_score=ss[14]['score'],other_score=ss[other]['score']))
    assert not residual(root)
    aggregates=[]
    assert len(points)==status['completed'] and len(failures)==status['failed']
    for weight in weights if complete else []:
        for scope in ('all11','without-Kafka'):
            rs=[r for r in points if r['weight']==weight and (scope=='all11' or r['workload']!='kafka.final')]
            aggregates.append(dict(weight=weight,scope=scope,workloads=len(rs),online_geomean_pct=100*(gm(rs,'speedup_vs_base')-1),
                selected_historical_fixed_geomean_pct=100*(gm(rs,'selected_fixed_speedup')-1)))
    same=[]
    for name in names:
        for left,right in itertools.combinations(weights,2):
            if (name,left) in traces and (name,right) in traces:
                same.append(dict(workload=name,left_weight=left,right_weight=right,
                    same_decisions=traces[name,left]==traces[name,right]))
    with connect(Path(commands[0]['run'])) as c:
        bases=[int(x) for x in c.execute("select value from metadata where key='atd_sample_bases'").fetchone()[0].split(',')]
    reverse=lambda x:int(f'{x:010b}'[::-1],2)
    physical=sorted(reverse(b+64*t) for b in bases for t in range(16))
    coverage=dict(seed=manifest['atd_seed'],base_logical_sets=bases,physical_sets=physical,
        lower_half_sets=sum(x<512 for x in physical),upper_half_sets=sum(x>=512 for x in physical),
        note='A fixed random sample is not guaranteed representative of access frequency; validate multiple seeds before causal claims.')
    margin_totals=[]
    for name in names:
        for weight in weights:
            for other in (12,13):
                rs=[r for r in margins if r['workload']==name and r['weight']==weight and r['comparison']=='S1024W18-minus-'+label(other)]
                if not rs: continue
                margin_totals.append(dict(workload=name,weight=weight,comparison='S1024W18-minus-'+label(other),
                    extra_meta_hits=sum(r['extra_meta_hits'] for r in rs),lost_data_hits=sum(r['lost_data_hits'] for r in rs),
                    net_score=sum(r['net_score'] for r in rs)))
    out=a.out.resolve();out.mkdir(parents=True,exist_ok=False)
    (out/'sample-coverage.json').write_text(json.dumps(coverage,indent=2)+'\n')
    csv_write(out/'score-margin-totals.csv',margin_totals)
    csv_write(out/'per-workload.csv',points)
    if aggregates: csv_write(out/'aggregate.csv',aggregates)
    csv_write(out/'occupancy.csv',occupancy);csv_write(out/'score-margins.csv',margins);csv_write(out/'identical-decisions.csv',same)
    (out/'configuration-differences.json').write_text(json.dumps(config_diffs,indent=2)+'\n')
    gate=dict(passed=complete,accepted_points=len(points),completed=len(points),total=len(commands),
        failures=failures,retries=0,aggregate_computed=bool(aggregates),
        last_status_at=status['updated_at'],checked_at=datetime.now().astimezone().isoformat(),residual_processes=[],
        binary_sha256=manifest['binary_sha256'],base_binary_sha256=base_reg['binary_sha256'],
        checks=checks,limitations=['Online/Base comparison is cross-binary; CPU, memory and input argv verified.',
            'Selected fixed results are historical eager measurements, not lazy fixed replays.',
            'Shared short-tag LRU is a functional capacity model on actual access streams; no IPC oracle.',
            'Single SimPoint and trial; sampled sets fixed at seed1; no statistical confidence intervals.'])
    (out/'validation.json').write_text(json.dumps(gate,indent=2)+'\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    labels=[n.replace('benchbase-','').replace('.no_security_features','').replace('.final','').replace('.dacapo-new','') for n in names]+(['GeoMean'] if complete else [])
    fig,ax=plt.subplots(figsize=(14,5),constrained_layout=True)
    for i,weight in enumerate(weights):
        lookup={r['workload']:r['change_pct'] for r in points if r['weight']==weight}
        vals=[lookup.get(n,float('nan')) for n in names]
        if complete: vals.append(next(r['online_geomean_pct'] for r in aggregates if r['weight']==weight and r['scope']=='all11'))
        ax.bar(np.arange(len(labels))+(i-1)*.25,vals,width=.25,label=f'metadata hit +{weight}')
    ax.axhline(0,color='black',lw=.7);ax.set_xticks(range(len(labels)),labels,rotation=30,ha='right')
    ax.set_ylabel('Online IPC change vs archived Base PDIP (%)');ax.legend()
    if not complete: ax.set_title('Incomplete matrix: failed points omitted; no aggregate')
    for ext in ('png','pdf'):fig.savefig(out/f'online-vs-base.{ext}',dpi=180)
    plt.close(fig)
    print(json.dumps(dict(analysis=str(out),aggregates=aggregates,same_decisions=same),indent=2))

if __name__=='__main__':main()
