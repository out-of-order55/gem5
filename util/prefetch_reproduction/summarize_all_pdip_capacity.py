from pathlib import Path
import csv,re,math
ROOT=Path('results/prefetch_reproduction')
FINAL=ROOT/'02_final_pdip_bloom'
groups={
'PDIP-512':FINAL/'pdip-capacity-queue-v1/pdip-capacity-512','PDIP-1024':FINAL/'pdip-capacity-queue-v1/pdip-capacity-1024','PDIP-2048':FINAL/'pdip-capacity-queue-v1/pdip-capacity-2048',
'Bloom-512':FINAL/'pdip-capacity-queue-v1/pdip-bloom-capacity-512','Bloom-1024':FINAL/'pdip-capacity-queue-v1/pdip-bloom-capacity-1024','Bloom-2048':FINAL/'pdip-capacity-queue-v1/pdip-bloom-capacity-2048',
'TieredBloom-2048':FINAL/'tiered-bloom-2048-8way-v1','TieredBloom-4096':FINAL/'tiered-bloom-4096-8way-v1'}
base=ROOT/'01_baseline/eval-pdip-baseline'; fields=['fecLinesOneEvent','fecLinesTwoEvents','fecLinesThreeToFourEvents','fecLinesFiveToSixteenEvents','fecLinesSeventeenPlusEvents']
def get(p,pat):
 q=re.findall(pat,p.read_text(errors='ignore')); return float(q[-1]) if q else None
def stat(root,w): return next(root.glob(f'{w}/pdip/*/stats.txt'))
workloads=sorted(p.parent.parent.parent.name for p in base.glob('*/*/*/stats.txt'))
rows=[]
for label,root in groups.items():
 vals=[]; buckets={f:0 for f in fields}; ok=0
 for w in workloads:
  p=stat(root,w); b=stat(base,w); bi=get(b,r'board\.processor\.cores1\.core\.ipc\s+([0-9.eE+-]+)'); iv=get(p,r'board\.processor\.cores1\.core\.ipc\s+([0-9.eE+-]+)')
  if iv is None: continue
  ok+=1; vals.append(iv/bi)
  for f in fields:
   q=re.findall(r'board\.cache_hierarchy\.l1icaches1\.prefetcher\.prefetchers1\.'+f+r'\s+(-?\d+)',p.read_text(errors='ignore')); q=[int(x) for x in q if int(x)>=0]
   if q: buckets[f]+=q[-1]
 rows.append({'config':label,'workloads':ok,'geomean':math.exp(sum(math.log(x) for x in vals)/len(vals)) if vals else 0,'ipc_mean':sum(vals)/len(vals) if vals else 0,**buckets})
out=FINAL/'pdip-capacity-all-breakdown.csv'
with out.open('w',newline='') as f: csv.DictWriter(f,fieldnames=rows[0].keys()).writeheader(); csv.DictWriter(f,fieldnames=rows[0].keys()).writerows(rows)
print(out)
for r in rows: print(r)
