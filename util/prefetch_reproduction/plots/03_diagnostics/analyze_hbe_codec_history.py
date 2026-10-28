#!/usr/bin/env python3
"""Audit complete historical HBE suites; report differences without causal attribution."""
import argparse
import csv
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import sys

STAGES = ('old_xor_ptw32', 'signed_ptw32', 'signed_ptwoff')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda: f.read(1048576), b''):
            h.update(b)
    return h.hexdigest()


def gm(values):
    return math.exp(sum(math.log(v) for v in values) / len(values))


def pct(n, d):
    return 100 * n / d if d else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--old', type=Path, required=True)
    parser.add_argument('--ptwon', type=Path, required=True)
    parser.add_argument('--ptwoff', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    roots = [p.resolve() for p in (args.old, args.ptwon, args.ptwoff)]
    out = args.out.resolve()
    require(not out.exists(), 'new output directory required')
    runtime = roots[2] / 'runtime/util/prefetch_reproduction'
    sys.path[:0] = [str(runtime), str(runtime / 'plots/05_smoke_setup')]
    import common
    from validate_prefetch_metrics_v2 import read_counts, check_counts
    accepted = [json.loads((r / p).read_text()) for r, p in zip(roots,
                ('analysis/validation.json', 'analysis-carryover-v1/validation.json', 'analysis/validation.json'))]
    require(accepted[0]['accepted'] == accepted[0]['total'] == 11, 'old suite incomplete')
    require(all(v['passed'] and v['completed'] == v['total'] == 44 for v in accepted[1:]),
            'signed suite incomplete')
    ref = roots[2] / 'inputs/fdip-reference.csv'
    reference = list(csv.DictReader(ref.open()))
    workloads = [r['workload'] for r in reference]
    fdip = {r['workload']: float(r['ipc']) for r in reference}
    historical = {r['workload']: float(r['ipc']) for r in csv.DictReader(
        (roots[0] / 'baseline-reference/baseline-fdip.csv').open())}
    require(fdip == historical, 'FDIP denominator changed')
    rows, artifacts, binary_hashes = [], {str(ref): digest(ref)}, []
    for stage, root in zip(STAGES, roots):
        pattern = ('formal/*/virtual-pdip/simpoint-*/config.json' if stage == STAGES[0]
                   else 'formal/results/*/hier_buffer_encode/simpoint-*/config.json')
        paths = sorted(root.glob(pattern))
        require(len(paths) == 11, '11 HBE points required: ' + stage)
        for path in paths:
            run = path.parent
            board = json.loads(path.read_text())['board']
            work = run.parents[1].name
            log = (run / 'gem5.log').read_text()
            require(log.count('end of SimPoint interval') == 1, 'completion marker')
            status_name = 'exit.json' if stage == STAGES[0] else 'exit-status.json'
            status = json.loads((run / status_name).read_text())
            require(status['complete'] and status['exit_code'] == 0
                    and not status.get('timed_out', False), 'exit status')
            command = json.loads((run / 'command.json').read_text())
            for flag, value in (('--warmup-insts', '10000000'),
                                ('--measurement-insts', '100000000')):
                require(str(command[command.index(flag)+1]) == value, 'command scope')
            blocks = common.stats_blocks(run / 'stats.txt')
            require(len(blocks) == 2, 'warmup and ROI required')
            s = blocks[-1]
            core = board['processor']['cores'][1]['core']
            cp = core['path'] + '.'
            require(100000000 <= s[cp+'thread_0.numInsts'] <= 100000012, 'ROI scope')
            wrapper = board['cache_hierarchy']['l1icaches'][1]['prefetcher']
            pdip = wrapper['prefetchers'][1]
            require(pdip['source_relative_target_encoding'] and pdip['source_virtualization']
                    and pdip['buffered_trigger_training'] and pdip['local_entries'] == 512
                    and pdip['backing_size'] == 40960
                    and pdip['target_encoding_payload_bits'] == 60
                    and pdip['target_encoding_confidence_bits'] == 2
                    and pdip['buffered_trigger_entries'] == 6
                    and pdip['row_replacement'] == 'max-confidence', 'HBE controls changed')
            enabled = bool(board['cache_hierarchy'].get('mmucaches'))
            require(enabled == (stage != STAGES[2]), 'wrong PTW setting')
            period = board['clk_domain']['clock'][0]
            row = dict(stage=stage, workload=work, sid=int(run.name.split('-')[-1]),
                       ipc=s[cp+'thread_0.numInsts']/s[cp+'numCycles'], clock_period=period)
            for owner, obj in (('pdip', pdip), ('system', wrapper)):
                c = read_counts(s, obj['path']); check_counts(c, s, obj['path'])
                for k in ('accepted', 'timelyUseful', 'lateUseful', 'timelyEpisodes',
                          'demandEpisodes', 'translationStarted', 'translationTicks'):
                    row[owner+'_'+k] = c[k]
                row[owner+'_accuracy_pct'] = pct(c['timelyUseful']+c['lateUseful'],c['accepted'])
                row[owner+'_timeliness_pct'] = pct(c['timelyUseful'],c['timelyUseful']+c['lateUseful'])
                row[owner+'_coverage_pct'] = pct(c['timelyEpisodes'],c['demandEpisodes'])
                row[owner+'_translation_cycles_mean'] = c['translationTicks']/period/c['translationStarted']
            for k in ('targetAddressOverflows', 'targetEncodingVictimEvictions', 'trainingEvents',
                      'criticalBlocks', 'targetTranslationRequests'):
                row[k] = int(s[pdip['path']+'.'+k])
            for k in ('Mode1Target','Mode2Targets','Mode3Targets','Mode4Targets'):
                row[k] = int(s[pdip['path']+'.targetEncodingModeEntries::'+k])
            row['speedup_vs_archived_fdip'] = row['ipc']/fdip[work]
            rows.append(row)
            for name in ('config.json','stats.txt','gem5.log',status_name,'command.json'):
                artifacts[str(run/name)] = digest(run/name)
        binary = root/'binary/gem5.fast'
        recorded_sha = accepted[STAGES.index(stage)].get('binary_sha256')
        if recorded_sha is None:
            provenance = root/'provenance.json'
            recorded_sha = json.loads(provenance.read_text())['binary_sha256']
            artifacts[str(provenance)] = digest(provenance)
        require(digest(binary) == recorded_sha, 'binary changed')
        artifacts[str(binary)] = digest(binary)
        binary_hashes.append(artifacts[str(binary)])
    require(binary_hashes[1] == binary_hashes[2], 'signed PTW binaries differ')
    for stage in STAGES:
        rr = [r for r in rows if r['stage'] == stage]
        require(len({r['workload'] for r in rr}) == 11
                and {r['workload'] for r in rr} == set(workloads), 'workload mismatch')
    for work in workloads:
        require(len({r['sid'] for r in rows if r['workload'] == work}) == 1,
                'SimPoint mismatch: ' + work)
    summary = {}
    for stage in STAGES:
        rr = [r for r in rows if r['stage'] == stage]
        z = dict(speedup_geomean=gm([r['speedup_vs_archived_fdip'] for r in rr]))
        for owner in ('pdip','system'):
            a,t,l,te,de = [sum(r[owner+'_'+k] for r in rr)
                          for k in ('accepted','timelyUseful','lateUseful','timelyEpisodes','demandEpisodes')]
            z.update({owner+'_accuracy_pct':pct(t+l,a),owner+'_timeliness_pct':pct(t,t+l),
                      owner+'_coverage_pct':pct(te,de)})
        for k in ('targetAddressOverflows','targetEncodingVictimEvictions','trainingEvents',
                  'Mode1Target','Mode2Targets','Mode3Targets','Mode4Targets'):
            z[k] = sum(r[k] for r in rr)
        summary[stage] = z
    comparison=[]
    for w in workloads:
        r = [next(r for r in rows if r['workload']==w and r['stage']==stage) for stage in STAGES]
        comparison.append(dict(workload=w, old_ipc=r[0]['ipc'], signed_ptwon_ipc=r[1]['ipc'],
            signed_ptwoff_ipc=r[2]['ipc'], signed_on_vs_old_pct=100*(r[1]['ipc']/r[0]['ipc']-1),
            signed_off_vs_on_pct=100*(r[2]['ipc']/r[1]['ipc']-1),
            signed_off_vs_old_pct=100*(r[2]['ipc']/r[0]['ipc']-1)))
    out.mkdir(parents=True)
    for name,data in [('per-workload.csv',rows),('ipc-comparison.csv',comparison)]:
        with (out/name).open('w',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(data[0]));writer.writeheader();writer.writerows(data)
    result=dict(passed=True,completed=33,total=33,generated_at=datetime.now().astimezone().isoformat(),
                summary=summary,artifact_sha256=artifacts,
                limits='Three complete historical implementations; old/new PTW32 differ in binary/source. '
                      'PTW on/off uses the same v6 binary. No encode-only causal attribution. '
                      'Mode counters are local-table snapshots at ROI end, not time-weighted residency.')
    (out/'validation.json').write_text(json.dumps(result,indent=2)+'\n')
    lines=['| workload | old XOR PTW32 IPC | signed PTW32 IPC | signed PTWoff IPC | new/old % |',
           '|---|---:|---:|---:|---:|']
    for r in comparison:
        lines.append('| '+r['workload']+' | '+' | '.join(f'{r[k]:.6f}' for k in
                     ('old_ipc','signed_ptwon_ipc','signed_ptwoff_ipc','signed_off_vs_old_pct'))+' |')
    (out/'comparison.md').write_text('\n'.join(lines)+'\n\n'+result['limits']+'\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,ax=plt.subplots(figsize=(13,4.8))
    labels=[w.replace('benchbase-','').replace('.no_security_features','').replace('.dacapo-new','').replace('.final','') for w in workloads]+['GeoMean']
    for i,stage in enumerate(STAGES):
        values=[100*(next(r['speedup_vs_archived_fdip'] for r in rows if r['workload']==w and r['stage']==stage)-1) for w in workloads]
        values.append(100*(summary[stage]['speedup_geomean']-1))
        ax.bar([j+(i-1)*.24 for j in range(12)],values,width=.24,label=stage)
    ax.set_xticks(range(12),labels,rotation=30,ha='right');ax.set_ylabel('IPC gain vs same historical FDIP (%)')
    ax.set_title('Historical HBE implementations; not an encoding-only controlled comparison')
    ax.legend();ax.grid(axis='y',alpha=.2);ax.set_axisbelow(True);fig.tight_layout()
    for ext in ('png','pdf'):fig.savefig(out/('hbe-history.'+ext),dpi=170)
    plt.close(fig)
    print(json.dumps({'passed':True,'summary':summary,'out':str(out)},indent=2))


if __name__=='__main__':
    main()
