#!/usr/bin/env python3
"""Run PDIP capacity experiments with a bounded two-job queue."""
import argparse, subprocess, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / 'util/prefetch_reproduction/run_prefetchers.py'

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--quick-points',type=Path,required=True)
    p.add_argument('--out-root',type=Path,required=True)
    p.add_argument('--max-active',type=int,default=2)
    p.add_argument('--jobs',type=int,default=8)
    p.add_argument('--timeout',type=int,default=12000)
    p.add_argument('--force',action='store_true')
    a=p.parse_args()
    if a.max_active<1: p.error('--max-active must be positive')
    configs=[
      ('pdip-capacity-512','capacity-512'),('pdip-capacity-1024','capacity-1024'),
      ('pdip-capacity-1536','capacity-1536'),('pdip-capacity-2048','capacity-2048'),
      ('pdip-bloom-capacity-512','capacity-bloom-512'),('pdip-bloom-capacity-1024','capacity-bloom-1024'),
      ('pdip-bloom-capacity-1536','capacity-bloom-1536'),('pdip-bloom-capacity-2048','capacity-bloom-2048')]
    pending=list(configs); active={}; results=[]
    a.out_root.mkdir(parents=True,exist_ok=True)
    while pending or active:
        while pending and len(active)<a.max_active:
            label,profile=pending.pop(0); out=a.out_root/label
            cmd=['python3',str(RUNNER),'--config','pdip','--pdip-profile',profile,
                 '--fec-monitor','--quick-points',str(a.quick_points.resolve()),
                 '--jobs',str(a.jobs),'--timeout',str(a.timeout),'--out',str(out)]
            if a.force: cmd.append('--force')
            log=(a.out_root/(label+'.log')).open('w')
            proc=subprocess.Popen(cmd,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
            active[proc]=(label,log)
            print(f'START {label} pid={proc.pid}',flush=True)
        for proc,(label,log) in list(active.items()):
            rc=proc.poll()
            if rc is not None:
                log.close(); del active[proc]; results.append((label,rc))
                print(f'DONE {label} rc={rc}',flush=True)
        if active: time.sleep(5)
    print('SUMMARY')
    for label,rc in results: print(f'{label}\t{rc}')
    return 0 if all(rc==0 for _,rc in results) else 1
if __name__=='__main__': raise SystemExit(main())
