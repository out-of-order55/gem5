#!/usr/bin/env python3
"""Same-binary HBE/shared-base/extra64 L2 size x associativity IPC matrix."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import copy
import json
import math
import os
from pathlib import Path
import signal
import shutil
import sqlite3
import subprocess
import sys

import run_pdip_extra_useful as base
from pdip_l2_replay import replay, write_csv

REPO = base.REPO
DEFAULT_REFERENCE = REPO/'results/prefetch_reproduction/06_running/pdip-shared-base-noconf-extra64-all11-10m100m-20261102-114947'


def option(command, flag, value):
    if flag in command:
        command[command.index(flag)+1] = str(value)
    else:
        command.extend([flag, str(value)])


def remove(command, flag):
    if flag in command:
        i = command.index(flag)
        del command[i:i+2]


def stamp():
    return datetime.now().astimezone().isoformat()


def normalized_configuration(config):
    """Check CPU, cache, TLB and prefetch settings, allowing only backing knobs."""
    value = copy.deepcopy(config)
    def clean(obj):
        if isinstance(obj, dict):
            for key in ('backing_size', 'pdip_metadata_assoc', 'pdip_metadata_trace'):
                obj.pop(key, None)
            for child in obj.values():
                clean(child)
        elif isinstance(obj, list):
            for child in obj:
                clean(child)
    # Board workload/readfile paths can contain run-specific locations.
    value = {key: value[key] for key in ('processor', 'cache_hierarchy')}
    clean(value)
    return value


def live_processes(root):
    result = []
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit() or int(entry.name) == os.getpid():
            continue
        try:
            args = (entry/'cmdline').read_bytes().split(b'\0')
            # Only this matrix's binary/outdir, not the analysis/runner itself.
            if any(x.startswith(b'--outdir='+str(root).encode()+b'/results/') for x in args):
                result.append(int(entry.name))
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            pass
    return result


def prepare(a):
    root = a.out.resolve()
    if root.exists():
        raise ValueError('fresh output directory required')
    if not a.smoke_validation:
        raise ValueError('--smoke-validation is required before preparing formal measurements')
    smoke = json.loads(a.smoke_validation.read_text())
    assert smoke['passed'] and smoke['complete'] == smoke['total'] == 4
    assert smoke['binary_sha256'] == base.digest(a.binary), 'smoke tested a different binary'
    originals = json.loads((a.reference/'commands.json').read_text())
    if len(originals) != 11 or len({t['workload'] for t in originals}) != 11:
        raise ValueError('reference must contain eleven fixed points')
    geometries = sorted({(s*1024, w) for s in a.sizes_kib for w in a.ways} | {(40960, 16)})
    if any(b < 4096 or b > 262144 or b % 512 or w < 1 or w > b//10 for b,w in geometries):
        raise ValueError('invalid backing geometry')
    tasks = []
    for original in originals:
        for size, ways in geometries:
            t = copy.deepcopy(original)
            arm = f'l2-{size//1024}k-w{ways}'
            run = root/'results'/t['workload']/arm/f"simpoint-{t['sid']}"
            c = t['command']
            c[0], c[1] = str(root/'binary/gem5.fast'), '--outdir='+str(run)
            for flag in ('--pdip-debug-db', '--pdip-debug-mode'):
                remove(c, flag)
            for flag, value in [('--pdip-backing-size', str(size)+'B'),
                                ('--pdip-backing-assoc', ways),
                                ('--pdip-local-entries', a.local_entries),
                                ('--pdip-local-assoc', a.local_assoc),
                                ('--warmup-insts', a.warmup_insts),
                                ('--measurement-insts', a.measurement_insts)]:
                option(c, flag, value)
            assert '--disable-ptw-cache' in c and '--ptw-cache-size' not in c
            assert '--pdip-shared-base-target-encoding' in c
            assert c[c.index('--pdip-target-encoding-confidence-bits')+1] == '0'
            assert c[c.index('--pdip-overflow-extra-entries')+1] == '64'
            assert c[c.index('--pdip-overflow-extra-policy')+1] == 'original'
            assert c[c.index('--pdip-local-entries')+1] == str(a.local_entries)
            assert c[c.index('--pdip-local-assoc')+1] == str(a.local_assoc)
            if a.trace and (size, ways) == (40960, 16):
                c.append('--pdip-backing-trace')
            t.update(arm=arm, bytes=size, ways=ways, entries=size//10//ways*ways, run=str(run))
            tasks.append(t)
    root.mkdir(parents=True)
    (root/'binary').mkdir()
    shutil.copy2(a.binary, root/'binary/gem5.fast')
    base.write(root/'commands.json', tasks)
    shutil.copy2(a.reference/'external-inputs.json', root/'external-inputs.json')
    files = [Path(__file__).resolve(), Path(base.__file__).resolve(),
             Path(__file__).with_name('pdip_l2_replay.py'),
             REPO/'util/prefetch_reproduction/common.py',
             REPO/'gem5-configs/svr-simpoint-run-x86.py']
    files += sorted((REPO/'gem5-configs/util').glob('*.py'))
    base.write(root/'provenance.json', dict(binary_sha256=base.digest(root/'binary/gem5.fast'),
        commands_sha256=base.digest(root/'commands.json'),
        inputs_sha256=base.digest(root/'external-inputs.json'),
        file_hashes={str(p): base.digest(p) for p in files},
        source_hashes={str(REPO/p): base.digest(REPO/p) for p in (
            'src/mem/cache/Cache.py','src/mem/cache/base.hh','src/mem/cache/base.cc','src/mem/cache/pdip_metadata.cc')},
        reference=str(a.reference.resolve()), warmup=a.warmup_insts, measurement=a.measurement_insts,
        created_at=stamp(), geometry=geometries, total=len(tasks), retries=0,
        local_entries=a.local_entries, local_assoc=a.local_assoc,
        source_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=REPO,text=True).strip(),
        scope='11 fixed points; fixed L1/new codec/extra64; variable L2 reservation and metadata ways; PTW off',
        latency_limit='Metadata access latency is unchanged across ways; no circuit timing/energy model.'))
    shutil.copy2(a.smoke_validation, root/'smoke-validation.json')
    print(json.dumps(dict(prepared=True, tasks=len(tasks), out=str(root)), indent=2))


def verify(root):
    p = json.loads((root/'provenance.json').read_text())
    assert base.digest(root/'binary/gem5.fast') == p['binary_sha256']
    assert base.digest(root/'commands.json') == p['commands_sha256']
    assert base.digest(root/'external-inputs.json') == p['inputs_sha256']
    for name, expected in p['file_hashes'].items():
        assert base.digest(name) == expected, 'runtime file changed: '+name
    for x in json.loads((root/'external-inputs.json').read_text()):
        s = Path(x['path']).stat()
        assert [s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns] == x['identity'], x['path']
    return json.loads((root/'commands.json').read_text()), p


def check(t, p):
    run = Path(t['run'])
    status = json.loads((run/'exit-status.json').read_text())
    assert status['complete'] and status['exit_code'] == 0 and not status['timed_out']
    log = (run/'gem5.log').read_text(errors='replace')
    assert log.count('end of SimPoint interval') == 1
    assert not any(x in log for x in ('fatal:', 'panic:', 'Traceback'))
    config = json.loads((run/'config.json').read_text())['board']
    h = config['cache_hierarchy']
    assert not h.get('mmucaches') and not h.get('mmubuses')
    blocks = base.common.stats_blocks(run/'stats.txt')
    assert len(blocks) == 2
    cpu = config['processor']['cores'][1]['core']['path']
    for block, expected in zip(blocks, (p['warmup'],p['measurement'])):
        assert expected <= block[cpu+'.thread_0.numInsts'] <= expected+12
        for i, l2 in enumerate(h['l2caches']):
            pf = h['l1icaches'][i]['prefetcher']['prefetchers'][1]
            assert l2['pdip_metadata_assoc'] == t['ways']
            assert pf['backing_size'] == t['bytes']
            assert pf['shared_base_target_encoding'] and pf['target_encoding_confidence_bits'] == 0
            assert pf['local_entries'] == p.get('local_entries', 512) and pf['local_assoc'] == p.get('local_assoc', 8)
            assert pf['overflow_extra_entries'] == 64 and pf['overflow_extra_policy'] == 'original'
            assert pf['buffered_trigger_training'] and not pf['event_trigger_training']
            for side in ('itb','dtb'):
                peer = config['processor']['cores'][i]['core']['mmu'][side]['walker']['port']['peer']
                assert peer.startswith(h['l2buses'][i]['path']+'.')
            prefix = l2['path']+'.pdipMetadata.'
            assert block[prefix+'reservedBytes'] == t['bytes']
            assert block[prefix+'capacityRecords'] == t['entries']
            assert block[prefix+'serializedRecordBytes'] == 10
            assert block[prefix+'reads'] == block[prefix+'hits']+block[prefix+'misses']
            assert block[prefix+'bytes'] == 10*(block[prefix+'reads']+block[prefix+'writes'])
    # Existing validators check extra feedback lifecycle and configured instances.
    base.check_run(run)
    # No databases requested; reject unexpected nonempty ones rather than skipping integrity.
    for db in run.glob('*.sqlite*'):
        with sqlite3.connect(f'file:{db}?mode=ro', uri=True) as conn:
            assert conn.execute('PRAGMA integrity_check').fetchone() == ('ok',)
    return config, blocks[-1]


def run(a):
    root = a.out.resolve()
    tasks, p = verify(root)
    if (root/'results').exists():
        raise ValueError('refusing to overwrite/resume results; use a fresh experiment')
    commands = {(t['workload'],t['arm']): t['command'] for t in tasks}
    common = base.common
    common.command_for_paper = lambda output,workload,config,*args,**kw: commands[workload,config]
    common._stop_event.clear()
    signal.signal(signal.SIGINT, common._stop_all)
    signal.signal(signal.SIGTERM, common._stop_all)
    status = dict(state='running', started_at=stamp(), complete=0, total=len(tasks),
                  failed=[], failure_reasons={}, retries=0, jobs=a.jobs, timeout=a.timeout)
    base.write(root/'run-status.json', status)
    def execute(t):
        ok = common._run_paper_job(root/'results',t['workload'],t['arm'],Path('/data2'),Path('/data2'),
            512,8,8192,'lru',False,a.timeout,False,'simpoint',0,p['warmup'],p['measurement'],t['sid'])
        if ok:
            check(t,p)
        return ok
    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        futures = {pool.submit(execute,t): t for t in tasks}
        for future in as_completed(futures):
            t = futures[future]
            name = t['workload']+'/'+t['arm']
            try:
                ok = future.result()
            except Exception as e:
                ok = False
                status['failure_reasons'][name] = repr(e)
            if ok:
                status['complete'] += 1
            else:
                status['failed'].append(name)
                common._stop_all(signal.SIGTERM,None)
            base.write(root/'run-status.json',status)
    status.update(state='complete' if status['complete']==len(tasks) else 'failed', ended_at=stamp(),
                  residual_processes=live_processes(root))
    if status['residual_processes']:
        status['state']='failed'
    base.write(root/'run-status.json',status)
    if status['state'] != 'complete':
        raise RuntimeError(status)
    analyze(a)


def analyze(a):
    root = a.out.resolve()
    tasks,p = verify(root)
    status = json.loads((root/'run-status.json').read_text())
    assert status['state']=='complete' and status['complete']==len(tasks) and not status['failed']
    assert not live_processes(root)
    rows, shadow, windows = [], [], []
    reference, configurations = {}, {}
    artifacts = {}
    for t in tasks:
        config,s = check(t,p)
        for name in ('config.json','stats.txt','exit-status.json'):
            path = Path(t['run'])/name
            artifacts[str(path)] = base.digest(path)
        normalized = normalized_configuration(config)
        if t['workload'] in configurations:
            assert normalized == configurations[t['workload']], 'nonprefetch/L1/codec/extra configuration mismatch'
        else:
            configurations[t['workload']] = normalized
        h = config['cache_hierarchy']
        cpu = config['processor']['cores'][1]['core']['path']
        l2 = h['l2caches'][1]['path']
        pf = h['l1icaches'][1]['prefetcher']['prefetchers'][1]['path']
        row = dict(workload=t['workload'],sid=t['sid'],bytes=t['bytes'],ways=t['ways'],entries=t['entries'],
            ipc=s[cpu+'.thread_0.numInsts']/s[cpu+'.numCycles'],cycles=s[cpu+'.numCycles'])
        for k in ('reads','writes','hits','misses','evictions'):
            row['metadata_'+k]=s[l2+'.pdipMetadata.'+k]
        for k in ('timelyUseful','lateUseful','accepted'):
            row['pdip_'+k]=s[pf+'.prefetchMetricsV2.'+k]
        requestor=cpu.split('.',1)[1]
        for side in ('inst','data'):
            row['l2_'+side+'_demand_misses']=s.get(l2+'.demandMisses::'+requestor+'.'+side,0)
        rows.append(row)
        if (t['bytes'],t['ways'])==(40960,16):
            reference[t['workload']]=row['ipc']
            if '--pdip-backing-trace' in t['command']:
                geometries=[tuple(g) for g in p['geometry']]
                geometries += [(b, b//10) for b in sorted({g[0] for g in geometries})]
                for i in range(len(h['l2caches'])):
                    trace=Path(t['run'])/f'pdip-l2-core{i}.csv'
                    totals,phases=replay(trace,geometries)
                    b=base.common.stats_blocks(Path(t['run'])/'stats.txt')
                    epochs=sorted({r['epoch'] for r in totals})
                    # Close trace event counts against the intended object's warmup and ROI blocks.
                    assert len(epochs)==len(b)
                    for epoch,block in zip(epochs,b):
                        r=next(r for r in totals if r['epoch']==epoch and (r['bytes'],r['ways'])==(40960,16))
                        prefix=h['l2caches'][i]['path']+'.pdipMetadata.'
                        for field,stat in [('reads','reads'),('writes','writes'),('read_hits','hits'),('read_misses','misses'),('evictions','evictions')]:
                            assert r[field]==block[prefix+stat], (trace,epoch,field)
                    if i==1:
                        shadow += [dict(workload=t['workload'],**r) for r in totals]
                        windows += [dict(workload=t['workload'],**r) for r in phases]
    for row in rows:
        row['ipc_ratio']=row['ipc']/reference[row['workload']]
        row['ipc_loss_pct']=100*(1-row['ipc_ratio'])
    choices=[]
    for workload in sorted(reference):
        for budget in a.loss_budgets:
            eligible=[r for r in rows if r['workload']==workload and r['ipc_loss_pct']<=budget]
            best=min(eligible,key=lambda r:(r['bytes'],r['ways']))
            choices.append(dict(workload=workload,loss_budget_pct=budget,**{k:best[k] for k in ('bytes','entries','ways','ipc','ipc_loss_pct')}))
    out=root/'analysis'
    out.mkdir(exist_ok=False)
    write_csv(out/'per-workload.csv',rows)
    write_csv(out/'minimum-capacity.csv',choices)
    if shadow:
        write_csv(out/'shadow.csv',shadow)
        write_csv(out/'shadow-windows.csv',windows)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,axes=plt.subplots(3,4,figsize=(18,11),layout='constrained')
    for ax,workload in zip(axes.flat,sorted(reference)):
        for ways in sorted({r['ways'] for r in rows}):
            group=sorted([r for r in rows if r['workload']==workload and r['ways']==ways],key=lambda r:r['bytes'])
            ax.plot([r['bytes']/1024 for r in group],[r['ipc_ratio'] for r in group],marker='o',label=f'{ways} ways')
        ax.axhline(.99,color='grey',linestyle='--'); ax.set_title(workload.replace('benchbase-',''))
        ax.set_xlabel('L2 metadata reservation (KiB)'); ax.set_ylabel('IPC / same-binary 40KiB,16-way'); ax.legend(fontsize=7)
    ax=axes.flat[-1]
    for ways in sorted({r['ways'] for r in rows}):
        points=[]
        for size in sorted({r['bytes'] for r in rows}):
            group=[r for r in rows if r['ways']==ways and r['bytes']==size]
            if len(group)==len(reference):
                points.append((size/1024,math.exp(sum(math.log(r['ipc_ratio']) for r in group)/len(group))))
        ax.plot([v[0] for v in points],[v[1] for v in points],marker='o',label=f'{ways} ways')
    ax.set_title('GeoMean'); ax.legend(); ax.set_xlabel('KiB')
    for ext in ('png','pdf'):
        fig.savefig(out/f'ipc-capacity.{ext}',dpi=160)
    base.write(out/'validation.json',dict(passed=True,completed=len(tasks),total=len(tasks),
        completion_time=status['ended_at'],failures=status['failed'],retries=status['retries'],residual_processes=[],
        loss_budgets=a.loss_budgets, artifact_sha256=artifacts,
        limits=['Minimum reservation among measured configurations only; tie chooses fewer ways.',
                'Fixed latency across ways; full-key/age side-array implementation overhead is extra.',
                'Shadow replay is fixed-stream backing locality, not useful-prefetch/IPC prediction.',
                'Full-associative diagnostic may have up to ways-1 more entries due to rounding; compare entries explicitly.',
                'No dynamic resize performance claim.']))
    print(json.dumps(dict(complete=len(tasks),total=len(tasks),analysis=str(out)),indent=2))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=('prepare','run','analyze'))
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--reference',type=Path,default=DEFAULT_REFERENCE)
    p.add_argument('--binary',type=Path,default=REPO/'build/X86/gem5.fast')
    p.add_argument('--smoke-validation',type=Path,help='Passed four-case same-binary smoke validation.json (required by prepare).')
    p.add_argument('--sizes-kib',type=int,nargs='+',default=[4,8,16,24,32,40])
    p.add_argument('--ways',type=int,nargs='+',default=[4,8,16,32])
    p.add_argument('--local-entries',type=int,default=512)
    p.add_argument('--local-assoc',type=int,default=8)
    p.add_argument('--trace',action='store_true',help='Collect baseline backing streams, including warmup, on both cores.')
    p.add_argument('--jobs',type=int,default=16)
    p.add_argument('--timeout',type=int,default=12000)
    p.add_argument('--warmup-insts',type=int,default=10000000)
    p.add_argument('--measurement-insts',type=int,default=100000000)
    p.add_argument('--loss-budgets',type=float,nargs='+',default=[.5,1,2])
    a=p.parse_args()
    if not 1<=a.jobs<=16 or min(a.timeout,a.warmup_insts,a.measurement_insts)<=0 or min(a.loss_budgets)<0:
        p.error('invalid jobs/timeout/interval/loss budgets')
    if a.local_entries < a.local_assoc or a.local_entries % a.local_assoc or any(v <= 0 or v & (v-1) for v in (a.local_entries, a.local_assoc)):
        p.error('local entries and associativity must be compatible positive powers of two')
    if a.action=='prepare': prepare(a)
    elif a.action=='run': run(a)
    else: analyze(a)


if __name__=='__main__':
    main()
