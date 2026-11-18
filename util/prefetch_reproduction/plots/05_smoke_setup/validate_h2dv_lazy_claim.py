#!/usr/bin/env python3
"""Check lazy claim counters, data-preservation phases and full-system UCB."""
import argparse
import csv
from datetime import datetime
import json
from pathlib import Path
import shutil
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'03_diagnostics'))
from analyze_h2dv_ducb import residual
from common import stats_blocks
from h2dv_ducb_metrics import digest, read_metrics
from validate_h2dv_ducb import validate

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--smoke-root',type=Path,required=True)
p.add_argument('--out',type=Path,required=True)
a=p.parse_args()
assert not a.out.exists()
rows=[]
for label,ways,lazy in [('h2dv-lazy-se-drained-W12-20261118',12,True),
        ('h2dv-eager-se-drained-W12-20261118',12,False)]+[
        (f'h2dv-lazy-se-drained-W{w}-20261118',w,True) for w in (4,8,16)]:
    run=a.smoke_root/label
    cfg=json.loads((run/'config.json').read_text())
    assert cfg['system']['cpu']['icache']['prefetcher']['prefetchers'][1]['e2dv_lazy_claim']==lazy
    blocks=stats_blocks(run/'stats.txt')
    assert len(blocks)==5
    q='system.l2.pdipMetadata.'
    for phase,b in enumerate(blocks):
        assert b[q+'reads']==b[q+'hits']+b[q+'misses']
        assert b[q+'bytes']==64*(b[q+'dataReadLines']+b[q+'dataWriteLines'])
        assert 0<=b[q+'claimedBytes']+b[q+'retainedOrdinaryBytes']<=b[q+'reservedBytes']
        if lazy:
            assert b[q+'typeChecks']==b[q+'dataReadLines']+b[q+'unclaimedLineReads']
            assert b[q+'resizeWritebacks']==0
        else:
            assert b[q+'typeChecks']==b[q+'lazyClaims']==b[q+'lazyClaimWritebacks']==0
            assert b[q+'claimedBytes']==b[q+'reservedBytes']
        if lazy and phase in (1,2):
            assert b[q+'claimedBytes']==b[q+'lazyClaims']==b[q+'lazyClaimWritebacks']==0
            assert b[q+'unclaimedLineReads']>0 and b[q+'dataReadLines']==0
            assert b[q+'retainedOrdinaryBytes']>0 and b[q+'retainedOrdinaryHits']>0
        keys=['reservedBytes','claimedBytes','retainedOrdinaryBytes','typeChecks',
            'unclaimedLineReads','lazyClaims','lazyClaimWritebacks','resizeWritebacks','retainedOrdinaryHits']
        rows.append(dict(test=label,phase=phase,**{k:int(b[q+k]) for k in keys}))
    last=blocks[-1]
    assert last[q+'transactionsStarted']==last[q+'transactionsCompleted']
    if lazy:
        assert last[q+'lazyClaims']==last[q+'lazyClaimWritebacks']>0
        assert blocks[3][q+'claimedBytes']==64*last[q+'lazyClaims']
        assert last[q+'claimedBytes']<blocks[3][q+'claimedBytes']
    else:
        assert blocks[2][q+'resizeWritebacks']>blocks[1][q+'resizeWritebacks']>0
    assert not residual(run)
