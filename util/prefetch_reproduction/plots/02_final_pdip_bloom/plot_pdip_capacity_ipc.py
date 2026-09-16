from pathlib import Path
import re, matplotlib.pyplot as plt
ROOT=Path('results/prefetch_reproduction/02_final_pdip_bloom/pdip-capacity-queue-v1')
configs=[('裸 PDIP', [512,1024,2048], 'pdip-capacity-', '#1f77b4'),('Bloom + PDIP',[512,1024,2048],'pdip-bloom-capacity-','#d62728')]
def ipc(root):
 v=[]
 for p in root.glob('*/*/*/stats.txt'):
  m=re.findall(r'board\.processor\.cores1\.core\.ipc\s+([0-9.eE+-]+)',p.read_text(errors='ignore'))
  if m:v.append(float(m[-1]))
 return sum(v)/len(v)
baseline=ipc(Path('results/prefetch_reproduction/01_baseline/eval-pdip-baseline'))
fig,ax=plt.subplots(figsize=(8,5))
for name,caps,prefix,color in configs:
 xs=[]; ys=[]
 for cap in caps:
  d=ROOT/(prefix+str(cap)); xs.append(cap); ys.append(ipc(d))
 ax.plot(xs,ys,marker='o',label=name,color=color)
ax.axhline(baseline,color='black',linestyle='--',label=f'4K baseline ({baseline:.4f})')
ax.set_xlabel('PDIP capacity (entries)'); ax.set_ylabel('Mean core1 IPC (11 workloads)')
ax.set_xticks([512,1024,2048,4096]); ax.grid(axis='y',alpha=.25); ax.legend(frameon=False)
fig.tight_layout(); out=ROOT/'pdip-capacity-ipc'; fig.savefig(out.with_suffix('.png'),dpi=220); fig.savefig(out.with_suffix('.pdf'))
print(f'4K baseline IPC={baseline:.6f}'); print(out.with_suffix('.png'))
