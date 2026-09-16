#!/usr/bin/env python3
import csv, re
from pathlib import Path
import matplotlib.pyplot as plt

ROOT = Path('results/prefetch_reproduction/03_diagnostics/fdip-quick-fec-breakdown-v4')
OUT = ROOT / 'fec-history-breakdown'
FIELDS = ('staticHistoryFecLines','oneShotFecLines','fecBiasedDynamicLines',
          'balancedDynamicFecLines','nonFecBiasedDynamicLines')
PAT = re.compile(r'l1icaches1\.prefetcher\.prefetchers1\.(\w+)\s+(\d+)')
rows=[]
for stats in sorted(ROOT.glob('*/fdip/simpoint-*/stats.txt')):
    text=stats.read_text(errors='replace')
    if 'End Simulation Statistics' not in text: continue
    vals={}
    for m in PAT.finditer(text):
        if m.group(1) in FIELDS and m.group(1) not in vals:
            vals[m.group(1)] = int(m.group(2))
    if len(vals)==len(FIELDS): rows.append({'workload':stats.parts[-4], **vals})
total={f:sum(r[f] for r in rows) for f in FIELDS}
with OUT.with_suffix('.csv').open('w',newline='') as fp:
    w=csv.DictWriter(fp,fieldnames=('workload',*FIELDS)); w.writeheader(); w.writerows(rows); w.writerow({'workload':'Overall',**total})
labels=[r['workload'] for r in rows]+['Overall']; x=list(range(len(labels)))
colors=['#4c78a8','#e45756','#f58518','#54a24b','#b279a2']
names=['Static FEC','One-shot FEC','FEC-biased dynamic','Balanced dynamic','non-FEC-biased dynamic']
fig,ax=plt.subplots(figsize=(13,6)); bottom=[0]*len(labels)
for f,c,n in zip(FIELDS,colors,names):
    v=[r[f] for r in rows]+[total[f]]; ax.bar(x,v,bottom=bottom,color=c,label=n); bottom=[a+b for a,b in zip(bottom,v)]
ax.set_xticks(x,labels,rotation=35,ha='right'); ax.set_ylabel('Classified FEC lines'); ax.set_title('FDIP FEC monitor line-history breakdown (core1)'); ax.legend(frameon=False,ncol=3); fig.tight_layout(); fig.savefig(OUT.with_suffix('.png'),dpi=220); fig.savefig(OUT.with_suffix('.pdf'))
print(f'wrote {OUT}.csv/.png/.pdf for {len(rows)} workloads')
