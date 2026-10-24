#!/usr/bin/env python3
"""Prepare, smoke and accept a frozen FDIP/PDIP/virtual-PDIP LRU matrix."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import sqlite3
import subprocess

from analyze_pdip_virtual_pair import comparable, require, stats_blocks
from run_pdip_virtual_matrix import digest, identity

ARMS = ('fdip', 'pdip', 'virtual-pdip')
OUTCOMES = ('accepted', 'timelyUseful', 'lateUseful', 'unused', 'otherClosed', 'unknown', 'pending')


def write(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + '\n')


def csv_write(path, rows):
    with Path(path).open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        w.writeheader()
        w.writerows(rows)


def change(command, flag, value):
    command[command.index(flag) + 1] = str(value)


def inputs(root):
    m = json.loads((root / 'manifest.json').read_text())
    for relative, sha in json.loads((root / 'validation/input-sha256.json').read_text()).items():
        require(digest(root / relative) == sha, 'changed frozen input: ' + relative)
    for e in json.loads((root / 'validation/external-inputs.json').read_text()):
        require(identity(Path(e['path'])) == e['identity'], 'changed external input: ' + e['path'])
    require(digest(root / 'binary/gem5.fast') == m['binary_sha256'], 'changed binary')
    return m


def validate(run, arm, m, instructions, marker, log_name='gem5.log'):
    require((run / log_name).read_text().count(marker) == 1, 'wrong completion marker')
    b = json.loads((run / 'config.json').read_text())['board']
    h, core = b['cache_hierarchy'], b['processor']['cores'][1]['core']
    virtual = arm == 'virtual-pdip'
    for l2 in h['l2caches']:
        require(l2['replacement_policy']['type'] == 'LRURP' and l2['size'] == 1048576 and l2['assoc'] == 16,
                'wrong physical L2 configuration')
        require(not l2.get('capacity_trace_db', ''), 'unexpected capacity DB')
    for i, c in enumerate(b['processor']['cores']):
        pred, mmu = c['core']['branchPred'], c['core']['mmu']
        require(pred['btb']['numEntries'] == 8192 and not pred['enableFecBtb'] and
                not pred['enableIdealFecBtb'] and pred['btb']['victimBtb'] is None, 'wrong BTB')
        require(mmu['l2']['size'] == 1536 and mmu['l2']['lookup_latency'] == 8, 'wrong TLB')
        require(h['mmucaches'][i]['size'] == 32768, 'wrong PTW cache')
        children = h['l1icaches'][i]['prefetcher']['prefetchers']
        expected = ['FetchDirectedPrefetcher'] + ([] if arm == 'fdip' else ['PriorityDirectedPrefetcher'])
        require([p['type'] for p in children] == expected, 'wrong prefetcher composition')
        require(not children[0]['repeat_trigger_filter'], 'unexpected FDIP repeat filtering')
        if arm != 'fdip':
            pf = children[1]
            require(all(pf.get(k) == v for k, v in m['expected_pdip_by_arm'][arm].items()), 'PDIP profile mismatch')
            for k in m.get('removed_historical_false_fields', []):
                require(k not in pf, 'removed parameter reappeared: ' + k)
            require(not pf.get('phr_stability_db', ''), 'unexpected PHR DB')
        require(not h['l1icaches'][i].get('mshr_trace_db', ''), 'unexpected MSHR DB')
    controls = h.get('pdip_metadata_controls', [])
    require(len(controls) == (3 if virtual else 0), 'wrong metadata MMIO count')
    for i, c in enumerate(controls):
        require(c['pdip'] == h['l1icaches'][i]['prefetcher']['prefetchers'][1]['path'] and
                c['pio_addr'] == 0x100000000000 + i * 4096 and c['pio_size'] == 4096, 'wrong MMIO binding')
    blocks = stats_blocks(run / 'stats.txt')
    require(blocks, 'no complete stats block')
    if marker == 'end of SimPoint interval':
        require(len(blocks) == 2, 'expected warmup and ROI stats blocks')
    s = blocks[-1]
    prefix, l1, l2 = core['path'], h['l1icaches'][1]['path'], h['l2caches'][1]['path']
    n, cycles = s[prefix + '.thread_0.numInsts'], s[prefix + '.numCycles']
    require(abs(n - instructions) <= 100 and cycles > 0 and math.isfinite(cycles), 'wrong ROI work')
    require(math.isclose(n / cycles, s[prefix + '.ipc'], abs_tol=1e-6), 'wrong IPC')
    row = dict(arm=arm, instructions=int(n), cycles=int(cycles), ipc=n / cycles,
               l1i_misses=int(s[l1 + '.demandMisses::total']),
               l1i_wait_cycles=s[l1 + '.demandAvgMissLatency::total'] / b['clk_domain']['clock'][0],
               icache_stall_cycles=int(s[prefix + '.fetchStats0.icacheStallCycles']),
               l2_misses=int(s[l2 + '.demandMisses::total']),
               l2_inst_misses=int(s[l2 + '.demandMisses::processor.cores1.core.inst']),
               l2_data_misses=int(s[l2 + '.demandMisses::processor.cores1.core.data']))
    children = h['l1icaches'][1]['prefetcher']['prefetchers']
    owners = [('all', l1 + '.prefetcher'), ('fdip', children[0]['path'])]
    if arm != 'fdip':
        owners.append(('pdip', children[1]['path']))
    for label, owner in owners:
        values = {k: int(s[owner + '.prefetchMetricsV2.' + k]) for k in OUTCOMES}
        require(values['accepted'] == sum(v for k, v in values.items() if k != 'accepted'), 'outcome closure: ' + label)
        row.update({label + '_' + k: v for k, v in values.items()})
    counts = {k: int(s[l2 + '.pdipMetadata.' + k]) for k in
              ('reads', 'hits', 'misses', 'writes', 'evictions', 'normalPriorityWaits',
               'reservedBytes', 'serializedRecordBytes', 'capacityRecords', 'resizeWritebacks')}
    require(counts['reads'] == counts['hits'] + counts['misses'], 'backing read closure')
    require(counts['reservedBytes'] == (40960 if virtual else 0), 'wrong backing reservation')
    if virtual:
        require(counts['serializedRecordBytes'] == 10 and counts['capacityRecords'] == 4096, 'wrong backing layout')
    else:
        require(all(counts[k] == 0 for k in ('reads', 'hits', 'misses', 'writes', 'evictions', 'reservedBytes')), 'backing active on control')
    if arm != 'fdip':
        pf = children[1]['path']
        vp = pf + '.virtualMetadata.'
        for k in ('directResponses', 'directHits', 'directMisses', 'directIssued', 'directSquashed',
                  'directContextChanged', 'directWithoutFtq', 'directPackets', 'directFills', 'negativeHits',
                  'fallbacks', 'lookupDropped', 'retryAtReset', 'retryEnqueued', 'retryDequeued', 'retryAtDump'):
            counts[k] = int(s[vp + k])
        require(counts['directResponses'] == counts['directHits'] + counts['directMisses'], 'direct response closure')
        require(counts['directHits'] == counts['directIssued'] + counts['directSquashed'] + counts['directContextChanged'], 'direct outcome closure')
        require(counts['directWithoutFtq'] <= counts['directIssued'], 'direct context bound')
        require(counts['retryAtReset'] + counts['retryEnqueued'] == counts['retryDequeued'] + counts['retryAtDump'], 'retry closure')
        require(s[pf + '.tableEntryCapacityAtDump'] == (512 if virtual else 4096), 'wrong local table size')
        require(s[vp + 'staleFeedback'] == 0, 'unexpected stale feedback')
        for k in m['removed_historical_zero_stats']:
            require(vp + k not in s, 'removed statistic reappeared')
        for k in ('targetEncodingConfidenceIncrements', 'targetEncodingConfidenceDecrements', 'targetEncodingConfidenceInvalidations'):
            require(s[pf + '.' + k] == 0, 'feedback must be disabled')
        if not virtual:
            require(all(counts[k] == 0 for k in ('directResponses', 'directPackets', 'directFills')), 'direct path on ordinary PDIP')
    for p in run.rglob('*'):
        if p.is_file() and p.suffix in ('.sqlite', '.sqlite3', '.db'):
            with sqlite3.connect('file:' + str(p) + '?mode=ro', uri=True) as db:
                require(db.execute('PRAGMA integrity_check').fetchall() == [('ok',)], 'database integrity failed')
    hardware = {k: comparable(h[k]) for k in ('l1dcaches', 'l2caches', 'l3cache', 'mmucaches') if k in h}
    l1cfg = comparable(h['l1icaches'][1]); l1cfg.pop('prefetcher')
    corecfg = comparable(core)
    # Three MMIO devices shift crossbar connection indices. Preserve the
    # endpoint and every interrupt parameter; only normalize those indices.
    for interrupt in corecfg['interrupts']:
        for port in ('int_responder', 'pio'):
            peer = interrupt[port]['peer']
            require(re.fullmatch(r'board\.cache_hierarchy\.membus\.mem_side_ports\[\d+\]', peer),
                    'unexpected interrupt bus endpoint')
            interrupt[port]['peer'] = 'board.cache_hierarchy.membus.mem_side_ports[*]'
    signature = dict(core=corecfg, fdip=comparable(children[0]), hardware=hardware,
                     l1i=l1cfg, clock=comparable(b['clk_domain']))
    return row, counts, signature


def prepare(a):
    repo, root, ref = Path.cwd().resolve(), a.root.resolve(), a.reference.resolve()
    old = json.loads((ref / 'manifest.json').read_text())
    require(len(old['workloads']) == 11 and len(old['runs']) == 22, 'wrong reference scope')
    require(1 <= a.jobs <= 33, 'concurrency must fit the authorized 33-task matrix')
    for relative, sha in json.loads((ref / 'validation/input-sha256.json').read_text()).items():
        require(digest(ref / relative) == sha, 'reference frozen input changed: ' + relative)
    root.mkdir(parents=True, exist_ok=False)
    for name in ('binary', 'runtime', 'validation', 'source-evidence'):
        (root / name).mkdir()
    shutil.copy2(ref / 'binary/gem5.fast', root / 'binary/gem5.fast')
    shutil.copytree(ref / 'configuration', root / 'configuration', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    shutil.copytree(ref / 'source-evidence', root / 'source-evidence/reference')
    here = Path(__file__).resolve().parent
    for name in (Path(__file__).name, 'run_pdip_virtual_matrix.py', 'analyze_pdip_virtual_pair.py', 'pdip_baseline.py'):
        source = repo / 'util/prefetch_reproduction/pdip_baseline.py' if name == 'pdip_baseline.py' else here / name
        shutil.copy2(source, root / 'runtime' / name)
    runs = []
    for w in old['workloads']:
        for arm in ARMS:
            original = next(e for e in old['runs'] if e['workload'] == w['workload'] and e['arm'] == ('pdip' if arm == 'fdip' else arm))
            out = root / 'formal' / w['workload'] / arm / ('simpoint-' + str(w['sid']))
            command = list(original['command'])
            command[:3] = [str(root / 'binary/gem5.fast'), '--outdir=' + str(out), str(root / 'configuration/svr-simpoint-run-x86.py')]
            for flag, value in (('--l2-rp', 'lru'), ('--warmup-insts', 1000000), ('--measurement-insts', 10000000)):
                change(command, flag, value)
            if arm == 'fdip':
                command[command.index('--pdip')] = '--fdp'
            runs.append(dict(original, arm=arm, command=command, run_output=str(out)))
    m = dict(old, runs=runs, arms=list(ARMS), authorized_jobs=a.jobs, warmup=1000000, measurement=10000000,
             timeout=24000, binary_sha256=digest(root / 'binary/gem5.fast'), expected_l2_replacement='LRURP',
             reference_scope_only=str(ref), comparison='fresh same-binary LRU three-arm comparison',
             user_direct_launch_authorized=True)
    write(root / 'manifest.json', m)
    write(root / 'scope.json', dict(workloads=old['workloads'], arms=list(ARMS), runs=33, jobs=a.jobs, warmup=1000000, measurement=10000000))
    ext = json.loads((ref / 'validation/external-inputs.json').read_text())
    for e in ext:
        require(identity(Path(e['path'])) == e['identity'], 'external input changed: ' + e['path'])
    write(root / 'validation/external-inputs.json', ext)
    write(root / 'validation/launch-readiness.json', dict(ready=False, repo=str(repo), binary_sha256=m['binary_sha256'],
          user_direct_launch_authorized=True, reason='Explicit current user authorization; awaiting three-arm smoke'))
    write(root / 'source-evidence/provenance.json', dict(reference=str(ref), binary_sha256=m['binary_sha256'],
          preparation_head=subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
          note='Reuse validated frozen binary and its existing dirty-source evidence. No production source or binary changes.'))
    wrapper = ['bash', str(repo / 'util/prefetch_reproduction/run_experiment.sh'), 'run', '--out', str(root),
               '--expected-runs', '33', '--jobs', str(a.jobs), '--wall-timeout', '54000', '--',
               'python3', str(root / 'runtime/run_pdip_virtual_matrix.py'), '--root', str(root), '--jobs', str(a.jobs)]
    (root / 'start-comparison.sh').write_text('#!/bin/sh\nset -eu\ncd ' + shlex.quote(str(repo)) + '\nexec ' + shlex.join(wrapper) + '\n')
    analysis = f'python3 {root}/runtime/{Path(__file__).name} analyze --root {root}'
    smoke = f'python3 {root}/runtime/{Path(__file__).name} smoke --root {root}'
    now = datetime.now().astimezone().isoformat()
    text = f'''# FDIP / PDIP / virtual PDIP, LRU, 1M+10M

## Identity and timing
- Experiment ID: {root.name}
- Status: planned
- Purpose: 直接比较PDIP虚拟化相对FDIP及普通PDIP的性能。
- Hypothesis or question: Does virtual PDIP improve target-core IPC over FDIP at eleven fixed SimPoints?
- Start time (ISO 8601 with timezone): {now} (preparation; launch time recorded by wrapper)
- End time (ISO 8601 with timezone): pending completion
- Replacement experiment, if rejected: none

## Source and binary
- Repository branch: {subprocess.check_output(['git', 'branch', '--show-current'], text=True).strip()}
- Source commit: preparation HEAD {m.get('source_commit', subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip())}; frozen dirty-source provenance inherited from {ref}/source-evidence, not a clean-HEAD build.
- Binary path: {root}/binary/gem5.fast
- Binary SHA256: {m['binary_sha256']}
- Configuration file and relevant parameters: configuration/svr-simpoint-run-x86.py; all arms same binary, physical L2 1MiB/16way/64B/LRURP, BTB8192, L2TLB1536/8cycles, PTW32KiB, FDIP repeat filter off; FDIP only / FDIP+ordinary PDIP4096 raw-VA event-trigger baseline v3 / FDIP+virtual PDIP local512/8 backing40KiB buf6 encoding60+2 feedback off. Training25%, ignore Return, PDIP repeat filter off. No new statistics or production changes.

## Scope and launch
- Workload/SimPoint list: {', '.join(e['workload'] + ':SP' + str(e['sid']) for e in old['workloads'])}; all three arms,33 tasks
- Warmup instructions: 1000000 per task
- Measurement instructions: 10000000 per task, last complete ROI on core1
- Per-workload timeout: 24000 seconds; wrapper wall-timeout54000 seconds
- Concurrency: {a.jobs} (33 total tasks); explicit user request overrides skill concurrency cap for this experiment
- Launch command: {shlex.join(wrapper)}
- Authorization: current user explicitly said 你直接可以跑; this overrides the prior user-launch-only instruction for this precisely scoped experiment. Use the standard outer wrapper. Preserve all existing runs.

## Statistics to validate
| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| thread_0.numInsts,numCycles,ipc | board.processor.cores1.core | last complete ROI | target work/performance | 10M +/-100 instructions; IPC=insts/cycles; positive cycles |
| demandMisses::total,inst/data components | board.cache_hierarchy.l2caches1 | last ROI | upstream requests, total includes prefetch ReadReq | report CPU components separately |
| demandMisses,demandAvgMissLatency,icacheStallCycles | core1 L1I and fetchStats0 | last ROI | L1I waits/frontend stalls | ticks converted by actual clock; no additive causal attribution |
| reads,hits,misses,writes,reservedBytes | core1 L2 pdipMetadata | last ROI | record service and real reservation | reads=hits+misses; 0/0/40960B reservation; virtual4096 10B records |
| directResponses,directHits,directMisses,directIssued,directSquashed,directContextChanged | core1 PDIP virtualMetadata | last ROI | callbacks not packets | responses=hits+misses;hits=issued+squashed+contextChanged |
| retryAtReset,retryEnqueued,retryDequeued,retryAtDump | core1 PDIP virtualMetadata | last ROI | deferred update lifecycle | reset+enqueued=dequeued+dump |
| accepted,timelyUseful,lateUseful,unused,otherClosed,unknown,pending | core1 MultiPrefetcher and each actual child | last ROI | accepted prefetch outcomes | accepted=sum of six outcomes |

### Smoke validation
- Smoke command: {smoke}
- Expected completion marker: end of short instruction test
- Expected values, bounds, or closure relations: TPCC2 SP2 each arm1M instructions; three L2 instances per arm LRURP; expected prefetcher composition and full actual profiles; same hardware/FDIP; virtual hits,writes,directPackets positive; all lifecycle closures. Smoke stdout named smoke.log, excluded from wrapper gem5.log discovery.
- Smoke result and evidence: validation/smoke.json after validation; no formal performance claim from smoke

## Formal acceptance gate
- Required completion marker for every workload: exactly one end of SimPoint interval,exit0,no timeout,complete10M ROI
- Required nonempty files: 33 formal gem5.log,stats.txt,config.json,command.json,exit.json
- Required database integrity checks: databases disabled; validate SQLite integrity for any produced database
- Required residual-process check: no experiment runner or gem5 child process
- Required completed/total count: 33/33, eleven complete triples before aggregate/GeoMean
- Required identity/configuration: frozen binary/runtime/config and external input identity unchanged; exact command/SID/interval; all actual L2 LRURP; same hardware/FDIP across arms and correct PDIP profiles

## Analysis and outputs
- Completion-check command: bash util/prefetch_reproduction/run_experiment.sh status --out {root} --follow
- Analysis/CSV command: {analysis}
- Figure command: {analysis} (also generates performance.png/.pdf)
- Expected per-workload tables/figures: analysis/performance.csv,metadata.csv,speedup.csv,validation.json,performance.png/.pdf
- Normalization and GeoMean rule: per-point PDIP/FDIP,virtual/FDIP,virtual/PDIP IPC; equal-point GeoMean only after33/33; raw event counters summed, not geometrically averaged.
- Known limitations and unknown_or_overlap cases: full schemes differ in training,encoding and storage; not isolated virtualization causality. Single representative point per workload; no repeated-run confidence intervals. Pending prefetches retained. directFills not usefulness; normalPriorityWaits not CPU stalls. Archived10M+100M references preserved and not used as these1M+10M denominators. No local/L2 storage redesign from the previous analysis is included.

## Final result
- Final status: planned
- Completed/total: 0/33
- Failed or retried workloads: none
- Evidence links: manifest.json,scope.json,source-evidence/,validation/
- Interpretation: awaiting the fresh controlled-hardware comparison
- Causal/performance claims and limits: no result before full acceptance
'''
    (root / 'EXPERIMENT.md').write_text(text)
    write(root / 'validation/wrapper-command.json', wrapper)
    print(json.dumps(dict(prepared=True, root=str(root), runs=33, jobs=a.jobs, binary_sha256=m['binary_sha256'])))


def smoke(a):
    root = a.root.resolve(); m = json.loads((root / 'manifest.json').read_text())
    def one(arm):
        e = next(e for e in m['runs'] if e['arm'] == arm and e['workload'] == 'benchbase-tpcc2.no_security_features')
        out = root / 'validation/smoke' / arm
        out.mkdir(parents=True, exist_ok=False)
        command, i = [], 0
        while i < len(e['command']):
            if e['command'][i] in ('--warmup-insts', '--measurement-insts'):
                i += 2
            else:
                command.append(e['command'][i]); i += 1
        command[1] = '--outdir=' + str(out); command += ['--test-insts', '1000000']
        write(out / 'command.json', command)
        with (out / 'smoke.log').open('w') as log:
            p = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=600,
                               env={**os.environ, 'M5_PATH': str(Path.cwd().resolve())})
        write(out / 'simulation-exit.json', dict(exit_code=p.returncode))
        require(p.returncode == 0, 'smoke exit failure: ' + arm)
        row, counts, signature = validate(out, arm, m, 1000000, 'end of short instruction test', 'smoke.log')
        return dict(arm=arm, row=row, counts=counts, signature=signature)
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(one, ARMS))
    require(all(e['signature'] == results[0]['signature'] for e in results), 'unmatched smoke hardware/FDIP')
    v = next(e['counts'] for e in results if e['arm'] == 'virtual-pdip')
    require(v['hits'] > 0 and v['writes'] > 0 and v['directPackets'] > 0, 'virtual smoke path not exercised')
    write(root / 'validation/smoke.json', dict(passed=True, completed=3, binary_sha256=m['binary_sha256'],
          scope='three-arm TPCC2 SP2 1M correctness smoke, no performance comparison',
          runs=[{k: v for k, v in e.items() if k != 'signature'} for e in results]))
    ready = json.loads((root / 'validation/launch-readiness.json').read_text()); ready.update(ready=True, reason='Three-arm actual LRU/profile/hardware/lifecycle smoke passed')
    write(root / 'validation/launch-readiness.json', ready)
    shutil.copy2(root / 'EXPERIMENT.md', root / 'validation/preflight.md')
    frozen = [root / 'manifest.json', root / 'scope.json', root / 'start-comparison.sh']
    for folder in ('binary', 'runtime', 'configuration', 'source-evidence', 'validation'):
        frozen.extend(p for p in (root / folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts
                      and p.name not in ('input-sha256.json', 'smoke-driver.log'))
    write(root / 'validation/input-sha256.json', {str(p.relative_to(root)): digest(p) for p in frozen})
    inputs(root)
    print(json.dumps(dict(passed=True, completed=3, formal_started=False, binary_sha256=m['binary_sha256'])))


def analyze(a):
    root = a.root.resolve(); m = inputs(root)
    status = json.loads((root / 'run-status.json').read_text())
    require(status['state'] == 'complete' and status['exit_code'] == 0 and
            status['progress']['complete'] == status['progress']['discovered'] == 33, 'complete all33 before analysis')
    lines = subprocess.check_output(['ps', '-eo', 'pid,comm,args'], text=True).splitlines()
    residual = [l for l in lines if str(root) in l and len(l.split(None, 2)) == 3 and
                (l.split(None, 2)[1] == 'gem5.fast' or ('python' in l.split(None, 2)[1] and 'runtime/run_pdip_virtual_matrix.py' in l))]
    require(not residual, 'residual runner/gem5')
    require({p.parent.resolve() for p in root.rglob('gem5.log')} == {Path(e['run_output']).resolve() for e in m['runs']}, 'wrong discovery scope')
    rows, metadata, signatures, triples = [], [], {}, {}
    for e in m['runs']:
        run = Path(e['run_output'])
        require(all((run / name).is_file() and (run / name).stat().st_size for name in
                    ('gem5.log', 'stats.txt', 'config.json', 'command.json', 'exit.json')), 'missing result files')
        exited = json.loads((run / 'exit.json').read_text())
        require(exited['complete'] and exited['exit_code'] == 0 and not exited['timed_out'], 'failed task')
        require(json.loads((run / 'command.json').read_text()) == e['command'], 'changed command')
        for flag, value in (('--warmup-insts', 1000000), ('--measurement-insts', 10000000), ('--sid', e['sid']), ('--l2-rp', 'lru')):
            require(e['command'][e['command'].index(flag) + 1] == str(value), 'wrong command interval/SID/policy')
        row, counts, signature = validate(run, e['arm'], m, 10000000, 'end of SimPoint interval')
        row = dict(workload=e['workload'], sid=e['sid'], **row)
        rows.append(row); metadata.append(dict(workload=e['workload'], sid=e['sid'], arm=e['arm'], **counts))
        signatures.setdefault(e['workload'], []).append(signature)
        triples.setdefault(e['workload'], {})[e['arm']] = row
    require(len(triples) == 11 and all(set(t) == set(ARMS) for t in triples.values()), 'wrong triple scope')
    require(all(all(s == group[0] for s in group) for group in signatures.values()), 'hardware/FDIP differs')
    for k in ('directIssued', 'directPackets', 'directFills'):
        require(sum(r[k] for r in metadata if r['arm'] == 'virtual-pdip') > 0, 'suite virtual path not exercised')
    summary = []
    for w in m['workloads']:
        t = triples[w['workload']]
        summary.append(dict(workload=w['workload'], sid=w['sid'], **{arm.replace('-', '_') + '_ipc': t[arm]['ipc'] for arm in ARMS},
                            pdip_vs_fdip=t['pdip']['ipc'] / t['fdip']['ipc'],
                            virtual_vs_fdip=t['virtual-pdip']['ipc'] / t['fdip']['ipc'],
                            virtual_vs_pdip=t['virtual-pdip']['ipc'] / t['pdip']['ipc']))
    ratios = ('pdip_vs_fdip', 'virtual_vs_fdip', 'virtual_vs_pdip')
    gm = {k: math.exp(sum(math.log(r[k]) for r in summary) / 11) for k in ratios}
    summary.append(dict(workload='GeoMean', sid='', **gm))
    out = root / 'analysis'; out.mkdir(exist_ok=True)
    for name, data in (('performance.csv', rows), ('metadata.csv', metadata), ('speedup.csv', summary)):
        csv_write(out / name, data)
    write(out / 'validation.json', dict(passed=True, accepted=33, total=33, triples=11, geomean=gm,
          binary_sha256=m['binary_sha256'], residual_processes=residual,
          limits='Same-binary hardware-matched complete scheme comparison; training/encoding/storage differ, not isolated virtualization causality. Single-run point estimates.'))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(2, 1, figsize=(12, 8))
    labels = [r['workload'].replace('benchbase-', '').split('.')[0] for r in summary]
    for j, (key, title) in enumerate((('pdip_vs_fdip', 'PDIP'), ('virtual_vs_fdip', 'Virtual PDIP'))):
        axes[0].bar([i + (j - .5) * .38 for i in range(12)], [(r[key] - 1) * 100 for r in summary], .38, label=title)
    axes[0].set_ylabel('IPC change vs FDIP (%)'); axes[0].legend()
    axes[1].bar(range(12), [(r['virtual_vs_pdip'] - 1) * 100 for r in summary], color='#386cb0')
    axes[1].set_ylabel('Virtual vs PDIP IPC change (%)')
    for ax in axes:
        ax.axhline(0, color='black', linewidth=.7)
        ax.set_xticks(range(12), labels, rotation=35, ha='right')
    axes[0].set_title('LRU; 1M warmup + 10M ROI; same binary and eleven fixed SimPoints')
    fig.tight_layout()
    for ext in ('png', 'pdf'):
        fig.savefig(out / ('performance.' + ext), dpi=170)
    plt.close(fig)
    print(json.dumps(dict(passed=True, accepted=33, geomean=gm)))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='action', required=True)
    q = sub.add_parser('prepare'); q.add_argument('--root', required=True, type=Path); q.add_argument('--reference', required=True, type=Path)
    q.add_argument('--jobs', type=int, default=16)
    for name in ('smoke', 'analyze'):
        sub.add_parser(name).add_argument('--root', required=True, type=Path)
    args = p.parse_args()
    {'prepare': prepare, 'smoke': smoke, 'analyze': analyze}[args.action](args)
