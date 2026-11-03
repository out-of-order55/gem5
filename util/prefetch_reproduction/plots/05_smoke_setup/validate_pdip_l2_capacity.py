#!/usr/bin/env python3
"""Close emitted backing CSV against the configured L2's actual stats blocks."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'03_diagnostics'))
import run_pdip_extra_useful as base
from pdip_l2_replay import replay


def validate(run):
    config=json.loads((run/'config.json').read_text())
    l2=config['system']['l2']
    trace=Path(l2['pdip_metadata_trace'])
    sizes=sorted({int(r['bytes']) for r in csv.DictReader(trace.open()) if r['event']=='resize' and int(r['bytes'])})
    geometry=[(b,w) for b in sizes for w in (4,8,16,32,l2['pdip_metadata_assoc'])]
    geometry=list(set(geometry))
    rows,windows=replay(trace,geometry,event_window=100)
    blocks=base.common.stats_blocks(run/'stats.txt')
    # 'dump' events delimit actual stats snapshots; reset starts a new epoch.
    snapshots=[]
    c=Counter(); epoch=0
    for r in csv.DictReader(trace.open()):
        if r['event']=='reset':
            epoch+=1; c=Counter()
        elif r['event']=='access':
            w=int(r['write']); h=int(r['hit'])
            c.update(reads=1-w,writes=w,hits=int(not w and h),misses=int(not w and not h))
        elif r['event']=='dump':
            snapshots.append((epoch,c.copy()))
    assert len(snapshots)==len(blocks),(len(snapshots),len(blocks))
    evidence=[]
    for (epoch,c),s in zip(snapshots,blocks):
        prefix=l2['path']+'.pdipMetadata.'
        for field,value in c.items():
            assert s[prefix+field]==value,(field,s[prefix+field],value)
        assert s[prefix+'reads']==s[prefix+'hits']+s[prefix+'misses']
        assert s[prefix+'bytes']==10*(s[prefix+'reads']+s[prefix+'writes'])
        b=int(s[prefix+'reservedBytes']); w=l2['pdip_metadata_assoc']
        assert s[prefix+'capacityRecords']==b//10//w*w
        assert s[prefix+'serializedRecordBytes']==10
        row=next(r for r in rows if (r['epoch'],r['bytes'],r['ways'])==(epoch,b,w))
        for field,stat in [('reads','reads'),('writes','writes'),('read_hits','hits'),('read_misses','misses'),('evictions','evictions')]:
            assert row[field]==s[prefix+stat],(field,row[field],s[prefix+stat])
        assert row['reference_content_mismatches']==row['lost_reference_hits']==0
        evidence.append(dict(epoch=epoch,bytes=b,ways=w,**c))
    assert sum(r['reads'] for r in evidence)>0
    assert sum(r['writes'] for r in evidence)>0
    assert sum(r['hits'] for r in evidence)>0
    result=dict(passed=True,instance=l2['path'],blocks=evidence,actual_replay_content_verified=True,
                geometries=len(geometry),shadow_rows=len(rows),window_rows=len(windows))
    (run/'l2-capacity-validation.json').write_text(json.dumps(result,indent=2)+'\n')
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run',type=Path,required=True)
    a=p.parse_args()
    print(json.dumps(validate(a.run),indent=2))


if __name__=='__main__': main()
