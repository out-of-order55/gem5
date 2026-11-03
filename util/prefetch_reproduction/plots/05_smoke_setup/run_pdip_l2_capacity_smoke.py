#!/usr/bin/env python3
"""Bounded SE tests for configurable backing ways and nonperturbing tracing."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess

from validate_pdip_l2_capacity import validate, base
from validate_prefetch_metrics_v2 import read_counts, check_counts

HERE=Path(__file__).resolve().parent
REPO=base.REPO


def execute(root,binary,workload,case):
    name,size,ways,trace=case
    run=root/name
    run.mkdir()
    cmd=[str(binary),'--outdir='+str(run),str(HERE/'pdip_source_virtualization_smoke.py'),
         '--binary',str(workload),'--backing-size',f'{size}KiB','--backing-assoc',str(ways),
         '--shared-base','--with-fdip','--overflow-extra-entries','64','--reset-tick','20000000',
         '--local-entries','8']
    if trace: cmd += ['--backing-trace',str(run/'metadata.csv')]
    base.write(run/'command.json',cmd)
    with (run/'gem5.log').open('w') as log:
        process=subprocess.Popen(cmd,cwd=REPO,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        try:
            rc=process.wait(timeout=120)
        except BaseException:
            os.killpg(process.pid,signal.SIGKILL); process.wait(); raise
    assert rc==0,(name,rc)
    text=(run/'gem5.log').read_text()
    assert 'PDIP virtualization smoke exit: exiting with last active thread context (code 0)' in text
    assert not any(x in text for x in ('fatal:','panic:','Traceback'))
    blocks=base.common.stats_blocks(run/'stats.txt')
    config=json.loads((run/'config.json').read_text())
    assert config['system']['l2']['pdip_metadata_assoc']==ways
    children=config['system']['cpu']['icache']['prefetcher']['prefetchers']
    for block in blocks:
        for child in children:
            c=read_counts(block,child['path']); check_counts(c,block,child['path'])
    evidence=validate(run) if trace else dict(passed=True,trace_disabled=True)
    return dict(name=name,exit_code=rc,process_reaped=True,evidence=evidence)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--binary',type=Path,default=REPO/'build/X86/gem5.fast')
    p.add_argument('--workload-binary',type=Path)
    a=p.parse_args(); root=a.out.resolve(); root.mkdir(parents=True,exist_ok=False)
    (root/'binary').mkdir()
    binary=root/'binary/gem5.fast'; shutil.copy2(a.binary,binary)
    workload=root/'binary/metadata-migration'
    if a.workload_binary:
        shutil.copy2(a.workload_binary,workload)
    else:
        subprocess.run(['python3',str(HERE/'pdip_metadata_migration_workload.py'),
                        '--out',str(root/'binary'),'--blocks','1024','--rounds','8'],check=True,
                        stdout=subprocess.DEVNULL)
    cases=[('default-trace',40,16,True),('default-no-trace',40,16,False),
           ('small-way4',4,4,True),('small-way32',4,32,True)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(lambda c:execute(root,binary,workload,c),cases))
    traced=base.common.stats_blocks(root/'default-trace/stats.txt')
    plain=base.common.stats_blocks(root/'default-no-trace/stats.txt')
    assert len(traced)==len(plain)==2
    # Simulated cycles/instructions and all metadata counters must be identical.
    for a,b in zip(traced,plain):
        for key in a:
            if key.startswith('system.l2.pdipMetadata.') or key in ('simTicks','simInsts','system.cpu.numCycles','system.cpu.thread_0.numInsts'):
                assert a[key]==b[key],key
    base.write(root/'validation.json',dict(passed=True,complete=4,total=4,failures=[],retries=0,
        ended_at=datetime.now().astimezone().isoformat(),binary_sha256=base.digest(binary),
        trace_nonperturbing=True,processes_reaped=True,results=results,
        scope='Bounded SE smoke; full encoded contents replay; reset carryover; fixed L1/extra; no IPC performance claims'))
    print(json.dumps(dict(passed=True,complete=4,total=4,out=str(root)),indent=2))


if __name__=='__main__': main()
