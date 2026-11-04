#!/usr/bin/env python3
"""Bounded base PDIP size validation and 512-set old/new simulation equivalence."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'03_diagnostics'))
import run_base_pdip_capacity as runner
from validate_prefetch_metrics_v2 import check_counts,read_counts
REPO=runner.REPO


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--binary',type=Path,default=REPO/'build/X86/gem5.fast')
    p.add_argument('--original-binary',type=Path,default=REPO/'results/prefetch_reproduction/06_running/pdip-l2-capacity-20261104-103154/binary/gem5.fast')
    a=p.parse_args();root=a.out.resolve();root.mkdir(parents=True,exist_ok=False)
    (root/'binary').mkdir();binary=root/'binary/gem5.fast';shutil.copy2(a.binary,binary)
    old=root/'binary/original.fast';shutil.copy2(a.original_binary,old)
    subprocess.run(['python3',str(HERE/'pdip_metadata_migration_workload.py'),'--out',str(root/'binary'),
                    '--blocks','1024','--rounds','8'],check=True,stdout=subprocess.DEVNULL)
    def execute(case):
        name,sets,exe=case;run=root/name;run.mkdir()
        command=[str(exe),'--outdir='+str(run),str(HERE/'pdip_source_virtualization_smoke.py'),
            '--pdip-mode','event','--table-sets',str(sets),'--with-fdip',
            '--binary',str(root/'binary/metadata-migration'),'--reset-tick','20000000']
        runner.write(run/'command.json',command)
        with (run/'gem5.log').open('w') as log:
            proc=subprocess.Popen(command,cwd=REPO,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
            try:rc=proc.wait(timeout=120)
            except BaseException:
                os.killpg(proc.pid,signal.SIGKILL);proc.wait();raise
        assert rc==0,(name,rc)
        log=(run/'gem5.log').read_text()
        assert 'PDIP virtualization smoke exit: exiting with last active thread context (code 0)' in log
        assert not any(x in log for x in ('fatal:','panic:','Traceback'))
        cfg=json.loads((run/'config.json').read_text())['system'];pf=cfg['cpu']['icache']['prefetcher']['prefetchers'][1]
        assert pf['event_trigger_training'] and not pf['buffered_trigger_training']
        assert not pf['source_virtualization'] and not pf['source_relative_target_encoding']
        assert not pf['shared_base_target_encoding'] and pf['overflow_extra_entries']==0
        assert pf['table_sets']==sets and pf['table_assoc']==8
        blocks=runner.common.stats_blocks(run/'stats.txt');assert len(blocks)==2
        prefix=pf['path']+'.'
        for stats in blocks:
            assert stats[prefix+'tableEntryCapacityAtDump']==sets*8
            assert stats['system.l2.pdipMetadata.reservedBytes']==0
            for child in cfg['cpu']['icache']['prefetcher']['prefetchers']:
                c=read_counts(stats,child['path']);check_counts(c,stats,child['path'])
        assert sum(s[prefix+'trainingEvents'] for s in blocks)>0
        assert sum(s[prefix+'predictorHits'] for s in blocks)>0
        return dict(name=name,sets=sets,process_reaped=True,blocks=blocks)
    cases=[(f'sets-{sets}',sets,binary) for sets in (128,256,384,512)]
    cases.append(('original-512',512,old))
    with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(execute,cases))
    new=next(x for x in results if x['name']=='sets-512')['blocks']
    before=next(x for x in results if x['name']=='original-512')['blocks']
    for x,y in zip(new,before):
        for key,value in x.items():
            if key.startswith('system.cpu.icache.prefetcher.prefetchers1.') or key in ('simTicks','simInsts','system.cpu.numCycles'):
                # Derived ratios may both be nan when their denominator is zero.
                assert key in y and (value==y[key] or (value!=value and y[key]!=y[key])),key
    evidence=[]
    for r in results:
        blocks=r.pop('blocks');prefix='system.cpu.icache.prefetcher.prefetchers1.'
        r['training_events']=[s[prefix+'trainingEvents'] for s in blocks]
        r['predictor_hits']=[s[prefix+'predictorHits'] for s in blocks]
        r['replacements']=[s[prefix+'tableReplacements'] for s in blocks]
        evidence.append(r)
    runner.write(root/'validation.json',dict(passed=True,sets=[128,256,384,512],binary_sha256=runner.digest(binary),
        baseline_512_equivalent=True,complete=5,total=5,failures=[],retries=0,processes_reaped=True,
        ended_at=runner.support.stamp(),scope='SE max 1M instructions/2e9 ticks per case; original/new512 exact cycle and PDIP stats equivalence; reset carryover',results=evidence))
    print(json.dumps(dict(passed=True,complete=5,total=5,output=str(root)),indent=2))


if __name__=='__main__':main()
