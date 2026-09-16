import csv
from pathlib import Path
import matplotlib.pyplot as plt
ROOT=Path('results/prefetch_reproduction/02_final_pdip_bloom'); src=ROOT/'pdip-capacity-all-breakdown.csv'
rows=list(csv.DictReader(src.open())); by={r['config']:r for r in rows}
families=[('PDIP',['PDIP-512','PDIP-1024','PDIP-2048'],'#2878b5'),('Bloom/Tiered Bloom',['Bloom-512','Bloom-1024','TieredBloom-2048','TieredBloom-4096'],'#2a9d55')]
fig,ax=plt.subplots(figsize=(8,5))
for name,keys,color in families:
 x=[int(k.split('-')[-1]) for k in keys]; y=[float(by[k]['geomean']) for k in keys]
 ax.plot(x,y,'o-',color=color,label=name)
 for a,b in zip(x,y): ax.text(a,b+.001,f'{b:.4f}',ha='center',fontsize=8)
ax.axhline(1,color='black',ls='--',lw=1,label='4K PDIP baseline')
ax.set_xticks([512,1024,2048,4096]); ax.set_xlabel('PDIP entries'); ax.set_ylabel('IPC geomean relative to 4K PDIP')
ax.grid(axis='y',alpha=.25); ax.legend(frameon=False); fig.tight_layout(); fig.savefig(ROOT/'pdip-capacity-all-ipc.png',dpi=220); fig.savefig(ROOT/'pdip-capacity-all-ipc.pdf')

keys=['PDIP-512','PDIP-1024','PDIP-2048','Bloom-512','Bloom-1024','TieredBloom-2048','TieredBloom-4096']
fields=['fecLinesOneEvent','fecLinesTwoEvents','fecLinesThreeToFourEvents','fecLinesFiveToSixteenEvents','fecLinesSeventeenPlusEvents']; labels=['1 event','2 events','3-4 events','5-16 events','17+ events']; colors=['#4c78a8','#f58518','#e45756','#54a24b','#b279a2']
fig,ax=plt.subplots(figsize=(11,6)); bottom=[0]*len(keys)
for f,label,color in zip(fields,labels,colors):
 vals=[int(by[k][f]) for k in keys]; den=[sum(int(by[k][q]) for q in fields) for k in keys]; pct=[100*a/b for a,b in zip(vals,den)]
 ax.bar(keys,pct,bottom=bottom,label=label,color=color)
 bottom=[a+b for a,b in zip(bottom,pct)]
ax.set_ylim(0,100); ax.set_ylabel('Share of unique FEC lines (%)'); ax.set_title('Full-cycle FEC event-count breakdown (core1 monitor)'); ax.legend(frameon=False,ncol=3)
ax.tick_params(axis='x',rotation=30); fig.tight_layout(); fig.savefig(ROOT/'pdip-capacity-fec-breakdown.png',dpi=220); fig.savefig(ROOT/'pdip-capacity-fec-breakdown.pdf')
