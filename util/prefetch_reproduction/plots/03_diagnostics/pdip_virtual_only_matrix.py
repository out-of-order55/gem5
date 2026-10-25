#!/usr/bin/env python3
"""Prepare, smoke-test and accept an LRU virtual-PDIP-only experiment."""
import argparse
import csv
from datetime import datetime
import json
import math
import os
from pathlib import Path
import shlex
import shutil
import sqlite3
import subprocess

from analyze_pdip_virtual_pair import require, stats_blocks
from run_pdip_virtual_matrix import digest, identity


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def save_csv(path, rows):
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def verify_inputs(root):
    manifest = json.loads((root / 'manifest.json').read_text())
    require(digest(root / 'binary/gem5.fast') == manifest['binary_sha256'], 'binary changed')
    for name, expected in json.loads((root / 'validation/input-sha256.json').read_text()).items():
        require(digest(root / name) == expected, 'frozen input changed: ' + name)
    for entry in json.loads((root / 'validation/external-inputs.json').read_text()):
        require(identity(Path(entry['path'])) == entry['identity'], 'external input changed')
    return manifest


def validate_virtual(run, manifest, instructions):
    board = json.loads((run / 'config.json').read_text())['board']
    hierarchy = board['cache_hierarchy']
    for l2 in hierarchy['l2caches']:
        require(l2['replacement_policy']['type'] == 'LRURP', 'L2 must use LRU, not DRRIP')
        require(l2['size'] == 1048576 and l2['assoc'] == 16, 'wrong physical L2 geometry')
    for l1 in hierarchy['l1icaches']:
        children = l1['prefetcher']['prefetchers']
        require([pf['type'] for pf in children] == ['FetchDirectedPrefetcher', 'PriorityDirectedPrefetcher'], 'wrong prefetchers')
        require(all(children[1].get(k) == v for k, v in manifest['expected_pdip_by_arm']['virtual-pdip'].items()), 'wrong PDIP controls')
    require(len(hierarchy['pdip_metadata_controls']) == 3, 'wrong metadata control count')
    for i, control in enumerate(hierarchy['pdip_metadata_controls']):
        require(control['pdip'] == hierarchy['l1icaches'][i]['prefetcher']['prefetchers'][1]['path'] and
                control['pio_addr'] == 0x100000000000 + i * 4096 and control['pio_size'] == 4096, 'wrong MMIO binding')
    core = board['processor']['cores'][1]['core']
    require(core['mmu']['l2']['size'] == 1536 and core['mmu']['l2']['lookup_latency'] == 8, 'wrong L2 TLB')
    require(hierarchy['mmucaches'][1]['size'] == 32768, 'wrong PTW cache')
    pred = core['branchPred']
    require(pred['btb']['numEntries'] == 8192 and not pred['enableFecBtb'] and not pred['enableIdealFecBtb'] and
            pred['btb']['victimBtb'] is None, 'wrong BTB')
    final = stats_blocks(run / 'stats.txt')[-1]
    count, cycles = final[core['path'] + '.thread_0.numInsts'], final[core['path'] + '.numCycles']
    require(abs(count - instructions) <= 100 and cycles > 0 and math.isfinite(cycles), 'wrong instruction scope')
    require(math.isclose(count / cycles, final[core['path'] + '.ipc'], abs_tol=1e-6), 'IPC mismatch')
    l1 = hierarchy['l1icaches'][1]['path']
    pdip = hierarchy['l1icaches'][1]['prefetcher']['prefetchers'][1]['path']
    l2 = hierarchy['l2caches'][1]['path']
    row = dict(instructions=int(count), cycles=int(cycles), ipc=count / cycles,
               l2_misses=int(final[l2 + '.demandMisses::total']),
               l2_inst_misses=int(final[l2 + '.demandMisses::processor.cores1.core.inst']),
               l2_data_misses=int(final[l2 + '.demandMisses::processor.cores1.core.data']),
               l1i_misses=int(final[l1 + '.demandMisses::total']),
               l1i_wait_cycles=final[l1 + '.demandAvgMissLatency::total'] / board['clk_domain']['clock'][0],
               icache_stall_cycles=int(final[core['path'] + '.fetchStats0.icacheStallCycles']))
    for label, owner in [('pdip', pdip), ('all', l1 + '.prefetcher')]:
        values = {name: int(final[owner + '.prefetchMetricsV2.' + name]) for name in
                  ['accepted', 'timelyUseful', 'lateUseful', 'unused', 'otherClosed', 'unknown', 'pending']}
        require(values['accepted'] == sum(v for k, v in values.items() if k != 'accepted'), 'prefetch lifecycle closure')
        row.update({label + '_' + name: value for name, value in values.items()})
    metadata = {name: int(final[l2 + '.pdipMetadata.' + name]) for name in
                ['reads', 'hits', 'misses', 'writes', 'reservedBytes', 'serializedRecordBytes', 'capacityRecords']}
    require(metadata['reads'] == metadata['hits'] + metadata['misses'], 'metadata read closure')
    record_bytes = manifest.get('metadata_record_bytes', 10)
    require(metadata['reservedBytes'] == 40960 and
            metadata['serializedRecordBytes'] == record_bytes and
            metadata['capacityRecords'] == (40960 // record_bytes // 16) * 16,
            'wrong backing geometry')
    for cache in hierarchy['l2caches']:
        prefix = cache['path'] + '.pdipMetadata.'
        require(final[prefix + 'serializedRecordBytes'] == record_bytes and
                final[prefix + 'logicalRecordBits'] == (152 if record_bytes == 20 else 78) and
                final[prefix + 'reservedBytes'] == 40960 and
                final[prefix + 'capacityRecords'] == (40960 // record_bytes // 16) * 16,
                'wrong per-core backing geometry')
        require(final[prefix + 'bytes'] == record_bytes *
                (final[prefix + 'reads'] + final[prefix + 'writes']), 'metadata byte closure')
    expected_pdip = manifest['expected_pdip_by_arm']['virtual-pdip']
    if manifest.get('compressed_event_nobuf', False):
        require(record_bytes == 10 and metadata['capacityRecords'] == 4096 and
                expected_pdip['source_relative_target_encoding'] and
                expected_pdip['event_trigger_training'] and
                not expected_pdip['buffered_trigger_training'] and
                not expected_pdip['virtual_targets'], 'wrong compressed/event mode')
        for name in ['trainingEvents', 'targetAddressOverflows', 'targetEncodingVictimEvictions']:
            metadata[name] = int(final[pdip + '.' + name])
    if not expected_pdip.get('buffered_trigger_training', True):
        require(all(final[pdip + '.' + name] == 0 for name in
                    ['bufferedTriggerObserved', 'bufferedTriggerSelected']),
                'disabled buffered-trigger path active')
    if record_bytes == 20:
        require(all(final[pdip + '.' + name] == 0 for name in
                    ['bufferedTriggerObserved', 'bufferedTriggerSelected',
                     'targetEncodingVictimEvictions', 'targetEncodingMissingTriggerPaddr']),
                'disabled buffer/encoding path active')
    virtual = pdip + '.virtualMetadata.'
    for name in ['directResponses', 'directHits', 'directMisses', 'directIssued', 'directSquashed',
                 'directContextChanged', 'directWithoutFtq', 'directPackets', 'directFills', 'negativeHits',
                 'lookupDropped', 'retryAtReset', 'retryEnqueued', 'retryDequeued', 'retryAtDump']:
        metadata[name] = int(final[virtual + name])
    require(metadata['directResponses'] == metadata['directHits'] + metadata['directMisses'], 'direct response closure')
    require(metadata['directHits'] == metadata['directIssued'] + metadata['directSquashed'] + metadata['directContextChanged'], 'direct outcome closure')
    require(metadata['directWithoutFtq'] <= metadata['directIssued'], 'direct no-FTQ bound')
    require(metadata['retryAtReset'] + metadata['retryEnqueued'] == metadata['retryDequeued'] + metadata['retryAtDump'], 'retry closure')
    local_entries = manifest.get('local_entries', 512)
    for l1 in hierarchy['l1icaches']:
        owner = l1['prefetcher']['prefetchers'][1]['path']
        require(final[owner + '.tableEntryCapacityAtDump'] == local_entries,
                'wrong local table capacity')
        if local_entries == 0:
            require(final[owner + '.tableEntriesResidentAtDump'] == 0,
                    'direct L2 retained a local row')
            for name in ['localReplacements', 'dirtyEvictions', 'negativeHits',
                         'writebackBypasses']:
                require(final[owner + '.virtualMetadata.' + name] == 0,
                        'direct L2 used a local cache/bypass: ' + name)
            require(final[owner + '.predictorHits'] ==
                    final[owner + '.virtualMetadata.directIssued'],
                    'direct L2 predictor hit bypassed L2 lookup')
            require(final[owner + '.prefetchMetricsV2.dequeued'] ==
                    final[owner + '.virtualMetadata.directPackets'],
                    'direct L2 packet lacks direct lookup provenance')
    for name in manifest['removed_historical_zero_stats']:
        require(virtual + name not in final, 'removed counter reappeared')
    require(final[virtual + 'staleFeedback'] == 0, 'unexpected stale feedback')
    for name in ['targetEncodingConfidenceIncrements', 'targetEncodingConfidenceDecrements', 'targetEncodingConfidenceInvalidations']:
        require(final[pdip + '.' + name] == 0, 'feedback must remain disabled')
    return row, metadata


def prepare(args):
    root, reference = args.root.resolve(), args.reference.resolve()
    repo = Path.cwd().resolve()
    old = json.loads((reference / 'manifest.json').read_text())
    require(json.loads((reference / 'analysis/validation.json').read_text())['accepted'] == 22, 'reference not accepted')
    root.mkdir(parents=True, exist_ok=False)
    for name in ['binary', 'runtime', 'validation', 'baseline-reference']:
        (root / name).mkdir()
    shutil.copy2(reference / 'binary/gem5.fast', root / 'binary/gem5.fast')
    shutil.copytree(reference / 'configuration', root / 'configuration', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    shutil.copytree(reference / 'source-evidence', root / 'source-evidence')
    here = Path(__file__).resolve().parent
    for name in [Path(__file__).name, 'run_pdip_virtual_matrix.py', 'analyze_pdip_virtual_pair.py']:
        shutil.copy2(here / name, root / 'runtime' / name)
    runs = []
    for entry in old['runs']:
        if entry['arm'] != 'virtual-pdip':
            continue
        out = root / 'formal' / entry['workload'] / 'virtual-pdip' / ('simpoint-' + str(entry['sid']))
        command = list(entry['command'])
        command[:3] = [str(root / 'binary/gem5.fast'), '--outdir=' + str(out), str(root / 'configuration/svr-simpoint-run-x86.py')]
        for flag, value in [('--l2-rp', 'lru'), ('--warmup-insts', '10000000'), ('--measurement-insts', '100000000')]:
            command[command.index(flag) + 1] = value
        runs.append(dict(entry, command=command, run_output=str(out)))
    require(len(runs) == 11, 'exactly eleven virtual-PDIP runs required')
    manifest = dict(old, runs=runs, arms=['virtual-pdip'], warmup=10000000, measurement=100000000,
                    authorized_jobs=11, expected_l2_replacement='LRURP', binary_sha256=digest(root / 'binary/gem5.fast'),
                    reference_scope_only=str(reference), comparison='Virtual PDIP only; archived FDIP/PDIP are descriptive references')
    write(root / 'manifest.json', manifest)
    write(root / 'scope.json', dict(workloads=old['workloads'], arms=['virtual-pdip'], runs=11, jobs=11, warmup=10000000, measurement=100000000))
    shutil.copy2(reference / 'validation/external-inputs.json', root / 'validation/external-inputs.json')
    registry_path = repo / 'results/prefetch_reproduction/01_baseline/registry/latest.json'
    registry = json.loads(registry_path.read_text())
    require(registry['status'] == 'validated' and registry['warmup'] == 10000000 and registry['measurement'] == 100000000, 'wrong archived baseline scope')
    shutil.copy2(registry_path, root / 'baseline-reference/registry.json')
    for arm in ['fdip', 'pdip']:
        shutil.copy2(registry['csv'][arm], root / 'baseline-reference' / ('baseline-' + arm + '.csv'))
    write(root / 'baseline-reference/limitations.json', dict(controlled_causality=False,
          archived_binary_sha256=registry['binary_sha256'], current_binary_sha256=manifest['binary_sha256'],
          differences=['different binary/source versions', 'archived PTW cache off versus virtual PTW32KiB',
                       'archived PDIP raw-VA/event-trigger, buffer/encoding off versus virtual buffered/encoded mode'],
          reuse='No FDIP/PDIP reruns. Existing archived CSVs remain unchanged. Ratios are descriptive cross-version comparisons.'))
    write(root / 'validation/launch-readiness.json', dict(ready=False, repo=str(repo), binary_sha256=manifest['binary_sha256'],
          instructions=100000000, warmup=10000000, runs=11, authorized_jobs=11, user_direct_launch_authorized=False,
          reason='Await bounded LRU smoke and dry-run before user launch'))
    wrapper = ['bash', str(repo / 'util/prefetch_reproduction/run_experiment.sh'), 'run', '--out', str(root),
               '--expected-runs', '11', '--jobs', '11', '--wall-timeout', '28800', '--',
               'python3', str(root / 'runtime/run_pdip_virtual_matrix.py'), '--root', str(root), '--jobs', '11']
    (root / 'start-virtual.sh').write_text('#!/bin/sh\nset -eu\ncd ' + shlex.quote(str(repo)) + '\nexec ' + shlex.join(wrapper) + '\n')
    command = f'python3 {root}/runtime/{Path(__file__).name}'
    scope = ', '.join(e['workload'] + ':SP' + str(e['sid']) for e in old['workloads'])
    doc = f'''# LRU virtual-PDIP only, 10M warmup +100M measurement

## Identity and timing
- Experiment ID: {root.name}
- Status: planned; user launches after smoke and static validation; no formal simulator started.
- Purpose: Run only virtual PDIP for eleven fixed points, retaining existing FDIP/PDIP results.
- Hypothesis or question: What is virtual-PDIP behavior with a longer warmup/measurement under ordinary LRU?
- Start time (ISO 8601 with timezone): {datetime.now().astimezone().isoformat()} (preparation; actual launch recorded by wrapper)
- End time (ISO 8601 with timezone): not started
- Replacement experiment, if rejected: supersedes unused pdip-drrip-vs-virtual-11point-10m100m-j22-20261024-205726

## Source and binary
- Repository branch: {subprocess.check_output(['git', 'branch', '--show-current'], text=True).strip()}
- Source commit: frozen binary/source evidence from {reference}; preparation HEAD {subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()}; preserved dirty production evidence, not a clean-HEAD build.
- Binary path: {root}/binary/gem5.fast
- Binary SHA256: {manifest['binary_sha256']}
- Configuration file and relevant parameters: frozen configuration/svr-simpoint-run-x86.py; --l2-rp lru, all three L2 LRURP, 1MiB/16way/64B. Only virtual PDIP, local512/8, backing40KiB, buf6, encoding60+2, feedback off, training25%, BTB8192, TLB1536/8cycles, PTW32KiB. Existing normal FDIP remains part of the virtual configuration; no separate FDIP or ordinary-PDIP experiment arm.

## Scope and launch
- Workload/SimPoint list: {scope}; virtual-pdip only,11 runs
- Warmup instructions: 10000000 per task
- Measurement instructions: 100000000 per task; last complete ROI on core1
- Per-workload timeout: 24000seconds; outer wrapper28800seconds
- Concurrency: 11, one virtual run per fixed point
- Launch command: {shlex.join(wrapper)}

## Statistics to validate
| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| ipc,numCycles,thread_0.numInsts | board.processor.cores1.core | last complete ROI | target performance/work |100M within100 instructions; IPC=insts/cycles |
| reads,hits,misses,writes,reservedBytes | board.cache_hierarchy.l2caches1.pdipMetadata | last ROI | record accesses, not DRAM misses |reads=hits+misses;reserved40960B;10B records4096slots |
| accepted,timelyUseful,lateUseful,unused,otherClosed,unknown,pending | target PDIP and MultiPrefetcher.prefetchMetricsV2 | last ROI | accepted lifecycle |accepted=sum six outcomes |
| directResponses,directHits,directMisses,directIssued,directSquashed,directContextChanged | target PDIP.virtualMetadata | last ROI | lookup callbacks, not packets |responses=hits+misses;hits=issued+squashed+contextChanged |
| retryAtReset,retryEnqueued,retryDequeued,retryAtDump | target PDIP.virtualMetadata | last ROI | training retry lifecycle |reset+enqueued=dequeued+dump |
| demandMisses::total and CPU inst/data components | board.cache_hierarchy.l2caches1 | last ROI | ordinary cache requests; total includes upstream prefetch ReadReq |report separately; no conversion of counts to recoverable cycles |

### Smoke validation
- Smoke command: {command} smoke --root {root}
- Expected completion marker: end of short instruction test
- Expected values, bounds, or closure relations: one bounded TPCC2 SP2 virtual-only1M instruction smoke, all L2 LRURP, backing hits/writes>0, metadata/direct/retry/prefetch closures; no new statistic or simulator source.
- Smoke result and evidence: validation/lru-smoke.json after test; formal launch gated by readiness and frozen hashes.

## Formal acceptance gate
- Required completion marker for every workload: exactly one end of SimPoint interval,exit0,no timeout
- Required nonempty files: gem5.log,stats.txt,config.json,command.json,exit.json for eleven formal runs
- Required database integrity checks: DB disabled; unexpected DB must pass SQLite integrity_check
- Required residual-process check: no runner or gem5 process for this experiment
- Required completed/total count:11/11 before any aggregate; validate actual LRURP and all configured PDIP objects

## Analysis and outputs
- Completion-check command: bash util/prefetch_reproduction/run_experiment.sh status --out {root} --follow
- Analysis/CSV command: {command} analyze --root {root}
- Figure command: same analyzer writes IPC.png/.pdf and archived-comparison.png/.pdf
- Expected per-workload tables/figures: analysis/performance.csv,metadata.csv,archived-comparison.csv,validation.json and PNG/PDF
- Normalization and GeoMean rule: only after11/11; virtualIPC/archivedFDIP or archivedPDIP IPC;11-point GeoMean. Raw counts sum. Archived ratios are cross-version descriptive, not controlled causality.
- Known limitations and unknown_or_overlap cases: archived binary/source and PTW differ (archived off, virtual32KiB), ordinary PDIP training/buf/encoding differs. No baseline reruns requested. Snapshot baseline-reference/ preserves selected archived CSVs and limitations; never alter those results. Pending callbacks need not drain; zero-hit workloads remain in the suite.

## Final result
- Final status: planned; not started
- Completed/total:0/11 formal
- Failed or retried workloads:none
- Evidence links:manifest.json,scope.json,validation/,baseline-reference/,source-evidence/
- Interpretation:no performance measurement yet
- Causal/performance claims and limits:no partial aggregate; no isolated virtualization or replacement-policy causal claim
'''
    (root / 'EXPERIMENT.md').write_text(doc)
    print(json.dumps(dict(prepared=True, root=str(root), runs=11, jobs=11, replacement='LRURP', formal_started=False)))


def smoke(args):
    root = args.root.resolve()
    manifest = json.loads((root / 'manifest.json').read_text())
    entry = next(e for e in manifest['runs'] if e['workload'] == 'benchbase-tpcc2.no_security_features')
    out = root / 'validation/lru-smoke'
    out.mkdir(exist_ok=False)
    old = entry['command']
    command, i = [], 0
    while i < len(old):
        if old[i] in ['--warmup-insts', '--measurement-insts']:
            i += 2
        else:
            command.append(old[i]); i += 1
    command[1] = '--outdir=' + str(out)
    command += ['--test-insts', '1000000']
    write(out / 'command.json', command)
    with (out / 'smoke.log').open('w') as stream:
        result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT, timeout=600,
                                env={**os.environ, 'M5_PATH': str(Path.cwd().resolve())})
    write(out / 'simulation-exit.json', dict(exit_code=result.returncode))
    require(result.returncode == 0 and (out / 'smoke.log').read_text().count('end of short instruction test') == 1, 'LRU smoke failed')
    row, counters = validate_virtual(out, manifest, 1000000)
    require(counters['hits'] > 0 and counters['writes'] > 0 and counters['directPackets'] > 0, 'smoke path coverage missing')
    if manifest.get('compressed_event_nobuf', False):
        require(counters['trainingEvents'] > 0, 'compressed training path not exercised')
    write(root / 'validation/lru-smoke.json', dict(passed=True, instructions=row['instructions'], counters=counters,
          replacement='LRURP on all three L2s', binary_sha256=digest(root / 'binary/gem5.fast'),
          scope='bounded correctness only; not a performance measurement'))
    readiness = json.loads((root / 'validation/launch-readiness.json').read_text())
    readiness.update(ready=True, reason='LRU virtual-only smoke passed; user launch after dry-run')
    write(root / 'validation/launch-readiness.json', readiness)
    shutil.copy2(root / 'EXPERIMENT.md', root / 'validation/preflight.md')
    frozen = [p for folder in ['binary', 'runtime', 'configuration', 'source-evidence', 'baseline-reference', 'validation']
              for p in (root / folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts
              and p.name != 'smoke-driver.log']
    frozen += [root / 'manifest.json', root / 'scope.json', root / 'start-virtual.sh']
    write(root / 'validation/input-sha256.json', {str(p.relative_to(root)): digest(p) for p in frozen})
    print(json.dumps(dict(passed=True, smoke='virtual-only LRU, 1M instructions', formal_started=False)))


def validate_wrapper_scope(root, manifest, status):
    """Accept formal scope without changing the historical wrapper record."""
    require(status['exit_code'] == 0 and status.get('ended_at') and
            status['expected_runs'] == 11, 'wrapper did not finish successfully')
    progress = status['progress']
    formal = {str(Path(e['run_output']).resolve().relative_to(root) / 'gem5.log')
              for e in manifest['runs']}
    runs = progress['runs']
    require(len({r['path'] for r in runs}) == len(runs), 'duplicate wrapper log')
    observed = {r['path']: r['state'] for r in runs}
    require(all(observed.get(p) == 'complete' for p in formal), 'wrapper formal run incomplete')
    extras = set(observed) - formal
    require(progress['complete'] == 11 and progress['failed'] == 0 and
            progress['pending'] == 0 and progress['discovered'] == len(runs), 'wrapper counts mismatch')
    if extras:
        require(extras == {'validation/lru-smoke/gem5.log'} and
                status['state'] == 'incomplete' and progress['incomplete'] == 1 and
                len(runs) == 12 and observed[next(iter(extras))] == 'incomplete',
                'unexplained wrapper scope discrepancy')
        smoke = root / next(iter(extras))
        log = smoke.read_text()
        require(log.count('end of short instruction test') == 1 and
                'end of SimPoint interval' not in log, 'unexpected smoke marker')
        evidence = json.loads((root / 'validation/lru-smoke.json').read_text())
        require(evidence['passed'] and evidence['binary_sha256'] == manifest['binary_sha256'],
                'smoke validation missing')
    else:
        require(status['state'] == 'complete' and progress['incomplete'] == 0 and len(runs) == 11,
                'wrapper incomplete')
    return dict(original_state=status['state'], original_progress={k: v for k, v in progress.items() if k != 'runs'},
                excluded_validation_logs=sorted(extras), formal_logs=sorted(formal),
                original_status_sha256=digest(root / 'run-status.json'),
                method='manifest formal scope; all original per-run/config/hash/lifecycle gates retained')


def analyze(args):
    root = args.root.resolve()
    manifest = verify_inputs(root)
    status = json.loads((root / 'run-status.json').read_text())
    wrapper_scope = validate_wrapper_scope(root, manifest, status)
    require(manifest['arms'] == ['virtual-pdip'] and len(manifest['runs']) == 11, 'wrong experiment arms')
    procs = subprocess.check_output(['ps', '-eo', 'pid,comm,args'], text=True)
    residual = [line for line in procs.splitlines() if root.name in line and len(line.split(None, 2)) == 3 and
                (line.split(None, 2)[1] == 'gem5.fast' or
                 ('python' in line.split(None, 2)[1] and
                  any(name in line for name in ['runtime/run_pdip_virtual_matrix.py', 'run_experiment.py run'])))]
    require(not residual, 'runner/gem5 processes remain')
    require({p.parent.resolve() for p in (root / 'formal').rglob('gem5.log')} ==
            {Path(e['run_output']).resolve() for e in manifest['runs']}, 'wrong formal output scope')
    rows, metadata = [], []
    for entry in manifest['runs']:
        run = Path(entry['run_output'])
        require(all((run / n).is_file() and (run / n).stat().st_size > 0 for n in
                    ['gem5.log', 'stats.txt', 'config.json', 'command.json', 'exit.json']), 'missing run files')
        exited = json.loads((run / 'exit.json').read_text())
        require(exited['complete'] and exited['exit_code'] == 0 and not exited['timed_out'], 'failed run')
        require((run / 'gem5.log').read_text().count('end of SimPoint interval') == 1, 'wrong completion marker')
        command = json.loads((run / 'command.json').read_text())
        require(command == entry['command'], 'command changed')
        for flag, expected in [('--warmup-insts', '10000000'), ('--measurement-insts', '100000000'),
                               ('--l2-rp', 'lru'), ('--sid', str(entry['sid']))]:
            require(command[command.index(flag) + 1] == expected, 'wrong command scope')
        require(len(stats_blocks(run / 'stats.txt')) >= 2, 'missing warmup/ROI blocks')
        row, counts = validate_virtual(run, manifest, 100000000)
        rows.append(dict(workload=entry['workload'], sid=entry['sid'], **row))
        metadata.append(dict(workload=entry['workload'], **counts))
        for path in run.rglob('*'):
            if path.is_file() and path.suffix in ['.db', '.sqlite', '.sqlite3']:
                with sqlite3.connect(f'file:{path}?mode=ro', uri=True) as db:
                    require(db.execute('PRAGMA integrity_check').fetchall() == [('ok',)], 'DB integrity failed')
    for name in ['directIssued', 'directPackets', 'directFills']:
        require(sum(r[name] for r in metadata) > 0, 'direct suite path coverage missing')
    baseline = {}
    for arm in ['fdip', 'pdip']:
        with (root / 'baseline-reference' / ('baseline-' + arm + '.csv')).open() as stream:
            data = list(csv.DictReader(stream))
        baseline[arm] = {(r['workload'], str(r['sid'])): float(r['ipc']) for r in data}
        require(len(data) == 11 and set(baseline[arm]) == {(r['workload'], str(r['sid'])) for r in rows}, 'archived scope mismatch')
    comparison = [dict(workload=r['workload'], sid=r['sid'], virtual_ipc=r['ipc'],
                      archived_fdip_ipc=baseline['fdip'][(r['workload'], str(r['sid']))],
                      archived_pdip_ipc=baseline['pdip'][(r['workload'], str(r['sid']))],
                      ratio_pdip_vs_fdip=baseline['pdip'][(r['workload'], str(r['sid']))] / baseline['fdip'][(r['workload'], str(r['sid']))],
                      ratio_vs_archived_fdip=r['ipc'] / baseline['fdip'][(r['workload'], str(r['sid']))],
                      ratio_vs_archived_pdip=r['ipc'] / baseline['pdip'][(r['workload'], str(r['sid']))]) for r in rows]
    gm = {key: math.exp(sum(math.log(r[key]) for r in comparison) / 11) for key in
          ['ratio_pdip_vs_fdip', 'ratio_vs_archived_fdip', 'ratio_vs_archived_pdip']}
    comparison.append(dict(workload='GeoMean', sid='', virtual_ipc='', archived_fdip_ipc='', archived_pdip_ipc='', **gm))
    out = root / 'analysis'
    out.mkdir(exist_ok=True)
    for name, data in [('performance.csv', rows), ('metadata.csv', metadata), ('archived-comparison.csv', comparison)]:
        save_csv(out / name, data)
    write(out / 'validation.json', dict(accepted=11, total=11, binary_sha256=manifest['binary_sha256'],
          residual_processes=residual, wrapper_scope=wrapper_scope,
          validated_at=datetime.now().astimezone().isoformat(),
          analyzer_sha256=digest(Path(__file__)),
          frozen_analyzer_sha256=digest(root / 'runtime' / Path(__file__).name),
          baseline_comparison='Descriptive cross-version only; see baseline-reference/limitations.json'))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    labels = [r['workload'].replace('benchbase-', '').split('.')[0] for r in rows]
    fig, ax = plt.subplots(figsize=(12, 4.5))
    ax.bar(labels, [r['ipc'] for r in rows]); ax.set_ylabel('IPC')
    ax.set_title('Virtual PDIP / LRU; 10M warmup +100M ROI'); ax.tick_params(axis='x', labelrotation=40)
    fig.tight_layout()
    for ext in ['png', 'pdf']: fig.savefig(out / ('IPC.' + ext), dpi=160)
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(12, 4.5))
    for arm, key, offset in [('FDIP', None, -.25), ('PDIP', 'ratio_pdip_vs_fdip', 0),
                             ('Virtual PDIP', 'ratio_vs_archived_fdip', .25)]:
        ax.bar([i + offset for i in range(12)],
               [r[key] if key else 1 for r in comparison], .25, label=arm)
    ax.set_xticks(range(12), labels + ['GeoMean'], rotation=40, ha='right')
    ax.axhline(1, color='black', linewidth=.6); ax.legend(); ax.set_ylabel('IPC / archived FDIP IPC')
    ax.set_title('10M warmup +100M ROI; cross-version comparison (binary/PTW/config differ)')
    fig.tight_layout()
    for ext in ['png', 'pdf']: fig.savefig(out / ('three-arm-normalized.' + ext), dpi=160)
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(12, 4.5))
    for arm, offset in [('fdip', -.2), ('pdip', .2)]:
        ax.bar([i + offset for i in range(12)], [100 * (r['ratio_vs_archived_' + arm] - 1) for r in comparison], .4, label='vs archived ' + arm.upper())
    ax.set_xticks(range(12), labels + ['GeoMean'], rotation=40, ha='right'); ax.axhline(0, color='black', linewidth=.6)
    ax.legend(); ax.set_ylabel('IPC change (%)'); ax.set_title('Descriptive cross-version comparison; binary/PTW/config differ')
    fig.tight_layout()
    for ext in ['png', 'pdf']: fig.savefig(out / ('archived-comparison.' + ext), dpi=160)
    plt.close(fig)
    print(json.dumps(dict(accepted=11, total=11, geomean=gm, controlled_causality=False)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    p = sub.add_parser('prepare'); p.add_argument('--root', type=Path, required=True); p.add_argument('--reference', type=Path, required=True)
    for action in ['smoke', 'analyze']:
        p = sub.add_parser(action); p.add_argument('--root', type=Path, required=True)
    args = parser.parse_args()
    {'prepare': prepare, 'smoke': smoke, 'analyze': analyze}[args.action](args)
