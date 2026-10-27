#!/usr/bin/env python3
"""Run only bounded VA34 correctness checks, never a formal measurement."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,required=True)
    p.add_argument('--kind',choices=('se','fs'),required=True)
    p.add_argument('--jobs',type=int,default=3)
    p.add_argument('--cross-boundary',action='store_true',help='also test SE code crossing1TiB boundary')
    p.add_argument('--encode-fs',action='store_true',help='also validate variable signed-displacement FS arms')
    a=p.parse_args()
    if not 1<=a.jobs<=3:p.error('bounded correctness smoke supports 1..3 jobs')
    r=a.root.resolve()
    if not (r/'EXPERIMENT.md').is_file():raise RuntimeError('missing preflight')
    manifest=json.loads((r/'binary/manifest.json').read_text())
    binary=r/'binary/gem5.fast'
    if hashlib.sha256(binary.read_bytes()).hexdigest()!=manifest['sha256']:
        raise RuntimeError('frozen binary changed')
    jobs=[]
    if a.kind=='se':
        for domain in (('low','high','cross') if a.cross_boundary else ('low','high')):
            for local in (-1,0,512):
                arm={-1:'base',0:'direct',512:'hier'}[local]
                cmd=[str(binary),'@OUT@',str(r/'runtime/pdip_va34_smoke.py'),
                     '--binary',str(r/'workload'/('migration-'+domain)),
                     '--local-entries',str(local)]
                if domain in ('high','cross'):cmd+=['--debug-db','@DB@']
                jobs.append((domain+'-'+arm,cmd))
        for local in (-1,0,512):
            arm={-1:'base',0:'direct',512:'hier'}[local]
            jobs.append(('encoded-high-'+arm,[str(binary),'@OUT@',
                str(r/'runtime/pdip_va34_smoke.py'),'--binary',
                str(r/'workload/migration-high'),'--local-entries',str(local),'--encode']))
        for local in (-1,0):
            arm={-1:'base',0:'direct'}[local]
            jobs.append(('reset-high-'+arm,[str(binary),'@OUT@',
                str(r/'runtime/pdip_va34_smoke.py'),'--binary',
                str(r/'workload/migration-high'),'--local-entries',str(local),
                '--debug-db','@DB@','--reset-ticks','10000000']))
    else:
        reference=json.loads((r/'inputs/twitter-reference-command.json').read_text())
        value_flags={'--pdip-local-entries','--pdip-backing-size',
                     '--pdip-target-encoding-confidence-bits'}
        switch_flags={'--pdip-source-relative-target-encoding'}
        rest=[];i=3
        while i<len(reference):
            if reference[i] in value_flags:i+=2
            elif reference[i] in switch_flags:i+=1
            else:rest.append(reference[i]);i+=1
        for local in (-1,0,512):
            arm={-1:'base',0:'direct',512:'hier'}[local]
            flags=list(rest)
            if local<0:
                flags.remove('--pdip-source-virtualization')
            else:flags+=['--pdip-local-entries',str(local)]
            flags+=['--pdip-backing-size','44KiB','--pdip-debug-db','@DB@']
            jobs.append((arm,[str(binary),'@OUT@',str(r/'configuration/svr-simpoint-run-x86.py'),*flags]))
            if a.encode_fs:
                encoded_flags=list(flags)
                encoded_flags[encoded_flags.index('--pdip-backing-size')+1]='40KiB'
                encoded_flags += ['--pdip-source-relative-target-encoding',
                                  '--pdip-target-encoding-confidence-bits','2']
                jobs.append(('encoded-'+arm,[str(binary),'@OUT@',
                    str(r/'configuration/svr-simpoint-run-x86.py'),*encoded_flags]))
    out=r/a.kind;out.mkdir(exist_ok=False)

    def execute(job):
        name,cmd=job;d=out/name;d.mkdir()
        cmd=[('--outdir='+str(d)) if x=='@OUT@' else str(d/'pdip.sqlite') if x=='@DB@' else x for x in cmd]
        (d/'command.json').write_text(json.dumps(cmd,indent=2)+'\n')
        start=datetime.now().astimezone().isoformat()
        with (d/'gem5.log').open('w') as log:
            proc=subprocess.Popen(cmd,stdout=log,stderr=subprocess.STDOUT,
                start_new_session=True,env={**os.environ,'M5_PATH':str(Path.cwd())})
            try:code=proc.wait(timeout=600)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid,signal.SIGTERM)
                try:proc.wait(timeout=5)
                except subprocess.TimeoutExpired:os.killpg(proc.pid,signal.SIGKILL);proc.wait()
                code=124
        result=dict(kind=a.kind,arm=name,started=start,
            ended=datetime.now().astimezone().isoformat(),exit_code=code,
            binary_sha256=manifest['sha256'])
        (d/'exit.json').write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps(result),flush=True)
        return code
    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        codes=list(pool.map(execute,jobs))
    if any(codes):raise SystemExit('smoke failed; inspect per-run logs')


if __name__=='__main__':main()
