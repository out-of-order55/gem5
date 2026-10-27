#!/usr/bin/env python3
"""Prepare/validate four PTW-off PDIP arms; user launches the formal matrix."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import copy
import csv
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import sys

ARMS = ('base', 'direct', 'hier', 'hier_buffer_encode')
FDIP_REFERENCE = Path('results/prefetch_reproduction/01_baseline/latest-fdip-pdip/baseline-fdip.csv')
ROOT_REPO = Path('/data1/GB/gem5')
SCRIPT = Path('util/prefetch_reproduction/plots/03_diagnostics/run_pdip_ptwoff_five_arm.py')
OUTCOMES = ('timelyUseful', 'lateUseful', 'unused', 'otherClosed', 'unknown', 'pending')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def owned(root):
    processes = []
    for entry in Path('/proc').iterdir():
        if not entry.name.isdecimal() or int(entry.name) == os.getpid():
            continue
        try:
            argv = (entry/'cmdline').read_bytes().decode(errors='replace').split('\0')
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue
        names = {Path(value).name for value in argv}
        if any(str(root) in value for value in argv) and names.intersection(
                {'gem5.fast', 'run_experiment.py', SCRIPT.name, 'time'}):
            processes.append(dict(pid=int(entry.name), argv=argv))
    return processes


def install(root):
    runtime = root / 'runtime/util/prefetch_reproduction'
    sys.path[:0] = [str(runtime), str(runtime / 'plots/03_diagnostics'),
                    str(runtime / 'plots/05_smoke_setup')]
    import run_pdip_delta_four_arm as previous
    common = previous.install(root)
    common.config_flags = lambda arm: ('--pdip',)
    return previous, common


def options(arm):
    import run_pdip_delta_four_arm as previous
    flags = list(previous.options(arm))
    i = flags.index('--ptw-cache-size')
    del flags[i:i+2]
    return (*flags, '--disable-ptw-cache')


def matrix(root, common, smoke=False):
    points = list(csv.DictReader((root / 'inputs/quick-points.csv').open()))
    require(len(points) == len({p['workload'] for p in points}) == 11, '11 fixed points')
    ckpt, sp = common.prepare_paper_inputs(root / 'input-links',
                                         [p['workload'] for p in points], 'simpoint')
    if smoke:
        points = [p for p in points if p['workload'] == 'benchbase-twitter']
    tasks = [(point, arm) for point in points for arm in ARMS]
    output = root / ('smoke/results' if smoke else 'formal/results')
    commands = [common.command_for_paper(output, p['workload'], arm, ckpt, sp,
                512, 8, 8192, 'lru', False, 'simpoint', 1000000 if smoke else 0,
                10000000, 100000000, simpoint_id=int(p['sid']), pdip_options=options(arm))
                for p, arm in tasks]
    for command in commands:
        require('--disable-ptw-cache' in command and '--ptw-cache-size' not in command,
                'explicit PTW off required')
    return tasks, commands, ckpt, sp


def normalized(board):
    """Remove only intended prefetch objects, their port numbering, and output path."""
    board = copy.deepcopy(board)
    board.pop('readfile', None)
    h = board['cache_hierarchy']
    h.pop('pdip_metadata_controls', None)
    peers = h['membus']['mem_side_ports']['peer']
    peers[:] = [p for p in peers if '.pdip_metadata_controls' not in p]
    for core in board['processor']['cores']:
        for interrupt in core['core']['interrupts']:
            for port in ('pio', 'int_responder'):
                # Verify the corresponding endpoint instead of ignoring the connection.
                endpoint = interrupt['path'] + '.' + port
                require(endpoint in peers, 'missing interrupt bus endpoint')
                interrupt[port]['peer'] = h['membus']['path'] + '.mem_side_ports[' + str(peers.index(endpoint)) + ']'
    def clean(value):
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items() if k != 'prefetcher'}
        if isinstance(value, list):
            return [clean(v) for v in value]
        return value
    return clean(board)


def check_config(board):
    h = board['cache_hierarchy']
    require(not h.get('mmucaches') and not h.get('mmubuses'), 'PTW cache/MMU bus must be absent')
    for i, item in enumerate(board['processor']['cores']):
        cpu = item['core']; bp = cpu['branchPred']; l2 = cpu['mmu']['l2']
        require(bp['btb']['numEntries'] == 8192 and bp['btb']['victimBtb'] is None
                and not any(bp.get(k) for k in ('enableFecBtb', 'enableIdealFecBtb', 'enableIdealFecBim')),
                'BTB features')
        require(l2['size'] == 1536 and l2['lookup_latency'] == 8, 'L2TLB')
        bus = h['l2buses'][i]
        for side, index in (('itb', 2), ('dtb', 3)):
            tlb = cpu['mmu'][side]
            require(tlb['size'] == 64 and tlb['next_level'] == l2['path'] and
                    tlb['walker']['port']['peer'] == bus['path'] + f'.cpu_side_ports[{index}]',
                    'direct walker-to-L2 topology')
        cache = h['l2caches'][i]
        require(cache['size'] == 1048576 and cache['assoc'] == 16 and
                cache['replacement_policy']['type'] == 'LRURP', 'L2 geometry/policy')


def check_sample(board, stats, arm, prior=None):
    # The PDIP-specific implementation below is derived from the frozen v6 validator.
    from pdip_baseline import RAW34_BASELINE_PARAMS
    from validate_prefetch_metrics_v2 import COUNTERS, SHARED, read_counts, check_counts
    check_config(board)
    h = board['cache_hierarchy']; cores = board['processor']['cores']
    encoded = buffered = arm == 'hier_buffer_encode'
    for i, item in enumerate(cores):
        cpu = item['core']
        for side in ('itb', 'dtb'):
            p = cpu['mmu'][side]['path'] + '.'
            require(stats[p+'l2Lookups'] == stats[p+'l2Hits'] + stats[p+'l2Misses'] and
                    stats[p+'l2Refills'] == stats[p+'l2Hits'], 'TLB closure')
        multi = h['l1icaches'][i]['prefetcher']; children = multi['prefetchers']
        require([c['type'] for c in children] == ['FetchDirectedPrefetcher'] +
                ([] if arm == 'fdip' else ['PriorityDirectedPrefetcher']), 'prefetch topology')
        fdip = children[0]
        require(fdip['pfq_size'] == 40 and fdip['tq_size'] == 64 and
                not fdip['repeat_trigger_filter'] and fdip['use_virtual_addresses'], 'FDIP controls')
        counts = []
        for child in children:
            require(child['cpu'] == cpu['path'], 'configured CPU')
            c = read_counts(stats, child['path']); check_counts(c, stats, child['path']); counts.append(c)
        total = read_counts(stats, multi['path']); check_counts(total, stats, multi['path'])
        require(all(total[k] == sum(c[k] for c in counts) for k in COUNTERS if k not in SHARED) and
                all(total[k] == c[k] for c in counts for k in SHARED), 'Multi closure')
        if arm == 'fdip':
            continue
        cfg = children[1]
        expected = {**RAW34_BASELINE_PARAMS, 'ignore_returns': True,
                    'source_virtualization': arm != 'base', 'repeat_trigger_filter': False}
        expected.pop('timely_trigger')
        if buffered:
            expected.update(source_relative_target_encoding=True, target_encoding_confidence_bits=2,
                            event_trigger_training=False, buffered_trigger_training=True,
                            buffered_trigger_entries=6, buffered_trigger_queue_margin=10,
                            row_replacement='max-confidence')
        if arm != 'base':
            expected.update(local_entries=0 if arm == 'direct' else 512, local_assoc=8,
                            backing_size=40960 if encoded else 45056)
        require(all(cfg.get(k) == v for k, v in expected.items()), 'delta34 config: ' + arm)
        require('virtual_targets' not in cfg and 'paper_target_layout' not in cfg, 'obsolete selector')
        p = cfg['path'] + '.'; n = lambda k: stats[p+k]
        require(n('targetAddressOverflows') == n('targetAddressOverflowsVaWidth') +
                n('targetAddressOverflowsVaPayload'), 'overflow closure')
        require((encoded or n('targetAddressOverflowsVaPayload') == 0) and
                n('targetAddressOverflowVaWidths::total') == n('targetAddressOverflowsVaPayload') and
                n('targetAddressOverflowRawVaWidths::total') == n('targetAddressOverflowsVaWidth'),
                'width histogram closure')
        require(n('tableEntryCapacityAtDump') == {'base':4096,'direct':0,'hier':512,
                'hier_buffer_encode':512}[arm], 'table capacity')
        if not buffered:
            require(n('bufferedTriggerSelected') == n('bufferedRedirectSeen') == 0, 'buffer disabled')
        require(n('tableLookups') == n('predictorHits') + n('predictorMisses'), 'lookup closure')
        require(n('branchBlockLookups') + n('nipLookups') == n('ftqInsertions'), 'FTQ closure')
        c = counts[1]
        carry = 0 if prior is None else prior[p+'prefetchMetricsV2.translationPending']
        require(c['physicalCandidates'] == 0 and n('targetTranslationRequests') == c['translationStarted']
                and n('targetTranslationFailures') == c['translationFailed'] and
                n('targetTranslationSuccess') == c['translationSuccess'] + carry - c['translationPending'],
                'VA translation boundary accounting')
        require(n('targetTranslationRequests') + carry == n('targetTranslationSuccess') +
                n('targetTranslationFailures') + c['translationPending'], 'translation closure')
        v = 'virtualMetadata.'
        require(n(v+'directResponses') == n(v+'directHits') + n(v+'directMisses') and
                n(v+'directHits') == n(v+'directIssued') + n(v+'directSquashed') +
                n(v+'directContextChanged'), 'metadata response closure')
    meta = {k[:-len('capacityRecords')] for k in stats
            if k.endswith('.pdipMetadata.capacityRecords') and stats[k] > 0}
    require(len(meta) == (0 if arm in ('fdip','base') else len(cores)), 'backing object count')
    for p in meta:
        n = lambda k: stats[p+k]
        require(n('capacityRecords') == 4096 and n('logicalRecordBits') == (78 if encoded else 88) and
                n('serializedRecordBytes') == (10 if encoded else 11) and
                n('reservedBytes') == (40960 if encoded else 45056), 'backing budget')
        require(n('reads') == n('hits') + n('misses') and
                n('bytes') == (10 if encoded else 11)*(n('reads') + n('writes')), 'backing closure')


def validate_runs(root, common, commands, smoke=False):
    require(not owned(root), 'residual experiment processes')
    results = root / ('smoke/results' if smoke else 'formal/results')
    require(len(list(results.rglob('gem5.log'))) == len(commands), 'complete run count')
    configs = {}; rows = {}; frozen_fdip = {}
    from validate_prefetch_metrics_v2 import read_counts
    for command in commands:
        run = Path(command[1].split('=',1)[1]); arm = run.parent.name; workload = run.parents[1].name
        require(json.loads((run/'command.json').read_text()) == command, 'argv changed')
        status = json.loads((run/'exit-status.json').read_text())
        require(status['complete'] and status['exit_code'] == 0 and not status['timed_out'] and
                not status['cancelled'], 'incomplete run: '+str(run))
        log = (run/'gem5.log').read_text()
        marker = 'end of short instruction test' if smoke else 'end of SimPoint interval'
        require(log.count(marker) == 1 and not re.search(r'fatal:|panic:|Traceback|Assertion .*failed',log),
                'completion marker: '+str(run))
        if not smoke:
            require(log.count('end of warmup, starting to simulate SimPoint') == 1, 'warmup marker')
        require(not list(run.glob('*.sqlite*')), 'unexpected database')
        board = json.loads((run/'config.json').read_text())['board']; configs[workload,arm] = normalized(board)
        for i, cache in enumerate(board['cache_hierarchy']['l1icaches']):
            f = copy.deepcopy(cache['prefetcher']['prefetchers'][0]);f.pop('name');f.pop('path')
            f['power_state'].pop('path')
            if (workload,i) not in frozen_fdip: frozen_fdip[workload,i] = f
            else: require(f == frozen_fdip[workload,i], 'FDIP child parameters differ')
        blocks = common.stats_blocks(run/'stats.txt')
        require(len(blocks) == (1 if smoke else 2), 'stats block count')
        cpu = board['processor']['cores'][1]['core']['path']; prior = None
        for s, expected in zip(blocks, (1000000,) if smoke else (10000000,100000000)):
            require(expected <= s[cpu+'.thread_0.numInsts'] <= expected+12, 'instruction interval')
            check_sample(board,s,arm,prior);prior=s
        s = blocks[-1];insts = int(s[cpu+'.commitStats0.numInsts']);cycles = int(s[cpu+'.numCycles'])
        require(cycles > 0 and math.isclose(insts/cycles,s[cpu+'.ipc'],abs_tol=1e-6), 'IPC closure')
        multi = board['cache_hierarchy']['l1icaches'][1]['prefetcher']
        row = dict(workload=workload,sid=run.name.split('-')[-1],arm=arm,
                   instructions=insts,cycles=cycles,ipc=insts/cycles)
        for owner,obj in [('system',multi),('pdip',multi['prefetchers'][1])]:
            c=read_counts(s,obj['path'])
            for k in ('accepted',)+OUTCOMES:row[owner+'_'+k]=c[k]
            useful=c['timelyUseful']+c['lateUseful']
            row[owner+'_accuracy_pct']=100*useful/c['accepted'] if c['accepted'] else None
            row[owner+'_timely_rate_pct']=100*c['timelyUseful']/useful if useful else None
        rows[workload,arm] = row
    for (workload,arm), cfg in configs.items():
        require(cfg == configs[workload,ARMS[0]], 'nonprefetch configuration mismatch: '+workload+'/'+arm)
    return [rows[key] for key in sorted(rows)]


def analyze(root, common, commands, out):
    rows = validate_runs(root,common,commands)
    with (root/'inputs/fdip-reference.csv').open() as stream:
        baseline_rows=list(csv.DictReader(stream))
    baseline={r['workload']:float(r['ipc']) for r in baseline_rows}
    require(set(baseline)=={r['workload'] for r in rows}, 'FDIP reference workload scope mismatch')
    reference_sid={r['workload']:str(r['sid']) for r in baseline_rows}
    require(all(str(r['sid'])==reference_sid[r['workload']] for r in rows),
            'FDIP reference SimPoint mismatch')
    for row in rows:row['speedup_vs_fdip']=row['ipc']/baseline[row['workload']]
    geomean={arm:math.exp(sum(math.log(r['speedup_vs_fdip']) for r in rows if r['arm']==arm)/11)
             for arm in ARMS}
    out.mkdir(parents=True,exist_ok=False)
    fields=list(dict.fromkeys(k for r in rows for k in r))
    with (out/'per-workload.csv').open('w') as stream:
        writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader();writer.writerows(rows)
    write_json(out/'validation.json',dict(passed=True,completed=44,total=44,
               completed_at=datetime.now().astimezone().isoformat(),residual_processes=[],
               binary_sha256=digest(root/'binary/gem5.fast'),ptw_cache_enabled=False,
               normalization='archived PTW-off FDIP reference; different binary, descriptive only',
               fdip_reference='inputs/fdip-reference.csv',speedup_geomean=geomean))
    lines=[]
    for key in ('speedup_vs_fdip','ipc','system_accuracy_pct','system_timely_rate_pct',
                'pdip_accuracy_pct','pdip_timely_rate_pct'):
        lines += ['\n'+key+'\n','| workload | '+' | '.join(ARMS)+' |','| --- | '+' | '.join(['---']*len(ARMS))+' |']
        for w in baseline:
            values=[next(r.get(key) for r in rows if r['workload']==w and r['arm']==arm) for arm in ARMS]
            lines.append('| '+w+' | '+' | '.join('N/A' if v is None else f'{v:.4f}' for v in values)+' |')
        if key=='speedup_vs_fdip':lines.append('| GeoMean | '+' | '.join(f'{geomean[a]:.4f}' for a in ARMS)+' |')
    (out/'per-workload.md').write_text('\n'.join(lines)+'\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,ax=plt.subplots(figsize=(15,5));labels=list(baseline)+['GeoMean']
    for i,arm in enumerate(ARMS):
        values=[next(r['speedup_vs_fdip'] for r in rows if r['workload']==w and r['arm']==arm)
                for w in baseline]+[geomean[arm]]
        ax.bar([j+(i-(len(ARMS)-1)/2)*.18 for j in range(12)],values,width=.18,label=arm)
    ax.set_xticks(range(12),labels,rotation=55,ha='right');ax.set_ylabel('IPC / archived FDIP IPC (PTW off; different binary)')
    ax.axhline(1,color='black',linewidth=.7);ax.legend();fig.tight_layout()
    for ext in ('png','pdf'):fig.savefig(out/('ipc-ratios.'+ext),dpi=150)
    plt.close(fig)
    print('PASS: 44/44 accepted; '+str(out))


def execute(root, common, tasks, ckpt, sp, jobs, timeout, smoke=False):
    common._stop_event.clear()
    signal.signal(signal.SIGINT,common._stop_all);signal.signal(signal.SIGTERM,common._stop_all)
    output = root / ('smoke/results' if smoke else 'formal/results')
    require(not list(output.rglob('gem5.log')), 'fresh output required')
    failures=[]
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures={pool.submit(common._run_paper_job,output,p['workload'],arm,ckpt,sp,512,8,8192,
                 'lru',False,timeout,False,'simpoint',1000000 if smoke else 0,10000000,100000000,
                 int(p['sid']),pdip_options=options(arm)):(p['workload'],arm) for p,arm in tasks}
        for future in as_completed(futures):
            try:
                if not future.result():failures.append(futures[future])
            except Exception as error:failures.append([futures[future],str(error)])
    require(not failures,'failed jobs: '+str(failures))


def prepare(root, source):
    require(not root.exists(),'new timestamped root required')
    root.mkdir(parents=True)
    for folder in ('binary','configuration','runtime','inputs'):
        shutil.copytree(source/folder,root/folder,ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copy2(ROOT_REPO/FDIP_REFERENCE,root/'inputs/fdip-reference.csv')
    (root/'source-evidence').mkdir();(root/'formal').mkdir();(root/'smoke').mkdir()
    for name in ('validation.json','working-source.patch','source-after.json','codec-commit.txt'):
        shutil.copy2(source/'source-evidence'/name,root/'source-evidence'/name)
    shutil.copy2(source/'provenance.json',root/'source-evidence/origin-provenance.json')
    shutil.copy2(ROOT_REPO/SCRIPT,root/'runtime'/SCRIPT)
    p=json.loads((source/'provenance.json').read_text())
    p.update(experiment_id=root.name,prepared_at=datetime.now().astimezone().isoformat(),
             preparation_head=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),
             user_authorized_jobs=16,user_authorization='2026-10-27 user requested controlled PTW-off rerun commands; formal execution by user only',
             origin_experiment=str(source),ptw_cache_enabled=False,arms=list(ARMS),per_workload_timeout=12000)
    previous,common=install(root)
    tasks,commands,_,_=matrix(root,common)
    write_json(root/'dry-run-commands.json',commands)
    runner=root/'runtime'/SCRIPT
    prefix=['python3',str(runner),'--root',str(root)]
    wrapper=['bash',str(ROOT_REPO/'util/prefetch_reproduction/run_experiment.sh')]
    launch=wrapper+['run','--out',str(root/'formal'),'--expected-runs','44','--jobs','16',
                   '--interval','30','--wall-timeout','86400','--',*prefix,'--action','formal','--jobs','16','--timeout','12000']
    commands_sh={'launch.sh':launch,'smoke.sh':prefix+['--action','smoke','--jobs','5','--timeout','300'],
                 'smoke-check.sh':prefix+['--action','smoke-check','--timeout','300'],
                 'dry-run.sh':prefix+['--action','dry-run'],
                 'monitor.sh':wrapper+['status','--out',str(root/'formal'),'--follow'],
                 'analyze.sh':prefix+['--action','analyze','--out',str(root/'analysis')]}
    for name,cmd in commands_sh.items():(root/name).write_text('#!/bin/sh\nset -eu\ncd /data1/GB/gem5\nexec '+shlex.join(cmd)+'\n')
    scope=', '.join(point['workload']+'/SP'+point['sid'] for point,arm in tasks if arm==ARMS[0])
    doc=f'''# Experiment record

## Identity and timing

- Experiment ID: {root.name}
- Status: planned; agent prepares and runs bounded correctness smoke only; user starts formal.
- Purpose: 关闭PTW cache，以同一冻结二进制重测四组PDIP；纯FDIP使用既有PTW-off归档IPC，不重新运行。
- Hypothesis or question: 在CPU/cache/TLB/输入/区间完全相同的条件下，测量PDIP及虚拟化的性能和预取质量。
- Start time (ISO 8601 with timezone): preparation {p['prepared_at']}; formal start recorded by wrapper.
- End time (ISO 8601 with timezone): not started; wrapper and accepted analysis record final timestamps.
- Replacement experiment, if rejected: not applicable; original PTW32 results remain historical valid measurements, excluded from this normalization.

## Source and binary

- Repository branch: {p['branch']}
- Source commit: binary origin {p['head']} plus frozen dirty source patch; preparation HEAD {p['preparation_head']}.
- Binary path: {root/'binary/gem5.fast'}
- Binary SHA256: {p['binary_sha256']}
- Configuration file and relevant parameters: frozen configuration/svr-simpoint-run-x86.py; all arms explicitly --disable-ptw-cache; no MMU bus/cache; walkers directly to L2. L1TLB64, L2TLB1536/8cycles, BTB8192, L2LRU1MiB/16. Ordinary CPU/cache/memory parameters unchanged from previous experiment. No simulator source/statistics changes or rebuild.
- Arms: base (FDIP+PDIP delta34 NRU512x8/tag10/two delta34+mask4/44KiB); direct (local0/backing4096/44KiB); hier (local512x8/backing4096/44KiB); hier_buffer_encode (local512x8/backing4096/40KiB, payload60/conf2, buffered6/margin10/max-confidence). Return ignored; repeat filters off; target usefulness feedback off. Signed VA line displacement throughout. Virtual backing and local/control overhead reported separately. FDIP reference is the archived PTW-off `latest-fdip-pdip/baseline-fdip.csv` (binary SHA256 5c90b6c0228d4654d96e8f592a8db66063df96d22a1379e5dbb940b595b197fd), so speedups are descriptive cross-binary comparisons.

## Scope and launch

- Workload/SimPoint list: {scope}; every point runs all four PDIP arms, 44 total. No FDIP simulation is included.
- Warmup instructions: 10000000 on core1.
- Measurement instructions: 100000000 on core1.
- Per-workload timeout: 12000 seconds; wrapper aggregate timeout 86400 seconds.
- Concurrency: 16 formal; 5 bounded smoke jobs.
- Launch command: bash {root/'launch.sh'}

```sh
{shlex.join(launch)}
```

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| config.json topology | all configured cores | board.cache_hierarchy / core.mmu | no dedicated PTW cache | mmucaches/mmubuses absent; ITB/DTB walkers connect directly L2 ports2/3; nonprefetch normalized config equal across four PDIP arms |
| numInsts/numCycles/ipc | board.processor.cores1.core | smoke or warmup/ROI stats blocks | measured performance | interval within +12; IPC=commitStats0.numInsts/numCycles |
| l2Lookups/l2Hits/l2Misses/l2Refills | every core ITB/DTB | same stats blocks | L2TLB lifecycle | lookups=hits+misses; refills=hits |
| prefetchMetricsV2.* | every core Multi and actual FDIP/PDIP children | same stats blocks | accepted/useful/late/unused/unknown/pending/queue/translation | all validator closures; Multi=sum(children) except shared demand counters; intended CPU instance |
| targetAddressOverflows and width histograms | every configured PDIP | same stats blocks | signed delta rejection reasons | reason and histogram sums; unencoded payload overflows zero |
| targetTranslationRequests/Success/Failures | every configured PDIP | adjacent warmup and ROI | VA translation lifecycle | starts match V2; raw successes=V2success+carryInPending-currentPending; starts+carry=success+failure+pending |
| tableLookups/predictorHits/predictorMisses/ftqInsertions | every configured PDIP | same stats blocks | lookup/training path | lookup=hit+miss; branchBlock+nip=ftqInsertions; capacity base4096/direct0/hier512 |
| pdipMetadata.* | configured per-core L2 backing | same stats blocks | virtualization cost | active backing only virtual arms;4096 rows;44KiB fixed/40KiB encoded;reads=hits+misses;bytes=recordBytes*(reads+writes) |
| trainingEvents/bufferedTriggerSelected | PDIP core1; all-core closure checks | same stats blocks | smoke proves actual training/translation/buffer activation | active core accepted/translation/training nonzero; buffered selected nonzero only HBE; pending and unknown reported explicitly |

### Smoke validation

- Smoke command: bash {root/'smoke.sh'}
- Expected completion marker: end of short instruction test exactly once for each PDIP arm; Twitter SP3/core1/1M instructions; timeout300s/job; no formal measurement.
- Expected values, bounds, or closure relations: all table relations; four configurations match outside prefetch objects; all PTW off; PDIP accepted/training/translation nonzero; HBE buffered selection nonzero.
- Smoke result and evidence: PASS {len(ARMS)}/{len(ARMS)} bounded correctness runs; smoke/validation.json records exact binary, PTW-off configs, per-arm lifecycle counters, and normalized hardware equality. Existing signed-delta codec smoke retained in source-evidence/validation.json; no new statistics introduced.

## Formal acceptance gate

- Required completion marker for every workload: end of SimPoint interval exactly once, plus one warmup marker; exit0, no fatal/panic/traceback/timeout/cancel.
- Required nonempty files: config.json, stats.txt, gem5.log, command.json, exit-status.json per run; exactly two stats blocks; identical frozen argv/binary/inputs verified before launch and analysis.
- Required database integrity checks: no SQLite databases enabled or allowed in formal or new smoke.
- Required residual-process check: frozen owned(root) scan must find no experiment runner/gem5/time processes before acceptance; wrapper status must complete.
- Required completed/total count: 44/44 PDIP runs; historical FDIP reference is read-only and is not part of this run count.

## Analysis and outputs

- Completion-check command: bash {root/'monitor.sh'}; final acceptance via bash {root/'analyze.sh'}.
- Analysis/CSV command: bash {root/'analyze.sh'}
- Figure command: same analyze command produces PNG/PDF only after all gates pass.
- Expected per-workload tables/figures: analysis/per-workload.csv, per-workload.md (separate IPC/speedup/accuracy/timely tables), validation.json, ipc-ratios.png, ipc-ratios.pdf.
- Normalization and GeoMean rule: IPC / archived PTW-off FDIP IPC per workload from inputs/fdip-reference.csv; equal-weight geometric mean of11 IPC ratios only. Reference binary differs (see above), so speedups are descriptive and not a controlled same-binary causal comparison. accuracy=(timely+late)/accepted; timelyRate=timely/(timely+late). No geomean of percentages; raw counters retained for pooled rates.
- Known limitations and unknown_or_overlap cases: speculative demand included; pending/unknown are ROI censored; warmup translation carry-in handled for every core. FDIP reference uses a different binary; do not interpret differences as a controlled same-binary comparison. Historical PTW32 baseline remains archived; new reusable baseline registration requires full acceptance.

## Final result

- Final status: prepared, not launched.
- Completed/total: formal0/44; smoke4/4 passed.
- Failed or retried workloads: formal not started; no automatic retries or reuse of failed outputs.
- Evidence links: provenance.json, dry-run-commands.json, smoke/validation.json, formal/run-status.json, source-evidence/.
- Interpretation: awaiting all44 formal PDIP runs and acceptance; FDIP reference is archival.
- Causal/performance claims and limits: no performance claim before44/44 pass; cross-binary speedups are descriptive only.
'''
    (root/'EXPERIMENT.md').write_text(doc);(root/'formal/EXPERIMENT.md').write_text(doc)
    p['frozen_sha256']={str(path.relative_to(root)):digest(path) for folder in ('binary','configuration','runtime','inputs','source-evidence')
                        for path in sorted((root/folder).rglob('*')) if path.is_file() and '__pycache__' not in path.parts}
    p['frozen_sha256']['dry-run-commands.json']=digest(root/'dry-run-commands.json')
    write_json(root/'provenance.json',p)
    print(root)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--source-root',type=Path)
    parser.add_argument('--action',choices=('prepare','dry-run','smoke','smoke-check','formal','analyze'),required=True)
    parser.add_argument('--jobs',type=int,default=16)
    parser.add_argument('--timeout',type=int,default=12000)
    parser.add_argument('--out',type=Path)
    args=parser.parse_args();root=args.root.resolve()
    require(1<=args.jobs<=16,'jobs must be1..16')
    if args.action=='prepare':
        require(args.source_root is not None,'--source-root required');prepare(root,args.source_root.resolve());return
    previous,common=install(root);p=previous.verify(root)
    require(digest(root/'binary/gem5.fast') == p['binary_sha256'], 'binary provenance mismatch')
    tasks,commands,ckpt,sp=matrix(root,common)
    require(commands==json.loads((root/'dry-run-commands.json').read_text()),'frozen argv changed')
    if args.action=='dry-run':
        print('PASS:44 frozen PDIP commands; all explicit PTW off; same binary/inputs; no gem5 started')
    elif args.action in ('smoke','smoke-check'):
        tasks,commands,ckpt,sp=matrix(root,common,smoke=True)
        require(args.timeout==300,'smoke timeout must be300s')
        if args.action=='smoke':
            execute(root,common,tasks,ckpt,sp,args.jobs,args.timeout,smoke=True)
        rows=validate_runs(root,common,commands,smoke=True)
        for row in rows:
            run=root/'smoke/results'/row['workload']/row['arm']/('simpoint-'+row['sid'])
            s=common.stats_blocks(run/'stats.txt')[-1]
            cfg=json.loads((run/'config.json').read_text())['board']['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1]
            require(row['pdip_accepted']>0 and s[cfg['path']+'.trainingEvents']>0 and
                    s[cfg['path']+'.targetTranslationRequests']>0,'active PDIP smoke')
            if row['arm']=='hier_buffer_encode':require(s[cfg['path']+'.bufferedTriggerSelected']>0,'active buffered smoke')
            for key in ('trainingEvents','targetTranslationRequests','bufferedTriggerSelected'):
                row['pdip_'+key]=int(s[cfg['path']+'.'+key])
        report=dict(passed=True,completed=len(ARMS),total=len(ARMS),binary_sha256=digest(root/'binary/gem5.fast'),
                    completed_at=datetime.now().astimezone().isoformat(),residual_processes=[],
                    ptw_cache_enabled=False,scope='TwitterSP3/core1/1M correctness tests only',rows=rows)
        evidence = root/'smoke/validation.json'
        if args.action == 'smoke-check':
            require(digest(evidence) == p['smoke_validation_sha256'], 'smoke evidence changed')
            existing = json.loads(evidence.read_text())
            require(all(existing[k] == v for k, v in report.items() if k != 'completed_at'),
                    'smoke validation no longer matches recorded evidence')
        else:
            write_json(evidence,report)
            p['smoke_validation_sha256']=digest(evidence);write_json(root/'provenance.json',p)
        print(f'PASS:{len(ARMS)}/{len(ARMS)} PTW-off PDIP correctness smoke and matched nonprefetch configs')
    elif args.action=='analyze':
        analyze(root,common,commands,args.out.resolve() if args.out else root/'analysis')
    else:
        state=json.loads((root/'formal/run-status.json').read_text())
        require(state['state'] in ('starting','running') and state['expected_runs']==44 and
                state['jobs']==args.jobs==16,'user-executed wrapper required, jobs16')
        require(args.timeout==p['per_workload_timeout']==12000,'formal timeout12000s')
        ready=root/'smoke/validation.json'
        require(digest(ready)==p['smoke_validation_sha256'],'smoke evidence changed')
        ready=json.loads(ready.read_text())
        require(ready['passed'] and ready['completed']==len(ARMS) and ready['total']==len(ARMS) and
                ready['binary_sha256']==p['binary_sha256'],
                'accepted PTW-off smoke binary required')
        execute(root,common,tasks,ckpt,sp,args.jobs,args.timeout)


if __name__=='__main__':
    main()
