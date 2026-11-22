#!/usr/bin/env python3
"""Bounded same-binary ATD validation; not a performance experiment."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0,str(ROOT/'util/prefetch_reproduction/plots/03_diagnostics'))
import run_h2dv_ducb as runner
from h2dv_ducb_metrics import digest
from h2dv_trace import connect
from analyze_h2dv_ducb import residual
from validate_h2dv_atd import validate


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--reference-commands',type=Path,required=True)
    p.add_argument('--binary',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--atd-candidates',nargs='+')
    p.add_argument('--atd-switch-margin',type=int,default=0)
    p.add_argument('--atd-fec-cycles', type=int, default=0)
    p.add_argument('--atd-fec-probability', type=int, default=100)
    p.add_argument('--atd-fec-weight', type=int, default=1)
    p.add_argument('--atd-feedback-slots', type=int, default=32)
    a=p.parse_args()
    root=a.out.resolve();root.mkdir(parents=True,exist_ok=False)
    (root/'binary').mkdir();binary=root/'binary/gem5.fast'
    shutil.copy2(a.binary,binary)
    candidate=next(r for r in json.loads(a.reference_commands.read_text())
                   if Path(r['run']).parts[-2]=='benchbase-noop')
    args=SimpleNamespace(reference_commands=a.reference_commands,
        lazy_claim=True,online_only=True,pdip_measurement_core_only=True,
        atd_weights=[1,2,4],atd_seed=1,atd_candidates=a.atd_candidates,warmup_insts=100000,
        atd_switch_margin=a.atd_switch_margin,
        atd_fec_probability=a.atd_fec_probability,
        atd_fec_cycles=a.atd_fec_cycles, atd_fec_weight=a.atd_fec_weight,
        atd_feedback_slots=a.atd_feedback_slots,
        measurement_insts=3000000,step_accesses=100000,
        switch_warmup_accesses=3000,jobs=3,timeout=900)
    common=dict(binary_sha256=digest(binary),source_commit=subprocess.check_output(
        ['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip())
    ctx=runner.prepare(args,candidate,root,'benchbase-noop',binary,common)
    status=lambda:runner.save_status(root,ctx['states'])
    status();runner.execute([ctx],args,status)
    results=[];initial=[]
    for row in ctx['commands']:
        result=validate(row['run'],args.warmup_insts,args.measurement_insts)
        assert result['allowed_arms'] == ctx['manifest']['allowed_arm_ids']
        assert result['windows']>=4 and result['switched_windows']>=1
        if result['stream_version'] >= 2:
            hit_field = 'l1_prefetch_hits_ignored' if result['stream_version'] == 3 else 'l1_prefetch_hits'
            for field in ('l1_misses',hit_field,'training','training_allocations','prediction_no_allocate'):
                assert result['semantic_event_totals'][field] > 0, field
        if a.atd_fec_cycles:
            for field in ('real_hit','real_miss','sent','useful','armed','expired'):
                assert result['feedback_event_totals'][field] > 0, field
            events = result['feedback_event_totals']
            if a.atd_fec_probability:
                assert events['fec'] > 0
            if 0 < a.atd_fec_probability < 100:
                assert events['fec_rejected'] > 0
        results.append(result)
        with connect(row['run']) as c:
            initial.append(c.execute('select arm,data_hits,meta_hits from atd_scores where window=1 order by arm').fetchall())
    assert [tuple(x) for x in initial[0]]==[tuple(x) for x in initial[1]]==[tuple(x) for x in initial[2]]
    assert not residual(root)
    result=dict(passed=True,binary_sha256=digest(binary),completed=3,total=3,
        failures=0,retries=0,residual_processes=[],
        completed_at=datetime.now().astimezone().isoformat(),
        scope='100K warmup / 3M measurement; survival masks, restored L1 miss/prefetch-hit and training/prediction validation; S512W6 start',policies=results)
    (root/'validation.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
