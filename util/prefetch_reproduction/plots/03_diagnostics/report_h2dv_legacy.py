#!/usr/bin/env python3
"""Accept one complete legacy profile; report other profile failures separately."""
import argparse
from collections import Counter
from datetime import datetime
import csv
import json
import math
from pathlib import Path
import re
import sys

from analyze_h2dv_ducb import residual
from analyze_pdip_e2dv_matched import differences, read_run
from h2dv_ducb_metrics import digest, read_metrics, ipc_reward
from h2dv_trace import read_summary, read_windows
from common import stats_blocks
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'05_smoke_setup'))
from validate_h2dv_ducb import validate


def load(p):
    return json.loads(Path(p).read_text())


def dump(p, value):
    p.write_text(json.dumps(value, indent=2)+'\n')


def csv_out(p, rows):
    with p.open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator='\n')
        w.writeheader(); w.writerows(rows)


def geo(values):
    values = list(values)
    return math.exp(sum(math.log(x) for x in values)/len(values))


def label(arm):
    return f"S{arm['sets']}W{arm['ways']}"


def baseline_metrics(run, cfg, measured):
    b = cfg['board']; h = b['cache_hierarchy']; s = stats_blocks(run/'stats.txt')[-1]
    pf = h['l1icaches'][1]['prefetcher']['prefetchers'][1]['path']
    l2 = h['l2caches'][1]['path']; ticks = s['simTicks']; inst = measured['instructions']
    fec = s[pf+'.finalizedFECs']; assert fec == s[pf+'.fecLinesByCause::total']
    bytes23 = s[h['l3bus']['path']+'.pktSize_'+l2+'.mem_side_port::'+h['l3cache']['path']+'.cpu_side_port']
    ctrls = b['memory']['mem_ctrl']; ctrls = [ctrls] if isinstance(ctrls, dict) else ctrls
    dram = sum(s[c['dram']['path']+'.dramBytesRead']+s[c['dram']['path']+'.dramBytesWritten'] for c in ctrls)
    return [fec*1000/inst, s[l2+'.demandMisses::total']*1000/inst, bytes23/ticks, dram/ticks]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--experiment', type=Path, required=True)
    p.add_argument('--profile', required=True)
    p.add_argument('--base-registry', type=Path, required=True)
    p.add_argument('--fixed-registry', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args(); root = a.experiment.resolve(); parent = root/a.profile
    assert not a.out.exists() and not residual(parent)
    m = load(parent/'manifest.json'); status = load(parent/'status.json')
    assert status['completed'] == status['total'] == m['runs'] == 176 and status['failed'] == 0
    assert digest(parent/'binary/gem5.fast') == m['binary_sha256']
    base, fixed = load(a.base_registry), load(a.fixed_registry)
    assert base['status'] == fixed['status'] == 'validated'
    assert m['binary_sha256'] == base['binary_sha256'] == fixed['binary_sha256']
    assert (m['warmup_insts'],m['measurement_insts']) == (base['warmup'],base['measurement']) == (10000000,100000000)
    grid_path = Path(fixed['csv']); grid = list(csv.DictReader(grid_path.open()))
    artifact = load(fixed['acceptance'])['artifact_sha256']
    assert digest(grid_path) == artifact[str(grid_path.relative_to(fixed['experiment_root']))]
    assert len(grid) == 341
    results, metrics, checks, occupancy, archive_repeats, config_diffs, times = [], [], [], [], [], {}, []
    commands = load(parent/'commands.json')
    archive_commands = load(Path(fixed['experiment_root'])/'commands.json')
    assert len(commands) == 176 and len(m['workloads']) == 11
    for name in m['workloads']:
        child = parent/name; ref = load(child/'reference.json')
        selected_commands = [r for r in commands if r['workload'] == name]
        fixed_rows = []; online = None
        for c in selected_commands:
            archived_argv = next(x['argv'] for x in archive_commands if x['workload']==name)
            for flag in ('--workload','--sid','--kernel','--disk','--checkpoint-dir','--simpoint-dir'):
                assert c['argv'][c['argv'].index(flag)+1] == archived_argv[archived_argv.index(flag)+1]
            run = Path(c['run']); e = load(run/'exit-status.json')
            assert e['complete'] and e['returncode'] == 0 and e['argv'] == c['argv']
            assert '--disable-ptw-cache' in c['argv'] and '--pdip-measurement-core-only' in c['argv']
            v = read_metrics(run, m['warmup_insts'],m['measurement_insts']); cfg = load(run/'config.json')
            pf = cfg['board']['cache_hierarchy']['l1icaches']
            assert [len(x['prefetcher']['prefetchers']) for x in pf] == [1,2,1]
            row = dict(workload=name,configuration=c['arm'],ipc=v['ipc'],fec_mpki=v['metrics'][0],l2_mpki=v['metrics'][1],
                l2_l3_GB_s=v['metrics'][2]*v['sim_freq']/1e9,dram_GB_s=v['metrics'][3]*v['sim_freq']/1e9,
                reward=ipc_reward(v['ipc'],ref['raw']['ipc'],v['metrics'],ref['metrics'],m['ipc_bandwidth_penalty']),
                stats_sha256=v['stats_sha256'],config_sha256=v['config_sha256'],run=str(run))
            metrics.append(row); times.append((run/'exit-status.json').stat().st_mtime)
            if c['arm'] == 'online':
                online = (run,cfg,v,row)
                continue
            assert (pf[1]['prefetcher']['prefetchers'][1]['e2dv_sets'],pf[1]['prefetcher']['prefetchers'][1]['e2dv_ways']) == (c['sets'],c['ways'])
            fixed_rows.append(row)
            archived = next(x for x in grid if x['workload']==name and x['configuration']==c['arm'])
            acfg = load(Path(archived['run'])/'config.json')
            diffs = differences(acfg,cfg)
            for path,before,after in diffs:
                assert path == '.board.readfile', (name,c['arm'],path)
                assert digest(before) == digest(after)
            archive_repeats.append(dict(workload=name,configuration=c['arm'],ipc=v['ipc'],archive_ipc=float(archived['ipc']),
                ipc_ratio_to_archive=v['ipc']/float(archived['ipc'])))
        assert len(fixed_rows) == 15 and online is not None
        run,cfg,v,row = online
        validation = validate(run,child/'reference.json',m['warmup_insts'],m['measurement_insts'])
        for k in ('gamma','exploration','step_accesses','switch_warmup_accesses','ipc_bandwidth_penalty'):
            assert validation[k] == m[k]
        assert validation['reward_mode'] == 'ipc'
        checks.append(dict(workload=name,**validation))
        anchor = next(x for x in fixed_rows if x['configuration']=='S256W12')
        assert ref['raw']['stats_sha256'] == anchor['stats_sha256']
        acfg = load(Path(anchor['run'])/'config.json')
        ds = differences(acfg,cfg)
        for path,before,after in ds:
            if path == '.board.h2dv_bandit': continue
            assert path == '.board.readfile',path
            assert digest(before) == digest(after)
        config_diffs[name] = ds
        br = next(x for x in base['runs'] if x['workload']==name); bp = Path(base['experiment_root'])/br['path']
        assert digest(bp/'stats.txt') == br['stats_sha256'] and digest(bp/'config.json') == br['config_sha256']
        bcfg,b = read_run(bp,base['warmup'],base['measurement'],False); bm = baseline_metrics(bp,bcfg,b)
        for path,before,after in differences(bcfg,cfg):
            if path.startswith('.board.h2dv_bandit') or path.startswith('.board.cache_hierarchy.l1icaches[1].prefetcher.prefetchers[1].'): continue
            if path == '.board.cache_hierarchy.pdip_metadata_controls':
                assert before == '<missing>' and len(after) == 1
                assert after[0]['type'] == 'PdipMetadataControl'
                continue
            if path == '.board.cache_hierarchy.membus.mem_side_ports.peer':
                assert after == before[:2]+['board.cache_hierarchy.pdip_metadata_controls.pio']+before[2:]
                continue
            if re.fullmatch(r'\.board\.processor\.cores\[[012]\]\.core\.interrupts\[0\]\.(pio|int_responder)\.peer',path):
                assert re.sub(r'\[(\d+)\]$',lambda x:'['+str(int(x[1])+1)+']',before) == after
                continue
            if path == '.board.readfile':
                assert digest(before) == digest(after)
            else:
                raise AssertionError((name,path))
        s = read_summary(run); windows = read_windows(run)
        learned = label(s['arms'][s['best_arm']]); chosen = next(x for x in fixed_rows if x['configuration']==learned)
        best = max(fixed_rows,key=lambda x:x['ipc']); best_reward = max(fixed_rows,key=lambda x:x['reward'])
        pergrid = [x for x in grid if x['workload']==name]; best_archive = max((x for x in pergrid if int(x['ways']) in (6,12,18)),key=lambda x:float(x['ipc']))
        cycle_share = Counter()
        for w in windows: cycle_share[w['arm']] += w['cpu_cycles']
        dominant = max(cycle_share,key=cycle_share.get)
        r = dict(profile=a.profile,workload=name,base_pdip_ipc=b['ipc'],online_ipc=v['ipc'],online_speedup_vs_base=v['ipc']/b['ipc'],
            selected_configuration=learned,selected_fixed_ipc=chosen['ipc'],selected_fixed_speedup_vs_base=chosen['ipc']/b['ipc'],
            best_fixed15=best['configuration'],best_fixed15_ipc=best['ipc'],best_fixed15_speedup_vs_base=best['ipc']/b['ipc'],
            selected_ipc_rank=1+sum(x['ipc']>chosen['ipc'] for x in fixed_rows),best_fixed_reward=best_reward['configuration'],
            selected_reward_rank=1+sum(x['reward']>chosen['reward'] for x in fixed_rows),
            archived_best15=best_archive['configuration'],archived_best15_speedup_vs_base=float(best_archive['ipc'])/b['ipc'],
            reference_S256W12_ipc=anchor['ipc'],windows=len(windows),switches=validation['switched_windows'],
            violations=validation['violations'],dominant_scored_configuration=label(s['arms'][dominant]),
            dominant_scored_cycle_share=cycle_share[dominant]/sum(cycle_share.values()),
            excluded_cycle_share=s['excluded_delta'][7]/v['cpu_cycles'],
            untried_arms=sum(x['samples']==0 for x in s['arms']),run=str(run))
        for i,k in enumerate(('fec_mpki','l2_mpki','l2_l3_GB_s','dram_GB_s')):
            r['online_'+k] = row[k]
            bv = bm[i]*(v['sim_freq']/1e9 if i>=2 else 1)
            r['base_'+k] = bv
            r['online_'+k+'_ratio_vs_base'] = row[k]/bv
        results.append(r)
        for i,arm in enumerate(s['arms']):
            occupancy.append(dict(workload=name,configuration=label(arm),windows=arm['samples'],
                scored_cycle_share=cycle_share[i]/sum(cycle_share.values()),mean_reward=arm['mean']))
    assert len(results)==11 and len(metrics)==176 and not residual(parent)
    other = []
    for d in sorted(root.iterdir()):
        if d==parent or not (d/'status.json').exists(): continue
        st = load(d/'status.json'); errors=[]
        for f in sorted(d.rglob('exit-status.json')):
            e=load(f)
            if e['complete']: continue
            errors.append(dict(run=str(f.parent),returncode=e['returncode'],first_log_line=(f.parent/'gem5.log').read_text().splitlines()[0]))
        other.append(dict(profile=d.name,completed=st['completed'],total=st['total'],state_counts=dict(Counter(st['arms'].values())),
            residual_processes=residual(d),errors=errors))
    aggregate = dict(profile=a.profile,workloads=11)
    for k in ('online_speedup_vs_base','selected_fixed_speedup_vs_base','best_fixed15_speedup_vs_base','archived_best15_speedup_vs_base'):
        aggregate['geomean_'+k] = geo(r[k] for r in results)
    report = dict(passed=True,scope='Complete I5 profile only; I7 failed before simulation and is not aggregated',
        completed=176,total=176,failures=0,retries=0,residual_processes=[],
        completed_at=datetime.fromtimestamp(max(times)).astimezone().isoformat(),checked_at=datetime.now().astimezone().isoformat(),
        binary_sha256=m['binary_sha256'],same_binary_baseline=True,checks=checks,other_profiles=other,
        limitations=['External inputs match archived command paths and SimPoints; this runner did not freeze input content hashes; I7 resource paths were absent at startup.',
            'Selected fixed replay is a separate fixed run, not the online ROI performance.',
            'Reference for online reward is this experiment S256W12, not Base PDIP.',
            'No repeated trials; excluded cycle share is not causal switching overhead; no joint I5/I7 aggregate.'],command_argv=sys.argv)
    a.out.mkdir(parents=True)
    for fn,rows in (('per-workload.csv',results),('geomean.csv',[aggregate]),('all-metrics.csv',metrics),('configuration-occupancy.csv',occupancy),('fixed-repeat-vs-archive.csv',archive_repeats)):
        csv_out(a.out/fn,rows)
    dump(a.out/'validation.json',report);dump(a.out/'online-config-differences.json',config_diffs)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    names=[r['workload'].removeprefix('benchbase-').split('.')[0] for r in results]+['GeoMean']
    fig,ax=plt.subplots(figsize=(15,5),layout='constrained')
    for i,(key,title) in enumerate((('online_speedup_vs_base','Online ROI'),('selected_fixed_speedup_vs_base','Selected fixed'),('best_fixed15_speedup_vs_base','Best fixed15'))):
        values=[100*(r[key]-1) for r in results]+[100*(aggregate['geomean_'+key]-1)]
        bars=ax.bar([j+(i-1)*.25 for j in range(12)],values,width=.25,label=title)
        ax.bar_label(bars,fmt='%+.2f',fontsize=7,padding=3)
    ax.set_xticks(range(12),names,rotation=35,ha='right');ax.set_ylabel('IPC change vs archived Base PDIP (%)')
    ax.set_title(a.profile+' legacy DUCB | complete profile | same binary | input hashes not frozen')
    ax.axhline(0,color='black',lw=.7);ax.legend();ax.margins(y=.25)
    for ext in ('png','pdf'):fig.savefig(a.out/f'ipc-vs-base-pdip.{ext}',dpi=180)
    plt.close(fig)
    print(json.dumps(dict(aggregate=aggregate,results=results,other_profiles=other),indent=2))


if __name__=='__main__':main()
