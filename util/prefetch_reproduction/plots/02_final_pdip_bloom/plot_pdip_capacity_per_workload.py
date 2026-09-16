from pathlib import Path
import re, math
import matplotlib.pyplot as plt
import numpy as np

ROOT=Path('results/prefetch_reproduction/02_final_pdip_bloom/pdip-capacity-queue-v1')
names=['benchbase-noop','benchbase-sibench','benchbase-smallbank','benchbase-tatp','benchbase-tpcc2.no_security_features','benchbase-twitter','benchbase-voter','benchbase-ycsb','kafka.final','tomcat.dacapo-new','verilator']
series=[('PDIP 512','pdip-capacity-512','#ff7f0e'),('PDIP 1024','pdip-capacity-1024','#9467bd'),('PDIP 2048','pdip-capacity-2048','#8c564b'),('Bloom 512','pdip-bloom-capacity-512','#2ca02c'),('Bloom 1024','pdip-bloom-capacity-1024','#17becf'),('Bloom 2048','pdip-bloom-capacity-2048','#e377c2')]
def read(root,name):
 p=next(root.glob(f'{name}/pdip/*/stats.txt'))
 m=re.findall(r'board\.processor\.cores1\.core\.ipc\s+([0-9.eE+-]+)',p.read_text(errors='ignore'))
 return float(m[-1])
base={n:read(Path('results/prefetch_reproduction/01_baseline/eval-pdip-baseline'),n) for n in names}
data=[]
for label,d,c in series:
 data.append((label,[read(ROOT/d,n)/base[n] for n in names],c))
geo=[math.exp(sum(math.log(v) for v in vals)/len(vals)) for _,vals,_ in data]
fig,ax=plt.subplots(figsize=(18,7)); x=np.arange(len(names)+1); width=.12
for i,(label,vals,color) in enumerate(data):
 vals=vals+[geo[i]]; pos=x+(i-(len(data)-1)/2)*width
 ax.bar(pos,vals,width,label=label,color=color)
 for p,v in zip(pos,vals): ax.text(p,v+.001,f'{v:.3f}',ha='center',va='bottom',fontsize=6,rotation=90)
ax.axhline(1,color='black',lw=1); ax.axvline(len(names)-.5,color='black',ls='--',lw=.8)
ax.set_ylabel('IPC relative to 4K PDIP baseline'); ax.set_title('PDIP capacity sensitivity per workload (11 quick checkpoints)')
ax.set_xticks(x,names+['geomean'],rotation=35,ha='right'); ax.set_ylim(.85,1.06); ax.legend(frameon=False,ncol=3)
fig.tight_layout(); out=ROOT/'pdip-capacity-per-workload'; fig.savefig(out.with_suffix('.png'),dpi=220); fig.savefig(out.with_suffix('.pdf'))
print(out.with_suffix('.png')); print('geomean',[(label,round(g,4)) for (label,_,_),g in zip(data,geo)])
