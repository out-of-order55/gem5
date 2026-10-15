#!/usr/bin/env python3
"""Matched FDIP / event-trigger PDIP / buffered encoded PDIP with a shared L2 TLB."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import sys

REPO = Path('/data1/GB/gem5')
ARMS = ('fdip', 'pdip', 'pdip-opt')
DISABLE_PTW_CACHE = False


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as handle:
        for data in iter(lambda: handle.read(1024 * 1024), b''):
            value.update(data)
    return value.hexdigest()


def owned_processes(root):
    processes = []
    for directory in Path('/proc').iterdir():
        if not directory.name.isdecimal() or int(directory.name) == os.getpid():
            continue
        try:
            argv = (directory / 'cmdline').read_bytes().decode(errors='replace').split('\0')
            names = {Path(a).name for a in argv}
            if any(str(root) in a for a in argv) and names.intersection(
                    {'gem5.fast', 'time', 'run_ptw8_three_arm.py', 'run_experiment.py',
                     'run_experiment.sh', 'launch.sh', 'run_l2_tlb_three_arm.py'}):
                processes.append(dict(pid=int(directory.name), argv=argv))
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            pass
    return processes


def verify(root):
    manifest = json.loads((root / 'provenance.json').read_text())
    require(manifest.get('disable_ptw_cache', False) == DISABLE_PTW_CACHE,
            'PTW cache setting differs from the frozen experiment')
    for path, sha in manifest['frozen_sha256'].items():
        require(digest(root / path) == sha, 'frozen artifact changed: ' + path)
    for item in manifest['external_inputs']:
        stat = Path(item['path']).stat()
        require([stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns]
                == item['identity'], 'external input identity changed: ' + item['path'])
    return manifest


def options(arm):
    ptw = (('--disable-ptw-cache',) if DISABLE_PTW_CACHE
           else ('--ptw-cache-size', '32KiB'))
    base = (*ptw, '--l2-tlb-entries', '1536',
            '--l2-tlb-latency', '8', '--pdip-training-probability', '25',
            '--pdip-key-mode', 'unified-trigger')
    if arm == 'pdip':
        return base + ('--pdip-virtual-targets', '--pdip-event-trigger-training',
                       '--no-pdip-target-encoding-usefulness-feedback')
    if arm == 'pdip-opt':
        return base + ('--pdip-source-relative-target-encoding',
                       '--pdip-target-encoding-payload-bits', '60',
                       '--pdip-target-encoding-confidence-bits', '2',
                       '--pdip-target-encoding-usefulness-feedback',
                       '--pdip-buffered-trigger-training', '--pdip-buffered-trigger-entries', '6',
                       '--pdip-buffered-trigger-queue-margin', '10')
    return base


def install_runtime(root):
    os.environ.update(PDIP_REPO_ROOT=str(REPO),
                      PDIP_GEM5_BIN=str(root / 'binary/gem5.fast'),
                      PDIP_GEM5_CONFIG=str(root / 'configuration/svr-simpoint-run-x86.py'))
    runtime = root / 'runtime/util/prefetch_reproduction'
    sys.path[:0] = [str(runtime), str(runtime / 'plots/03_diagnostics'),
                    str(runtime / 'plots/05_smoke_setup')]
    import common
    # The arm label selects the prefetch topology, never changes other flags.
    original = common.config_flags
    common.config_flags = lambda arm: ('--pdip',) if arm == 'pdip-opt' else original(arm)
    return common


def execute(root, action, common, jobs):
    points = list(csv.DictReader((root / 'inputs/quick-points.csv').open()))
    if action.startswith('smoke'):
        points = [p for p in points if p['workload'] == 'benchbase-twitter']
    out = root / ('formal/results' if action in ('formal', 'dry-run') else action)
    if action == 'formal':
        ready = json.loads((root / 'smoke-validation/validation.json').read_text())
        require(ready['ready'] and ready['binary_sha256'] == digest(root / 'binary/gem5.fast'),
                'validated smoke required')
        require(ready.get('ptw_cache_enabled', True) == (not DISABLE_PTW_CACHE),
                'smoke used a different PTW cache setting')
        for path, sha in ready['raw_artifacts'].items():
            require(digest(root / path) == sha, 'smoke evidence changed')
        state = json.loads((root / 'formal/run-status.json').read_text())
        require(state['state'] in ('starting', 'running') and state['expected_runs'] == 33
                and state['jobs'] == jobs, 'user-executed wrapper required')
    require(action == 'dry-run' or not list(out.rglob('gem5.log')), 'outputs exist')
    if action != 'dry-run':
        out.mkdir(parents=True, exist_ok=True)
    checkpoint, simpoints = common.prepare_paper_inputs(root / 'input-links',
                                                       [p['workload'] for p in points], 'simpoint')
    test = 1000000 if action == 'smoke' else 0
    warmup, measurement = (100000, 100000) if action == 'smoke-reset' else (10000000, 100000000)
    tasks = [(p, arm) for p in points for arm in ARMS]
    if action == 'dry-run':
        commands = [common.command_for_paper(out, p['workload'], arm, checkpoint, simpoints,
                    512, 8, 8192, 'lru', False, 'simpoint', 0, warmup, measurement,
                    simpoint_id=int(p['sid']), pdip_options=options(arm)) for p, arm in tasks]
        require(len(commands) == 33 and all(
                (('--disable-ptw-cache' in c and '--ptw-cache-size' not in c)
                 if DISABLE_PTW_CACHE else
                 (c.count('--ptw-cache-size') == 1 and
                  c[c.index('--ptw-cache-size') + 1] == '32KiB'))
                and c[c.index('--l2-tlb-entries') + 1] == '1536'
                and c[c.index('--l2-tlb-latency') + 1] == '8' for c in commands), 'invalid matrix argv')
        (root / 'dry-run-commands.json').write_text(json.dumps(commands, indent=2) + '\n')
        ptw = 'disabled' if DISABLE_PTW_CACHE else '32KiB'
        print(f'Static matrix: 33 commands, one binary, L2TLB1536/8cycles, '
              f'PTW Cache {ptw} on every arm, max jobs16')
        return
    failures = 0
    common._stop_event.clear()
    signal.signal(signal.SIGINT, common._stop_all)
    signal.signal(signal.SIGTERM, common._stop_all)
    # Workload-major order interleaves all three arms; one shared executor caps
    # total gem5 processes rather than independently granting 16 to each arm.
    with ThreadPoolExecutor(max_workers=jobs) as executor:
        futures = [executor.submit(common._run_paper_job, out, p['workload'], arm,
                   checkpoint, simpoints, 512, 8, 8192, 'lru', False,
                   24000 if action == 'formal' else 600, False, 'simpoint', test,
                   warmup, measurement, int(p['sid']), pdip_options=options(arm))
                   for p, arm in tasks]
        for future in as_completed(futures):
            try:
                failures += not future.result()
            except Exception as error:
                failures += 1
                print(str(error), file=sys.stderr)
    require(failures == 0, f'{failures} failed jobs; no partial aggregate')


def check_run(run, arm, mode, root, common):
    from pdip_baseline import RAW_VA_BASELINE_PARAMS, EVENT_TRIGGER_BASELINE_PARAMS
    from validate_prefetch_metrics_v2 import COUNTERS, SHARED, read_counts, check_counts
    from analyze_pdip_redirect_margin_buf import check_ftq_lookup, check_source_lookup, sparse_histogram_bins
    for name in ('config.json', 'stats.txt', 'gem5.log', 'command.json', 'exit-status.json'):
        require((run / name).is_file() and (run / name).stat().st_size, 'missing ' + str(run / name))
    log = (run / 'gem5.log').read_text()
    marker = 'end of short instruction test' if mode == 'smoke' else 'end of SimPoint interval'
    require(log.count(marker) == 1 and not re.search(r'fatal:|panic:|Traceback|Assertion .*failed', log),
            'bad completion ' + str(run))
    status = json.loads((run / 'exit-status.json').read_text())
    require(status['complete'] and status['exit_code'] == 0 and not status['timed_out']
            and not status['cancelled'], 'bad exit')
    require(not list(run.glob('*.sqlite*')), 'unexpected DB')
    command = json.loads((run / 'command.json').read_text())
    require(Path(command[0]) == root / 'binary/gem5.fast' and
            Path(command[2]) == root / 'configuration/svr-simpoint-run-x86.py', 'wrong binary/config')
    if DISABLE_PTW_CACHE:
        require('--disable-ptw-cache' in command and
                '--ptw-cache-size' not in command, 'PTW cache must be disabled')
    else:
        require('--disable-ptw-cache' not in command and
                command.count('--ptw-cache-size') == 1 and
                command[command.index('--ptw-cache-size') + 1] == '32KiB',
                'wrong inherited PTW setting')
    config = json.loads((run / 'config.json').read_text())['board']
    blocks = common.stats_blocks(run / 'stats.txt')
    expected_blocks = 1 if mode == 'smoke' else 2
    require(len(blocks) == expected_blocks, 'wrong stats blocks')
    core = config['processor']['cores'][1]['core']['path']
    measurement = 1000000 if mode == 'smoke' else 100000 if mode == 'smoke-reset' else 100000000
    key = '--test-insts' if mode == 'smoke' else '--measurement-insts'
    require(int(command[command.index(key) + 1]) == measurement and
            measurement <= blocks[-1][core + '.thread_0.numInsts'] <= measurement + 12, 'wrong ROI')
    if mode != 'smoke':
        warmup = 100000 if mode == 'smoke-reset' else 10000000
        require(log.count('end of warmup, starting to simulate SimPoint') == 1 and
                int(command[command.index('--warmup-insts') + 1]) == warmup and
                warmup <= blocks[0][core + '.thread_0.numInsts'] <= warmup + 12, 'wrong warmup')
    geometry = dict(size=32768, assoc=4, tag_latency=1, data_latency=1,
                    response_latency=1, mshrs=20, tgts_per_mshr=12)
    caches = config['cache_hierarchy'].get('mmucaches', [])
    mmubuses = config['cache_hierarchy'].get('mmubuses', [])
    cores = config['processor']['cores']
    require(len(caches) == len(mmubuses) ==
            (0 if DISABLE_PTW_CACHE else len(cores)), 'wrong PTW cache count')
    if DISABLE_PTW_CACHE:
        require(not any('.mmucaches' in key for stats in blocks for key in stats),
                'disabled PTW cache emitted counters')
    for i, core_config in enumerate(cores):
        if not DISABLE_PTW_CACHE:
            mmu = caches[i]
            require(all(mmu[k] == v for k, v in geometry.items()) and
                    mmu['tags']['block_size'] == 64, 'wrong MMUCache geometry')
        bus = (config['cache_hierarchy']['l2buses'][i]
               if DISABLE_PTW_CACHE else mmubuses[i])
        cpu = core_config['core']
        bp = cpu['branchPred']
        require(bp['btb']['numEntries'] == 8192 and bp['btb']['victimBtb'] is None and
                not any(bp.get(k) for k in ('enableFecBtb', 'enableIdealFecBtb', 'enableIdealFecBim')),
                'wrong BTB features')
        for side in ('itb', 'dtb'):
            tlb = cpu['mmu'][side]
            require(tlb['size'] == 64 and tlb['next_level'] == cpu['mmu']['l2']['path'] and
                    'ptw_cache_entries' not in tlb and
                    'instruction_translation_pipeline' not in tlb and
                    tlb['walker']['port']['peer'].startswith(bus['path'] + '.cpu_side_ports['),
                    'wrong L1/L2/walker topology')
        l2 = cpu['mmu']['l2']
        require(l2['size'] == 1536 and l2['lookup_latency'] == 8
                and l2['walker'] is None and l2['next_level'] is None,
                'wrong shared L2 TLB')
        for stats in blocks:
            root_counts = {k: 0 for k in ('l2Lookups', 'l2Hits', 'l2Misses')}
            for side in ('itb', 'dtb'):
                prefix = cpu['mmu'][side]['path'] + '.'
                n = lambda k: stats[prefix + k]
                require(n('l2Lookups') == n('l2Hits') + n('l2Misses') and
                        n('l2Refills') == n('l2Hits'), 'L1/L2 counter closure')
                for key in root_counts:
                    root_counts[key] += n(key)
            for root_key, suffix in (('l2Lookups', 'Accesses'), ('l2Misses', 'Misses')):
                require(sum(stats[l2['path'] + '.' + mode + suffix]
                            for mode in ('rd', 'wr', 'ex')) == root_counts[root_key],
                        'shared L2 counter closure')
        if not DISABLE_PTW_CACHE:
            require(mmu['cpu_side']['peer'] == bus['path'] + '.mem_side_ports[0]' and
                    mmu['mem_side']['peer'].startswith(
                        config['cache_hierarchy']['l2buses'][i]['path']
                        + '.cpu_side_ports['), 'changed PTW topology')
    for i, l1 in enumerate(config['cache_hierarchy']['l1icaches']):
        multi = l1['prefetcher']
        children = multi['prefetchers']
        require([c['type'] for c in children] == ['FetchDirectedPrefetcher'] +
                ([] if arm == 'fdip' else ['PriorityDirectedPrefetcher']), 'wrong prefetch topology')
        require(all(c['cpu'] == config['processor']['cores'][i]['core']['path'] for c in children),
                'wrong configured CPU')
        if arm != 'fdip':
            expected = dict(EVENT_TRIGGER_BASELINE_PARAMS if arm == 'pdip'
                            else RAW_VA_BASELINE_PARAMS)
            if arm == 'pdip-opt':
                expected.update(virtual_targets=False, source_relative_target_encoding=True, target_encoding_usefulness_feedback=True,
                                buffered_trigger_training=True, buffered_trigger_entries=6,
                                buffered_trigger_queue_margin=10, target_encoding_payload_bits=60,
                                target_encoding_confidence_bits=2)
            require(all(children[1].get(k) == v for k, v in expected.items()), 'wrong PDIP features')
        for stats in blocks:
            counts = []
            for child in children:
                path = child['path']
                c = read_counts(stats, path)
                check_counts(c, stats, path)
                require(stats.get(l1['path'] + '.HardPFReq.mshrMisses::' + path.split('.', 1)[1], 0)
                        == c['accepted'], 'acceptance source mismatch')
                counts.append(c)
                if child['type'] == 'PriorityDirectedPrefetcher':
                    prefix = path + '.'
                    n = lambda k: stats[prefix + k]
                    check_ftq_lookup(stats, prefix)
                    check_source_lookup(stats, prefix)
                    require(n('tableLookups') == n('predictorHits') + n('predictorMisses'), 'lookup closure')
                    bins = sparse_histogram_bins(stats, prefix + 'bufferedTriggerLeadCycles::')
                    require(n('bufferedTriggerSelected') == n('bufferedTriggerTimelySelected') +
                            n('bufferedTriggerFallback') == n('bufferedTriggerLeadCycles::samples') ==
                            sum(bins.values()), 'buffer selection closure')
                    require(n('bufferedRedirectSeen') == sum(n(k) for k in
                            ('bufferedTriggerObserved', 'bufferedRedirectIgnored',
                             'bufferedRedirectRejected', 'bufferedRedirectDuplicate')), 'redirect closure')
                    require(n('pdipQueueIssued') == n('pdipAccepted') + n('pdipDropped') and
                            n('pdipAccepted') == n('pdipAcceptedRefills') + n('pdipOutstandingInflight') and
                            n('pdipAccepted') == c['accepted'] and
                            n('pdipAcceptedRefills') == c['fillSamples'], 'PDIP cohort closure')
                    require(c['physicalCandidates'] == 0 and n('targetTranslationRequests') == c['translationStarted']
                            and n('targetTranslationSuccess') == c['translationSuccess']
                            and n('targetTranslationFailures') == c['translationFailed'], 'VA translation closure')
                    if arm == 'pdip':
                        require(all(n(k) == 0 for k in ('bufferedRedirectSeen', 'bufferedTriggerSelected',
                                'bufferedTriggerLookups', 'targetEncodingVictimEvictions',
                                'targetEncodingConfidenceIncrements', 'targetEncodingConfidenceDecrements',
                                'targetEncodingConfidenceInvalidations')), 'disabled path executed')
            total = read_counts(stats, multi['path'])
            check_counts(total, stats, multi['path'])
            require(all(total[k] == sum(c[k] for c in counts) for k in COUNTERS if k not in SHARED)
                    and all(total[k] == c[k] for c in counts for k in SHARED), 'Multi sum closure')
            require(total['demandEpisodes'] == sum(c['timelyEpisodes'] for c in counts) +
                    total['demandMissEpisodes'] + total['demandUnknownEpisodes'], 'demand closure')
    for stats in blocks:
        for mmu in caches:
            n = lambda field: stats.get(mmu['path'] + '.overall' + field + '::total', 0)
            require(n('Accesses') == n('Hits') + n('Misses'), 'MMU closure')
    final = blocks[-1]
    insts, cycles = (int(final[core + '.' + k]) for k in ('commitStats0.numInsts', 'numCycles'))
    require(math.isclose(insts / cycles, final[core + '.ipc'], abs_tol=1e-6), 'IPC mismatch')
    child = config['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][-1]
    c = read_counts(final, child['path'])
    useful = c['timelyUseful'] + c['lateUseful']
    mmu = caches[1]['path'] if caches else None
    l2_counts = {key: int(sum(final[core + '.mmu.' + side + '.' + key]
                             for side in ('itb', 'dtb')))
                 for key in ('l2Lookups', 'l2Hits', 'l2Misses', 'walks')}
    return dict(workload=run.parents[1].name, sid=run.name.split('-')[-1], arm=arm,
                instructions=insts, cycles=cycles, ipc=insts / cycles,
                accepted=c['accepted'], dequeued=c['dequeued'], accuracy=useful / c['accepted'] if c['accepted'] else 0,
                timelyRate=c['timelyUseful'] / useful if useful else 0,
                timelyUseful=c['timelyUseful'], lateUseful=c['lateUseful'],
                translationStarted=c['translationStarted'], translationSuccess=c['translationSuccess'],
                translationFailed=c['translationFailed'], unknown=c['unknown'], pending=c['pending'],
                bufferSelected=int(final.get(child['path'] + '.bufferedTriggerSelected', 0)),
                mmuHits=int(final.get(mmu + '.overallHits::total', 0)) if mmu else 0,
                mmuMisses=int(final.get(mmu + '.overallMisses::total', 0)) if mmu else 0,
                ptwCacheEnabled=int(not DISABLE_PTW_CACHE), **l2_counts)


def analyze(root, smoke, out, common):
    require(not out.exists(), 'choose a new analysis directory')
    require(not owned_processes(root), 'owned runner/gem5 remains')
    points = list(csv.DictReader((root / 'inputs/quick-points.csv').open()))
    if smoke:
        points = [p for p in points if p['workload'] == 'benchbase-twitter']
    else:
        state = json.loads((root / 'formal/run-status.json').read_text())
        require(state['state'] == 'complete' and state['exit_code'] == 0 and
                state['progress']['complete'] == 33 and not state['progress']['failed'], '33/33 required')
    rows, hashes = [], {}
    for mode in (('smoke', 'smoke-reset') if smoke else ('formal',)):
        source = root / ('formal/results' if mode == 'formal' else mode)
        require(len(list(source.glob('*/*/simpoint-*/config.json'))) == len(points) * 3, 'wrong run count')
        for point in points:
            for arm in ARMS:
                run = source / point['workload'] / arm / ('simpoint-' + point['sid'])
                rows.append(dict(mode=mode, **check_run(run, arm, mode, root, common)))
                for name in ('config.json', 'stats.txt', 'gem5.log', 'command.json', 'exit-status.json'):
                    hashes[str((run / name).relative_to(root))] = digest(run / name)
    if smoke:
        require(all(r['accepted'] > 0 and
                    (DISABLE_PTW_CACHE or (r['mmuHits'] > 0 and r['mmuMisses'] > 0))
                    for r in rows),
                'prefetch/MMU paths not exercised')
        require(all(r['l2Lookups'] > 0 and r['l2Hits'] > 0 and
                    r['l2Misses'] > 0 and r['walks'] > 0 for r in rows),
                'L2 TLB and walker paths not exercised')
        require(all(r['translationStarted'] > 0 and r['translationSuccess'] > 0
                    for r in rows if r['arm'] != 'fdip'), 'VA path not exercised')
        require(all(r['bufferSelected'] > 0 for r in rows if r['arm'] == 'pdip-opt'), 'buf not exercised')
    require(not owned_processes(root), 'owned process appeared during validation')
    out.mkdir(parents=True)
    with (out / 'per-workload.csv').open('w') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    (out / 'validation.json').write_text(json.dumps(dict(ready=True, completed=len(rows),
        ptw_cache_enabled=not DISABLE_PTW_CACHE,
        binary_sha256=digest(root / 'binary/gem5.fast'), raw_artifacts=hashes,
        checks='actual configs / ROI / V2 / PDIP / buf / MMU / L2 TLB / no residual processes'), indent=2) + '\n')
    if not smoke:
        ratios = []
        for point in points:
            group = {r['arm']: r for r in rows if r['workload'] == point['workload']}
            ratios.append(dict(workload=point['workload'], sid=point['sid'],
                pdip_over_fdip=group['pdip']['ipc'] / group['fdip']['ipc'],
                opt_over_fdip=group['pdip-opt']['ipc'] / group['fdip']['ipc'],
                opt_over_pdip=group['pdip-opt']['ipc'] / group['pdip']['ipc']))
        keys = ('pdip_over_fdip', 'opt_over_fdip', 'opt_over_pdip')
        geomeans = {k: math.exp(sum(math.log(r[k]) for r in ratios) / len(ratios)) for k in keys}
        ratios.append(dict(workload='GeoMean', sid='', **geomeans))
        with (out / 'ipc-ratios.csv').open('w') as handle:
            writer = csv.DictWriter(handle, fieldnames=list(ratios[0]), lineterminator='\n')
            writer.writeheader(); writer.writerows(ratios)
        (out / 'summary.json').write_text(json.dumps(geomeans, indent=2) + '\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    fig, ax = plt.subplots(figsize=(13, 5))
    if smoke:
        ax.bar([r['mode'] + '/' + r['arm'] for r in rows], [r['ipc'] for r in rows])
        ax.set_ylabel('Smoke IPC (implementation validation only)')
    else:
        x = np.arange(len(ratios))
        for i, key in enumerate(keys):
            ax.bar(x + (i - 1) * .25, [r[key] for r in ratios], .25, label=key)
        ax.set_xticks(x, [r['workload'].replace('benchbase-', '') for r in ratios], rotation=35, ha='right')
        ax.axhline(1, color='black', linewidth=.6)
        ax.set_ylabel('IPC ratio; equal-weight GeoMean of 11 selected points')
        ax.legend()
    fig.tight_layout()
    for ext in ('png', 'pdf'):
        fig.savefig(out / ('metrics.' + ext), dpi=180)
    plt.close(fig)
    print(f'Validated {len(rows)} runs: {out}')


def main():
    global DISABLE_PTW_CACHE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--action', choices=('verify', 'dry-run', 'smoke', 'smoke-reset',
                        'validate-smoke', 'formal', 'analyze'), required=True)
    parser.add_argument('--jobs', type=int, default=16)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--disable-ptw-cache', action='store_true',
                        help='Remove dedicated PTW caches; retain L1/L2 TLBs')
    args = parser.parse_args()
    DISABLE_PTW_CACHE = args.disable_ptw_cache
    root = args.root.resolve()
    require(1 <= args.jobs <= 16, 'jobs must be 1..16')
    verify(root)
    common = install_runtime(root)
    if args.action in ('validate-smoke', 'analyze'):
        analyze(root, args.action == 'validate-smoke',
                args.out.resolve() if args.out else root / ('smoke-validation' if args.action == 'validate-smoke' else 'analysis'), common)
    elif args.action != 'verify':
        execute(root, args.action, common, args.jobs)
    else:
        print('Frozen artifacts and external input identities verified')


if __name__ == '__main__':
    main()
