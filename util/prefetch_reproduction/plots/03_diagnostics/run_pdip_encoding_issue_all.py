#!/usr/bin/env python3
"""Matched raw-VA PDIP, gated encoding and unconditional encoded issuance."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import sys

ARMS = ('pdip', 'encoding-gated', 'encoding-all')


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()


def options(arm):
    base = ('--disable-ptw-cache', '--l2-tlb-entries', '1536', '--l2-tlb-latency', '8',
            '--pdip-training-probability', '25', '--pdip-key-mode', 'unified-trigger',
            '--pdip-event-trigger-training', '--no-pdip-target-encoding-usefulness-feedback')
    if arm == 'pdip':
        return base + ('--pdip-virtual-targets',)
    enc = ('--pdip-source-relative-target-encoding', '--pdip-target-encoding-payload-bits', '60',
           '--pdip-target-encoding-confidence-bits', '2')
    return base + enc + (('--pdip-target-encoding-issue-all',) if arm == 'encoding-all' else ())


def install(root):
    os.environ.update(PDIP_REPO_ROOT=str(Path.cwd()), PDIP_GEM5_BIN=str(root / 'binary/gem5.fast'),
                      PDIP_GEM5_CONFIG=str(root / 'configuration/svr-simpoint-run-x86.py'))
    runtime = root / 'runtime/util/prefetch_reproduction'
    sys.path[:0] = [str(runtime), str(runtime / 'plots/03_diagnostics'), str(runtime / 'plots/05_smoke_setup')]
    import common
    original = common.config_flags
    common.config_flags = lambda arm: ('--pdip',) if arm in ARMS else original(arm)
    return common


def verify(root):
    m = json.loads((root / 'provenance.json').read_text())
    for rel, sha in m['frozen_sha256'].items():
        require(digest(root / rel) == sha, 'changed frozen input: ' + rel)
    for item in m['external_inputs']:
        s = Path(item['path']).stat()
        require([s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns] == item['identity'],
                'external input changed: ' + item['path'])
    return m


def execute(root, action, jobs, common, arms=ARMS):
    points = list(csv.DictReader((root / 'inputs/quick-points.csv').open()))
    smoke = action in ('smoke', 'smoke-four')
    if smoke:
        workload = 'benchbase-twitter' if action == 'smoke' else 'verilator'
        points = [p for p in points if p['workload'] == workload]
        require(len(points) == 1, 'missing smoke point: ' + workload)
    out = root / ('smoke' if smoke else 'formal/results')
    for p in points:
        require(not list((out / p['workload']).rglob('gem5.log')), 'existing simulation output')
    expected = len(points) * len(arms)
    if action == 'formal':
        ready = json.loads((root / 'smoke-validation/validation.json').read_text())
        require(ready['ready'] and ready['binary_sha256'] == digest(root / 'binary/gem5.fast'), 'validated smoke required')
        for rel, sha in ready['raw_artifacts'].items():
            require(digest(root / rel) == sha, 'smoke evidence changed')
        wrapper = json.loads((root / 'formal/run-status.json').read_text())
        require(wrapper['state'] in ('starting', 'running') and wrapper['expected_runs'] == expected and wrapper['jobs'] == jobs,
                'user-executed matching wrapper required')
    checkpoint, simpoints = common.prepare_paper_inputs(root / 'input-links', [p['workload'] for p in points], 'simpoint')
    test = 10000000 if smoke else 0
    tasks = [(p, arm) for p in points for arm in arms]
    commands = [common.command_for_paper(out, p['workload'], arm, checkpoint, simpoints, 512, 8, 8192, 'lru', False,
                'simpoint', test, 10000000, 100000000, simpoint_id=int(p['sid']), pdip_options=options(arm)) for p, arm in tasks]
    if action == 'dry-run':
        require(len(commands) == expected, 'wrong matrix size')
        (root / 'dry-run-commands.json').write_text(json.dumps(commands, indent=2) + '\n')
        print(f'{expected} commands; no simulations launched')
        return
    common._stop_event.clear()
    signal.signal(signal.SIGINT, common._stop_all)
    signal.signal(signal.SIGTERM, common._stop_all)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = [pool.submit(common._run_paper_job, out, p['workload'], arm, checkpoint, simpoints, 512, 8, 8192,
                   'lru', False, 900 if smoke else 24000, False, 'simpoint', test,
                   10000000, 100000000, int(p['sid']), pdip_options=options(arm)) for p, arm in tasks]
        failures = sum(not f.result() for f in as_completed(futures))
    require(failures == 0, f'{failures} simulation failures')


def analyze(root, smoke, out, common, arms=ARMS):
    from run_l2_tlb_three_arm import owned_processes
    require(not out.exists(), 'choose a new analysis output')
    require(not owned_processes(root), 'runner/gem5 remains')
    points = list(csv.DictReader((root / 'inputs/quick-points.csv').open()))
    if smoke:
        points = [p for p in points if p['workload'] in ('benchbase-twitter', 'verilator')]
    else:
        s = json.loads((root / 'formal/run-status.json').read_text())
        require(s['state'] == 'complete' and s['exit_code'] == 0 and s['progress']['complete'] == len(points) * len(arms) and
                all(s['progress'][k] == 0 for k in ('failed', 'incomplete', 'pending')), 'complete selected matrix required')
    # Keep the frozen strict checks; only adapt arm expectations and bounded test length.
    src = (root / 'runtime/util/prefetch_reproduction/plots/03_diagnostics/run_l2_tlb_three_arm.py').read_text()
    begin = src.index('            expected = dict(EVENT_TRIGGER_BASELINE_PARAMS')
    end = src.index('            require(all(children[1].get(k)', begin)
    replacement = '''            expected = dict(EVENT_TRIGGER_BASELINE_PARAMS)
            expected['target_encoding_issue_all'] = (arm == 'encoding-all')
            if arm != 'pdip':
                expected.update(virtual_targets=False, source_relative_target_encoding=True,
                                target_encoding_payload_bits=60, target_encoding_confidence_bits=2)
'''
    src = (src[:begin] + replacement + src[end:]).replace("1000000 if mode == 'smoke'", "10000000 if mode == 'smoke'")
    ns = dict(__name__='frozen_issue_all_validation')
    exec(compile(src, '<frozen issue-all validation>', 'exec'), ns)
    ns['DISABLE_PTW_CACHE'] = True
    rows, hashes = [], {}
    source = root / ('smoke' if smoke else 'formal/results')
    require(len(list(source.glob('*/*/simpoint-*/stats.txt'))) == len(points) * len(arms), 'wrong run count')
    for p in points:
        for arm in arms:
            run = source / p['workload'] / arm / ('simpoint-' + p['sid'])
            row = ns['check_run'](run, arm, 'smoke' if smoke else 'formal', root, common)
            cfg = json.loads((run / 'config.json').read_text())['board']
            pf = cfg['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1]
            st = common.stats_blocks(run / 'stats.txt')[-1]
            prefix = pf['path'] + '.'
            require(pf['target_encoding_issue_all'] == (arm == 'encoding-all'), 'issue-all config mismatch')
            for k in ('candidates', 'trainingEvents', 'targetEncodingConfidenceIncrements', 'targetEncodingConfidenceDecrements'):
                row[k] = int(st[prefix + k])
            row['live_confidence_zero'] = sum(int(st[prefix + f'targetEncodingConfidenceByTargetCount::Targets{i}_Confidence0']) for i in range(1, 5))
            row['stored_four_target_rows'] = sum(int(st[prefix + f'targetEncodingConfidenceByTargetCount::Targets4_Confidence{c}']) for c in range(4)) // 4
            total_prefix = cfg['cache_hierarchy']['l1icaches'][1]['prefetcher']['path'] + '.prefetchMetricsV2.'
            for k in ('accepted', 'timelyUseful', 'lateUseful', 'timelyEpisodes', 'demandEpisodes', 'demandMissEpisodes'):
                row['system_' + k] = int(st[total_prefix + k])
            if smoke:
                require(row['accepted'] > 0 and row['translationStarted'] > 0, 'prefetch path not exercised')
            if arm != 'pdip':
                require(row['bufferSelected'] == 0 and row['targetEncodingConfidenceIncrements'] == row['targetEncodingConfidenceDecrements'] == 0, 'buffer/feedback active')
            rows.append(row)
            for name in ('config.json', 'stats.txt', 'gem5.log', 'command.json', 'exit-status.json'):
                hashes[str((run / name).relative_to(root))] = digest(run / name)
    if smoke:
        all_rows = [r for r in rows if r['arm'] == 'encoding-all']
        require(any(r['live_confidence_zero'] > 0 and r['stored_four_target_rows'] > 0 for r in all_rows), 'low confidence/four-target path not exercised')
        for all_row in all_rows:
            gated = next(r for r in rows if r['workload'] == all_row['workload'] and r['arm'] == 'encoding-gated')
            require(all_row['candidates'] > gated['candidates'], 'unconditional issuance traffic not exercised')
    out.mkdir(parents=True)
    with (out / 'per-workload.csv').open('w') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    (out / 'validation.json').write_text(json.dumps(dict(ready=True, completed=len(rows), binary_sha256=digest(root / 'binary/gem5.fast'),
        raw_artifacts=hashes, checks='actual configs/ROI/V2/Multi/PDIP/L2 TLB/buffer/feedback; smoke low-confidence and four-target rows exercised'), indent=2) + '\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    ratios = []
    if not smoke and len(arms) > 1:
        for p in points:
            g = {r['arm']: r for r in rows if r['workload'] == p['workload']}
            ratios.append(dict(workload=p['workload'], all_over_gated=g['encoding-all']['ipc'] / g['encoding-gated']['ipc'],
                               all_over_pdip=g['encoding-all']['ipc'] / g['pdip']['ipc'], gated_over_pdip=g['encoding-gated']['ipc'] / g['pdip']['ipc']))
        keys = list(ratios[0])[1:]
        ratios.append(dict(workload='GeoMean', **{k: math.exp(sum(math.log(r[k]) for r in ratios) / len(ratios)) for k in keys}))
        with (out / 'ipc-ratios.csv').open('w') as f:
            w = csv.DictWriter(f, fieldnames=list(ratios[0])); w.writeheader(); w.writerows(ratios)
    fig, ax = plt.subplots(figsize=(13, 5))
    if smoke:
        ax.bar([r['workload'] + '\n' + r['arm'] for r in rows], [r['candidates'] for r in rows])
        ax.set_ylabel('Bounded smoke candidates (validation only)')
    elif len(arms) == 1:
        ax.bar([r['workload'] for r in rows], [r['ipc'] for r in rows])
        ax.tick_params(axis='x', labelrotation=35)
        ax.set_ylabel('IPC (single arm; no normalized speedup)')
    else:
        for i, k in enumerate(keys):
            ax.bar([j + (i - 1) * .25 for j in range(len(ratios))], [r[k] for r in ratios], .25, label=k)
        ax.set_xticks(range(len(ratios)), [r['workload'].replace('benchbase-', '') for r in ratios], rotation=35, ha='right')
        ax.axhline(1, color='black', lw=.5); ax.legend(); ax.set_ylabel('IPC ratio; equal-weight selected SimPoints')
    fig.tight_layout()
    for ext in ('png', 'pdf'):
        fig.savefig(out / ('comparison.' + ext), dpi=160)
    print(json.dumps(rows if smoke or len(arms) == 1 else ratios, indent=2))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root', type=Path, required=True)
    ap.add_argument('--action', choices=('dry-run', 'smoke', 'smoke-four', 'formal', 'validate-smoke', 'analyze'), required=True)
    ap.add_argument('--jobs', type=int, default=32)
    ap.add_argument('--out', type=Path)
    ap.add_argument('--arm', choices=ARMS, action='append', help='Select formal/dry-run/analysis arms; default all three')
    a = ap.parse_args()
    require(1 <= a.jobs <= 32, 'jobs must be 1..32')
    arms = tuple(dict.fromkeys(a.arm)) if a.arm else ARMS
    if a.action in ('smoke', 'smoke-four', 'validate-smoke'):
        require(arms == ARMS, 'smoke validation requires all three control arms')
    root = a.root.resolve(); verify(root); common = install(root)
    if a.action in ('validate-smoke', 'analyze'):
        analyze(root, a.action == 'validate-smoke', a.out.resolve() if a.out else root / ('smoke-validation' if a.action == 'validate-smoke' else 'analysis'), common, arms)
    else:
        execute(root, a.action, a.jobs, common, arms)


if __name__ == '__main__':
    main()
