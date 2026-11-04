#!/usr/bin/env python3
"""Base fixed-delta34 PDIP capacity, 8 ways, without virtualization/encoding/extra."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import json
from pathlib import Path
import shutil
import signal
import subprocess
import sys

import run_pdip_l2_capacity as support
from pdip_l2_replay import write_csv

REPO=support.REPO
common=support.base.common
write=support.base.write
digest=support.base.digest
REFERENCE=REPO/'results/prefetch_reproduction/01_baseline/latest-pdip'


def verify_inputs(inputs):
    for item in inputs:
        st=Path(item['path']).stat()
        assert [st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns]==item['identity'],item['path']


def prepare(a):
    root=a.out.resolve()
    if root.exists():raise ValueError('Fresh output directory required')
    validation=json.loads(a.smoke_validation.read_text())
    assert validation['passed'] and validation['binary_sha256']==digest(a.binary)
    assert validation['sets']==[128,256,384,512] and validation['baseline_512_equivalent']
    registry=json.loads((REPO/'results/prefetch_reproduction/01_baseline/registry/latest-pdip.json').read_text())
    points=registry['workloads']
    assert len(points)==11
    origin=json.loads((REFERENCE/'source-evidence/provenance.json').read_text())
    inputs=origin['external_inputs'];verify_inputs(inputs)
    sizes=sorted(set(a.sets)|{512})
    if not sizes or min(sizes)<=0:raise ValueError('positive sets required')
    root.mkdir(parents=True)
    (root/'binary').mkdir();shutil.copy2(a.binary,root/'binary/gem5.fast')
    tasks=[]
    for point in points:
        workload,sid=point['workload'],point['sid']
        original=json.loads((REFERENCE/'formal/results'/workload/'base'/f'simpoint-{sid}'/'command.json').read_text())
        for sets in sizes:
            command=original.copy();arm=f'base-{sets}s-8w'
            run=root/'results'/workload/arm/f'simpoint-{sid}'
            command[0]=str(root/'binary/gem5.fast');command[1]='--outdir='+str(run)
            command[2]=str(REPO/'gem5-configs/svr-simpoint-run-x86.py')
            for flag,value in [('--pdip-table-sets',sets),('--pdip-table-assoc',8),
                               ('--warmup-insts',a.warmup_insts),('--measurement-insts',a.measurement_insts)]:
                support.option(command,flag,value)
            assert '--disable-ptw-cache' in command and '--ptw-cache-size' not in command
            assert '--pdip-event-trigger-training' in command
            for forbidden in ('--pdip-source-virtualization','--pdip-source-relative-target-encoding',
                              '--pdip-buffered-trigger-training','--pdip-shared-base-target-encoding',
                              '--pdip-overflow-extra-entries','--pdip-debug-db'):
                assert forbidden not in command
            tasks.append(dict(workload=workload,sid=sid,sets=sets,arm=arm,entries=sets*8,
                              logical_bytes=sets*8*11,run=str(run),command=command))
    write(root/'commands.json',tasks);write(root/'external-inputs.json',inputs)
    files=[Path(__file__).resolve(),Path(support.__file__).resolve(),Path(support.base.__file__).resolve(),
           REPO/'util/prefetch_reproduction/common.py',REPO/'gem5-configs/svr-simpoint-run-x86.py']
    files+=sorted((REPO/'gem5-configs/util').glob('*.py'))
    write(root/'provenance.json',dict(binary_sha256=digest(root/'binary/gem5.fast'),
        commands_sha256=digest(root/'commands.json'),inputs_sha256=digest(root/'external-inputs.json'),
        file_hashes={str(p):digest(p) for p in files},source_commit=subprocess.check_output(
            ['git','rev-parse','HEAD'],cwd=REPO,text=True).strip(),
        source_sha256=digest(REPO/'src/mem/cache/prefetch/pdip.cc'),
        warmup=a.warmup_insts,measurement=a.measurement_insts,sets=sizes,total=len(tasks),
        created_at=support.stamp(),reference=str(REFERENCE.resolve()),
        scope='Base FDIP+PDIP event-trigger fixed delta34, 8 ways, PTW off. No virtualization, variable encoding, shared-base or extra.',
        indexing='line % sets; tag=(line // sets) & 1023; modulo circuit cost/latency not modeled'))
    shutil.copy2(a.smoke_validation,root/'smoke-validation.json')
    print(json.dumps(dict(prepared=True,total=len(tasks),output=str(root)),indent=2))


def verify(root):
    p=json.loads((root/'provenance.json').read_text())
    for name,key in [('commands.json','commands_sha256'),('external-inputs.json','inputs_sha256'),('binary/gem5.fast','binary_sha256')]:
        assert digest(root/name)==p[key],name
    for name,expected in p['file_hashes'].items():assert digest(name)==expected,name
    verify_inputs(json.loads((root/'external-inputs.json').read_text()))
    return json.loads((root/'commands.json').read_text()),p


def check(t,p):
    run=Path(t['run']);status=json.loads((run/'exit-status.json').read_text())
    assert status['exit_code']==0 and not status['timed_out'] and not status['cancelled']
    log=(run/'gem5.log').read_text(errors='replace')
    assert log.count('end of SimPoint interval')==1
    assert log.count('end of warmup, starting to simulate SimPoint')==1
    assert not any(word in log for word in ('fatal:','panic:','Traceback'))
    board=json.loads((run/'config.json').read_text())['board'];h=board['cache_hierarchy']
    assert not h.get('mmucaches') and not h.get('mmubuses')
    blocks=common.stats_blocks(run/'stats.txt');assert len(blocks)==2
    cpu=board['processor']['cores'][1]['core']['path']
    for stats,expected in zip(blocks,(p['warmup'],p['measurement'])):
        assert expected<=stats[cpu+'.thread_0.numInsts']<=expected+12
        for i,cache in enumerate(h['l1icaches']):
            pf=cache['prefetcher']['prefetchers'][1];assert pf['type']=='PriorityDirectedPrefetcher'
            assert cache['prefetcher']['prefetchers'][0]['type']=='FetchDirectedPrefetcher'
            assert pf['table_sets']==t['sets'] and pf['table_assoc']==8 and pf['tag_bits']==10
            assert pf['event_trigger_training'] and not pf['buffered_trigger_training']
            assert not pf['source_virtualization'] and not pf['source_relative_target_encoding']
            assert not pf['shared_base_target_encoding'] and pf['overflow_extra_entries']==0
            assert pf['targets_per_entry']==2 and pf['target_encoding_confidence_bits']==0
            assert pf['training_probability']==25 and pf['row_replacement']=='nru'
            assert stats[pf['path']+'.tableEntryCapacityAtDump']==t['entries']
            for side in ('itb','dtb'):
                peer=board['processor']['cores'][i]['core']['mmu'][side]['walker']['port']['peer']
                assert peer.startswith(h['l2buses'][i]['path']+'.')
            l2=h['l2caches'][i]['path']
            assert stats[l2+'.pdipMetadata.reservedBytes']==0
    return board,blocks[-1]


def run(a):
    root=a.out.resolve();tasks,p=verify(root)
    if (root/'results').exists():raise ValueError('Fresh result directory required; no implicit resume')
    commands={(t['workload'],t['arm']):t['command'] for t in tasks}
    common.command_for_paper=lambda output,workload,config,*args,**kw:commands[workload,config]
    common._stop_event.clear()
    signal.signal(signal.SIGINT,common._stop_all);signal.signal(signal.SIGTERM,common._stop_all)
    state=dict(state='running',started_at=support.stamp(),complete=0,total=len(tasks),failed=[],failure_reasons={},
               jobs=a.jobs,timeout=a.timeout,retries=0)
    write(root/'run-status.json',state)
    def execute(t):
        ok=common._run_paper_job(root/'results',t['workload'],t['arm'],Path('/data2'),Path('/data2'),
            t['sets'],8,8192,'lru',False,a.timeout,False,'simpoint',0,p['warmup'],p['measurement'],t['sid'])
        if ok:check(t,p)
        return ok
    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        pending={pool.submit(execute,t):t for t in tasks}
        for future in as_completed(pending):
            t=pending[future];name=t['workload']+'/'+t['arm']
            try:ok=future.result()
            except Exception as error:
                ok=False;state['failure_reasons'][name]=repr(error)
            if ok:state['complete']+=1
            else:state['failed'].append(name)
            # A workload timeout must not cancel other workloads.
            write(root/'run-status.json',state)
    state.update(state='complete' if state['complete']==len(tasks) else 'failed',ended_at=support.stamp(),
                 residual_processes=support.live_processes(root))
    if state['residual_processes']:state['state']='failed'
    write(root/'run-status.json',state)
    if state['state']!='complete':raise RuntimeError(state)
    analyze(a)


def analyze(a):
    root=a.out.resolve();tasks,p=verify(root);state=json.loads((root/'run-status.json').read_text())
    assert state['state']=='complete' and state['complete']==len(tasks) and not state['failed']
    assert not support.live_processes(root)
    rows=[];references={};configs={}
    for t in tasks:
        board,stats=check(t,p)
        normalized=support.normalized_configuration(board)
        # Capacity is the sole experiment variable.
        for cache in normalized['cache_hierarchy']['l1icaches']:
            cache['prefetcher']['prefetchers'][1]['table_sets']=512
        if t['workload'] in configs:assert normalized==configs[t['workload']]
        else:configs[t['workload']]=normalized
        cpu=board['processor']['cores'][1]['core']['path'];pf=board['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1]['path']
        row=dict(workload=t['workload'],sid=t['sid'],sets=t['sets'],ways=8,entries=t['entries'],
                 logical_bytes=t['logical_bytes'],ipc=stats[cpu+'.thread_0.numInsts']/stats[cpu+'.numCycles'])
        for key in ('tableLookups','tableReplacements','predictorHits','predictorMisses'):
            row[key]=stats[pf+'.'+key]
        row['timelyUseful']=stats[pf+'.prefetchMetricsV2.timelyUseful'];rows.append(row)
        if t['sets']==512:references[t['workload']]=row['ipc']
    for row in rows:
        row['ipc_speedup']=row['ipc']/references[row['workload']]
        row['ipc_loss_pct']=100*(1-row['ipc_speedup'])
    out=root/'analysis';out.mkdir(exist_ok=False);write_csv(out/'per-workload.csv',rows)
    import math
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,axes=plt.subplots(3,4,figsize=(17,10),layout='constrained')
    for ax,workload in zip(axes.flat,sorted(references)):
        group=sorted([r for r in rows if r['workload']==workload],key=lambda r:r['sets'])
        ax.plot([r['logical_bytes']/1024 for r in group],[r['ipc_speedup'] for r in group],marker='o')
        ax.set_title(workload.replace('benchbase-',''));ax.axhline(.99,color='gray',linestyle='--')
        ax.set_xlabel('Base PDIP table (KiB)');ax.set_ylabel('IPC / same-binary 512-set IPC')
    ax=axes.flat[-1];ratios=[]
    for sets in p['sets']:
        group=[r['ipc_speedup'] for r in rows if r['sets']==sets]
        ratios.append(dict(sets=sets,geomean_speedup=math.exp(sum(math.log(x) for x in group)/len(group))))
    ax.plot([r['sets']*8*11/1024 for r in ratios],[r['geomean_speedup'] for r in ratios],marker='o');ax.set_title('GeoMean (11 workloads)')
    write_csv(out/'geomean.csv',ratios)
    for ext in ('png','pdf'):fig.savefig(out/f'base-capacity-ipc.{ext}',dpi=160)
    write(out/'validation.json',dict(passed=True,completed=len(tasks),total=len(tasks),completion_time=state['ended_at'],
        failures=[],retries=state['retries'],residual_processes=[],reference='same-binary base PDIP 512sets x8ways',
        limits='Data bits only: valid/tag10/NRU/two delta34+mask4. No area/timing model for modulo384 or dynamic resizing.'))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=('prepare','run','analyze'))
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--sets',type=int,nargs='+',default=[128,256,384,512])
    p.add_argument('--binary',type=Path,default=REPO/'build/X86/gem5.fast')
    p.add_argument('--smoke-validation',type=Path)
    p.add_argument('--jobs',type=int,default=48);p.add_argument('--timeout',type=int,default=12000)
    p.add_argument('--warmup-insts',type=int,default=10000000);p.add_argument('--measurement-insts',type=int,default=100000000)
    a=p.parse_args()
    if not 1<=a.jobs<=48 or min(a.timeout,a.warmup_insts,a.measurement_insts)<=0:p.error('invalid jobs/timeout/interval')
    if a.action=='prepare':
        if not a.smoke_validation:p.error('prepare requires --smoke-validation')
        prepare(a)
    elif a.action=='run':run(a)
    else:analyze(a)


if __name__=='__main__':main()