fs=[]
for mechanism in ('lazy','eager'):
    root=a.smoke_root/f'h2dv-{mechanism}-fs-I5-20261118'
    status=json.loads((root/'status.json').read_text())
    assert status['completed']==status['total']==3 and status['failed']==0
    assert not residual(root)
    checks=validate(root/'online/verilator/simpoint-0',root/'reference.json',100000,2000000)
    assert checks['arms_explored']==15
    commands=json.loads((root/'commands.json').read_text())
    for r in commands:
        run=Path(r['run'])
        exit_status=json.loads((run/'exit-status.json').read_text())
        assert exit_status['complete'] and exit_status['returncode']==0
        b=stats_blocks(run/'stats.txt')[-1]
        q='board.cache_hierarchy.l2caches1.pdipMetadata.'
        if r['arm']!='Base-PDIP':
            read_metrics(run,100000,2000000)
        for core in (0,2):
            assert b[f'board.cache_hierarchy.l2caches{core}.pdipMetadata.typeChecks']==0
        if mechanism=='lazy' and r['arm']!='Base-PDIP':
            assert b[q+'typeChecks']>0 and b[q+'resizeWritebacks']==0
            assert b[q+'typeChecks']==b[q+'dataReadLines']+b[q+'unclaimedLineReads']
            if r['arm']=='online':assert b[q+'lazyClaimWritebacks']>0
        else:
            assert b[q+'typeChecks']==b[q+'lazyClaims']==b[q+'lazyClaimWritebacks']==0
        fs.append(dict(mechanism=mechanism,arm=r['arm'],run=str(run),
            stats_sha256=digest(run/'stats.txt'),config_sha256=digest(run/'config.json')))
    fs.append(dict(mechanism=mechanism,controller_validation=checks))
a.out.mkdir(parents=True)
(a.out/'binary').mkdir()
binary=a.smoke_root/'h2dv-lazy-fs-I5-20261118/binary/gem5.fast'
shutil.copy2(binary,a.out/'binary/gem5.fast')
with (a.out/'phase-counters.csv').open('w',newline='') as f:
    w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n');w.writeheader();w.writerows(rows)
(a.out/'validation.json').write_text(json.dumps(dict(passed=True,
    checked_at=datetime.now().astimezone().isoformat(),se_cases=5,fs_runs=6,
    failures=0,residual_processes=[],phase_counters=rows,full_system=fs,
    binary_sha256=digest(binary),binary_path=str((a.out/'binary/gem5.fast').resolve()),
    source_sha256={str(p):digest(p) for p in map(Path,(
        'src/mem/cache/pdip_metadata.cc','src/mem/cache/base.cc','src/mem/cache/base.hh',
        'src/mem/cache/tags/base.cc','src/mem/cache/tags/base.hh','src/mem/cache/tags/base_set_assoc.hh',
        'src/mem/cache/prefetch/Prefetcher.py','src/mem/cache/prefetch/pdip.cc',
        'src/mem/cache/prefetch/pdip.hh','src/mem/cache/prefetch/pdip_virtual.cc',
        'gem5-configs/svr-simpoint-run-x86.py','gem5-configs/util/arguments.py',
        'util/prefetch_reproduction/plots/03_diagnostics/run_h2dv_ducb.py'))},
    validation_scope='Bounded data preservation, ownership transitions, timed checks, counter closure and controller replay; no performance claim',
    modeling=['Existing per-line pdipMetadata ownership bit; geometry-derived allocation callback, no per-line partition bitmap.',
        'Sequential type tag then data read; normal requests have priority at metadata tag issue; same-way data arbitration retained.',
        'Eviction data saved to ordinary writeback packet before SRAM takeover; conflicting MSHR/readiness/full buffer defers claim.'],
    command_argv=sys.argv),indent=2)+'\n')
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
fig,axes=plt.subplots(1,2,figsize=(11,4),layout='constrained')
for label,color in [('h2dv-lazy-se-drained-W12-20261118','#4477AA'),('h2dv-eager-se-drained-W12-20261118','#EE7733')]:
    data=[r for r in rows if r['test']==label]
    axes[0].plot([r['phase'] for r in data],[r['claimedBytes']/1024 for r in data],marker='o',color=color,label='lazy' if 'lazy' in label else 'eager')
    axes[1].plot([r['phase'] for r in data],[r['resizeWritebacks']+r['lazyClaimWritebacks'] for r in data],marker='o',color=color)
axes[0].set_ylabel('Actually claimed KiB');axes[0].legend(frameon=False)
axes[1].set_ylabel('Cumulative dirty ordinary evictions')
for ax in axes:
    ax.set_xticks(range(5),['filled','S64 read','S128 read','trained','S64 read'],rotation=20)
    ax.grid(alpha=.2)
fig.suptitle('Bounded correctness smoke | no IPC performance conclusion')
for ext in ('png','pdf'):fig.savefig(a.out/f'claim-phases.{ext}',dpi=170)
plt.close(fig)
print('Validated 5 SE cases and 6 FS runs; no formal matrix launched')
