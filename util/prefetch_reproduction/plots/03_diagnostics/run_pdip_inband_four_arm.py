#!/usr/bin/env python3
"""Freeze and run four PDIP virtualization arms using in-data backing identity."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import csv
import json
from pathlib import Path
import shutil
import signal
import sqlite3
import sys

import run_pdip_windowed_comparison as base
common = base.common
REPO = base.REPO
TEMPLATE = REPO/'results/prefetch_reproduction/06_running/pdip-base-vs-hbe-extra-window-p99-100k-20261106-154113/tasks.json'
ARMS = ('direct', 'hier', 'hbe', 'hbe-extra')


def option(c, flag, value):
    if flag in c:
        c[c.index(flag)+1] = str(value)
    else:
        c.extend((flag, str(value)))


def live_processes(root):
    found = []
    token = ('--outdir='+str(root.resolve())+'/').encode()
    for p in Path('/proc').glob('[0-9]*/cmdline'):
        try:
            args = p.read_bytes().split(b'\0')
            if any(arg.startswith(token) for arg in args):
                found.append(int(p.parent.name))
        except (OSError, ProcessLookupError):
            pass
    return found


def prepare(a):
    root = a.out.resolve()
    if root.exists():
        raise ValueError('output already exists; use a new timestamp')
    source = json.loads(a.template.read_text())
    by_kind = {k: {t['workload']: t for t in source['tasks'] if t['kind']==k}
               for k in ('base', 'hbe')}
    if not by_kind['hbe']:
        # Older task manifests label the encoded arm as hbe-extra.
        by_kind['hbe'] = {t['workload']: t for t in source['tasks'] if t['kind']!='base'}
    names = list(by_kind['base'])
    if a.workload:
        names = [n for n in names if n in a.workload]
        if set(names) != set(a.workload):
            raise ValueError('unknown workload filter')
    assert names and all(n in by_kind['hbe'] for n in names)
    base.verify_inputs(source['inputs'])
    root.mkdir(parents=True)
    (root/'binary').mkdir()
    shutil.copy2(a.binary, root/'binary/gem5.fast')
    tasks = []
    for name in names:
        for arm in ARMS:
            encoded = arm.startswith('hbe')
            template = by_kind['hbe' if encoded else 'base'][name]
            c = list(template['command'])
            run = root/'results'/name/arm/f"simpoint-{template['sid']}"
            c[0] = str(root/'binary/gem5.fast')
            c[1] = '--outdir='+str(run)
            if '--stats-window-insts' in c:
                i = c.index('--stats-window-insts'); del c[i:i+2]
            if '--pdip-source-virtualization' not in c:
                c.append('--pdip-source-virtualization')
            size = 40960 if encoded else 45056
            for flag, value in (
                ('--pdip-local-entries', 0 if arm=='direct' else 256),
                ('--pdip-local-assoc', 8), ('--pdip-backing-size', str(size)+'B'),
                ('--pdip-backing-assoc', 16), ('--pdip-mmio-base', '0x100000000000'),
                ('--warmup-insts', a.warmup_insts),
                ('--measurement-insts', a.measurement_insts)):
                option(c, flag, value)
            if encoded:
                option(c, '--pdip-overflow-extra-entries', 64 if arm=='hbe-extra' else 0)
                option(c, '--pdip-overflow-extra-policy', 'original')
                assert '--pdip-shared-base-target-encoding' in c
            assert '--disable-ptw-cache' in c and '--ptw-cache-size' not in c
            tasks.append(dict(workload=name, sid=template['sid'], arm=arm,
                              bytes=size, run=str(run), command=c))
    base.write(root/'commands.json', tasks)
    base.write(root/'external-inputs.json', source['inputs'])
    files = [Path(__file__).resolve(), Path(base.__file__).resolve(),
             REPO/'util/prefetch_reproduction/common.py',
             REPO/'gem5-configs/svr-simpoint-run-x86.py']
    files += sorted((REPO/'gem5-configs/util').glob('*.py'))
    sources = [REPO/p for p in ('src/mem/cache/base.hh', 'src/mem/cache/pdip_metadata.hh',
        'src/mem/cache/pdip_metadata.cc','src/mem/cache/prefetch/pdip.hh',
        'src/mem/cache/prefetch/pdip.cc','src/mem/cache/prefetch/pdip_virtual.cc')]
    base.write(root/'provenance.json', dict(
        binary_sha256=base.digest(root/'binary/gem5.fast'),
        commands_sha256=base.digest(root/'commands.json'),
        inputs_sha256=base.digest(root/'external-inputs.json'),
        runtime_hashes={str(f):base.digest(f) for f in files},
        source_hashes={str(f):base.digest(f) for f in sources},
        warmup=a.warmup_insts, measurement=a.measurement_insts,
        total=len(tasks), created_at=datetime.now().astimezone().isoformat(),
        model='in-data short tag / NRU; canonical48 local full tag; serial 64B data-port transfers',
        template=str(a.template.resolve())))
    print(json.dumps(dict(prepared=True, out=str(root), tasks=len(tasks))))


def verify(root):
    p = json.loads((root/'provenance.json').read_text())
    for file, key in (('binary/gem5.fast','binary_sha256'),
                      ('commands.json','commands_sha256'),
                      ('external-inputs.json','inputs_sha256')):
        assert base.digest(root/file)==p[key], 'frozen artifact changed: '+file
    for file, sha in p['runtime_hashes'].items():
        assert base.digest(file)==sha, 'runtime changed: '+file
    base.verify_inputs(json.loads((root/'external-inputs.json').read_text()))
    return json.loads((root/'commands.json').read_text()), p


def check(t, p):
    run = Path(t['run'])
    e = json.loads((run/'exit-status.json').read_text())
    assert e['complete'] and e['exit_code']==0 and not e['timed_out']
    log = (run/'gem5.log').read_text(errors='replace')
    assert log.count('end of SimPoint interval')==1
    assert not any(x in log for x in ('fatal:', 'panic:', 'Traceback'))
    cfg = json.loads((run/'config.json').read_text())['board']
    h = cfg['cache_hierarchy']
    assert not h.get('mmucaches') and not h.get('mmubuses')
    blocks = common.stats_blocks(run/'stats.txt')
    assert len(blocks)==2, 'expected warmup and ROI blocks'
    cpu = cfg['processor']['cores'][1]['core']['path']
    encoded = t['arm'].startswith('hbe')
    for s, expected in zip(blocks, (p['warmup'],p['measurement'])):
        assert expected <= s[cpu+'.thread_0.numInsts'] <= expected+12
        for i, l2 in enumerate(h['l2caches']):
            pf = h['l1icaches'][i]['prefetcher']['prefetchers'][1]
            assert pf['source_virtualization'] and pf['backing_size']==t['bytes']
            assert pf['local_entries']==(0 if t['arm']=='direct' else 256)
            assert pf['local_assoc']==8 and l2['pdip_metadata_assoc']==16
            assert pf['source_relative_target_encoding']==encoded
            assert pf['shared_base_target_encoding']==encoded
            assert pf['event_trigger_training']==(not encoded)
            assert pf['buffered_trigger_training']==encoded
            assert pf['overflow_extra_entries']==(64 if t['arm']=='hbe-extra' else 0)
            for side in ('itb','dtb'):
                peer = cfg['processor']['cores'][i]['core']['mmu'][side]['walker']['port']['peer']
                assert 'mmucache' not in str(peer).lower()
            q = l2['path']+'.pdipMetadata.'
            assert s[q+'reads']==s[q+'hits']+s[q+'misses']
            assert s[q+'bytes']==64*(s[q+'dataReadLines']+s[q+'dataWriteLines'])
            assert s[q+'serializedRecordBytes']==(10 if encoded else 11)
    # A transaction may span the warmup/ROI reset. Close cumulative counters.
    for l2 in h['l2caches']:
        q = l2['path']+'.pdipMetadata.'
        total = lambda k: sum(s[q+k] for s in blocks)
        assert 0 <= total('transactionsStarted')-total('transactionsCompleted') <= 1
        assert 0 <= total('reads')+total('writes')-total('transactionsCompleted') <= 1
    for db in run.glob('*.sqlite*'):
        with sqlite3.connect(f'file:{db}?mode=ro', uri=True) as conn:
            assert conn.execute('PRAGMA integrity_check').fetchone()==('ok',)
    return cfg, blocks[-1]


def analyze(a):
    root = a.out.resolve(); tasks, p = verify(root)
    status = json.loads((root/'run-status.json').read_text())
    assert status['state']=='complete' and status['complete']==len(tasks)
    assert not live_processes(root)
    rows = []
    for t in tasks:
        cfg, s = check(t,p)
        cpu = cfg['processor']['cores'][1]['core']['path']
        q = cfg['cache_hierarchy']['l2caches'][1]['path']+'.pdipMetadata.'
        row = dict(workload=t['workload'], arm=t['arm'], sid=t['sid'],
                   ipc=s[cpu+'.thread_0.numInsts']/s[cpu+'.numCycles'])
        row.update({k:s[q+k] for k in ('reads','writes','hits','misses','evictions',
                    'bytes','dataReadLines','dataWriteLines')})
        rows.append(row)
    (root/'analysis').mkdir(exist_ok=True)
    with (root/'analysis/per-workload.csv').open('w') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    base.write(root/'analysis/validation.json', dict(valid=True, total=len(rows),
               residual_processes=[], note='Raw IPC; no historical baseline mixed in.'))
    print('Validated '+str(len(rows))+' runs: '+str(root/'analysis/per-workload.csv'))


def run(a):
    root = a.out.resolve(); tasks, p = verify(root)
    assert 1 <= a.jobs <= 48
    if (root/'results').exists():
        raise ValueError('refusing to overwrite results; prepare a fresh output')
    commands = {(t['workload'],t['arm']):t['command'] for t in tasks}
    common.command_for_paper = lambda output,workload,config,*args,**kw: commands[workload,config]
    common._stop_event.clear()
    signal.signal(signal.SIGINT, common._stop_all)
    signal.signal(signal.SIGTERM, common._stop_all)
    status = dict(state='running', complete=0, total=len(tasks), failed=[],
                  failure_reasons={}, retries=0, jobs=a.jobs, timeout=a.timeout,
                  started_at=datetime.now().astimezone().isoformat())
    base.write(root/'run-status.json', status)
    def execute(t):
        ok = common._run_paper_job(root/'results',t['workload'],t['arm'],Path('/data2'),
             Path('/data2'),512,8,8192,'lru',False,a.timeout,False,'simpoint',0,
             p['warmup'],p['measurement'],t['sid'])
        if ok:
            check(t,p)
        else:
            log = Path(t['run'])/'gem5.log'
            lines = log.read_text(errors='replace').splitlines() if log.exists() else []
            errors = [line for line in lines if 'fatal:' in line or 'panic:' in line]
            raise RuntimeError(errors[0] if errors else
                               'gem5 failed or was cancelled; see '+str(log))
        return ok
    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        futures = {pool.submit(execute,t):t for t in tasks}
        for future in as_completed(futures):
            t = futures[future]; name = t['workload']+'/'+t['arm']
            try:
                ok = future.result()
            except Exception as e:
                ok = False; status['failure_reasons'][name]=repr(e)
            if ok:
                status['complete'] += 1
            else:
                status['failed'].append(name)
                common._stop_all(signal.SIGTERM,None)
            base.write(root/'run-status.json',status)
    status.update(state='complete' if status['complete']==len(tasks) else 'failed',
                  ended_at=datetime.now().astimezone().isoformat(),
                  residual_processes=live_processes(root))
    if status['residual_processes']:
        status['state']='failed'
    base.write(root/'run-status.json',status)
    if status['state']!='complete':
        raise RuntimeError(status)
    analyze(a)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action',required=True)
    p = sub.add_parser('prepare')
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--binary',type=Path,default=REPO/'build/X86/gem5.fast')
    p.add_argument('--template',type=Path,default=TEMPLATE)
    p.add_argument('--workload',action='append')
    p.add_argument('--warmup-insts',type=int,default=10_000_000)
    p.add_argument('--measurement-insts',type=int,default=100_000_000)
    p.set_defaults(func=prepare)
    p = sub.add_parser('run')
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--jobs',type=int,default=48)
    p.add_argument('--timeout',type=int,default=24000)
    p.set_defaults(func=run)
    p = sub.add_parser('analyze')
    p.add_argument('--out',type=Path,required=True)
    p.set_defaults(func=analyze)
    a = parser.parse_args(); a.func(a)

if __name__=='__main__':
    main()
