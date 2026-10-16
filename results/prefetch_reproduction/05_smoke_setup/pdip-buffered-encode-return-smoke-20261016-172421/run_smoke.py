#!/usr/bin/env python3
from pathlib import Path
import csv,json,signal,sys
MATRIX = Path('/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-encode-return-11point-1m10m-20261016-172331')
ROOT = Path(__file__).resolve().parent
sys.path.insert(0,str(MATRIX/'code'))
import run_pdip_buffered_return_matrix as runner
from analyze_pdip_buffered_return_matrix import read_run
common=runner.setup(MATRIX)
common._stop_event.clear()
signal.signal(signal.SIGINT,common._stop_all)
signal.signal(signal.SIGTERM,common._stop_all)
assert runner.sha256(MATRIX/'binary/gem5.fast')==json.loads((MATRIX/'provenance.json').read_text())['sha256']
ok=common._run_paper_job(ROOT/'smoke','benchbase-twitter','pdip-buffered',ROOT/'unused',ROOT/'unused',512,8,8192,'lru',False,600,False,'simpoint',10000000,1000000,10000000,3,pdip_options=runner.options('pdip-buffered'))
assert ok
run=ROOT/'smoke/benchbase-twitter/pdip-buffered/simpoint-3'
row=read_run(run,'pdip-buffered',common,smoke=True,candidate_encoded=True)
assert row['encodedLiveRows']>0 and row['bufferedTriggerSelected']>0 and row['translationStarted']>0 and row['accepted']>0
out=ROOT/'analysis';out.mkdir(exist_ok=True)
with (out/'metrics.csv').open('w') as f:
 w=csv.DictWriter(f,fieldnames=list(row),lineterminator='\n');w.writeheader();w.writerow(row)
(out/'validation.json').write_text(json.dumps(dict(passed=True,completed=1,total=1,source_relative_encoding=True,returns_included=True,feedback=False,metrics=row),indent=2)+'\n')
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
fig,ax=plt.subplots(figsize=(6,3));fields=('accepted','timelyUseful','lateUseful','unused');ax.bar(fields,[row[x] for x in fields]);ax.set_title('Buffered + encoded targets + Return: Twitter SP3 10M smoke');ax.set_ylabel('Requests');fig.tight_layout()
for ext in ('png','pdf'):fig.savefig(out/('smoke.'+ext),dpi=160)
plt.close(fig)
print(json.dumps(row,indent=2))
