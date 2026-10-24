#!/usr/bin/env python3
"""Freeze and analyze the explicitly authorized 22-run DRRIP PDIP comparison.

Preparation never starts a simulator. Formal execution uses the existing
run_pdip_virtual_matrix.py under the outer experiment wrapper.
"""
import argparse
from datetime import datetime
import csv
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def identity(path):
    s = Path(path).stat()
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def require_policy(policy):
    assert policy['type'] == 'DuelingRP'
    assert policy['team_size'] == 16 and policy['constituency_size'] == 512
    for key, btp in [('replacement_policy_a', 3), ('replacement_policy_b', 100)]:
        c = policy[key]
        assert c['type'] == 'BRRIPRP' and c['num_bits'] == 2 and c['hit_priority'] and c['btp'] == btp


def prepare(a):
    repo, root = Path.cwd().resolve(), a.root.resolve()
    warmup, measurement = a.warmup_insts, a.measurement_insts
    assert warmup > 0 and measurement > 0
    interval = f'{warmup / 1000000:g}M+{measurement / 1000000:g}M'
    reference = json.loads((a.reference / 'manifest.json').read_text())
    assert len(reference['workloads']) == 11 and len(reference['runs']) == 22
    assert reference['local_entries'] == 512 and reference['direct_l2_issue']
    assert reference['warmup'] == 1000000 and reference['measurement'] == 10000000
    sha = digest(a.gem5)
    smoke = json.loads((a.smoke_root / 'fs-validation.json').read_text())
    candidates = json.loads((a.smoke_root / 'candidate-tests-static/validation.json').read_text())
    assert smoke['passed'] and smoke['completed'] == 2 and smoke['binary_sha256'] == sha
    assert candidates['passed'] and candidates['cases'] == 23
    root.mkdir(parents=True, exist_ok=False)
    for sub in ('binary', 'runtime', 'validation', 'source-evidence'):
        (root / sub).mkdir()
    shutil.copy2(a.gem5, root / 'binary/gem5.fast')
    configuration_source = (a.configuration_dir or repo / 'gem5-configs').resolve()
    shutil.copytree(configuration_source, root / 'configuration', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    directory = Path(__file__).resolve().parent
    for name in ('run_pdip_virtual_matrix.py', 'analyze_pdip_baseline_virtual.py', 'analyze_pdip_virtual_pair.py',
                 'analyze_pdip_baseline_virtual_details.py', 'analyze_pdip_drrip_causes.py'):
        shutil.copy2(directory / name, root / 'runtime' / name)
    # Current analysis requires removed schema fields absent, without zeros.
    common = root / 'runtime/analyze_pdip_baseline_virtual.py'
    original = common.read_text()
    assert 'removed_historical_zero_stats' in original
    write(root / 'validation/analyzer-schema-adaptation.json', dict(
        source_sha256=hashlib.sha256(original.encode()).hexdigest(),
        frozen_sha256=digest(common), removed_zero_counters=smoke['removed_historical_zero_stats'],
        reason='Current analyzer checks declared removed fields absent and direct exercise at suite level; no transformation or fallback zero.'))
    shutil.copy2(__file__, root / 'runtime' / Path(__file__).name)
    write(root / 'validation/fs-smoke.json', smoke)
    write(root / 'validation/candidate-tests.json', candidates)
    runs, external = [], set()
    for old in reference['runs']:
        e = dict(old)
        out = root / 'formal' / e['workload'] / e['arm'] / ('simpoint-' + str(e['sid']))
        command = list(e['command'])
        command[:3] = [str(root / 'binary/gem5.fast'), '--outdir=' + str(out), str(root / 'configuration/svr-simpoint-run-x86.py')]
        command[command.index('--l2-rp') + 1] = 'drrip'
        command[command.index('--warmup-insts') + 1] = str(warmup)
        command[command.index('--measurement-insts') + 1] = str(measurement)
        assert '--pdip' in command and '--pdip-monitor-only' not in command
        assert '--capacity-trace-db' not in command
        e.update(command=command, run_output=str(out)); runs.append(e)
        for option in ('--kernel', '--disk'):
            external.add(Path(command[command.index(option) + 1]))
        checkpoint = Path(e['checkpoint'])
        workload = command[command.index('--workload') + 1]
        assert checkpoint.is_dir() and checkpoint == Path(command[command.index('--checkpoint-dir') + 1]) / workload / ('cpt.SimPoint' + str(e['sid']))
        external.update(p for p in checkpoint.rglob('*') if p.is_file())
        simpoints = Path(command[command.index('--simpoint-dir') + 1]) / workload
        for name in ('results.simpts', 'results.weights'):
            assert (simpoints / name).is_file()
        external.update(p for p in simpoints.rglob('*') if p.is_file())
    manifest = dict(reference, runs=runs, authorized_jobs=22, binary_sha256=sha,
                    warmup=warmup, measurement=measurement,
                    expected_l2_replacement='DRRIP team16 constituency512 A=BRRIP3 B=SRRIP100 2bit hit_priority=true',
                    comparison='fresh DRRIP baseline PDIP versus current buffered/encoded virtual PDIP; joint scheme comparison',
                    reference_scope_only=str(a.reference.resolve()), smoke_source=str(a.smoke_root.resolve()))
    manifest['expected_pdip_by_arm'] = {arm: dict(values) for arm, values in reference['expected_pdip_by_arm'].items()}
    manifest['removed_historical_false_fields'] = smoke['removed_historical_false_fields']
    manifest['removed_historical_zero_stats'] = smoke['removed_historical_zero_stats']
    for values in manifest['expected_pdip_by_arm'].values():
        for k in manifest['removed_historical_false_fields']:
            if k in values:
                assert values.pop(k) is False
    write(root / 'manifest.json', manifest)
    write(root / 'scope.json', dict(workloads=reference['workloads'], runs=22, warmup=warmup, measurement=measurement, jobs=22))
    write(root / 'validation/external-inputs.json', [dict(path=str(p), identity=identity(p),
          sha256=digest(p) if p.stat().st_size < 2**20 else None) for p in sorted(external)])
    # The shared binary depends on existing dirty implementation. Preserve it,
    # including untracked source; never pretend HEAD alone reproduces this run.
    (root / 'source-evidence/worktree.patch').write_bytes(subprocess.check_output(['git', 'diff', 'HEAD', '--binary', '--', 'src', 'gem5-configs']))
    paths = set(filter(None, subprocess.check_output(['git', 'ls-files', '-z', '--', 'src', 'gem5-configs']).decode().split('\0')))
    untracked = set(filter(None, subprocess.check_output(['git', 'ls-files', '--others', '--exclude-standard', '-z', '--', 'src', 'gem5-configs']).decode().split('\0')))
    paths |= untracked
    for rel in untracked:
        target = root / 'source-evidence/untracked' / rel; target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(repo / rel, target)
    write(root / 'source-evidence/source-sha256.json', {rel: digest(repo / rel) for rel in sorted(paths) if (repo / rel).is_file()})
    branch = subprocess.check_output(['git', 'branch', '--show-current'], text=True).strip()
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
    wrapper = ['bash', str(repo / 'util/prefetch_reproduction/run_experiment.sh'), 'run', '--out', str(root),
               '--expected-runs', '22', '--jobs', '22', '--wall-timeout', '28800', '--',
               'python3', str(root / 'runtime/run_pdip_virtual_matrix.py'), '--root', str(root), '--jobs', '22']
    start = root / 'start-comparison.sh'
    start.write_text('#!/bin/sh\nset -eu\ncd ' + shlex.quote(str(repo)) + '\nexec ' + shlex.join(wrapper) + '\n')
    start.chmod(0o755)
    analyze = f'python3 {root}/runtime/{Path(__file__).name} analyze --root {root}'
    scope = ', '.join(e['workload'] + ':SP' + str(e['sid']) for e in reference['workloads'])
    authorization = ('User requested a copyable command; prepared for user launch, not started by agent. '
                     'Concurrency22 continues the explicitly selected previous scope.' if a.user_launch else
                     'User explicitly authorized direct agent launch and concurrency22 for this scope.')
    doc = f'''# DRRIP PDIP versus virtual PDIP

## Identity and timing
- Experiment ID: {root.name}
- Status: planned; {authorization}
- Purpose: Compare ordinary PDIP and virtual PDIP with DRRIP on all11 fixed points.
- Hypothesis or question: What is the virtual/base IPC ratio under DRRIP, and how do L2 misses and prefetch outcomes change?
- Start time (ISO 8601 with timezone): {datetime.now().astimezone().isoformat()} (preparation; wrapper records actual launch)
- End time (ISO 8601 with timezone): pending formal completion
- Replacement experiment, if rejected: none
- Authorization: {authorization}

## Source and binary
- Repository branch: {branch}
- Source commit: {commit} plus preserved dirty source in source-evidence; not a clean-HEAD build.
- Binary path: {root}/binary/gem5.fast
- Binary SHA256: {sha}
- Configuration file and relevant parameters: frozen from {configuration_source}, configuration/svr-simpoint-run-x86.py. All L2s DRRIP, team16/constituency512; A BRRIP btp3/B SRRIP btp100,2-bit,hit_priority=true;32 leader sets per team. Physical L2=1MiB/16way/64B. PDIP ordinary512x8/raw-VA/event-trigger/buf off/encoding off; virtual local512/8,40KiB backing,buf6/encoding60+2,feedback off. Both actual PDIP enabled. L2TLB1536/8,PTW32KiB,BTB8192 unchanged. No capacity trace DB or instruction DB. Existing Dueling supports filtered same-set candidates; no new statistics.

## Scope and launch
- Workload/SimPoint list: {scope};2 arms each,22 runs.
- Warmup instructions: {warmup} per task
- Measurement instructions: {measurement} per task; core1 last complete ROI
- Per-workload timeout: 24000 seconds; wrapper28800seconds
- Concurrency: 22 explicitly user authorized
- Launch command: {shlex.join(wrapper)}

## Statistics to validate
| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| selectedA,selectedB (existing) | board.cache_hierarchy.l2caches1.replacement_policy | last ROI stats | victim-selection dispatches to BRRIP/SRRIP, not miss counts | both nonnegative,sumpositive; actual child params exact; no equality to misses assumed |
| ipc,numCycles,thread_0.numInsts | board.processor.cores1.core | last complete ROI | target performance/work |{measurement} within100 instructions; IPC=insts/cycles |
| reads,hits,misses,writes,reservedBytes | board.cache_hierarchy.l2caches1.pdipMetadata | last ROI | backing metadata activity,not DRAM misses | reads=hits+misses;0/40960B,virtual10B records4096slots |
| prefetchMetricsV2 accepted/outcomes | target L1I PDIP and MultiPrefetcher | last ROI | accepted request lifecycle | accepted=timely+late+unused+otherClosed+unknown+pending |
| directResponses/directHits/directMisses/directIssued/directSquashed/directContextChanged | target L1I PDIP.virtualMetadata | last ROI | direct backing return callbacks | responses=hits+misses;hits=issued+squashed+contextChanged;packets/fills not useful counts |
| retryAtReset/retryEnqueued/retryDequeued/retryAtDump | target L1I PDIP.virtualMetadata | last ROI | training retry lifecycle | reset+enqueued=dequeued+dump |
| demandMisses/demandAccesses | board.cache_hierarchy.l2caches1 | last ROI | L2 demand-class requests incl upstream prefetch ReadReq | finite nonnegative; per-workload off/on,not all CPU fetch |

### Smoke validation
- Smoke command: python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_drrip_filtered_candidates.py --out {a.smoke_root.resolve()}/candidate-tests-static ; python3 util/prefetch_reproduction/plots/05_smoke_setup/run_drrip_pdip_smoke.py --root {a.smoke_root.resolve()} --reference {a.reference.resolve()} --gem5 build/X86/gem5.fast --instructions {smoke['instructions']} --output-subdir {smoke['output_subdir']}
- Expected completion marker: end of short instruction test; candidate23 cases passed
- Expected values, bounds, or closure relations: both{smoke['instructions']} instruction FS tests exact DRRIP configuration,selectedA>0/selectedB>0,0/40960B;metadata/prefetch/retry closure,virtual backing hits/writes>0;filtered15way/leader/follower/pointer restoration/rejection checks pass ASan/UBSan.
- Smoke result and evidence: validation/fs-smoke.json passed2/2,same binary SHA;validation/candidate-tests.json23/23. Reproduction requires fresh smoke outputs,do not overwrite completed tests.

## Formal acceptance gate
- Required completion marker for every workload: exactly one end of SimPoint interval,exit0,no timeout for all22.
- Required nonempty files: gem5.log,stats.txt,config.json,command.json,exit.json;wrapper run-status/launcher/progress logs.
- Required database integrity checks: DB disabled;any unexpected DB must pass integrity check.
- Required residual-process check: no runner or gem5 child in wrapper process group after completion.
- Required completed/total count:22/22 and11 complete pairs before any aggregate.

## Analysis and outputs
- Completion-check command: bash util/prefetch_reproduction/run_experiment.sh status --out {root} --follow
- Analysis/CSV command: {analyze}
- Figure command: same analyzer creates speedup.png/.pdf and replacement.png/.pdf.
- Expected per-workload tables/figures: analysis/performance.csv,speedup.csv,metadata.csv,replacement.csv,validation.json,replacement-validation.json and PNG/PDF;all11 points and IPC GeoMean.
- Normalization and GeoMean rule: fresh DRRIP virtualIPC/baseIPC;11 ratios unweighted GeoMean only after22 accepted. Raw counts summed,not geometrically averaged. Old LRU data is historical context only,not same-binary proof of replacement-policy causality.
- Known limitations and unknown_or_overlap cases: ordinary and virtual differ in buf/encoding/table hierarchy;full scheme comparison,not isolated virtualization or LRU-vs-DRRIP causal ablation. Single fixed points,{interval},no repeated-run uncertainty. SelectedA/B are victim dispatch counts;pending metadata need not drain. External large files frozen by identity with small files hashed,not full new disk hashes.

## Final result
- Final status: ready for authorized launch after dry-run and frozen-input verification
- Completed/total:0/22 formal;smoke2/2 and candidate23/23
- Failed or retried workloads:none launched
- Evidence links:manifest.json,scope.json,validation/,source-evidence/
- Interpretation:no formal performance result yet
- Causal/performance claims and limits:no partial aggregate;not a common baseline registry replacement.
'''
    (root / 'EXPERIMENT.md').write_text(doc)
    shutil.copy2(root / 'EXPERIMENT.md', root / 'validation/preflight.md')
    write(root / 'validation/launch-readiness.json', dict(ready=True, repo=str(repo), binary_sha256=sha,
          instructions=measurement, warmup=warmup, runs=22, authorized_jobs=22,
          user_direct_launch_authorized=not a.user_launch))
    frozen = [root / 'manifest.json', root / 'scope.json', start]
    for sub in ('configuration', 'runtime', 'validation', 'source-evidence'):
        frozen.extend(p for p in (root / sub).rglob('*') if p.is_file())
    write(root / 'validation/input-sha256.json', {str(p.relative_to(root)): digest(p) for p in frozen})
    print(json.dumps(dict(prepared=True, root=str(root), binary_sha256=sha, runs=22, jobs=22, command=wrapper)))


def analyze(a):
    root = a.root.resolve()
    sys.path.insert(0, str(root / 'runtime'))
    from analyze_pdip_virtual_pair import stats_blocks
    from run_pdip_virtual_matrix import digest as check_digest, identity as check_identity
    status = json.loads((root / 'run-status.json').read_text())
    assert status['state'] == 'complete' and status['exit_code'] == 0
    assert status['progress']['complete'] == status['progress']['discovered'] == 22
    ready = json.loads((root / 'validation/launch-readiness.json').read_text())
    assert check_digest(root / 'binary/gem5.fast') == ready['binary_sha256']
    for rel, sha in json.loads((root / 'validation/input-sha256.json').read_text()).items():
        assert check_digest(root / rel) == sha, rel
    for e in json.loads((root / 'validation/external-inputs.json').read_text()):
        assert check_identity(Path(e['path'])) == e['identity'], e['path']
    manifest = json.loads((root / 'manifest.json').read_text())
    rows = []
    for e in manifest['runs']:
        out = Path(e['run_output'])
        exited = json.loads((out / 'exit.json').read_text())
        assert exited['complete'] and exited['exit_code'] == 0 and not exited['timed_out']
        board = json.loads((out / 'config.json').read_text())['board']
        for cache in board['cache_hierarchy']['l2caches']:
            require_policy(cache['replacement_policy'])
        stats = stats_blocks(out / 'stats.txt')[-1]
        pdip_path = board['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1]['path']
        for key in manifest['removed_historical_zero_stats']:
            assert pdip_path + '.virtualMetadata.' + key not in stats
        prefix = 'board.cache_hierarchy.l2caches1.'
        row = dict(workload=e['workload'], arm=e['arm'])
        for key in ('selectedA', 'selectedB'):
            row[key] = int(stats[prefix + 'replacement_policy.' + key]); assert row[key] >= 0
        assert row['selectedA'] + row['selectedB'] > 0
        for key in ('demandMisses::total', 'demandAccesses::total'):
            value = stats[prefix + key]; assert math.isfinite(value) and value >= 0
            row[key] = int(value)
        rows.append(row)
    # Common analyzer performs every existing PDIP/config/ROI/lifecycle gate
    # and publishes only after all22 pass. Extra DRRIP outputs follow it.
    if getattr(a, 'common_analyzer', None):
        common_path = a.common_analyzer.resolve()
        spec = importlib.util.spec_from_file_location('completed_common_analyzer', common_path)
        analyze_pdip_baseline_virtual = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(analyze_pdip_baseline_virtual)
    else:
        import analyze_pdip_baseline_virtual
    previous = sys.argv
    try:
        sys.argv = [previous[0], '--root', str(root)]
        analyze_pdip_baseline_virtual.main()
    finally:
        sys.argv = previous
    out = root / 'analysis'
    if getattr(a, 'common_analyzer', None):
        write(out / 'analyzer-revision.json', dict(
            path=str(common_path), sha256=digest(common_path),
            frozen_common_sha256=digest(root / 'runtime/analyze_pdip_baseline_virtual.py'),
            reason='Keep workload-zero-hit results; require direct-path exercise at suite level. '
                   'Explicitly require removed schema fields absent. Frozen inputs unchanged.'))
    with (out / 'replacement.csv').open('w', newline='') as stream:
        w = csv.DictWriter(stream, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    write(out / 'replacement-validation.json', dict(passed=True, runs=22, binary_sha256=ready['binary_sha256'],
          policy=manifest['expected_l2_replacement'], limits='selectedA/B are dispatches, not miss/sample counts'))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 2, figsize=(14, 5))
    workloads = [e['workload'] for e in manifest['workloads']]
    for arm, offset in [('pdip', -.2), ('virtual-pdip', .2)]:
        values = [next(r for r in rows if r['workload'] == w and r['arm'] == arm) for w in workloads]
        axes[0].bar([i+offset for i in range(11)], [r['demandMisses::total'] for r in values], .4, label=arm)
        axes[1].bar([i+offset for i in range(11)], [r['selectedA']/(r['selectedA']+r['selectedB']) for r in values], .4, label=arm)
    for ax in axes:
        ax.set_xticks(range(11), [w.removeprefix('benchbase-').split('.')[0] for w in workloads], rotation=55, ha='right'); ax.legend()
    axes[0].set_title('L2 demandMisses (includes upstream prefetch reads)'); axes[0].set_ylabel('Raw count')
    axes[1].set_title('BRRIP share of victim-selection dispatches'); axes[1].set_ylim(0, 1)
    fig.tight_layout()
    for ext in ('png', 'pdf'): fig.savefig(out / ('replacement.' + ext), dpi=160)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__); sub = p.add_subparsers(dest='action', required=True)
    s = sub.add_parser('prepare')
    for flag in ('root', 'reference', 'smoke-root', 'gem5'): s.add_argument('--'+flag, type=Path, required=True)
    s.add_argument('--warmup-insts', type=int, default=1000000)
    s.add_argument('--measurement-insts', type=int, default=10000000)
    s.add_argument('--configuration-dir', type=Path, help='Reuse an already frozen configuration tree')
    s.add_argument('--user-launch', action='store_true', help='Prepare commands only, record user launch requirement')
    s = sub.add_parser('analyze'); s.add_argument('--root', type=Path, required=True)
    s.add_argument('--common-analyzer', type=Path,
                   help='Explicit offline analyzer revision; frozen runtime remains verified and unchanged')
    a = p.parse_args(); {'prepare': prepare, 'analyze': analyze}[a.action](a)
