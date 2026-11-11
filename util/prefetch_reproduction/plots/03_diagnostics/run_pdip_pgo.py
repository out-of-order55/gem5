#!/usr/bin/env python3
"""Profile max-HBE once per workload using the existing SimPoint job runner."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import json
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import traceback

import run_pdip_extra_useful as base
from pdip_pgo_score import profile_from_stats, score, stats_blocks, validate_use_closure

REPO = base.REPO
REFERENCE = REPO/'results/prefetch_reproduction/06_running/pdip-shared-base-noconf-extra64-all11-10m100m-20261102-114947'


def stamp():
    return datetime.now().astimezone().isoformat()


def option(command, flag, value):
    if flag in command:
        command[command.index(flag)+1] = str(value)
    else:
        command.extend([flag, str(value)])


def prepare(a):
    source = json.loads((a.reference/'commands.json').read_text())
    if a.workloads:
        source = [t for t in source if t['workload'] in a.workloads]
        if set(a.workloads) != {t['workload'] for t in source}:
            raise ValueError('Unknown requested workload')
    if not source or len({t['workload'] for t in source}) != len(source):
        raise ValueError('Require one fixed point per workload')
    # Smoke demonstrates counter semantics on the binary actually being frozen.
    smoke = json.loads(a.smoke_validation.read_text())
    if not smoke['passed'] or smoke['binary_sha256'] != base.digest(a.binary):
        raise ValueError('Passed same-binary PGO smoke validation required')
    root = a.out.resolve()
    root.mkdir(parents=True, exist_ok=False)
    (root/'binary').mkdir()
    shutil.copy2(a.binary, root/'binary/gem5.fast')
    for t in source:
        run = root/'results'/t['workload']/'pgo_profile'/f"simpoint-{t['sid']}"
        c = t['command']
        c[0], c[1] = str(root/'binary/gem5.fast'), '--outdir='+str(run)
        for flag in ('--pdip-debug-db', '--pdip-debug-mode'):
            if flag in c:
                i = c.index(flag)
                del c[i:i+2]
        if '--pdip-backing-trace' in c:
            c.remove('--pdip-backing-trace')
        for flag, value in [('--pdip-local-entries',0),('--pdip-local-assoc',8),
                            ('--pdip-overflow-extra-entries',0),
                            ('--pdip-backing-size','320KiB'),('--pdip-backing-assoc',16),
                            ('--warmup-insts',a.warmup_insts),
                            ('--measurement-insts',a.measurement_insts),
                            ('--pdip-pgo-sample-sets',a.samples),
                            ('--pdip-pgo-sample-seed',a.seed)]:
            option(c,flag,value)
        for flag in ('--disable-ptw-cache', '--pdip-pgo'):
            if flag not in c:
                c.append(flag)
        assert '--ptw-cache-size' not in c
        assert '--pdip-shared-base-target-encoding' in c
        t.update(arm='pgo_profile', run=str(run))
    base.write(root/'commands.json', source)
    # This is a new profiling experiment. Freeze current input identities;
    # historical inode/ctime fingerprints need not survive storage migration.
    inputs = []
    for entry in json.loads((a.reference/'external-inputs.json').read_text()):
        s = Path(entry['path']).stat()
        inputs.append(dict(path=entry['path'],
            identity=[s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns]))
    base.write(root/'external-inputs.json',inputs)
    files = [Path(__file__).resolve(), Path(base.__file__).resolve(),
             Path(__file__).with_name('pdip_pgo_score.py'),
             REPO/'util/prefetch_reproduction/common.py',
             REPO/'gem5-configs/svr-simpoint-run-x86.py']
    files += sorted((REPO/'gem5-configs/util').glob('*.py'))
    base.write(root/'provenance.json', dict(created_at=stamp(),
        source_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=REPO,text=True).strip(),
        binary_sha256=base.digest(root/'binary/gem5.fast'),
        commands_sha256=base.digest(root/'commands.json'),
        inputs_sha256=base.digest(root/'external-inputs.json'),
        file_hashes={str(p):base.digest(p) for p in files},
        warmup=a.warmup_insts, measurement=a.measurement_insts,
        samples=a.samples, seed=a.seed, total=len(source),
        scope='2048x16 direct shared-base HBE; local=extra=0; PTW off; 21 masked candidates'))
    shutil.copy2(a.smoke_validation, root/'smoke-validation.json')
    return source


def verify(root):
    p = json.loads((root/'provenance.json').read_text())
    assert base.digest(root/'binary/gem5.fast') == p['binary_sha256']
    assert base.digest(root/'commands.json') == p['commands_sha256']
    assert base.digest(root/'external-inputs.json') == p['inputs_sha256']
    for filename, expected in p['file_hashes'].items():
        assert base.digest(filename) == expected, 'Runtime file changed: '+filename
    for entry in json.loads((root/'external-inputs.json').read_text()):
        s = Path(entry['path']).stat()
        assert [s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns] == entry['identity'], entry['path']
    return json.loads((root/'commands.json').read_text()), p


def check(task, provenance):
    run = Path(task['run'])
    exit_status = json.loads((run/'exit-status.json').read_text())
    assert exit_status['complete'] and exit_status['exit_code'] == 0
    log = (run/'gem5.log').read_text(errors='replace')
    assert log.count('end of SimPoint interval') == 1
    assert not any(s in log for s in ('fatal:', 'panic:', 'Traceback'))
    config = json.loads((run/'config.json').read_text())['board']
    h = config['cache_hierarchy']
    assert not h.get('mmucaches') and not h.get('mmubuses')
    blocks = stats_blocks(run/'stats.txt')
    assert len(blocks) == 2
    cpu = config['processor']['cores'][1]['core']['path']
    for block, instructions in zip(blocks, (provenance['warmup'],provenance['measurement'])):
        assert instructions <= block[cpu+'.thread_0.numInsts'] <= instructions+12
        for i, l2 in enumerate(h['l2caches']):
            pf = h['l1icaches'][i]['prefetcher']['prefetchers'][1]
            assert pf['pgo_enabled'] and pf['local_entries'] == pf['overflow_extra_entries'] == 0
            assert pf['backing_size'] == 327680 and l2['pdip_metadata_assoc'] == 16
            assert pf['shared_base_target_encoding'] and pf['target_encoding_confidence_bits'] == 0
            assert pf['pgo_sample_sets'] == provenance['samples']
            assert pf['pgo_sample_seed'] == provenance['seed']
            assert pf['buffered_trigger_training'] and not pf['event_trigger_training']
            for side in ('itb','dtb'):
                peer = config['processor']['cores'][i]['core']['mmu'][side]['walker']['port']['peer']
                assert peer.startswith(h['l2buses'][i]['path']+'.')
            p = profile_from_stats(block,l2['path']+'.pdipPgo')
            assert len(p['bytes']) == 21
            assert sum(p['fec_count'])+p['unknown_fec'] == block[pf['path']+'.highCostFecsByCause::total']
            validate_use_closure(p, block, pf['path'])
            score(p)  # mask, bank and geometry invariants; not selection acceptance
            meta = l2['path']+'.pdipMetadata.'
            assert block[meta+'reservedBytes'] == 327680
            assert block[meta+'capacityRecords'] == 32768
            assert block[meta+'reads'] == block[meta+'hits']+block[meta+'misses']
            assert block[meta+'bytes'] == 64*(block[meta+'dataReadLines']+block[meta+'dataWriteLines'])
    assert not list(run.glob('*.sqlite*')) and not list(run.glob('*.db'))
    return h['l2caches'][1]['path']+'.pdipPgo'


def run(a):
    root = a.out.resolve()
    tasks, provenance = verify(root)
    if (root/'results').exists():
        raise ValueError('Existing output cannot be resumed; use a new directory')
    commands = {t['workload']:t['command'] for t in tasks}
    common = base.common
    common.command_for_paper = lambda output,workload,config,*args,**kw: commands[workload]
    common._stop_event.clear()
    signal.signal(signal.SIGINT,common._stop_all)
    signal.signal(signal.SIGTERM,common._stop_all)
    status = dict(state='running',started_at=stamp(),complete=0,total=len(tasks),
                  failed=[],failure_reasons={},jobs=a.jobs,timeout=a.timeout,retries=0)
    base.write(root/'run-status.json',status)
    def execute(t):
        ok = common._run_paper_job(root/'results',t['workload'],'pgo_profile',
            Path('/data2'),Path('/data2'),512,8,8192,'lru',False,a.timeout,False,
            'simpoint',0,provenance['warmup'],provenance['measurement'],t['sid'])
        if ok:
            check(t,provenance)
        return ok
    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        futures = {pool.submit(execute,t):t for t in tasks}
        for future in as_completed(futures):
            t = futures[future]
            try:
                ok = future.result()
            except Exception as error:
                ok = False
                detail = traceback.format_exc()
                status['failure_reasons'][t['workload']] = detail
                print(f"[{t['workload']}] validation failed:\n{detail}",
                      file=sys.stderr, flush=True)
            if ok:
                status['complete'] += 1
            else:
                status['failed'].append(t['workload'])
                common._stop_all(signal.SIGTERM,None)
            base.write(root/'run-status.json',status)
    live = [line for line in subprocess.check_output(['ps','-eo','pid,args'],text=True).splitlines()
            if str(root/'binary/gem5.fast') in line]
    status.update(state='complete' if status['complete']==len(tasks) and not live else 'failed',
                  ended_at=stamp(),residual_processes=live)
    base.write(root/'run-status.json',status)
    if status['state'] != 'complete':
        raise RuntimeError(status)


def analyze(a):
    root = a.out.resolve()
    tasks, provenance = verify(root)
    status = json.loads((root/'run-status.json').read_text())
    assert status['state']=='complete' and status['complete']==len(tasks)
    assert not status['failed'] and not status['residual_processes']
    for t in tasks:
        prefix = check(t,provenance)
        subprocess.run([sys.executable,str(Path(__file__).with_name('pdip_pgo_score.py')),
            '--stats',str(Path(t['run'])/'stats.txt'),'--prefix',prefix,
            '--penalty-weight',str(a.penalty_weight),
            '--out',str(root/'analysis'/t['workload'])],check=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=('prepare','run','analyze'))
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--reference',type=Path,default=REFERENCE)
    p.add_argument('--binary',type=Path,default=REPO/'build/X86/gem5.fast')
    p.add_argument('--smoke-validation',type=Path)
    p.add_argument('--workloads',nargs='+')
    p.add_argument('--samples',type=int,choices=(32,64),default=64)
    p.add_argument('--seed',type=int,default=1)
    p.add_argument('--jobs',type=int,default=16)
    p.add_argument('--timeout',type=int,default=12000)
    p.add_argument('--warmup-insts',type=int,default=10_000_000)
    p.add_argument('--measurement-insts',type=int,default=100_000_000)
    p.add_argument('--penalty-weight',type=float,default=1.0)
    a = p.parse_args()
    if not 1 <= a.jobs <= 48 or min(a.timeout,a.warmup_insts,a.measurement_insts) <= 0:
        p.error('Invalid concurrency, timeout or instruction interval')
    if a.action=='prepare':
        if not a.smoke_validation:
            p.error('prepare requires --smoke-validation')
        tasks = prepare(a)
        print(json.dumps(dict(prepared=True,total=len(tasks),output=str(a.out.resolve()))))
    elif a.action=='run':
        run(a)
    else:
        analyze(a)


if __name__ == '__main__':
    main()
