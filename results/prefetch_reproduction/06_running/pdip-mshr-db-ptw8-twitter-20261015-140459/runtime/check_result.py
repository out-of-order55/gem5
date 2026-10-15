from pathlib import Path
import json, sqlite3, subprocess
root=Path(__file__).resolve().parent.parent
job=root/'formal/benchbase-twitter/pdip/simpoint-3'
assert json.loads((root/'formal/run-status.json').read_text())['state']=='complete'
text=(job/'gem5.log').read_text()
assert text.count('end of SimPoint interval')==1
assert text.count('end of warmup, starting to simulate SimPoint')==1
assert (job/'stats.txt').stat().st_size>0
c=json.loads((job/'config.json').read_text()); b=c['board']; cache=b['cache_hierarchy']
p=cache['l1icaches'][1]['prefetcher']['prefetchers'][1]
from pdip_baseline import RAW_VA_BASELINE_PARAMS
for k,v in RAW_VA_BASELINE_PARAMS.items():
 assert p[k]==v, (k,p[k],v)
assert cache['mmucaches'][1]['size']==8192
assert cache['mmucaches'][1]['assoc']==4
bp=b['processor']['cores'][1]['core']['branchPred']
assert bp['btb']['numEntries']==8192
assert not any(bp[k] for k in ('enableFecBtb','enableIdealFecBtb','enableIdealFecBim'))
assert bp['btb'].get('victimEntries',0)==0
for i,ic in enumerate(cache['l1icaches']):
 dbpath=Path(ic['mshr_trace_db'])
 assert dbpath==job/f'mshr-trace.core{i}.sqlite'
 with sqlite3.connect(f'file:{dbpath}?mode=ro',uri=True) as db:
  assert db.execute('PRAGMA integrity_check').fetchall()==[('ok',)]
  assert db.execute('PRAGMA foreign_key_check').fetchall()==[]
  assert db.execute("SELECT COUNT(*) FROM boundaries WHERE kind='exit'").fetchone()[0]>0
processes=subprocess.check_output(['ps','-eo','pid=,args='],text=True).splitlines()
left=[x for x in processes if str(root) in x and ('/binary/gem5.fast ' in x or '/runtime/run_prefetchers.py ' in x or '/runtime/run_experiment.py run ' in x)]
assert not left, left
print('1/1 marker, configuration, all-core DB integrity, and residual-process checks passed')
