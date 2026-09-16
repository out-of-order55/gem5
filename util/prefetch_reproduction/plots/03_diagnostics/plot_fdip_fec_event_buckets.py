#!/usr/bin/env python3
import csv, re
from pathlib import Path
import matplotlib.pyplot as plt

ROOT = Path('results/prefetch_reproduction/03_diagnostics/fdip-quick-fec-event-buckets-v5')
FIELDS = ('fecLinesOneEvent','fecLinesTwoEvents','fecLinesThreeToFourEvents','fecLinesFiveToSixteenEvents','fecLinesSeventeenPlusEvents')
NAMES = ('1 FEC event','2 FEC events','3-4 FEC events','5-16 FEC events','17+ FEC events')
COLORS = ('#4c78a8','#f58518','#e45756','#54a24b','#b279a2')
pat = re.compile(r'board\.cache_hierarchy\.l1icaches1\.prefetcher\.prefetchers1\.(' + '|'.join(FIELDS) + r')\s+(-?\d+)')
rows=[]
for stats in sorted(ROOT.glob('*/fdip/*/stats.txt')):
    candidates=[]; vals={}
    for line in stats.read_text(errors='replace').splitlines():
        m=pat.search(line)
        if m:
            vals[m.group(1)] = int(m.group(2))
            if len(vals) == len(FIELDS):
                candidates.append(dict(vals)); vals={}
    good=[v for v in candidates if all(v[f] >= 0 for f in FIELDS)]
    if not good: raise SystemExit(f'missing nonnegative fields in {stats}')
    rows.append({'workload': stats.parts[-4], **good[-1]})
if not rows: raise SystemExit('no stats found')
overall={'workload':'Overall', **{f:sum(r[f] for r in rows) for f in FIELDS}}
rows.append(overall)
out=ROOT/'fec-event-buckets.csv'
with out.open('w',newline='') as fp:
    w=csv.DictWriter(fp,fieldnames=('workload',*FIELDS)); w.writeheader(); w.writerows(rows)
labels=[r['workload'] for r in rows]; x=list(range(len(rows))); bottom=[0.0]*len(rows)
fig,ax=plt.subplots(figsize=(15,7))
for f,n,c in zip(FIELDS,NAMES,COLORS):
    vals=[r[f] for r in rows]; den=[sum(r[q] for q in FIELDS) for r in rows]
    pct=[100*v/d if d else 0 for v,d in zip(vals,den)]
    ax.bar(x,pct,bottom=bottom,color=c,label=n)
    for i,p in enumerate(pct):
        if p>=3: ax.text(i,bottom[i]+p/2,f'{p:.1f}%',ha='center',va='center',color='white',fontsize=9)
    bottom=[a+b for a,b in zip(bottom,pct)]
ax.set_ylim(0,100); ax.set_ylabel('Share of FEC lines (%)')
ax.set_title('FDIP FEC event-count breakdown (full simulation cycle, core1 monitor)')
ax.set_xticks(x,labels,rotation=35,ha='right'); ax.legend(frameon=False,ncol=3)
fig.tight_layout(); fig.savefig(ROOT/'fec-event-buckets.png',dpi=220); fig.savefig(ROOT/'fec-event-buckets.pdf')
for r in rows: assert all(r[f]>=0 for f in FIELDS), r
print(out); print('Overall:', {f: overall[f] for f in FIELDS}, 'total=', sum(overall[f] for f in FIELDS))
